"""Stage-7 municipal corpus: audited statements + budget books (ADRs 0060, 0061, 0064).

`evals/municipal/sources.yaml` lists each PDF (entity, year, kind FS | BUDGET, URL).
Steps, each idempotent and resumable:
- fetch: download to `data/raw/municipal/` (allowlisted hosts, rate limit, raw files
  never overwritten); `manifest.json` records source_url, retrieval date and SHA-256.
- parse: Docling, cached by raw_hash (ADR 0016). Slow for budget books (CPU only).
- naive: the naive row's index for this set, `naive-all-v1` = a $0 copy of the
  FinanceBench `naive-v1` (left untouched, so its reported row stays reproducible)
  plus PyMuPDF fixed-token chunks of the municipal documents, so the naive row
  searches the same corpus as the struct-v1 rows.
- ingest: the shared `ingest_document` (clean, structure, tables, hidden-text scan as
  for every new document since stage 5), then index into the active index version
  (embeddings reused where unchanged), link the year's FIR facts to its audited
  statements, and drop the entity's cached answers.

Documents use `doc_type` FS / BUDGET and `fiscal_period` FY{year} (ADR 0065: the
existing columns; for a budget book the year is the budget year).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tieout.config import REPO_ROOT
from tieout.db import DocumentRow, FactRow, IndexVersionRow, session_factory
from tieout.facts.fir import MUNICIPALITIES, USER_AGENT
from tieout.ingest import parse
from tieout.ingest.fetch import RateLimiter, fetch, sha256_file

SOURCES = REPO_ROOT / "evals" / "municipal" / "sources.yaml"
RAW_DIR = REPO_ROOT / "data" / "raw" / "municipal"
KINDS = ("FS", "BUDGET")
_SHORT = {
    "City of Burlington": "BURLINGTON",
    "Town of Oakville": "OAKVILLE",
    "City of St. Catharines": "STCATHARINES",
    "City of Niagara Falls": "NIAGARAFALLS",
}


@dataclass(frozen=True)
class Source:
    entity: str
    year: int
    kind: str
    url: str
    note: str = ""

    @property
    def title(self) -> str:
        """Corpus-style document name, e.g. BURLINGTON_2023_FS."""
        return f"{_SHORT[self.entity]}_{self.year}_{self.kind}"

    @property
    def dest(self) -> Path:
        return RAW_DIR / _SHORT[self.entity].lower() / Path(urlparse(self.url).path).name

    def meta(self) -> dict[str, Any]:
        return {
            "doc_type": self.kind,
            "fiscal_period": f"FY{self.year}",
            "period_end": date(self.year, 12, 31),
            "filed_date": None,
            "accession_no": None,
            "source_url": self.url,
        }


def load_sources(path: Path = SOURCES) -> list[Source]:
    out = [Source(**d) for d in yaml.safe_load(path.read_text())["documents"]]
    for s in out:
        if s.entity not in MUNICIPALITIES or s.kind not in KINDS:
            raise ValueError(f"bad source entry: {s}")
    if len({s.title for s in out}) != len(out):
        raise ValueError("duplicate (entity, year, kind) in sources")
    return out


def _manifest_path() -> Path:
    return RAW_DIR / "manifest.json"


def _manifest() -> dict[str, dict[str, str]]:
    p = _manifest_path()
    return json.loads(p.read_text()) if p.exists() else {}


def fetch_all(sources: list[Source]) -> dict[str, dict[str, str]]:
    m = _manifest()
    limiter = RateLimiter(1.0)
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=180) as c:
        for s in sources:
            key = s.dest.relative_to(RAW_DIR).as_posix()
            at = datetime.fromisoformat(m[key]["retrieved_at"]) if key in m else None
            r = fetch(s.url, s.dest, c, limiter=limiter, retrieved_at=at)
            if key not in m:
                m[key] = {
                    "title": s.title,
                    "source_url": s.url,
                    "retrieved_at": r.retrieved_at.isoformat(),
                    "sha256": r.raw_hash,
                }
                _manifest_path().write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
            print(f"{s.title}: {'downloaded' if r.downloaded else 'cached'} {key}")
    return m


def parse_all(sources: list[Source]) -> None:
    for s in sources:
        h = sha256_file(s.dest)
        if parse.is_cached(h):
            print(f"{s.title}: parsed (cached)")
            continue
        t0 = datetime.now(UTC)
        parse.parse_pdf(s.dest, h)
        print(f"{s.title}: parsed in {(datetime.now(UTC) - t0).total_seconds():.0f} s", flush=True)


def link_fir_facts(s: Session, doc: DocumentRow, src: Source) -> int:
    """Attach the year's FIR facts to that year's audited statements (FS only)."""
    if src.kind != "FS":
        return 0
    acc = f"FIR{src.year}-{MUNICIPALITIES[src.entity].munid}"
    res = s.execute(
        update(FactRow)
        .where(FactRow.accession_no == acc, FactRow.document_id.is_(None))
        .values(document_id=doc.id)
    )
    return int(getattr(res, "rowcount", 0) or 0)


def ingest_all(sources: list[Source]) -> list[dict[str, Any]]:
    from tieout.index.embeddings import Embedder
    from tieout.index.structured import index_document
    from tieout.index.versions import active_version, chunking_of
    from tieout.ingest.pipeline import ingest_document
    from tieout.llm.base import CostMeter
    from tieout.retrieval.cache import invalidate_entity

    m = _manifest()
    meter = CostMeter()
    embedder = Embedder()
    report = []
    with session_factory()() as s:
        version = active_version(s)
        cfg = chunking_of(s, version)
        for src in sources:
            key = src.dest.relative_to(RAW_DIR).as_posix()
            h = sha256_file(src.dest)
            dr = ingest_document(
                s,
                doc_name=src.title,
                pdf=src.dest,
                raw_hash=h,
                info={},
                retrieved_at=datetime.fromisoformat(m[key]["retrieved_at"]),
                company=src.entity,
                meta=src.meta(),
                scan_hidden=True,
            )
            if dr.status == "not_parsed":
                report.append({"title": src.title, "status": "not_parsed"})
                continue
            s.commit()
            doc = s.scalar(select(DocumentRow).where(DocumentRow.raw_hash == h))
            assert doc is not None
            linked = link_fir_facts(s, doc, src)
            added, embedded = index_document(s, h, version, cfg, embedder, meter)
            dropped = invalidate_entity(s, doc.entity_id)
            s.commit()
            row = {
                "title": src.title,
                "doc_id": doc.id,
                "status": dr.status,
                "pages": dr.pages,
                "units": dr.units,
                "quarantined": dr.quarantined,
                "facts_linked": linked,
                "chunks_added": added,
                "embedded": embedded,
                "cache_dropped": dropped,
            }
            report.append(row)
            print(json.dumps(row), flush=True)
    print(f"embedding cost: ${meter.total_usd():.4f}")
    return report


NAIVE_SRC, NAIVE_ALL = "naive-v1", "naive-all-v1"


def naive_all(sources: list[Source]) -> dict[str, Any]:
    from tieout.index import naive
    from tieout.index.embeddings import Embedder
    from tieout.llm.base import CostMeter

    meter = CostMeter()
    embedder = Embedder()
    out: dict[str, Any] = {"cloned": 0, "chunks_added": 0}
    with session_factory()() as s:
        src = s.get(IndexVersionRow, NAIVE_SRC)
        if src is None:
            raise SystemExit(f"{NAIVE_SRC} missing; build the FinanceBench naive index first")
        naive.ensure_index_version(s, NAIVE_ALL, src.embedding_model, src.chunking_config)
        out["cloned"] = naive.clone_version(s, NAIVE_SRC, NAIVE_ALL)
        s.commit()
        for src_doc in sources:
            doc = s.scalar(
                select(DocumentRow).where(DocumentRow.raw_hash == sha256_file(src_doc.dest))
            )
            if doc is None:
                print(f"{src_doc.title}: not ingested yet")
                continue
            n = naive.index_pdf(s, doc, src_doc.dest, NAIVE_ALL, embedder, meter=meter)
            s.commit()
            out["chunks_added"] += n
            print(f"{src_doc.title}: +{n} naive chunks", flush=True)
    out["usd"] = meter.total_usd()
    print(out)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Stage-7 municipal corpus.")
    ap.add_argument("cmd", choices=["fetch", "parse", "ingest", "naive"])
    ap.add_argument("--only", help="substring of a document title, e.g. BURLINGTON_2023")
    a = ap.parse_args(argv)
    sources = [s for s in load_sources() if not a.only or a.only in s.title]
    if a.cmd == "fetch":
        fetch_all(sources)
    elif a.cmd == "parse":
        parse_all(sources)
    elif a.cmd == "naive":
        naive_all(sources)
    else:
        ingest_all(sources)


if __name__ == "__main__":
    main()
