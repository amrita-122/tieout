"""Amendments (BRIEF › Freshness; ADR 0071): a complete 10-K/A or 10-Q/A replaces its original.

A complete amendment supersedes its original (same entity, base form and period end):
the original is marked `superseded` and the amendment's `supersedes_doc_id` points at
it. Retrieval already excludes superseded documents (`retrieval/dense.py`
`apply_filters`) and the comparable-filing rule skips replaced originals
(`changes/comparable.py`). The reports to re-run are the amendment's own and every
report that used the original as its comparison base.

A partial amendment (often Part III only, or one exhibit) does not: superseding the
full filing with it would drop the MD&A and financial statements from retrieval and
reports. It stays active next to its original, without a supersedes link, and the
comparable-filing rule never uses it as a report or a comparison base. "Complete"
(ADR 0071): at least half the original's page count, or both an MD&A heading and a
financial-statements heading (Items 7 and 8 of a 10-K, Part I Items 1 and 2 of a 10-Q).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tieout.db import ChangeRow, DocumentRow, PageRow

MIN_PAGE_RATIO = 0.5
_MDA = re.compile(r"\bitem\s*[27]\s*[.:\-–—]?\s*management.s\s+discussion\s+and\s+analysis", re.I)
_FS = re.compile(r"\bitem\s*[18]\s*[.:\-–—]?\s*(?:consolidated\s+)?financial\s+statements", re.I)


@dataclass
class AmendResult:
    amendment_id: int
    original_id: int | None = None
    partial: bool = False  # original found, but the amendment is not complete: no supersede
    rerun_reports: list[int] = field(default_factory=list)  # new_doc_ids to rebuild


def page_count(s: Session, doc_id: int) -> int:
    return s.scalar(select(func.count()).where(PageRow.document_id == doc_id)) or 0


def has_core_items(s: Session, doc_id: int) -> bool:
    """Both an MD&A heading and a financial-statements heading appear in the text."""
    mda = fs = False
    for text in s.scalars(select(PageRow.text_clean).where(PageRow.document_id == doc_id)):
        mda = mda or bool(_MDA.search(text))
        fs = fs or bool(_FS.search(text))
        if mda and fs:
            return True
    return False


def is_complete(s: Session, amendment_id: int, original_id: int) -> bool:
    """ADR 0071: page count ≥ 50% of the original's, or MD&A and financial statements."""
    if page_count(s, amendment_id) >= MIN_PAGE_RATIO * page_count(s, original_id):
        return True
    return has_core_items(s, amendment_id)


def apply_amendment(s: Session, doc: DocumentRow) -> AmendResult:
    """Link a complete amendment to its original and supersede it. Idempotent; caller commits."""
    res = AmendResult(doc.id)
    if not doc.doc_type.upper().endswith("/A") or doc.period_end is None:
        return res
    base = doc.doc_type.upper().removesuffix("/A")
    orig = s.scalar(
        select(DocumentRow)
        .where(
            DocumentRow.entity_id == doc.entity_id,
            DocumentRow.id != doc.id,
            DocumentRow.period_end == doc.period_end,
            DocumentRow.doc_type.in_([base, base.lower()]),
            DocumentRow.status.in_(["active", "superseded"]),
        )
        .order_by(DocumentRow.filed_date.desc().nulls_last(), DocumentRow.id.desc())
        .limit(1)
    )
    if orig is None:
        return res
    res.original_id = orig.id
    if doc.supersedes_doc_id != orig.id and not is_complete(s, doc.id, orig.id):
        res.partial = True
        return res
    doc.supersedes_doc_id = orig.id
    orig.status = "superseded"
    based_on_orig = s.scalars(
        select(ChangeRow.new_doc_id).where(ChangeRow.old_doc_id == orig.id).distinct()
    ).all()
    res.rerun_reports = sorted({doc.id, *based_on_orig})
    s.flush()
    return res
