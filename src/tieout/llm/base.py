"""Provider-neutral LLM interface (ADR 0007). Swap providers by implementing LLMProvider."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


@dataclass(frozen=True)
class LLMResponse:
    text: str
    usage: Usage
    stop_reason: str | None = None

    @property
    def refused(self) -> bool:
        return self.stop_reason == "refusal"


# --- tool use (chat agent, stage 6) ---------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]  # JSON schema; closed (additionalProperties false), all required


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ToolOutput:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class AgentTurn:
    """One model turn. `raw` is the provider's own content, replayed unchanged."""

    text: str
    calls: list[ToolCall]
    usage: Usage
    stop_reason: str | None = None
    raw: Any = None


# A conversation is append-only: user text, model turns, and the outputs of a turn's calls.
Message = str | AgentTurn | list[ToolOutput]


class LLMProvider(Protocol):
    def complete(
        self,
        *,
        model: str,
        system: str,
        user: str,
        max_tokens: int = 4096,
        effort: str | None = None,
    ) -> LLMResponse: ...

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
    ) -> tuple[T | None, LLMResponse]: ...


class ToolUseProvider(LLMProvider, Protocol):
    """A provider that also runs tool-use conversations (the chat agent needs one)."""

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
    ) -> AgentTurn: ...


@dataclass
class CostMeter:
    """Thread-safe accumulator of usage per stage (e.g. 'generate', 'judge', 'embed')."""

    by_stage: dict[str, list[Usage]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, stage: str, usage: Usage) -> None:
        with self._lock:
            self.by_stage.setdefault(stage, []).append(usage)

    def total_usd(self, stage: str | None = None) -> float:
        stages = [stage] if stage else list(self.by_stage)
        return sum(u.cost_usd for s in stages for u in self.by_stage.get(s, []))

    def summary(self) -> dict[str, dict[str, float]]:
        out = {}
        for s, us in self.by_stage.items():
            out[s] = {
                "calls": len(us),
                "input_tokens": sum(u.input_tokens for u in us),
                "output_tokens": sum(u.output_tokens for u in us),
                "cost_usd": round(sum(u.cost_usd for u in us), 6),
            }
        return out
