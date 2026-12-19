"""EDGAR submissions polling (BRIEF › Freshness; ADRs 0041, 0047).

For each watchlist entity, read its submissions feed, pick the filings that are new
and enqueue one `ingest_filing` job per filing (dedupe key = accession, so a filing is
never ingested twice, however often it is polled).

What counts as new (ADR 0047):
- first poll (no cursor): only the next comparable 10-K after the latest 10-K in the
  corpus, so the new filing pairs with one we have and gets a change report. The
  cursor is then set to the newest filing date in the feed, so the years of filings
  between the corpus and today are not ingested.
- later polls: every 10-K/10-Q (and /A) filed after the cursor.

Live requests are off unless `EDGAR_LIVE=true` (ADR 0041); they use SEC_USER_AGENT
from .env, at most 5 requests/s, and every response is kept as an immutable raw file.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.config import RAW_DIR, get_settings
from tieout.db import DocumentRow, EntityRow
from tieout.jobs import queue

SUBMISSIONS_BASE = "https://data.sec.gov/submissions"
SUBMISSIONS_URL = SUBMISSIONS_BASE + "/CIK{cik}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
FORMS = frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A"})
SUBMISSIONS_DIR = RAW_DIR / "sec" / "submissions"

# key -> JSON: a 10-digit CIK (main feed) or an older page's file name from
# `filings.files`, e.g. CIK0000732712-submissions-001.json
FetchJson = Callable[[str], dict[str, Any]]


@dataclass(frozen=True)
class EdgarFiling:
    cik: str
    accession: str
    form: str
    filed: date
    report_date: date | None
    primary_doc: str

    @property
    def base_form(self) -> str:
        return self.form.removesuffix("/A")

    @property
    def is_amendment(self) -> bool:
        return self.form.endswith("/A")

    @property
    def url(self) -> str:
        return ARCHIVE_URL.format(
            cik=int(self.cik), acc=self.accession.replace("-", ""), doc=self.primary_doc
        )

    def payload(self, entity_id: int) -> dict[str, Any]:
        d = asdict(self)
        d["filed"] = self.filed.isoformat()
        d["report_date"] = self.report_date.isoformat() if self.report_date else None
        return {"entity_id": entity_id, "url": self.url, **d}


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def parse_submissions(
    data: dict[str, Any], pages: list[dict[str, Any]] | None = None
) -> list[EdgarFiling]:
    """10-K/10-Q (and /A) filings in the feed's `filings.recent` block, plus any older
    pages (same columns, at the top level of each page file)."""
    cik = str(data.get("cik", "")).zfill(10)
    blocks = [(data.get("filings") or {}).get("recent") or {}, *(pages or [])]
    seen: set[str] = set()
    out: list[EdgarFiling] = []
    for b in blocks:
        for f in _rows(cik, b):
            if f.accession not in seen:
                seen.add(f.accession)
                out.append(f)
    return sorted(out, key=lambda f: (f.filed, f.accession))


def older_pages_needed(data: dict[str, Any], since: date) -> list[str]:
    """Names of the older submission pages that cover filings after `since`.

    The main feed lists only about the last 1,000 filings. A frequent filer (e.g. one
    with many prospectus filings) can push the 10-K that follows the corpus out of it.
    """
    out = []
    for f in (data.get("filings") or {}).get("files") or []:
        to = _d(f.get("filingTo"))
        if f.get("name") and to is not None and to > since:
            out.append(str(f["name"]))
    return out


def _rows(cik: str, r: dict[str, Any]) -> list[EdgarFiling]:
    cols = ("accessionNumber", "form", "filingDate", "reportDate", "primaryDocument")
    rows = zip(*(r.get(c, []) for c in cols), strict=False)
    out = []
    for acc, form, filed, report, doc in rows:
        if form in FORMS and doc and filed:
            out.append(EdgarFiling(cik, acc, form, date.fromisoformat(filed), _d(report), doc))
    return out


@dataclass(frozen=True)
class CorpusDoc:
    accession: str | None
    doc_type: str
    period_end: date | None


def select_new(
    filings: list[EdgarFiling], corpus: list[CorpusDoc], cursor: date | None
) -> tuple[list[EdgarFiling], date | None]:
    """(filings to ingest, new cursor). See the module docstring for the rule."""
    known = {c.accession for c in corpus if c.accession}
    fresh = [f for f in filings if f.accession not in known]
    newest = max((f.filed for f in filings), default=cursor)
    if cursor is not None:
        picked = [f for f in fresh if f.filed > cursor]
        return picked, max([cursor, *(f.filed for f in picked)])
    ends = [c.period_end for c in corpus if c.doc_type == "10-K" and c.period_end]
    if not ends:
        return [], newest
    last = max(ends)
    nxt = [f for f in fresh if f.form == "10-K" and f.report_date and f.report_date > last]
    return nxt[:1], newest  # earliest one after the corpus (filings are date-sorted)


@dataclass
class PollResult:
    entity: str
    found: int
    picked: list[str]
    enqueued: list[int]
    cursor: date | None


def poll_entity(s: Session, ent: EntityRow, fetch_json: FetchJson) -> PollResult:
    if not ent.cik:
        raise ValueError(f"{ent.name}: no CIK")
    data = fetch_json(ent.cik.zfill(10))
    corpus = [
        CorpusDoc(a, t, p)
        for a, t, p in s.execute(
            select(DocumentRow.accession_no, DocumentRow.doc_type, DocumentRow.period_end).where(
                DocumentRow.entity_id == ent.id, DocumentRow.status != "deleted"
            )
        ).all()
    ]
    pages: list[dict[str, Any]] = []
    ends = [c.period_end for c in corpus if c.doc_type == "10-K" and c.period_end]
    if ent.poll_cursor is None and ends:
        # first poll: the next comparable 10-K may be older than the main feed reaches
        recent = parse_submissions(data)
        if not recent or recent[0].filed > max(ends):
            pages = [fetch_json(n) for n in older_pages_needed(data, max(ends))]
    filings = parse_submissions(data, pages)
    picked, cursor = select_new(filings, corpus, ent.poll_cursor)
    ids = []
    for f in picked:
        jid = queue.enqueue(
            s, "ingest_filing", f.payload(ent.id), dedupe_key=f"ingest:{f.accession}"
        )
        if jid is not None:
            ids.append(jid)
    ent.poll_cursor = cursor
    ent.last_polled_at = datetime.now(UTC)
    s.commit()
    return PollResult(ent.name, len(filings), [f.accession for f in picked], ids, cursor)


def fixture_fetcher(root: Path) -> FetchJson:
    def get(cik: str) -> dict[str, Any]:
        name = cik if cik.endswith(".json") else f"CIK{cik}.json"
        data: dict[str, Any] = json.loads((root / name).read_text())
        return data

    return get


def live_fetcher() -> FetchJson:  # pragma: no cover - live SEC traffic, ADR 0041
    """Fetch the submissions feed; each response is saved as a new immutable raw file."""
    import httpx

    from tieout.facts.xbrl import SEC_RATE
    from tieout.ingest.fetch import ALLOWED_HOSTS, RateLimiter

    st = get_settings()
    if not st.edgar_live:
        raise RuntimeError(
            "live EDGAR polling is off (ADR 0041); set EDGAR_LIVE=true once approved"
        )
    if not st.sec_user_agent:
        raise RuntimeError("SEC_USER_AGENT is not set in .env")
    limiter = RateLimiter(SEC_RATE)
    client = httpx.Client(
        headers={"User-Agent": st.sec_user_agent}, timeout=60, follow_redirects=False
    )

    def get(cik: str) -> dict[str, Any]:
        page = cik.endswith(".json")
        url = f"{SUBMISSIONS_BASE}/{cik}" if page else SUBMISSIONS_URL.format(cik=cik)
        assert "data.sec.gov" in ALLOWED_HOSTS
        limiter.wait("data.sec.gov")
        r = client.get(url)
        r.raise_for_status()
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        folder = f"CIK{cik.split('-')[0].removeprefix('CIK')}" if page else f"CIK{cik}"
        dest = SUBMISSIONS_DIR / folder / (f"{stamp}-{cik}" if page else f"{stamp}.json")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(r.content)
        data: dict[str, Any] = r.json()
        return data

    return get


def default_fetcher() -> FetchJson:
    st = get_settings()
    if st.edgar_live:
        return live_fetcher()
    if st.edgar_fixture_dir:
        return fixture_fetcher(Path(st.edgar_fixture_dir))
    raise RuntimeError(
        "no EDGAR source: live polling is off (ADR 0041) and EDGAR_FIXTURE_DIR is unset"
    )


def poll_watchlist(s: Session, fetch_json: FetchJson | None = None) -> list[PollResult]:
    fj = fetch_json or default_fetcher()
    ents = s.scalars(
        select(EntityRow).where(EntityRow.on_watchlist.is_(True), EntityRow.cik.is_not(None))
    ).all()
    return [poll_entity(s, e, fj) for e in ents]
