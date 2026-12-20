"""Ontario FIR loader: second facts source (BRIEF.md › Facts table; ADRs 0060–0066).

Downloads the Ontario Financial Information Return "data by year" zips (CSV inside)
from the EFIS open-data site (Open Government Licence – Ontario) to `data/raw/fir/`.
The site re-publishes a year's zip as late returns arrive, so each download is kept
under its retrieval date and never overwritten; `manifest.json` records URL, date
and SHA-256.

Loading (ADR 0065, existing `facts` columns): only numeric rows whose SLC is in the
concept map (`aliases.all_concepts()`), for the watchlist municipalities in
`MUNICIPALITIES`, become facts: source 'fir', unit CAD, form 'FIR', fy = year,
fp 'FY', accession_no `FIR{year}-{MUNID}`, source_ref = SLC + schedule/line/column
text, filed_date = the return's LAST_UPDATE_DATE. Text rows (names, emails, ...) are
never read into the DB. A row from a newer return update replaces the older value.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tieout.config import REPO_ROOT
from tieout.db import EntityRow, FactRow, session_factory
from tieout.facts.aliases import all_concepts
from tieout.ingest.fetch import RateLimiter, fetch, sha256_file

FIR_DIR = REPO_ROOT / "data" / "raw" / "fir"
ZIP_URL = "https://efis.fma.csc.gov.on.ca/fir/MultiYearReport/fir_data_{year}.zip"
DOC_URL = "https://efis.fma.csc.gov.on.ca/fir/MultiYearReport/Documentation%20for%20CSV%20files.pdf"
USER_AGENT = "tieout-research-client"  # generic; no personal details (CLAUDE.md)
YEARS = (2022, 2023, 2024)  # ADR 0061


@dataclass(frozen=True)
class Municipality:
    munid: str
    fir_name: str  # MUNICIPALITY_DESC in the FIR CSV, checked before loading


# ADR 0060. Entity name -> FIR identity (MUNID, the FIR's five-digit municipal id).
MUNICIPALITIES: dict[str, Municipality] = {
    "City of Burlington": Municipality("24002", "Burlington C"),
    "Town of Oakville": Municipality("24001", "Oakville T"),
    "City of St. Catharines": Municipality("26053", "St Catharines C"),
    "City of Niagara Falls": Municipality("26043", "Niagara Falls C"),
}


class FirError(RuntimeError):
    pass


def slc_ref(slc: str) -> str:
    """'slc.10X.L9910.C01.01' -> 'SLC 10 9910 01' (the FIR's own cross-reference style)."""
    _, sched, line, sect, col = slc.split(".")
    sched = sched[:-1] if sched.endswith("X") else sched
    ref = f"SLC {sched} {line[1:]} {col}"
    return ref if sect == "C01" else f"{ref} (section {sect[1:]})"


@dataclass(frozen=True)
class FirRow:
    year: int
    munid: str
    municipality: str
    slc: str
    value: Decimal
    updated: date | None
    schedule: str
    line: str
    column: str


def _updated(s: str) -> date | None:
    s = s.strip()
    return datetime.strptime(s, "%Y%m%d").date() if len(s) == 8 and s.isdigit() else None


def iter_rows(lines: Iterable[str], munids: set[str], slcs: set[str]) -> Iterator[FirRow]:
    """Numeric FIR rows for the given municipalities and SLC codes (text rows skipped)."""
    for r in csv.DictReader(lines):
        if r["MUNID"].strip() not in munids or r["SLC"] not in slcs:
            continue
        if r["DATATYPE_DESC"] == "text":
            continue
        try:
            value = Decimal(r["AMOUNT"].strip())
        except InvalidOperation:
            continue
        yield FirRow(
            year=int(r["MARSYEAR"]),
            munid=r["MUNID"].strip(),
            municipality=r["MUNICIPALITY_DESC"],
            slc=r["SLC"],
            value=value,
            updated=_updated(r["LAST_UPDATE_DATE"]),
            schedule=r["SCHEDULE_DESC"].strip(),
            line=r["SCHEDULE_LINE_DESC"].strip(),
            column=r["SCHEDULE_COLUMN_DESC"].strip(),
        )


def zip_lines(path: Path) -> Iterator[str]:
    z = zipfile.ZipFile(path)
    names = [n for n in z.namelist() if n.lower().endswith(".csv")]
    if len(names) != 1:
        raise FirError(f"{path.name}: expected one CSV, found {names}")
    with z.open(names[0]) as f:
        yield from io.TextIOWrapper(f, encoding="utf-8-sig", newline="")


def _kinds() -> dict[str, str]:
    return {slc: c.kind for c in all_concepts().values() for slc in c.fir}


def fact_values(row: FirRow, kind: str, entity_id: int) -> dict[str, Any]:
    start = None if kind == "instant" else date(row.year, 1, 1)
    end = date(row.year, 12, 31)
    period = end.isoformat() if start is None else f"{start.isoformat()}/{end.isoformat()}"
    detail = " / ".join(x for x in (row.schedule, row.line, row.column) if x)
    return {
        "entity_id": entity_id,
        "concept": row.slc,
        "period": period,
        "unit": "CAD",
        "value": row.value,
        "scale": 1,
        "source": "fir",
        "source_ref": f"{slc_ref(row.slc)}: {detail}",
        "filed_date": row.updated,
        "document_id": None,
        "period_start": start,
        "period_end": end,
        "form": "FIR",
        "accession_no": f"FIR{row.year}-{row.munid}",
        "fy": row.year,
        "fp": "FY",
        "frame": None,
    }


def ensure_entities(s: Session) -> dict[str, int]:
    """MUNID -> entity id; creates the municipality rows (on the watchlist) if missing."""
    out = {}
    for name, m in MUNICIPALITIES.items():
        e = s.scalar(select(EntityRow).where(EntityRow.name == name))
        if e is None:
            e = EntityRow(name=name, entity_type="municipality", on_watchlist=True)
            s.add(e)
            s.flush()
        elif e.entity_type != "municipality":
            raise FirError(f"entity {name!r} exists with type {e.entity_type}")
        out[m.munid] = e.id
    return out


def load_rows(s: Session, rows: Iterable[FirRow], entity_ids: dict[str, int]) -> dict[str, int]:
    """Upsert facts. A conflicting row is replaced only by a newer return update."""
    kinds = _kinds()
    names = {m.munid: m.fir_name for m in MUNICIPALITIES.values()}
    counts = {"rows": 0, "written": 0}
    batch: list[dict[str, Any]] = []

    def flush() -> None:
        if not batch:
            return
        ins = insert(FactRow).values(batch)
        stmt = ins.on_conflict_do_update(
            index_elements=["entity_id", "concept", "period", "unit", "accession_no"],
            set_={
                "value": ins.excluded.value,
                "filed_date": ins.excluded.filed_date,
                "source_ref": ins.excluded.source_ref,
            },
            where=FactRow.filed_date < ins.excluded.filed_date,
        ).returning(FactRow.id)
        counts["written"] += len(s.execute(stmt).all())
        batch.clear()

    for r in rows:
        if r.municipality.strip() != names.get(r.munid):
            raise FirError(
                f"MUNID {r.munid} is {r.municipality!r}, expected {names.get(r.munid)!r}"
            )
        counts["rows"] += 1
        batch.append(fact_values(r, kinds[r.slc], entity_ids[r.munid]))
        if len(batch) >= 2000:
            flush()
    flush()
    return counts


def load_year(s: Session, year: int, root: Path = FIR_DIR) -> dict[str, int]:
    path = latest_zip(year, root)
    if path is None:
        raise FirError(f"no FIR zip for {year}; run fetch first")
    ids = ensure_entities(s)
    rows = iter_rows(zip_lines(path), set(ids), set(_kinds()))
    return load_rows(s, (r for r in rows if r.year == year), ids)


def _manifest(root: Path) -> dict[str, dict[str, str]]:
    p = root / "manifest.json"
    return json.loads(p.read_text()) if p.exists() else {}


def latest_zip(year: int, root: Path = FIR_DIR) -> Path | None:
    """The newest raw zip for `year` on disk (by retrieval date in the file name)."""
    found = sorted(root.glob(f"fir_data_{year}_*.zip"))
    return found[-1] if found else None


def fetch_year(
    year: int,
    client: httpx.Client,
    *,
    root: Path = FIR_DIR,
    refresh: bool = False,
    limiter: RateLimiter | None = None,
) -> Path:
    """Return the raw zip for `year`, downloading it if none is cached (or `refresh`)."""
    have = latest_zip(year, root)
    if have and not refresh:
        return have
    today = datetime.now(UTC).strftime("%Y%m%d")
    url = ZIP_URL.format(year=year)
    res = fetch(url, root / f"fir_data_{year}_{today}.zip", client, limiter=limiter)
    _record(root, res.path, url, res.retrieved_at)
    return res.path


def fetch_doc(client: httpx.Client, *, root: Path = FIR_DIR) -> Path:
    res = fetch(DOC_URL, root / "Documentation for CSV files.pdf", client)
    _record(root, res.path, DOC_URL, res.retrieved_at)
    return res.path


def _record(root: Path, path: Path, url: str, at: datetime) -> None:
    m = _manifest(root)
    if path.name in m:
        return
    m[path.name] = {
        "source_url": url,
        "retrieved_at": at.isoformat(),
        "sha256": sha256_file(path),
        "licence": "Open Government Licence – Ontario",
    }
    (root / "manifest.json").write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")


def _client() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=120, follow_redirects=False)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Fetch Ontario FIR data-by-year zips.")
    ap.add_argument("cmd", choices=["fetch", "load"])
    ap.add_argument("--year", type=int, action="append")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        limiter = RateLimiter(1.0)
        with _client() as c:
            print(fetch_doc(c))
            for y in a.year or YEARS:
                print(fetch_year(y, c, refresh=a.refresh, limiter=limiter))
        return
    with session_factory()() as s:
        for y in a.year or YEARS:
            counts = load_year(s, y)
            s.commit()
            print(f"FIR {y}: {counts['rows']} rows, {counts['written']} facts written")


if __name__ == "__main__":
    main()
