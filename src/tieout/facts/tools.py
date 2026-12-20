"""Facts tools (BRIEF.md › Facts table): `get_fact` and `calculator`.

`get_fact(entity, concept, period)` returns a value with provenance, or not_found.
Which filing's value is returned:
- policy "original" (default): as first reported (earliest filed), the number the
  filing a question is about most likely shows;
- policy "latest": the most recent restatement;
- `as_reported_in=<accession>`: exactly that filing's value.

`calculator(expression, inputs)` evaluates arithmetic in Python with Decimal (no LLM
math) and returns the result plus the formula with the inputs substituted.
"""

from __future__ import annotations

import ast
import operator
import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, DivisionByZero, InvalidOperation, getcontext
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.db import EntityRow, FactRow
from tieout.facts.aliases import Concept, canonical
from tieout.facts.periods import PeriodSpec, fiscal_period_end, matches, parse_period
from tieout.retrieval.filters import match_entities

getcontext().prec = 28


@dataclass(frozen=True)
class Provenance:
    source: str
    accession_no: str
    form: str | None
    filed_date: date | None
    source_ref: str | None
    document_id: int | None


@dataclass(frozen=True)
class FactResult:
    status: Literal["found", "not_found"]
    entity: str | None = None
    concept: str | None = None  # canonical name
    tag: str | None = None  # XBRL tag the value came from
    period: str | None = None  # canonical period key
    period_start: date | None = None
    period_end: date | None = None
    unit: str | None = None
    value: Decimal | None = None
    provenance: Provenance | None = None
    other_values: int = 0  # restatements / other filings of the same fact
    reason: str | None = None  # why not found
    searched: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, (date, Decimal)):
                d[k] = str(v)
        if d["provenance"] and d["provenance"]["filed_date"]:
            d["provenance"]["filed_date"] = str(d["provenance"]["filed_date"])
        return d


def resolve_entity(s: Session, name: str) -> EntityRow | None:
    """Entity by exact name, ticker, or the retrieval filter's alias matching."""
    key = name.strip()
    for col in (EntityRow.name, EntityRow.ticker):
        e = s.scalar(select(EntityRow).where(col.ilike(key)))
        if e is not None:
            return e
    rows = s.execute(select(EntityRow.id, EntityRow.name)).all()
    ids = match_entities(key, [(r.id, r.name) for r in rows])
    return s.get(EntityRow, ids[0]) if len(ids) == 1 else None


def get_fact(
    s: Session,
    entity: str,
    concept: str,
    period: str,
    *,
    span: str | None = None,
    policy: Literal["original", "latest"] = "original",
    as_reported_in: str | None = None,
) -> FactResult:
    ent = resolve_entity(s, entity)
    if ent is None:
        return FactResult("not_found", reason=f"unknown entity: {entity}")
    c = canonical(concept)
    if c is None:
        return FactResult("not_found", entity=ent.name, reason=f"unknown concept: {concept}")
    try:
        spec = parse_period(period, span)
    except ValueError as e:
        return FactResult("not_found", entity=ent.name, concept=c.name, reason=str(e))
    spec = _for_kind(spec, c)
    resolved_end = None
    if spec.fiscal is not None:
        resolved_end = fiscal_period_end(s, ent.id, spec.fiscal)
        if resolved_end is None:
            return FactResult(
                "not_found",
                entity=ent.name,
                concept=c.name,
                reason=f"no filing found for {spec.fiscal.label}",
            )
    searched = []
    tags, unit = c.for_entity(ent.entity_type)
    if not tags:
        return FactResult(
            "not_found",
            entity=ent.name,
            concept=c.name,
            reason=f"concept not reported by a {ent.entity_type}",
        )
    for tag in tags:
        searched.append(tag)
        rows = _candidates(s, ent.id, tag, unit, spec, resolved_end)
        if as_reported_in:
            rows = [r for r in rows if r.accession_no == as_reported_in]
        if not rows:
            continue
        rows.sort(key=lambda r: (r.filed_date or date.min, r.accession_no))
        pick = rows[0] if policy == "original" else rows[-1]
        return FactResult(
            "found",
            entity=ent.name,
            concept=c.name,
            tag=tag,
            period=pick.period,
            period_start=pick.period_start,
            period_end=pick.period_end,
            unit=pick.unit,
            value=Decimal(pick.value) * Decimal(pick.scale),
            provenance=Provenance(
                pick.source,
                pick.accession_no,
                pick.form,
                pick.filed_date,
                pick.source_ref,
                pick.document_id,
            ),
            other_values=len({r.value for r in rows}) - 1,
            searched=searched,
        )
    return FactResult(
        "not_found",
        entity=ent.name,
        concept=c.name,
        reason="no fact for this period under any alias",
        searched=searched,
    )


