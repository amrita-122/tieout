"""Job kind → handler. Later stage-5 steps register poll_edgar, ingest_filing and
build_report here."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tieout.jobs.worker import Handler

REGISTRY: dict[str, Handler] = {}
