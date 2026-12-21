"""Comparable-filing rule (BRIEF.md › Change detection engine).

A change report compares a filing to the latest prior filing of the same form and
period type: a 10-K to the previous 10-K, a 10-Q to the 10-Q for the same fiscal
quarter a year earlier. A complete amendment (form ending in "/A", or a document that
supersedes another) replaces its original; superseded and deleted documents are
never compared against. A partial amendment (ADR 0071: a "/A" with no supersedes link
while its original is still active) is neither reported nor used as a base.

Stage 4 builds reports only for consecutive pairs in the corpus (ADR 0035): the
period ends must be about one year apart. A municipality's audited statements ("FS",
stage 7, ADR 0065) compare like a 10-K: to the previous year's statements.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.db import DocumentRow

REPORTABLE_FORMS = ("10-K", "10-Q", "FS")
ANNUAL_FORMS = ("10-K", "FS")
YEAR_DAYS = 365
YEAR_TOLERANCE_DAYS = 21  # 52/53-week fiscal years drift by up to a week; leave room
_QUARTER = re.compile(r"\bQ([1-4])\b")


@dataclass(frozen=True)
class Filing:
    id: int
    entity_id: int
    doc_type: str
    fiscal_period: str | None
    period_end: date | None
    status: str = "active"
    supersedes_doc_id: int | None = None

    @property
    def base_form(self) -> str:
        return self.doc_type.upper().removesuffix("/A")

    @property
    def is_amendment(self) -> bool:
        return self.doc_type.upper().endswith("/A") or self.supersedes_doc_id is not None

    @property
    def quarter(self) -> int | None:
        """Fiscal quarter for a 10-Q (from fiscal_period, e.g. "FY2023 Q2"); None for 10-K."""
        if self.base_form != "10-Q" or not self.fiscal_period:
            return None
        m = _QUARTER.search(self.fiscal_period)
        return int(m.group(1)) if m else None

    @classmethod
    def of(cls, d: DocumentRow) -> Filing:
        return cls(
            d.id,
            d.entity_id,
            d.doc_type,
            d.fiscal_period,
            d.period_end,
            d.status,
            d.supersedes_doc_id,
        )


def _same_type(a: Filing, b: Filing) -> bool:
    if a.base_form != b.base_form or a.base_form not in REPORTABLE_FORMS:
        return False
    return a.base_form in ANNUAL_FORMS or (a.quarter is not None and a.quarter == b.quarter)


def _is_partial(f: Filing, active: Sequence[Filing]) -> bool:
    """A "/A" that `apply_amendment` did not link while its original is still active."""
    if not f.doc_type.upper().endswith("/A") or f.supersedes_doc_id is not None:
        return False
    return any(
        o.id != f.id
        and o.entity_id == f.entity_id
        and o.period_end == f.period_end
        and o.doc_type.upper() == f.base_form
        for o in active
    )


def _live(filings: Iterable[Filing]) -> list[Filing]:
    """Active filings, minus originals an amendment replaces and partial amendments."""
    fs = [f for f in filings if f.status == "active"]
    replaced = {f.supersedes_doc_id for f in fs if f.supersedes_doc_id is not None}
    return [f for f in fs if f.id not in replaced and not _is_partial(f, fs)]


def previous_comparable(doc: Filing, filings: Sequence[Filing]) -> Filing | None:
    """Latest earlier filing of the same entity, form and period type, or None.

    "Earlier" means an earlier period, not just an earlier filing date: an amendment
    of the same period is a replacement, not a comparison base. If both an original
    and a complete amendment for one period survive, the amendment wins; a partial
    amendment (no supersedes link, original still active) is skipped (ADR 0071).
    """
    if doc.period_end is None or doc.base_form not in REPORTABLE_FORMS:
        return None
    if doc.base_form == "10-Q" and doc.quarter is None:
        return None
    cands = [
        f
        for f in _live(filings)
        if f.id != doc.id
        and f.entity_id == doc.entity_id
        and f.period_end is not None
        and f.period_end < doc.period_end
        and (doc.period_end - f.period_end).days > YEAR_TOLERANCE_DAYS
        and _same_type(doc, f)
    ]
    if not cands:
        return None
    return max(cands, key=lambda f: (f.period_end or date.min, f.is_amendment, f.id))


def is_consecutive(new: Filing, old: Filing) -> bool:
    """Period ends about one year apart (ADR 0035)."""
    if new.period_end is None or old.period_end is None:
        return False
    return abs((new.period_end - old.period_end).days - YEAR_DAYS) <= YEAR_TOLERANCE_DAYS


def pairs(filings: Sequence[Filing]) -> list[tuple[Filing, Filing]]:
    """(new, old) for every live filing whose previous comparable filing is consecutive."""
    out = []
    for f in _live(filings):
        prev = previous_comparable(f, filings)
        if prev is not None and is_consecutive(f, prev):
            out.append((f, prev))
    out.sort(key=lambda p: (p[0].entity_id, p[0].period_end or date.min, p[0].id))
    return out


def load_filings(s: Session, entity_id: int | None = None) -> list[Filing]:
    q = select(DocumentRow)
    if entity_id is not None:
        q = q.where(DocumentRow.entity_id == entity_id)
    return [Filing.of(d) for d in s.scalars(q)]


def report_pairs(s: Session) -> list[tuple[Filing, Filing]]:
    """The in-corpus (new, old) pairs that get a change report (ADR 0035)."""
    return pairs(load_filings(s))


def comparable_for(s: Session, doc_id: int) -> Filing | None:
    d = s.get(DocumentRow, doc_id)
    if d is None:
        return None
    return previous_comparable(Filing.of(d), load_filings(s, d.entity_id))
