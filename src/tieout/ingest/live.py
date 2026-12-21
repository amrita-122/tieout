"""Ingest one new EDGAR filing end to end (the `ingest_filing` job; stage 5 step 5).

fetch raw HTML (immutable) → render to PDF offline (ADR 0009) → Docling parse + clean +
structure + injection scan (`ingest_document`) → XBRL facts reload for the entity →
index into the active index version → enqueue the change report.

Every step is idempotent, so the job can be retried or re-run: same raw_hash → same
document row, the PDF/parse caches are reused, facts insert ON CONFLICT DO NOTHING,
indexing skips a document already in the version, the report job is deduped.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tieout.config import RAW_DIR, get_settings
from tieout.db import DocumentRow, EntityRow, FactRow
from tieout.index.embeddings import EmbedderLike
from tieout.ingest.fetch import FetchResult, sha256_file
from tieout.llm.base import CostMeter

FILINGS_DIR = RAW_DIR / "sec" / "filings"
COMPANYFACTS_DIR = RAW_DIR / "sec" / "companyfacts-live"


@dataclass
class Sources:
    """Where raw bytes come from. Live sources need ADR 0041 approval (EDGAR_LIVE)."""

    fetch_html: Callable[[str, Path], FetchResult]  # (url, raw dest) -> result
    fetch_facts: Callable[[str], dict[str, Any] | None]  # cik -> companyfacts JSON
    embedder: EmbedderLike


@dataclass
class LiveResult:
    accession: str
    doc_id: int | None = None
    title: str = ""
    status: str = ""
    facts_inserted: int = 0
    chunks_added: int = 0
    embedded: int = 0
    report_job: int | None = None
    superseded: int | None = None  # original replaced by this amendment
    rerun_reports: list[int] = field(default_factory=list)
    blocked_urls: int = 0
    steps: list[str] = field(default_factory=list)


def _slug(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def title_for(entity: str, form: str, fiscal_period: str | None, report: date | None) -> str:
    """Corpus-style title, e.g. CORNING_2023_10K, JPMORGAN_2023Q2_10Q, …_10KA."""
    m = re.match(r"FY(\d{4})(?: (Q[1-4]))?", fiscal_period or "")
    year = m.group(1) if m else (str(report.year) if report else "NA")
    q = (m.group(2) or "") if m else ""
    return f"{_slug(entity)}_{year}{q}_{form.replace('-', '').replace('/', '')}"


def fiscal_period_of(
    s: Session, entity_id: int, accession: str, form: str, report: date | None
) -> str | None:
    """10-K: FY<period-end year> (the corpus convention). 10-Q: the filing's own XBRL
    fiscal year/period focus (fy, fp), so quarters line up across years."""
    if form.startswith("10-K"):
        return f"FY{report.year}" if report else None
    fy, fp = s.execute(
        select(FactRow.fy, FactRow.fp)
        .where(FactRow.entity_id == entity_id, FactRow.accession_no == accession)
        .where(FactRow.fy.is_not(None), FactRow.fp.is_not(None))
        .limit(1)
    ).first() or (None, None)
    return f"FY{fy} {fp}" if fy and fp and str(fp).startswith("Q") else None


def ingest_filing(
    s: Session, payload: dict[str, Any], src: Sources, meter: CostMeter | None = None
) -> LiveResult:
    from tieout.facts.xbrl import load_entity
    from tieout.index.structured import index_document
    from tieout.index.versions import active_version, chunking_of
    from tieout.ingest.html_pdf import pdf_path, render_pdf
    from tieout.ingest.pipeline import ingest_document

    acc, form = payload["accession"], payload["form"]
    res = LiveResult(acc)
    ent = s.get(EntityRow, payload["entity_id"])
    if ent is None:
        raise ValueError(f"entity {payload['entity_id']} not found")
    report = date.fromisoformat(payload["report_date"]) if payload.get("report_date") else None
    filed = date.fromisoformat(payload["filed"])

    # 1. raw HTML, immutable, cached by path
    raw_dest = FILINGS_DIR / payload["cik"] / acc / payload["primary_doc"]
    fr = src.fetch_html(payload["url"], raw_dest)
    res.steps.append("fetched" if fr.downloaded else "fetch cached")

    # 2. offline render
    rd = render_pdf(fr.path, pdf_path(fr.raw_hash))
    res.blocked_urls = len(rd.blocked)
    res.steps.append("rendered" if rd.rendered else "render cached")

    # 3. facts first: a 10-Q's fiscal quarter comes from its own XBRL facts
    facts = src.fetch_facts(payload["cik"])
    if facts is not None:
        res.facts_inserted = load_entity(s, ent, facts)
        s.commit()
        res.steps.append(f"facts +{res.facts_inserted}")
    fp = fiscal_period_of(s, ent.id, acc, form, report)

    # 4. parse + clean + structure + scan → document + pages + units
    title = title_for(ent.name, form, fp, report)
    meta = {
        "doc_type": form,
        "fiscal_period": fp,
        "period_end": report,
        "filed_date": filed,
        "accession_no": acc,
        "source_url": payload["url"],
    }
    dr = ingest_document(
        s,
        doc_name=title,
        pdf=rd.pdf,
        raw_hash=fr.raw_hash,
        info={},
        retrieved_at=fr.retrieved_at,
        company=ent.name,
        parse_if_missing=True,
        meta=meta,
        scan_hidden=True,  # new filings get the stage-5 hidden-text rules (ADR 0045)
    )
    s.commit()
    doc = s.scalar(select(DocumentRow).where(DocumentRow.raw_hash == fr.raw_hash))
    assert doc is not None
    res.doc_id, res.title, res.status = doc.id, title, dr.status
    res.steps.append(f"ingest {dr.status} (pages {dr.pages}, quarantined {dr.quarantined})")
    # facts loaded before the document existed get linked to it now
    s.execute(
        update(FactRow)
        .where(FactRow.accession_no == acc, FactRow.document_id.is_(None))
        .values(document_id=doc.id)
    )
    s.commit()

    # amendment: a complete one supersedes the original and its dependent reports are
    # rebuilt; a partial one stays next to it (ADR 0071)
    if form.endswith("/A"):
        from tieout.changes.amend import apply_amendment

        am = apply_amendment(s, doc)
        s.commit()
        res.superseded, res.rerun_reports = am.original_id, am.rerun_reports
        if am.partial:
            res.steps.append(f"partial amendment of {am.original_id}: original kept (ADR 0071)")
        else:
            res.steps.append(f"amends {am.original_id}; reports to rerun {am.rerun_reports}")

    # 5. index into the live version (skips if already indexed)
    version = active_version(s)
    res.chunks_added, res.embedded = index_document(
        s,
        fr.raw_hash,
        version,
        chunking_of(s, version),
        src.embedder,
        meter,
    )
    s.commit()
    res.steps.append(f"indexed {version}: +{res.chunks_added} chunks")

    # 6. cached answers that the new filing (or its superseded original) may change
    from tieout.retrieval.cache import invalidate_docs, invalidate_entity

    dropped = invalidate_entity(s, doc.entity_id)
    if res.superseded:
        dropped += invalidate_docs(s, [res.superseded])
    s.commit()
    res.steps.append(f"cache: dropped {dropped} entries")
    return res


# ---------------------------------------------------------------- sources


def fixture_sources(root: Path, embedder: EmbedderLike) -> Sources:
    """Offline sources: HTML and companyfacts files from a fixture directory."""

    def html(url: str, dest: Path) -> FetchResult:
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / url.rsplit("/", 1)[-1], dest)
            return FetchResult(dest, sha256_file(dest), url, datetime.now(UTC), downloaded=True)
        return FetchResult(dest, sha256_file(dest), url, datetime.now(UTC), downloaded=False)

    def facts(cik: str) -> dict[str, Any] | None:
        p = root / f"companyfacts-CIK{cik}.json"
        return json.loads(p.read_text()) if p.exists() else None

    return Sources(html, facts, embedder)


def live_sources(embedder: EmbedderLike) -> Sources:  # pragma: no cover - live SEC, ADR 0041
    import httpx

    from tieout.facts.xbrl import FACTS_URL, SEC_RATE
    from tieout.ingest.fetch import RateLimiter, fetch

    st = get_settings()
    if not st.edgar_live or not st.sec_user_agent:
        raise RuntimeError("live EDGAR is off (ADR 0041) or SEC_USER_AGENT is unset")
    limiter = RateLimiter(SEC_RATE)
    client = httpx.Client(headers={"User-Agent": st.sec_user_agent}, timeout=120)

    def html(url: str, dest: Path) -> FetchResult:
        return fetch(url, dest, client, limiter=limiter)

    def facts(cik: str) -> dict[str, Any] | None:
        # A fresh snapshot per filing (the cached stage-3 file predates it); kept raw.
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        r = fetch(
            FACTS_URL.format(cik=cik),
            COMPANYFACTS_DIR / f"CIK{cik}" / f"{stamp}.json",
            client,
            limiter=limiter,
        )
        data: dict[str, Any] = json.loads(r.path.read_text())
        return data

    return Sources(html, facts, embedder)


def default_sources() -> Sources:
    from tieout.index.embeddings import Embedder

    st = get_settings()
    if st.edgar_live:
        return live_sources(Embedder())
    if st.edgar_fixture_dir:
        return fixture_sources(Path(st.edgar_fixture_dir), Embedder())
    raise RuntimeError("no EDGAR source: live is off (ADR 0041) and EDGAR_FIXTURE_DIR is unset")
