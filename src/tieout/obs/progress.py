"""Progress events for streamed /ask (ADR 0052).

Pipeline stages already open a tracing span (`obs/trace.py`); each span start also
tells the current listener, if any, which stage began. Only stage names are sent:
never draft text, so no unverified number is shown.
"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar, Token

STAGES = frozenset({"guard", "route", "facts", "retrieve", "generate", "verify"})

Listener = Callable[[str], None]
_listener: ContextVar[Listener | None] = ContextVar("tieout_progress", default=None)


def listen(fn: Listener) -> Token[Listener | None]:
    return _listener.set(fn)


def reset(tok: Token[Listener | None]) -> None:
    _listener.reset(tok)


def emit(stage: str) -> None:
    fn = _listener.get()
    if fn is not None and stage in STAGES:
        fn(stage)
