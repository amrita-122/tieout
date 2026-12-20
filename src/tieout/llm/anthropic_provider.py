"""Anthropic implementation of LLMProvider (ADR 0007)."""

from __future__ import annotations

import time
from typing import Any

import anthropic
from pydantic import ValidationError

from tieout.config import get_settings
from tieout.llm.base import AgentTurn, LLMResponse, Message, T, ToolCall, ToolSpec, Usage
from tieout.llm.pricing import cost_usd


class AnthropicProvider:
    def __init__(self, client: anthropic.Anthropic | None = None) -> None:
        # A key in .env wins; otherwise the zero-arg client resolves the
        # ANTHROPIC_API_KEY env var or an `ant auth login` profile.
        if client is None:
            key = get_settings().anthropic_api_key
            client = (
                anthropic.Anthropic(api_key=key, max_retries=4, timeout=180.0)
                if key
                else anthropic.Anthropic(max_retries=4, timeout=180.0)
            )
        self.client = client

    @staticmethod
    def _usage(model: str, resp: Any, latency: float) -> Usage:
        u = resp.usage
        inp = u.input_tokens or 0
        out = u.output_tokens or 0
        cr = getattr(u, "cache_read_input_tokens", 0) or 0
        cw = getattr(u, "cache_creation_input_tokens", 0) or 0
        return Usage(
            model=model,
            input_tokens=inp,
            output_tokens=out,
            cache_read_tokens=cr,
            cache_write_tokens=cw,
            cost_usd=cost_usd(model, inp, out, cr, cw),
            latency_s=latency,
        )

    @staticmethod
    def _text(resp: Any) -> str:
        return "".join(b.text for b in resp.content if b.type == "text")

    def _kwargs(
        self,
        model: str,
        system: str,
        user: str,
        max_tokens: int,
        effort: str | None,
        cache_prefix: str | None = None,
    ) -> dict[str, Any]:
        content: Any = user
        if cache_prefix and user.startswith(cache_prefix) and len(cache_prefix) < len(user):
            # Same text, split in two blocks: the shared prefix is cached (5-minute TTL)
            # for the next call that repeats it, e.g. the judge's draft vs final answer.
            content = [
                {"type": "text", "text": cache_prefix, "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": user[len(cache_prefix) :]},
            ]
        kw: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": content}],
        }
        if effort:
            kw["output_config"] = {"effort": effort}
        return kw

    def complete(
        self,
        *,
        model: str,
        system: str,
        user: str,
        max_tokens: int = 4096,
        effort: str | None = None,
    ) -> LLMResponse:
        t0 = time.perf_counter()
        resp = self.client.messages.create(**self._kwargs(model, system, user, max_tokens, effort))
        usage = self._usage(model, resp, time.perf_counter() - t0)
        return LLMResponse(text=self._text(resp), usage=usage, stop_reason=resp.stop_reason)

    def parse(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        max_tokens: int = 4096,
        effort: str | None = None,
        cache_prefix: str | None = None,
    ) -> tuple[T | None, LLMResponse]:
        t0 = time.perf_counter()
        try:
            resp = self.client.messages.parse(
                output_format=schema,
                **self._kwargs(model, system, user, max_tokens, effort, cache_prefix),
            )
        except ValidationError:
            # Output that breaks the schema is a parse failure (callers fall back), not a
            # crash. The SDK drops the response here, so its tokens are not metered.
            return None, LLMResponse(
                text="",
                usage=Usage(model=model, latency_s=time.perf_counter() - t0),
                stop_reason="schema_violation",
            )
        usage = self._usage(model, resp, time.perf_counter() - t0)
        parsed = resp.parsed_output if resp.stop_reason != "refusal" else None
        return parsed, LLMResponse(text=self._text(resp), usage=usage, stop_reason=resp.stop_reason)

    @staticmethod
    def _message(m: Message) -> dict[str, Any]:
        if isinstance(m, str):
            return {"role": "user", "content": m}
        if isinstance(m, AgentTurn):
            return {"role": "assistant", "content": m.raw}  # thinking blocks included, unchanged
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": o.call_id,
                    "content": o.content,
                    "is_error": o.is_error,
                }
                for o in m
            ],
        }

    def converse(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        allow_tools: bool = True,
        max_tokens: int = 4096,
        effort: str | None = None,
    ) -> AgentTurn:
        """One turn of a tool-use conversation. `allow_tools=False` keeps the tool list
        (so the cached prefix stays valid) but makes the model answer in text."""
        kw: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [self._message(m) for m in messages],
            "tools": [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.schema,
                    "strict": True,
                }
                for t in tools
            ],
            "tool_choice": {"type": "auto" if allow_tools else "none"},
            "cache_control": {"type": "ephemeral"},  # each turn re-reads the one before it
        }
        if effort:
            kw["output_config"] = {"effort": effort}
        t0 = time.perf_counter()
        resp = self.client.messages.create(**kw)
        usage = self._usage(model, resp, time.perf_counter() - t0)
        return AgentTurn(
            text=self._text(resp),
            calls=[
                ToolCall(b.id, b.name, dict(b.input)) for b in resp.content if b.type == "tool_use"
            ],
            usage=usage,
            stop_reason=resp.stop_reason,
            raw=resp.content,
        )