def _for_kind(spec: PeriodSpec, c: Concept) -> PeriodSpec:
    """Balance-sheet concepts are instants at the period end, whatever span was asked."""
    if c.kind == "instant":
        return PeriodSpec(fiscal=spec.fiscal, end=spec.end, span="instant")
    if spec.span == "instant":
        return PeriodSpec(fiscal=spec.fiscal, start=spec.start, end=spec.end, span=None)
    return spec


def _candidates(
    s: Session, entity_id: int, tag: str, unit: str, spec: PeriodSpec, resolved_end: date | None
) -> list[FactRow]:
    want_end = spec.end or resolved_end
    rows = s.scalars(
        select(FactRow).where(
            FactRow.entity_id == entity_id,
            FactRow.concept == tag,
            FactRow.unit == unit,
            FactRow.period_end == want_end,
        )
    ).all()
    return [r for r in rows if matches(spec, r.period_start, r.period_end, resolved_end)]


# --- calculator ---------------------------------------------------------------


class CalcError(ValueError):
    pass


@dataclass(frozen=True)
class CalcResult:
    result: Decimal
    formula: str  # expression with inputs substituted
    expression: str

    def as_dict(self) -> dict[str, str]:
        return {"result": str(self.result), "formula": self.formula, "expression": self.expression}


_BIN: dict[type[ast.operator], Callable[[Decimal, Decimal], Decimal]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def _avg(*xs: Decimal) -> Decimal:
    return sum(xs, Decimal(0)) / Decimal(len(xs))


def _round(x: Decimal, n: Decimal = Decimal(0)) -> Decimal:
    return round(x, int(n))


_FUNCS: dict[str, Callable[..., Decimal]] = {
    "abs": abs,
    "min": min,
    "max": max,
    "avg": _avg,
    "round": _round,
}
MAX_EXPR = 500


def calculator(expression: str, inputs: Mapping[str, Any] | None = None) -> CalcResult:
    """Evaluate +, -, *, /, unary -, parentheses, abs/min/max/avg/round over named inputs."""
    inputs = dict(inputs or {})
    if len(expression) > MAX_EXPR:
        raise CalcError("expression too long")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as e:
        raise CalcError(f"bad expression: {e.msg}") from None
    vals: dict[str, Decimal] = {}
    for k, v in inputs.items():
        try:
            vals[k] = Decimal(str(v))
        except InvalidOperation:
            raise CalcError(f"input {k} is not a number: {v!r}") from None

    def ev(n: ast.AST) -> Decimal:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if (
            isinstance(n, ast.Constant)
            and isinstance(n.value, (int, float))
            and not isinstance(n.value, bool)
        ):
            return Decimal(str(n.value))
        if isinstance(n, ast.Name):
            if n.id not in vals:
                raise CalcError(f"unknown input: {n.id}")
            return vals[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            x = ev(n.operand)
            return -x if isinstance(n.op, ast.USub) else x
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            try:
                return _BIN[type(n.op)](ev(n.left), ev(n.right))
            except (DivisionByZero, InvalidOperation):
                raise CalcError("division by zero") from None
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id in _FUNCS
            and not n.keywords
            and n.args
        ):
            return _FUNCS[n.func.id](*(ev(a) for a in n.args))
        raise CalcError(f"not allowed: {ast.dump(n)[:60]}")

    result = ev(tree)

    formula = expression
    for k in sorted(vals, key=len, reverse=True):
        formula = _replace_name(formula, k, _fmt(vals[k]))
    return CalcResult(result=result, formula=f"{formula} = {_fmt(result)}", expression=expression)


def _replace_name(expr: str, name: str, value: str) -> str:
    return re.sub(rf"\b{re.escape(name)}\b", value, expr)


def _fmt(x: Decimal) -> str:
    """Display form for the formula: integers as-is, otherwise up to 6 decimals."""
    if x == x.to_integral_value():
        return format(x.quantize(Decimal(1)), "f")
    s = format(round(x, 6), "f")
    return s.rstrip("0").rstrip(".")
