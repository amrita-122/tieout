"""Amendments (BRIEF › Freshness): a 10-K/A or 10-Q/A replaces its original.

The original (same entity, base form and period end) is marked `superseded` and the
amendment's `supersedes_doc_id` points at it. Retrieval already excludes superseded
documents (`retrieval/dense.py` `apply_filters`) and the comparable-filing rule skips
replaced originals (`changes/comparable.py`). The reports to re-run are the
amendment's own and every report that used the original as its comparison base.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.db import ChangeRow, DocumentRow


@dataclass
class AmendResult:
    amendment_id: int
    original_id: int | None = None
    rerun_reports: list[int] = field(default_factory=list)  # new_doc_ids to rebuild


def apply_amendment(s: Session, doc: DocumentRow) -> AmendResult:
    """Link an amendment to its original and supersede it. Idempotent; caller commits."""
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
    doc.supersedes_doc_id = orig.id
    orig.status = "superseded"
    based_on_orig = s.scalars(
        select(ChangeRow.new_doc_id).where(ChangeRow.old_doc_id == orig.id).distinct()
    ).all()
    res.rerun_reports = sorted({doc.id, *based_on_orig})
    s.flush()
    return res
