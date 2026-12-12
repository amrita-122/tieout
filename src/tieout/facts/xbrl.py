"""XBRL company facts loader (BRIEF.md › Verification layer and facts › Facts table).

Fetches SEC `company_tickers.json` once and one `companyfacts/CIK##########.json`
per corpus company (ADR 0024), caches the raw JSON under `data/raw/sec/` (never
re-fetched while cached), and loads every reported value into `facts` (ADR 0023).

SEC fair access: the User-Agent comes from `.env` `SEC_USER_AGENT` only and is never
logged; requests are rate-limited to 5/s.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tieout.config import REPO_ROOT, get_settings
from tieout.db import DocumentRow, EntityRow, FactRow, session_factory
from tieout.ingest.fetch import RateLimiter, fetch

SEC_DIR = REPO_ROOT / "data" / "raw" / "sec"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_RATE = 5.0  # requests/s (SEC allows 10)


@dataclass(frozen=True)
class Company:
    ticker: str
    expect: str  # case-insensitive substring of SEC entityName, checked before loading
    cik: str | None = None  # fallback when the ticker is no longer listed


# Hand-maintained: corpus entity name -> SEC identity. Fallback CIKs cover tickers
# that left company_tickers.json (acquisitions, renames); every one is verified
# against the fetched file's entityName.
COMPANIES: dict[str, Company] = {
    "3M": Company("MMM", "3m"),
    "Activision Blizzard": Company("ATVI", "activision", cik="718877"),
    "Adobe": Company("ADBE", "adobe"),
    "AES Corporation": Company("AES", "aes corp"),
    "Amazon": Company("AMZN", "amazon"),
    "Amcor": Company("AMCR", "amcor"),
    "AMD": Company("AMD", "advanced micro devices"),
    "American Express": Company("AXP", "american express"),
    "American Water Works": Company("AWK", "american water works"),
    "Best Buy": Company("BBY", "best buy"),
    "Block": Company("XYZ", "block", cik="1512673"),
    "Boeing": Company("BA", "boeing"),
    "Coca-Cola": Company("KO", "coca cola"),
    "Corning": Company("GLW", "corning"),
    "Costco": Company("COST", "costco"),
    "CVS Health": Company("CVS", "cvs"),
    "Foot Locker": Company("FL", "foot locker", cik="850209"),
    "General Mills": Company("GIS", "general mills"),
    "Johnson & Johnson": Company("JNJ", "johnson & johnson"),
    "JPMorgan": Company("JPM", "jpmorgan"),
    "Kraft Heinz": Company("KHC", "kraft heinz"),
    "Lockheed Martin": Company("LMT", "lockheed martin"),
    "MGM Resorts": Company("MGM", "mgm resorts"),
    "Microsoft": Company("MSFT", "microsoft"),
    "Netflix": Company("NFLX", "netflix"),
    "Nike": Company("NKE", "nike"),
    "Paypal": Company("PYPL", "paypal"),
    "PepsiCo": Company("PEP", "pepsico"),
    "Pfizer": Company("PFE", "pfizer"),
    "Ulta Beauty": Company("ULTA", "ulta beauty"),
    "Verizon": Company("VZ", "verizon"),
    "Walmart": Company("WMT", "walmart"),
}


class XbrlError(RuntimeError):
    pass


def _norm(s: str) -> str:
    return " ".join(s.lower().replace("-", " ").replace(",", " ").replace(".", " ").split())


def resolve_ciks(tickers_json: dict[str, Any]) -> dict[str, str]:
    """Corpus entity name -> 10-digit CIK from company_tickers.json, else the fallback."""
    by_ticker = {str(v["ticker"]).upper(): str(v["cik_str"]) for v in tickers_json.values()}
    out: dict[str, str] = {}
    for name, c in COMPANIES.items():
        cik = by_ticker.get(c.ticker.upper()) or c.cik
        if cik is None:
            raise XbrlError(f"no CIK for {name} ({c.ticker})")
        out[name] = cik.zfill(10)
    return out


def check_entity(name: str, facts_json: dict[str, Any]) -> None:
    got = _norm(str(facts_json.get("entityName", "")))
    if _norm(COMPANIES[name].expect) not in got:
        raise XbrlError(f"{name}: SEC entityName {facts_json.get('entityName')!r} does not match")


def _client() -> httpx.Client:
    ua = get_settings().sec_user_agent
    if not ua:
        raise XbrlError("SEC_USER_AGENT is not set in .env")
    return httpx.Client(headers={"User-Agent": ua}, timeout=60, follow_redirects=True)


def fetch_all(root: Path = SEC_DIR) -> dict[str, Path]:
    """Fetch (or reuse cached) tickers + companyfacts; return entity name -> JSON path."""
    limiter = RateLimiter(SEC_RATE)
    with _client() as client:
        tickers = fetch(TICKERS_URL, root / "company_tickers.json", client, limiter=limiter)
        ciks = resolve_ciks(json.loads(tickers.path.read_text()))
        paths: dict[str, Path] = {}
        for name, cik in sorted(ciks.items()):
            r = fetch(
                FACTS_URL.format(cik=cik),
                root / "companyfacts" / f"CIK{cik}.json",
                client,
                limiter=limiter,
            )
            print(f"{'fetched' if r.downloaded else 'cached '} {name} CIK{cik}")
            paths[name] = r.path
    return paths


@dataclass(frozen=True)
class RawFact:
    concept: str
    unit: str
    value: Decimal
    period_start: date | None
    period_end: date
    accession_no: str
    form: str | None
    filed: date | None
    fy: int | None
    fp: str | None
    frame: str | None

    @property
    def period(self) -> str:
        return period_key(self.period_start, self.period_end)


def period_key(start: date | None, end: date) -> str:
    return f"{start.isoformat()}/{end.isoformat()}" if start else end.isoformat()


def _date(s: Any) -> date | None:
    return date.fromisoformat(s) if s else None


def iter_facts(facts_json: dict[str, Any]) -> Iterator[RawFact]:
    """Every reported value in a companyfacts file, concept as `taxonomy:Tag`."""
    for taxonomy, concepts in facts_json.get("facts", {}).items():
        for tag, body in concepts.items():
            for unit, rows in body.get("units", {}).items():
                for r in rows:
                    end = _date(r.get("end"))
                    if end is None or r.get("val") is None or not r.get("accn"):
                        continue
                    yield RawFact(
                        concept=f"{taxonomy}:{tag}",
                        unit=unit,
                        value=Decimal(str(r["val"])),
                        period_start=_date(r.get("start")),
                        period_end=end,
                        accession_no=r["accn"],
                        form=r.get("form"),
                        filed=_date(r.get("filed")),
                        fy=r.get("fy"),
                        fp=r.get("fp"),
                        frame=r.get("frame"),
                    )


def load_entity(
    s: Session, entity: EntityRow, facts_json: dict[str, Any], batch: int = 3000
) -> int:
    """Insert the entity's facts (idempotent: ON CONFLICT DO NOTHING). Returns rows inserted."""
    docs = dict(
        s.execute(
            select(DocumentRow.accession_no, DocumentRow.id).where(
                DocumentRow.entity_id == entity.id, DocumentRow.accession_no.is_not(None)
            )
        ).all()
    )
    inserted = 0
    rows: list[dict[str, Any]] = []

    def flush() -> None:
        nonlocal inserted
        if not rows:
            return
        stmt = insert(FactRow).values(rows).on_conflict_do_nothing().returning(FactRow.id)
        inserted += len(s.execute(stmt).all())
        rows.clear()

    for f in iter_facts(facts_json):
        rows.append(
            {
                "entity_id": entity.id,
                "concept": f.concept,
                "period": f.period,
                "unit": f.unit,
                "value": f.value,
                "scale": 1,
                "source": "xbrl",
                "source_ref": f"xbrl:{f.concept} accn={f.accession_no} form={f.form}",
                "filed_date": f.filed,
                "document_id": docs.get(f.accession_no),
                "period_start": f.period_start,
                "period_end": f.period_end,
                "form": f.form,
                "accession_no": f.accession_no,
                "fy": f.fy,
                "fp": f.fp,
                "frame": f.frame,
            }
        )
        if len(rows) >= batch:
            flush()
    flush()
    return inserted


def load_all(paths: dict[str, Path]) -> dict[str, int]:
    out: dict[str, int] = {}
    with session_factory()() as s:
        for name, path in sorted(paths.items()):
            data = json.loads(path.read_text())
            check_entity(name, data)
            entity = s.scalar(select(EntityRow).where(EntityRow.name == name))
            if entity is None:
                raise XbrlError(f"entity not in DB: {name}")
            cik = str(data.get("cik", "")).zfill(10)
            s.execute(
                update(EntityRow)
                .where(EntityRow.id == entity.id)
                .values(cik=cik, ticker=COMPANIES[name].ticker)
            )
            out[name] = load_entity(s, entity, data)
            s.commit()
            print(f"loaded {name}: {out[name]} new facts")
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fetch-only", action="store_true")
    a = p.parse_args(argv)
    paths = fetch_all()
    if not a.fetch_only:
        load_all(paths)


if __name__ == "__main__":
    main()
