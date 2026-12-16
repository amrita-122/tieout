"""Job kind → handler. Each handler is idempotent (a job may run more than once)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tieout.jobs.worker import Ctx, Handler

log = logging.getLogger("tieout.jobs")


def poll_edgar(payload: dict[str, Any], ctx: Ctx) -> None:
    """Poll every watchlist entity; new filings become ingest_filing jobs (ADR 0047).
    The source is fixtures unless live polling was approved (ADR 0041)."""
    from tieout.ingest.edgar import poll_watchlist

    with ctx.sessions() as s:
        for r in poll_watchlist(s):
            log.info("poll %s: %d filings, picked %s", r.entity, r.found, r.picked)


REGISTRY: dict[str, Handler] = {"poll_edgar": poll_edgar}
