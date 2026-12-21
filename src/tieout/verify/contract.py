"""Structured output contract (BRIEF.md › Claim verifier › Output contract).

Every answer leaves the system as a validated `Answer`. The API's POST /ask returns
it as {answer, claims[], citations[], abstained} (BRIEF.md › API and MCP surface).

Invariant (ADR 0004): no number reaches the user unverified without a ⚠. The
`Answer` validator enforces it: a numeric/comparative claim that is not verified or
corrected must carry `warning=True`, and `render` puts ⚠ next to its text.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ClaimKind = Literal["numeric", "comparative", "narrative"]
ClaimStatus = Literal[
    "verified",  # numeric: matches a fact/calculation within tolerance; narrative: entailed
    "corrected",  # numeric: mismatched, replaced by the fact value
    "unverified",  # numeric: no fact or evidence to check against (shown with ⚠)
    "unsupported",  # narrative: the cited text does not support it (shown with ⚠ or removed)
    "reasoning",  # narrative, cites nothing, no numbers: the model's own reasoning (ADR 0027);
    # no ⚠, shown as "reasoning, not from the filings"
    "removed",  # dropped from the final answer
]
Route = Literal["narrative", "numeric", "multi_period", "multi_entity", "advice", "out_of_scope"]


class Citation(BaseModel):
    id: str = Field(pattern=r"^C\d+$")
    document: str
    page: int  # 0-based
    chunk_id: int | None = None


class FactRef(BaseModel):
    id: str = Field(pattern=r"^F\d+$")
    entity: str
    concept: str
    period: str
    value: Decimal
    unit: str
    tag: str
    accession_no: str
    form: str | None = None
    filed_date: str | None = None

    @property
    def source(self) -> str:
        """The fact's official source: "FIR" (Ontario Financial Information Return,
        ADR 0065) or "XBRL" (SEC filings). Shown to the model next to the tag."""
        return "FIR" if self.form == "FIR" else "XBRL"


class CalcRef(BaseModel):
    id: str = Field(pattern=r"^K\d+$")
    expression: str
    formula: str
    result: Decimal


class Claim(BaseModel):
    text: str
    kind: ClaimKind
    status: ClaimStatus
    warning: bool = False
    value: str | None = None  # the number as written in the claim
    checked_against: list[str] = Field(default_factory=list)  # F/K/C ids
    corrected_text: str | None = None
    note: str | None = None


class Answer(BaseModel):
    answer: str
    route: Route
    claims: list[Claim] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    facts: list[FactRef] = Field(default_factory=list)
    calculations: list[CalcRef] = Field(default_factory=list)
    abstained: bool = False
    searched: list[str] = Field(default_factory=list)  # what was searched, for abstentions

    @model_validator(mode="after")
    def _numbers_carry_warnings(self) -> Answer:
        for c in self.claims:
            if c.status == "reasoning" and (c.kind != "narrative" or c.checked_against):
                raise ValueError(f"only uncited narrative claims can be reasoning: {c.text!r}")
            if c.kind != "narrative" and c.status in ("unverified",) and not c.warning:
                raise ValueError(f"unverified number without ⚠: {c.text!r}")
            if c.status == "unsupported" and not c.warning:
                raise ValueError(f"unsupported claim without ⚠: {c.text!r}")
        ids = {c.id for c in self.citations} | {f.id for f in self.facts}
        ids |= {k.id for k in self.calculations}
        for c in self.claims:
            missing = [i for i in c.checked_against if i not in ids]
            if missing:
                raise ValueError(f"claim checked against unknown ids {missing}")
        return self
