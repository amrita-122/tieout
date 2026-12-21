"""Job kind → handler. Each handler is idempotent (a job may run more than once)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tieout.ingest.live import Sources
    from tieout.jobs.worker import Ctx, Handler

log = logging.getLogger("tieout.jobs")

# Tests (and the offline demo) can swap the sources; None = from settings.
SOURCES: Sources | None = None


def poll_edgar(payload: dict[str, Any], ctx: Ctx) -> None:
    """Poll every watchlist entity; new filings become ingest_filing jobs (ADR 0047).
    The source is fixtures unless live polling was approved (ADR 0041)."""
    from tieout.ingest.edgar import poll_watchlist

    with ctx.sessions() as s:
        for r in poll_watchlist(s):
            log.info("poll %s: %d filings, picked %s", r.entity, r.found, r.picked)


def ingest_filing(payload: dict[str, Any], ctx: Ctx) -> None:
    """Fetch, render, parse, facts, index one filing; then enqueue its change report."""
    from tieout.ingest.live import default_sources
    from tieout.ingest.live import ingest_filing as run
    from tieout.llm.base import CostMeter

    meter = CostMeter()
    with ctx.sessions() as s:
        r = run(s, payload, SOURCES or default_sources(), meter)
    log.info(
        "ingest %s → doc %s %s; %s; $%.4f",
        r.accession,
        r.doc_id,
        r.title,
        r.steps,
        meter.total_usd(),
    )
    if r.doc_id is not None:
        ctx.enqueue("build_report", {"doc_id": r.doc_id}, dedupe_key=f"report:{r.doc_id}")
    for d in r.rerun_reports:  # an amendment changed these reports' comparison base
        ctx.enqueue("build_report", {"doc_id": d}, dedupe_key=f"report:{d}:amend:{r.doc_id}")


def build_report(payload: dict[str, Any], ctx: Ctx) -> None:
    """Change report for one filing. Paid parts (risk lines, explanations) run only when
    enabled in settings (REPORT_RISK, REPORT_EXPLAIN), i.e. after the user approved."""
    from tieout.changes.report import ReportConfig, RiskDeps, explain_rows, report_for_doc
    from tieout.config import get_settings
    from tieout.llm.base import CostMeter

    st = get_settings()
    meter = CostMeter()
    deps = None
    if st.report_risk:
        from tieout.index.embeddings import Embedder
        from tieout.llm.anthropic_provider import AnthropicProvider

        deps = RiskDeps(Embedder(), AnthropicProvider(), meter, st.generation_model)
    with ctx.sessions() as s:
        rows = report_for_doc(s, payload["doc_id"], ReportConfig(risk=st.report_risk), deps)
        s.commit()
    if rows is None:
        log.info("doc %s: no consecutive comparable filing; no report", payload["doc_id"])
        return
    if rows and st.report_explain in ("plain", "agent"):
        explain_rows(rows, "configs/agent_investigator.yaml", st.report_explain, meter, 4)
    log.info("doc %s: %d change lines; $%.4f", payload["doc_id"], len(rows), meter.total_usd())


REGISTRY: dict[str, Handler] = {
    "poll_edgar": poll_edgar,
    "ingest_filing": ingest_filing,
    "build_report": build_report,
}
