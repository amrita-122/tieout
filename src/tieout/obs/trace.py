"""Tracing (BRIEF › Observability; ADR 0042): Langfuse spans per pipeline stage.

A no-op unless LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set (.env), so tests,
evals and CI never send anything by default. Everything sent passes through the same
redaction as the logs. Where the spans go (self-hosted or cloud) is OPEN_QUESTIONS #35.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from tieout.config import get_settings
from tieout.obs import progress
from tieout.obs.logs import _clean

_client: Any = None


def enabled() -> bool:
    st = get_settings()
    return bool(st.langfuse_public_key and st.langfuse_secret_key)


def _get() -> Any:
    global _client
    if _client is None:
        from langfuse import Langfuse

        st = get_settings()
        _client = Langfuse(
            public_key=st.langfuse_public_key,
            secret_key=st.langfuse_secret_key,
            host=st.langfuse_host,
            mask=lambda *, data, **_: _clean(data),
        )
    return _client


class _Noop:
    def update(self, **_: Any) -> None:
        return None


@contextmanager
def span(name: str, as_type: str = "span", **fields: Any) -> Iterator[Any]:
    """`with span("retrieve", input=q) as s: ...; s.update(output=...)`."""
    progress.emit(name)
    if not enabled():
        yield _Noop()
        return
    with _get().start_as_current_observation(name=name, as_type=as_type, **fields) as obs:
        yield obs


def current_trace_id() -> str | None:
    if not enabled():
        return None
    tid = _get().get_current_trace_id()
    return str(tid) if tid else None


def flush() -> None:
    if _client is not None:
        _client.flush()
