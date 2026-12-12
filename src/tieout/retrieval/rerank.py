"""Cross-encoder reranking on local CPU (BRIEF.md › Indexing and retrieval engine, ADR 0019).

The top `top_n` candidates (default 30) are scored as (question, context header + chunk)
pairs by a bge-reranker cross-encoder and reordered by that score. The model name is a
config value (`retrieval.rerank.model`); both `BAAI/bge-reranker-base` and
`BAAI/bge-reranker-v2-m3` are supported, with no silent fallback between them.

Scores are cached on disk for eval runs, keyed by (model, question, content hash), so
repeated runs over the same candidates cost no CPU (ADR 0019 condition 5). Model weights
download once to the Hugging Face cache (`HF_HOME`), never into the repo or the image.
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from tieout.config import DERIVED_DIR
from tieout.retrieval.dense import Retrieved

MODELS = ("BAAI/bge-reranker-base", "BAAI/bge-reranker-v2-m3")
CACHE_PATH = DERIVED_DIR / "rerank_cache.sqlite"
MAX_LENGTH = 512
BATCH_SIZE = 16

Scorer = Callable[[list[tuple[str, str]]], list[float]]


def passage(c: Retrieved) -> str:
    return f"{c.context_header}\n{c.content}" if c.context_header else c.content


def _key(model: str, question: str, text: str) -> str:
    h = hashlib.sha256()
    for part in (model, question, text):
        h.update(part.encode())
        h.update(b"\0")
    return h.hexdigest()


class ScoreCache:
    """Thread-safe sqlite cache of cross-encoder scores."""

    def __init__(self, path: Path = CACHE_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS scores (key TEXT PRIMARY KEY, score REAL)")
        self._lock = threading.Lock()

    def get(self, keys: Sequence[str]) -> dict[str, float]:
        if not keys:
            return {}
        with self._lock:
            marks = ",".join("?" * len(keys))
            rows = self._db.execute(
                f"SELECT key, score FROM scores WHERE key IN ({marks})", list(keys)
            ).fetchall()
        return {k: float(v) for k, v in rows}

    def put(self, items: dict[str, float]) -> None:
        with self._lock:
            self._db.executemany("INSERT OR REPLACE INTO scores VALUES (?, ?)", items.items())
            self._db.commit()


_models: dict[str, Any] = {}
_load_lock = threading.Lock()
_predict_lock = threading.Lock()  # one CPU inference at a time; torch uses all cores


def cross_encoder_scorer(model: str) -> Scorer:
    if model not in MODELS:
        raise ValueError(f"unsupported reranker {model!r}; expected one of {MODELS}")
    with _load_lock:
        if model not in _models:
            from sentence_transformers import CrossEncoder  # heavy import, only when used

            _models[model] = CrossEncoder(model, max_length=MAX_LENGTH, device="cpu")
    ce = _models[model]

    def score(pairs: list[tuple[str, str]]) -> list[float]:
        with _predict_lock:
            out = ce.predict(pairs, batch_size=BATCH_SIZE, show_progress_bar=False)
        return [float(x) for x in out]

    return score


def rerank(
    question: str,
    hits: list[Retrieved],
    *,
    model: str,
    top_n: int = 30,
    scorer: Scorer | None = None,
    cache: ScoreCache | None = None,
) -> list[Retrieved]:
    """Rerank the first `top_n` hits; the rest keep their order after them.
    Each reranked hit's `score` becomes its cross-encoder score."""
    head, tail = hits[:top_n], hits[top_n:]
    if not head:
        return hits
    texts = [passage(c) for c in head]
    keys = [_key(model, question, t) for t in texts]
    known = cache.get(keys) if cache else {}
    missing = [i for i, k in enumerate(keys) if k not in known]
    if missing:
        fn = scorer or cross_encoder_scorer(model)
        new = fn([(question, texts[i]) for i in missing])
        fresh = {keys[i]: s for i, s in zip(missing, new, strict=True)}
        if cache:
            cache.put(fresh)
        known |= fresh
    order = sorted(range(len(head)), key=lambda i: -known[keys[i]])
    return [replace(head[i], score=known[keys[i]]) for i in order] + tail
