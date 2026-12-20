"""Period normalization (TASKS.md › Stage 3): durations, instants, fiscal calendars.

- Duration vs instant: an instant fact has no start date (balance-sheet values).
- 3-month vs YTD: a 10-Q reports both for the same end date; `span_of` tells them
  apart by length (a quarter is ~91 days, YTD ~182 or ~273, a fiscal year ~364).
- Non-calendar fiscal years: the company's own labels are used. The end date of
  fiscal period (fy, fp) is read from its filings: the latest end date among the
  facts filed in the 10-K (fp=FY) or 10-Q (fp=Q1..Q3) the SEC tags with that fy/fp.
  52/53-week years and naming quirks (Foot Locker's fiscal 2022 ends in Jan 2023)
  come out right because nothing is inferred from the calendar.
- Municipalities (Ontario FIR) report calendar years: FY2023 ends 2023-12-31, read
  from the FIR facts the same way (ADR 0065).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tieout.db import FactRow

SPANS = ("instant", "3M", "6M", "9M", "FY")
_RANGES = {"3M": (80, 100), "6M": (170, 195), "9M": (260, 285), "FY": (350, 380)}


def span_of(start: date | None, end: date) -> str:
    """instant | 3M | 6M | 9M | FY | other, from the period length."""
    if start is None:
        return "instant"
    days = (end - start).days + 1
    for span, (lo, hi) in _RANGES.items():
        if lo <= days <= hi:
            return span
    return "other"


@dataclass(frozen=True)
class FiscalPeriod:
    fy: int
    fp: str  # FY | Q1 | Q2 | Q3 | Q4

    @property
    def label(self) -> str:
        return f"FY{self.fy}" if self.fp == "FY" else f"{self.fp} FY{self.fy}"


@dataclass(frozen=True)
class PeriodSpec:
    """What a question means by a period, before it is resolved to dates."""

    fiscal: FiscalPeriod | None = None
    start: date | None = None
    end: date | None = None
    span: str | None = None  # wanted span for durations (3M default for quarters)


_FY = re.compile(r"^\s*(?:FY\s*'?)?(\d{4}|\d{2})\s*$", re.I)
_Q = re.compile(r"^\s*Q([1-4])\s*(?:of\s*)?(?:FY\s*'?)?(\d{4}|\d{2})\s*$", re.I)
_Q_ALT = re.compile(r"^\s*(?:FY\s*'?)?(\d{4}|\d{2})\s*Q([1-4])\s*$", re.I)
_RANGE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s*/\s*(\d{4}-\d{2}-\d{2})\s*$")
_DATE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s*$")


def _year(s: str) -> int:
    y = int(s)
    return y + 2000 if y < 100 else y


def parse_period(text: str, span: str | None = None) -> PeriodSpec:
    """Parse "FY2022", "2022", "Q2 FY2023", "FY23 Q2", "2022-12-31", "2022-01-01/2022-12-31"."""
    if span is not None and span not in SPANS:
        raise ValueError(f"unknown span: {span}")
    if m := _RANGE.match(text):
        return PeriodSpec(start=date.fromisoformat(m[1]), end=date.fromisoformat(m[2]), span=span)
    if m := _DATE.match(text):
        return PeriodSpec(end=date.fromisoformat(m[1]), span=span or "instant")
    if m := _Q.match(text):
        return PeriodSpec(fiscal=FiscalPeriod(_year(m[2]), f"Q{m[1]}"), span=span or "3M")
    if m := _Q_ALT.match(text):
        return PeriodSpec(fiscal=FiscalPeriod(_year(m[1]), f"Q{m[2]}"), span=span or "3M")
    if m := _FY.match(text):
        return PeriodSpec(fiscal=FiscalPeriod(_year(m[1]), "FY"), span=span or "FY")
    raise ValueError(f"unrecognised period: {text!r}")


def fiscal_period_end(s: Session, entity_id: int, fp: FiscalPeriod) -> date | None:
    """End date of a fiscal period, read from the company's own filings (see module doc)."""
    if fp.fp == "Q4":
        return fiscal_period_end(s, entity_id, FiscalPeriod(fp.fy, "FY"))
    if fp.fp == "FY":
        fir = s.scalar(
            select(func.max(FactRow.period_end)).where(
                FactRow.entity_id == entity_id,
                FactRow.source == "fir",
                FactRow.fy == fp.fy,
            )
        )
        if fir is not None:
            return fir
    forms = ("10-K", "10-K/A") if fp.fp == "FY" else ("10-Q", "10-Q/A")
    q = select(func.max(FactRow.period_end)).where(
        FactRow.entity_id == entity_id,
        FactRow.source == "xbrl",
        FactRow.fy == fp.fy,
        FactRow.fp == fp.fp,
        FactRow.form.in_(forms),
        FactRow.concept.like("us-gaap:%"),
    )
    if fp.fp == "FY":
        # annual durations only, so subsequent-event instants cannot push the date out
        q = q.where(
            FactRow.period_start.is_not(None),
            FactRow.period_end - FactRow.period_start >= 350,
        )
    else:
        q = q.where(FactRow.period_start.is_not(None))
    return s.scalar(q)


def matches(spec: PeriodSpec, start: date | None, end: date, resolved_end: date | None) -> bool:
    """Does a fact's (start, end) satisfy the spec, given the resolved fiscal end date?"""
    want_end = spec.end or resolved_end
    if want_end is None or end != want_end:
        return False
    if spec.start is not None:
        return start == spec.start
    if spec.span == "instant":
        return start is None
    if spec.span is None:
        return True
    return span_of(start, end) == spec.span
