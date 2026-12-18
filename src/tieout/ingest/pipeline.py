"""Stage-2 ingestion: fetch → Docling parse (cached) → clean → dedupe → structure →
tables → metadata → injection scan → pages (DB) + units (data/derived/units/).

Units are the cleaned, structured elements of one document (one JSON object per line).
Index builders chunk them per index version, so chunking stays a retrieval toggle.
Idempotent: unchanged input changes nothing (pages, units and document metadata are
only written when they differ), so a re-run reports zero changes.

`python -m tieout.ingest.pipeline` ingests every FinanceBench document.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.config import DERIVED_DIR
from tieout.db import DocumentRow, EntityRow, PageRow, session_factory
from tieout.index.embeddings import encoding
from tieout.ingest import parse
from tieout.ingest.clean import Scale, clean, detect_scale
from tieout.ingest.elements import Element, from_docling
from tieout.ingest.fetch import existing_document, fetch
from tieout.ingest.scan import HiddenSpan, hidden_in, hidden_spans, scan
from tieout.ingest.structure import item_scope, section_paths
from tieout.ingest.tables import Table, build_table, link_continuations, render

UNITS_DIR = DERIVED_DIR / "units"
QUARANTINE_DIR = DERIVED_DIR / "quarantine"
INGEST_VERSION = "ingest-v2"  # v2: Item text headings, section-level scales  # bump when cleaning/structuring logic changes


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def n_tokens(s: str) -> int:
    return len(encoding().encode(s, disallowed_special=()))


# ---------------------------------------------------------------- document metadata

_DOC_TYPES = {
    "10k": "10-K",
    "10q": "10-Q",
    "8k": "8-K",
    "earnings": "earnings",
    "10k_annualreport": "annual-report",
}


def doc_metadata(doc_name: str, info: dict[str, Any]) -> dict[str, Any]:
    """Document metadata from FinanceBench's doc info and file name. Fields that are not
    stated anywhere (e.g. period_end) stay None: never guessed."""
    m = re.search(r"_(\d{4})(Q[1-4])?_", doc_name + "_")
    year = m.group(1) if m else str(info.get("doc_period") or "")
    quarter = m.group(2) if m else None
    filed = re.search(r"dated[-_](\d{4}-\d{2}-\d{2})", doc_name)
    acc = re.search(r"\d{10}-\d{2}-\d{6}", info.get("doc_link") or "")
    return {
        "doc_type": _DOC_TYPES.get(str(info["doc_type"]).lower(), str(info["doc_type"])),
        "fiscal_period": f"FY{year}" + (f" {quarter}" if quarter else "") if year else None,
        "filed_date": date.fromisoformat(filed.group(1)) if filed else None,
        "accession_no": acc.group(0) if acc else None,
        "source_url": info.get("doc_link"),
    }


# ---------------------------------------------------------------- units


@dataclass
class Unit:
    uid: int
    kind: str  # heading | text | list_item | caption | table | other
    page_no: int
    section_path: str
    text: str  # tables: full markdown
    boxes: list[dict[str, Any]]
    meta: dict[str, Any] = field(default_factory=dict)
    table: dict[str, Any] | None = None  # {columns, rows} for re-splitting
    skip: str | None = None  # "toc" | "dup_page": kept for audit, not chunked

    def as_json(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if v is not None}
        return d


def build_units(
    elements: list[Element], n_pages: int, *, web: bool = False
) -> tuple[list[Unit], dict[str, Any]]:
    cr = clean(elements, n_pages, web=web)
    els = cr.elements
    paths = section_paths(els)

    tables: list[tuple[Element, Table]] = []
    table_of: dict[int, Table] = {}
    for i, e in enumerate(els):
        if e.kind in ("table", "toc") and e.grid is not None:
            ctx = [x.text for x in els[max(0, i - 3) : i] if x.page_no == e.page_no and x.text]
            t = build_table(e, ctx, table_id=len(tables))
            tables.append((e, t))
            table_of[i] = t
    inherit_section_scales(els, paths, table_of)
    link_continuations([(e, t) for e, t in tables if e.kind == "table"])

    units: list[Unit] = []
    for i, e in enumerate(els):
        boxes = [b.as_dict() for b in e.boxes]
        if i in table_of:
            t = table_of[i]
            u = Unit(
                len(units),
                "table",
                e.page_no,
                paths[i],
                render(t, t.rows),
                boxes,
                t.meta(),
                {"columns": t.columns, "rows": t.rows},
            )
        else:
            kind = e.kind if e.kind in ("heading", "text", "list_item", "caption") else "other"
            u = Unit(len(units), kind, e.page_no, paths[i], e.text, boxes)
        if e.page_no in cr.toc_pages or e.kind == "toc":
            u.skip = "toc"
        units.append(u)
    stats = {"removed": dict(cr.removed), "toc_pages": sorted(cr.toc_pages)}
    return units, stats


_SECTION_SCALE = re.compile(
    r"\((?:[^()]*?\b)?(?:in|\$)\s*(?:thousands|millions|billions|thousand|million|billion)\b[^()]*\)",
    re.IGNORECASE,
)


def inherit_section_scales(
    els: list[Element], paths: list[str], table_of: dict[int, Table]
) -> None:
    """Filings often state the scale once per Item ("(amounts in millions, except per
    share data)"). A table with no scale of its own inherits the last such note seen in
    the same Item, marked scale_source="section" so later stages can tell it apart."""
    current: dict[str, Scale] = {}
    for i, e in enumerate(els):
        scope = item_scope(paths[i])
        if i in table_of:
            t = table_of[i]
            if t.scale is None and scope in current:
                t.scale, t.scale_source = current[scope], "section"
            elif t.scale is not None and t.scale_source is None:
                t.scale_source = "table"
            continue
        if len(e.text) <= 300:
            m = _SECTION_SCALE.search(e.text)
            sc = detect_scale(m.group(0)) if m else None
            if sc:
                current[scope] = sc


def page_texts(units: list[Unit], n_pages: int) -> list[str]:
    by_page: dict[int, list[str]] = {p: [] for p in range(n_pages)}
    for u in units:
        if 0 <= u.page_no < n_pages:
            by_page[u.page_no].append(u.text)
    return ["\n\n".join(by_page[p]) for p in range(n_pages)]


def mark_duplicate_pages(units: list[Unit], texts: list[str]) -> list[str]:
    """Dedupe by page_hash within the document: units on a non-empty page whose
    normalized text repeats an earlier page are marked skip="dup_page"."""
    hashes = [sha256_text(t) for t in texts]
    first: dict[str, int] = {}
    dup = set()
    for p, (h, t) in enumerate(zip(hashes, texts, strict=True)):
        if not t.strip():
            continue
        if h in first:
            dup.add(p)
        else:
            first[h] = p
    for u in units:
        if u.page_no in dup and u.skip is None:
            u.skip = "dup_page"
    return hashes


def quarantine(
    units: list[Unit], hidden: list[HiddenSpan] | None = None
) -> tuple[list[Unit], list[dict[str, Any]]]:
    """Split units into kept and flagged (instruction rules, or hidden text found in the
    PDF). A flagged record keeps the whole unit, so the red-team "scan off" index can be
    built from the same parse (ADR 0045)."""
    kept, flagged = [], []
    for u in units:
        hits = scan(u.text)
        hid = hidden_in(u.text, u.page_no, hidden) if hidden else []
        if hits or hid:
            flagged.append(
                {
                    "uid": u.uid,
                    "page_no": u.page_no,
                    "rules": [h.rule for h in hits] + sorted({h.rule for h in hid}),
                    "matches": [h.match for h in hits] + [h.text[:200] for h in hid],
                    "text": u.text,
                    "unit": u.as_json(),
                }
            )
        else:
            kept.append(u)
    return kept, flagged


# ---------------------------------------------------------------- per-document ingest


@dataclass
class DocResult:
    doc_name: str
    status: str  # ingested | unchanged | not_parsed | error
    pages: int = 0
    pages_written: int = 0
    units: int = 0
    units_written: bool = False
    meta_written: bool = False
    quarantined: int = 0
    detail: dict[str, Any] = field(default_factory=dict)


def _write_if_changed(path: Path, content: str) -> bool:
    if path.exists() and path.read_text() == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(content)
    tmp.rename(path)
    return True


def pdf_page_count(pdf: Path) -> int:
    import pypdfium2

    doc = pypdfium2.PdfDocument(pdf)
    try:
        return len(doc)
    finally:
        doc.close()


def ingest_document(
    s: Session,
    *,
    doc_name: str,
    pdf: Path,
    raw_hash: str,
    info: dict[str, Any],
    retrieved_at: datetime | None,
    company: str,
    parse_if_missing: bool = False,
    meta: dict[str, Any] | None = None,
    acl_scope: str = "public",
    scan_hidden: bool = False,
) -> DocResult:
    res = DocResult(doc_name, "ingested")
    if not parse.is_cached(raw_hash):
        if not parse_if_missing:
            res.status = "not_parsed"
            return res
        parse.parse_pdf(pdf, raw_hash)
    n_pages = pdf_page_count(pdf)
    res.pages = n_pages
    elements = from_docling(parse.load_docling(raw_hash))
    units, stats = build_units(elements, n_pages)
    units, flagged = quarantine(units, hidden_spans(pdf) if scan_hidden else None)
    texts = page_texts(units, n_pages)
    hashes = mark_duplicate_pages(units, texts)
    res.quarantined = len(flagged)
    res.units = len(units)
    res.detail = {
        **stats,
        "dup_pages": sorted({u.page_no for u in units if u.skip == "dup_page"}),
        "docling_pages": len(parse.load_docling(raw_hash).pages),
    }

    # Document row: skip-on-same-hash, then fill metadata where it differs.
    # Live filings pass their metadata (from the EDGAR feed); FinanceBench derives it.
    meta = meta if meta is not None else doc_metadata(doc_name, info)
    doc = existing_document(s, raw_hash)
    if doc is None:
        ent = s.scalar(select(EntityRow).where(EntityRow.name == company))
        if ent is None:
            ent = EntityRow(name=company, entity_type="company")
            s.add(ent)
            s.flush()
        doc = DocumentRow(
            entity_id=ent.id,
            title=doc_name,
            raw_hash=raw_hash,
            acl_scope=acl_scope,
            status="active",
            retrieved_at=retrieved_at,
            **meta,
        )
        s.add(doc)
        s.flush()
        res.meta_written = True
    else:
        for k, v in meta.items():
            if getattr(doc, k) != v:
                setattr(doc, k, v)
                res.meta_written = True

    # Pages: page numbers intact (one row per PDF page, 0-based), written only on change.
    existing = {
        p.page_no: p for p in s.scalars(select(PageRow).where(PageRow.document_id == doc.id))
    }
    for p in range(n_pages):
        row = existing.get(p)
        if row is None:
            s.add(PageRow(document_id=doc.id, page_no=p, page_hash=hashes[p], text_clean=texts[p]))
            res.pages_written += 1
        elif row.page_hash != hashes[p] or row.text_clean != texts[p]:
            row.page_hash, row.text_clean = hashes[p], texts[p]
            res.pages_written += 1
    s.flush()

    body = "".join(json.dumps(u.as_json(), sort_keys=True) + "\n" for u in units)
    header = json.dumps(
        {"ingest_version": INGEST_VERSION, "doc_name": doc_name, "raw_hash": raw_hash},
        sort_keys=True,
    )
    res.units_written = _write_if_changed(UNITS_DIR / f"{raw_hash}.jsonl", header + "\n" + body)
    q = "".join(json.dumps(f, sort_keys=True) + "\n" for f in flagged)
    qpath = QUARANTINE_DIR / f"{raw_hash}.jsonl"
    if flagged:
        _write_if_changed(qpath, q)
    elif qpath.exists():
        qpath.unlink()
    if not (res.meta_written or res.pages_written or res.units_written):
        res.status = "unchanged"
    return res


def load_units(raw_hash: str, include_quarantined: bool = False) -> list[dict[str, Any]]:
    lines = (UNITS_DIR / f"{raw_hash}.jsonl").read_text().splitlines()
    units = [json.loads(x) for x in lines[1:]]
    q = QUARANTINE_DIR / f"{raw_hash}.jsonl"
    if include_quarantined and q.exists():  # red-team "scan off" only (ADR 0045)
        units += [json.loads(x)["unit"] for x in q.read_text().splitlines() if x.strip()]
        units.sort(key=lambda u: u["uid"])
    return units


# ---------------------------------------------------------------- FinanceBench batch


def ingest_financebench(
    *, limit: int | None = None, parse_if_missing: bool = False
) -> list[DocResult]:
    from tieout.evals.financebench import (
        FB_DIR,
        MANIFEST,
        load_doc_info,
        load_questions,
        needed_docs,
    )

    manifest = json.loads(MANIFEST.read_text())
    info = load_doc_info()
    names = sorted(needed_docs(load_questions(FB_DIR)))[:limit]
    results = []
    Session_ = session_factory()
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for name in names:
            rel = f"pdfs/{name}.pdf"
            m = manifest["files"][rel]
            fr = fetch(
                m["url"],
                FB_DIR / rel,
                client,
                retrieved_at=datetime.fromisoformat(m["retrieved_at"]),
            )
            if fr.raw_hash != m["sha256"]:
                raise RuntimeError(f"raw file changed on disk: {rel}")
            with Session_() as s:
                try:
                    r = ingest_document(
                        s,
                        doc_name=name,
                        pdf=fr.path,
                        raw_hash=fr.raw_hash,
                        info=info[name],
                        retrieved_at=fr.retrieved_at,
                        company=info[name]["company"],
                        parse_if_missing=parse_if_missing,
                    )
                    s.commit()
                except Exception as e:  # report per document; keep going
                    s.rollback()
                    r = DocResult(name, "error", detail={"error": repr(e)})
            results.append(r)
            print(
                f"{r.status:10s} {name} pages={r.pages} written={r.pages_written} "
                f"units={r.units} q={r.quarantined}",
                flush=True,
            )
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--parse-missing", action="store_true")
    a = ap.parse_args()
    rs = ingest_financebench(limit=a.limit, parse_if_missing=a.parse_missing)
    print(Counter(r.status for r in rs))
