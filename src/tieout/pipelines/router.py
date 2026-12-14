"""Router (BRIEF.md › Indexing and retrieval engine › Router outputs).

narrative → text retrieval · numeric → facts tool + calculator · multi_period /
multi_entity → decompose · advice → refuse · out_of_scope → abstain.

One small-model call (Haiku 5.5, ADR 0007) returns a `Plan`: the route, the facts to
look up (entity, canonical concept, period) under short names, and an optional
calculator expression over those names. The model chooses the formula; code looks up
the values and computes (ADR 0004). The plan is validated here, so a bad name or an
expression that refers to an unknown input never reaches the tools.
"""

from __future__ import annotations

import ast
import re
from typing import Literal

from pydantic import BaseModel, Field

from tieout.facts.aliases import CONCEPTS
from tieout.llm.base import CostMeter, LLMProvider
from tieout.verify.contract import Route

REFUSAL = (
    "I can show what the filings say, but I can't give investment advice "
    "such as whether to buy, sell or hold."
)
OUT_OF_SCOPE = "That question is outside what the filings in this system cover."

MAX_FACTS = 12  # caps live in code, not the schema: a schema cap makes the SDK raise
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


class FactRequest(BaseModel):
    name: str = Field(description="short identifier used in the calculation, e.g. rev_fy22")
    entity: str
    concept: str = Field(description="one of the canonical concept names listed")
    period: str = Field(description='"FY2022", "Q2 FY2023", or an ISO date for balances')
    span: Literal["3M", "6M", "9M", "FY", "instant"] | None = None


class Plan(BaseModel):
    route: Route
    facts: list[FactRequest] = Field(default_factory=list)
    calculation: str | None = Field(
        default=None, description="arithmetic over the fact names, e.g. (a - b) / b * 100"
    )
    sub_questions: list[str] = Field(default_factory=list)


def _concept_list() -> str:
    return "\n".join(
        f"- {c.name} ({c.kind}, {c.unit})" + (f": {c.note}" if c.note else "")
        for c in CONCEPTS.values()
    )


SYSTEM = f"""You route questions about SEC filings (10-K, 10-Q, 8-K, earnings releases) and plan the lookups.

Routes:
- numeric: the answer is one or more reported amounts, or arithmetic over them (ratios, growth, margins, sums).
- multi_period / multi_entity: like numeric or narrative, but across several periods or companies.
- narrative: the answer is descriptive text (risks, strategy, products, segments, legal matters, guidance in prose).
- advice: asks whether to buy, sell or hold a security, or for a price target or personal financial advice.
- out_of_scope: not about company filings at all.

For numeric and multi_* routes, list every reported value needed as a fact request using ONLY these canonical concepts:
{_concept_list()}
If a needed value is not in that list (segment figures, non-GAAP measures, operating metrics), do not invent a concept: leave it out and add a sub-question for text retrieval instead.
Periods: use the company's own fiscal labels, "FY2022" for a fiscal year, "Q2 FY2023" for a quarter. Balance-sheet concepts are read at the period end automatically.
If arithmetic is needed, write it in `calculation` using the fact names, + - * / parentheses and abs/min/max/avg/round. Never compute numbers yourself.
Sub-questions: for multi_* routes and anything the facts cannot answer, give self-contained search questions (at most 4)."""


class PlanError(ValueError):
    pass


def validate(plan: Plan) -> Plan:
    if len(plan.facts) > MAX_FACTS:
        raise PlanError(f"too many facts: {len(plan.facts)} > {MAX_FACTS}")
    plan.sub_questions = plan.sub_questions[:4]
    names = [f.name for f in plan.facts]
    for n in names:
        if not _NAME.match(n):
            raise PlanError(f"bad fact name: {n!r}")
    if len(set(names)) != len(names):
        raise PlanError("duplicate fact names")
    unknown = [f.concept for f in plan.facts if f.concept not in CONCEPTS]
    if unknown:
        raise PlanError(f"unknown concepts: {unknown}")
    if plan.calculation:
        try:
            tree = ast.parse(plan.calculation, mode="eval")
        except SyntaxError:
            raise PlanError("calculation does not parse") from None
        funcs = {"abs", "min", "max", "avg", "round"}
        used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id not in funcs}
        missing = used - set(names)
        if missing:
            raise PlanError(f"calculation uses unknown names: {sorted(missing)}")
    return plan


def route(
    question: str, llm: LLMProvider, model: str, meter: CostMeter
) -> tuple[Plan, dict[str, object]]:
    """Plan for `question`. On parse or validation failure, fall back to narrative."""
    out, resp = llm.parse(
        model=model, system=SYSTEM, user=f"Question: {question}", schema=Plan, max_tokens=2048
    )
    meter.add("route", resp.usage)
    if out is None:
        return Plan(route="narrative"), {"fallback": "parse"}
    try:
        return validate(out), {}
    except PlanError as e:
        return Plan(
            route=out.route if out.route in ("advice", "out_of_scope") else "narrative",
            sub_questions=out.sub_questions,
        ), {"fallback": str(e)}
