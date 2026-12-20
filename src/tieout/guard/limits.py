"""Abuse and cost limits (BRIEF › Security: rate limits per IP/role, max input length,
per-request token budget). In-process, no new dependency: one API process per
deployment for now (a shared store comes with horizontal scaling, not before)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from tieout.llm.base import CostMeter, Usage


class TokenBucket:
    """Per-key token bucket: `rate` tokens per second, up to `burst`."""

    def __init__(
        self, rate: float, burst: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.rate, self.burst, self.clock = rate, burst, clock
        self._state: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, float]:
        """(allowed, seconds until the next token)."""
        now = self.clock()
        with self._lock:
            tokens, last = self._state.get(key, (float(self.burst), now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens >= 1:
                self._state[key] = (tokens - 1, now)
                return True, 0.0
            self._state[key] = (tokens, now)
            return False, (1 - tokens) / self.rate


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class BudgetMeter(CostMeter):
    """A CostMeter that stops the request once its tokens pass `max_tokens`: the call
    that crosses the line completes, every later call is refused."""

    max_tokens: int = 120_000
    _used: int = field(default=0, repr=False)

    def add(self, stage: str, usage: Usage) -> None:
        super().add(stage, usage)
        self._used += usage.total_tokens  # cached tokens count too: they are still work
        if self._used > self.max_tokens:
            raise BudgetExceeded(f"request token budget {self.max_tokens} exceeded at {stage}")

    @property
    def tokens(self) -> int:
        return self._used
