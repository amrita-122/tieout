"""OpenAI embeddings (text-embedding-3-small), with token counting and cost."""

from __future__ import annotations

import time
from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

import tiktoken
from openai import OpenAI

from tieout.config import get_settings
from tieout.llm.base import Usage
from tieout.llm.pricing import cost_usd

MAX_INPUTS_PER_REQUEST = 256
MAX_TOKENS_PER_INPUT = 8191


class EmbedderLike(Protocol):
    """What indexing needs from an embedder (tests pass fakes)."""

    model: str

    def embed(self, texts: Sequence[str]) -> tuple[list[list[float]], Usage]: ...


@lru_cache
def encoding() -> tiktoken.Encoding:
    # cl100k_base is the tokenizer for OpenAI's text-embedding-3 models.
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(encoding().encode(text, disallowed_special=()))


class Embedder:
    def __init__(self, model: str | None = None, client: OpenAI | None = None) -> None:
        s = get_settings()
        self.model = model or s.embedding_model
        self._client = client
        self._api_key = s.openai_api_key

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            if not self._api_key:
                raise RuntimeError("OPENAI_API_KEY is not set (put it in .env)")
            self._client = OpenAI(api_key=self._api_key, max_retries=5, timeout=60.0)
        return self._client

    def embed(self, texts: Sequence[str]) -> tuple[list[list[float]], Usage]:
        vectors: list[list[float]] = []
        tokens = 0
        t0 = time.perf_counter()
        for i in range(0, len(texts), MAX_INPUTS_PER_REQUEST):
            batch = [t if t.strip() else " " for t in texts[i : i + MAX_INPUTS_PER_REQUEST]]
            resp = self.client.embeddings.create(model=self.model, input=batch)
            vectors.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
            tokens += resp.usage.total_tokens
        usage = Usage(
            model=self.model,
            input_tokens=tokens,
            cost_usd=cost_usd(self.model, tokens),
            latency_s=time.perf_counter() - t0,
        )
        return vectors, usage
