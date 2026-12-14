"""Fill documents.accession_no / filed_date / period_end from the loaded XBRL facts.

FinanceBench gives none of these for most documents (TASKS.md session log,
2026-12-08). The companyfacts files already fetched (ADR 0024) say which accession
the SEC tags with each company's fiscal year/quarter, so no new requests are made.

A match is written only when it is unambiguous and verified:
- exactly one accession for (entity, form, fy, fp) among 10-K / 10-Q facts;
- that filing's fiscal period end date, written as on a cover page ("May 31, 2023"),
  appears in the document's first pages.
Existing values are never overwritten; disagreements are reported. Facts whose
accession now matches a document get their `document_id`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import cast

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.orm import Session

from tieout.db import DocumentRow, FactRow, PageRow, session_factory

COVER_PAGES = 3
_FP = re.compile(r"^FY(\d{4})(?:\s+(Q[1-4]))?$")


@dataclass
class Outcome:
    title: str
    status: str  # filled | already | mismatch | ambiguous | no_filing | unverified | skipped
    detail: str = ""


def cover_dates(d: date) -> list[str]:
    month = d.strftime("%B")
    return [
        f"{month} {d.day}, {d.year}",
        f"{month} {d.day} , {d.year}",
        f"{d.day} {month} {d.year}",
    ]


def candidates(
    s: Session, entity_id: int, form: str, fy: int, fp: str
) -> list[tuple[str, date | None, date]]:
    """(accession, filed, fiscal period end) per filing tagged with this fy/fp."""
    q = (
        select(
            FactRow.accession_no,
            func.min(FactRow.filed_date),
            func.max(FactRow.period_end),
        )
        .where(
            FactRow.entity_id == entity_id,
            FactRow.form == form,
            FactRow.fy == fy,
            FactRow.fp == fp,
            FactRow.period_start.is_not(None),
            FactRow.concept.like("us-gaap:%"),
        )
        .group_by(FactRow.accession_no)
    )
    return [(a, f, e) for a, f, e in s.execute(q).all()]


def backfill_document(s: Session, doc: DocumentRow) -> Outcome:
    if doc.doc_type not in ("10-K", "10-Q") or not doc.fiscal_period:
        return Outcome(doc.title, "skipped", doc.doc_type)
    m = _FP.match(doc.fiscal_period)
    if not m:
        return Outcome(doc.title, "skipped", f"period {doc.fiscal_period}")
    fy, fp = int(m[1]), (m[2] or "FY")
    cands = candidates(s, doc.entity_id, doc.doc_type, fy, fp)
    if not cands:
        return Outcome(doc.title, "no_filing", f"{doc.doc_type} fy={fy} fp={fp}")
    if len(cands) > 1:
        return Outcome(doc.title, "ambiguous", ", ".join(c[0] for c in cands))
    accn, filed, end = cands[0]
    if doc.accession_no and doc.accession_no != accn:
        return Outcome(doc.title, "mismatch", f"doc {doc.accession_no} vs facts {accn}")
    text = " ".join(
        s.scalars(
            select(PageRow.text_clean)
            .where(PageRow.document_id == doc.id, PageRow.page_no < COVER_PAGES)
            .order_by(PageRow.page_no)
        ).all()
    )
    text = " ".join(text.split()).lower()
    if not any(x.lower() in text for x in cover_dates(end)):
        return Outcome(doc.title, "unverified", f"{accn}: {end} not on the first pages")
    changed = []
    if not doc.accession_no:
        doc.accession_no = accn
        changed.append("accession")
    if not doc.filed_date and filed:
        doc.filed_date = filed
        changed.append("filed")
    if not doc.period_end:
        doc.period_end = end
        changed.append("period_end")
    if not changed:
        return Outcome(doc.title, "already", accn)
    return Outcome(doc.title, "filled", f"{accn} filed {filed} ends {end} ({', '.join(changed)})")


def relink_facts(s: Session) -> int:
    """Set facts.document_id where the accession matches a document of the same entity."""
    res = cast(
        "CursorResult[object]",
        s.execute(
            update(FactRow)
            .where(
                FactRow.document_id.is_(None),
                FactRow.accession_no == DocumentRow.accession_no,
                FactRow.entity_id == DocumentRow.entity_id,
            )
            .values(document_id=DocumentRow.id)
            .execution_options(synchronize_session=False)
        ),
    )
    return res.rowcount or 0


def main() -> None:
    from collections import Counter

    with session_factory()() as s:
        docs = s.scalars(select(DocumentRow).order_by(DocumentRow.title)).all()
        outcomes = [backfill_document(s, d) for d in docs]
        linked = relink_facts(s)
        s.commit()
    for o in outcomes:
        if o.status not in ("skipped",):
            print(f"{o.status:10s} {o.title:40s} {o.detail}")
    print(Counter(o.status for o in outcomes), f"facts linked: {linked}")


if __name__ == "__main__":
    main()
