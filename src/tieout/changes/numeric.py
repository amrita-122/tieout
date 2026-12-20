"""Numeric diffs and restatements (BRIEF.md › Change detection engine). Code only.

For a (new, old) pair of comparable filings and each alias concept:
- new_current: the new filing's value for its own period;
- new_prior:   the new filing's comparative value for the old filing's period;
- old_current: the old filing's value for its own period.

YoY change = new_current vs new_prior (both as the new filing reports them, so a
restated prior year is compared like for like). If the new filing has no comparative,
old_current is used and `meta.prior_source = "old_filing"` says so.
Restatement = new_prior differs from old_current beyond rounding.

Durations compare the same span (FY for 10-Ks, 3M for 10-Qs); instants compare the
two period-end balances. All values come from `get_fact(..., as_reported_in=...)`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from tieout.changes.comparable import ANNUAL_FORMS, Filing
from tieout.db import EntityRow
from tieout.facts.aliases import Concept, all_concepts
from tieout.facts.tools import FactResult, get_fact

DEFAULT_MATERIALITY: dict[str, Any] = {
    "pct": 0.10,
    # CAD: municipal statements (stage 7); cities report in the hundreds of millions
    "floor": {"USD": 10_000_000, "USD/shares": 0.05, "shares": 1_000_000, "CAD": 1_000_000},
}
# Restatement tolerance: relative, because XBRL values are exact while filings round.
RESTATEMENT_REL_TOL = Decimal("0.0005")


@dataclass
class ConceptValues:
    concept: str
    unit: str
    kind: str
    new_current: FactResult
    new_prior: FactResult
    old_current: FactResult
    accession_new: str | None
    accession_old: str | None

    @staticmethod
    def _v(r: FactResult) -> Decimal | None:
        return r.value if r.status == "found" else None

    @property
    def cur(self) -> Decimal | None:
        return self._v(self.new_current)

    @property
    def prior(self) -> Decimal | None:
        """Comparative from the new filing, else the old filing's own value."""
        v = self._v(self.new_prior)
        return v if v is not None else self._v(self.old_current)

    @property
    def prior_source(self) -> str | None:
        if self._v(self.new_prior) is not None:
            return "new_filing"
        return "old_filing" if self._v(self.old_current) is not None else None


@dataclass
class NumericChange:
    change_type: str  # numeric | restatement
    concept: str
    unit: str
    old_value: Decimal
    new_value: Decimal
    pct_change: Decimal | None
    material: bool
    meta: dict[str, Any] = field(default_factory=dict)


def _span(new: Filing, c: Concept) -> str:
    if c.kind == "instant":
        return "instant"
    return "FY" if new.base_form in ANNUAL_FORMS else "3M"


def concept_values(
    s: Session,
    new: Filing,
    old: Filing,
    concept: str,
    accession_new: str | None,
    accession_old: str | None,
) -> ConceptValues:
    c = all_concepts()[concept]
    ent = s.get(EntityRow, new.entity_id)
    assert ent is not None and new.period_end is not None and old.period_end is not None
    span = _span(new, c)
    _, unit = c.for_entity(ent.entity_type)

    def look(end: Any, accn: str | None) -> FactResult:
        if accn is None:
            return FactResult("not_found", reason="no accession")
        return get_fact(s, ent.name, concept, end.isoformat(), span=span, as_reported_in=accn)

    return ConceptValues(
        concept,
        unit,
        c.kind,
        new_current=look(new.period_end, accession_new),
        new_prior=look(old.period_end, accession_new),
        old_current=look(old.period_end, accession_old),
        accession_new=accession_new,
        accession_old=accession_old,
    )


def pct_change(old: Decimal, new: Decimal) -> Decimal | None:
    if old == 0:
        return None
    return (new - old) / abs(old)


def is_material(old: Decimal, new: Decimal, unit: str, rule: dict[str, Any] | None = None) -> bool:
    """|change| ≥ pct of |old| AND |change| ≥ the unit's absolute floor."""
    rule = rule or DEFAULT_MATERIALITY
    delta = abs(new - old)
    floor = Decimal(str((rule.get("floor") or {}).get(unit, 0)))
    if delta < floor:
        return False
    p = pct_change(old, new)
    if p is None:
        return delta > 0  # from zero to anything above the floor
    return abs(p) >= Decimal(str(rule["pct"]))


def is_restated(prior_in_new: Decimal, old_value: Decimal) -> bool:
    if prior_in_new == old_value:
        return False
    base = max(abs(prior_in_new), abs(old_value))
    return abs(prior_in_new - old_value) > base * RESTATEMENT_REL_TOL


def _meta(cv: ConceptValues, which: str) -> dict[str, Any]:
    def ref(r: FactResult) -> dict[str, Any] | None:
        if r.status != "found" or r.provenance is None:
            return None
        return {
            "value": str(r.value),
            "tag": r.tag,
            "period": r.period,
            "accession_no": r.provenance.accession_no,
            "filed_date": str(r.provenance.filed_date) if r.provenance.filed_date else None,
        }

    return {
        "kind": cv.kind,
        "unit": cv.unit,
        "which": which,
        "new_current": ref(cv.new_current),
        "new_prior": ref(cv.new_prior),
        "old_current": ref(cv.old_current),
        "prior_source": cv.prior_source,
    }


def diff(cv: ConceptValues, rule: dict[str, Any] | None = None) -> list[NumericChange]:
    """YoY change (always, flagged material or not) and a restatement if there is one."""
    out: list[NumericChange] = []
    cur, prior = cv.cur, cv.prior
    if cur is not None and prior is not None:
        out.append(
            NumericChange(
                "numeric",
                cv.concept,
                cv.unit,
                old_value=prior,
                new_value=cur,
                pct_change=pct_change(prior, cur),
                material=is_material(prior, cur, cv.unit, rule),
                meta=_meta(cv, "yoy"),
            )
        )
    np_, oc = ConceptValues._v(cv.new_prior), ConceptValues._v(cv.old_current)
    if np_ is not None and oc is not None and is_restated(np_, oc):
        out.append(
            NumericChange(
                "restatement",
                cv.concept,
                cv.unit,
                old_value=oc,
                new_value=np_,
                pct_change=pct_change(oc, np_),
                material=True,
                meta=_meta(cv, "restatement"),
            )
        )
    return out
