"""Read-only filing tools with validated arguments (BRIEF.md › Agents; API and MCP surface).

`FilingTools` is used by the chat agent (agents/chat.py) and the MCP server
(mcp/server.py). Callers are models, so every argument is checked here by code:

- entity: must be on the watchlist, i.e. have an active filing the role may read;
- period: must parse, and a filing for it must exist for that entity;
- concept: must be one of the canonical concepts;
- ACL: the scopes come from the pipeline, which the server built from the session role
  or API key (ADR 0003/0044). No tool has a scope argument.

A bad argument raises `ToolArgError`, whose message tells the model what is valid.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.db import DocumentRow, EntityRow
from tieout.facts.aliases import CONCEPTS, all_concepts
from tieout.facts.periods import parse_period
from tieout.facts.tools import CalcError, FactResult, calculator, get_fact, resolve_entity
from tieout.index.versions import REDTEAM_DOC_TYPE
from tieout.llm.base import CostMeter
from tieout.pipelines.rag import RagPipeline
from tieout.retrieval.dense import Filters, Retrieved
from tieout.retrieval.transforms import Transformed, transform
from tieout.verify.contract import CalcRef, Citation, FactRef
from tieout.verify.numeric import parse_numbers
from tieout.verify.verifier import Evidence

MAX_QUERY_CHARS = 500
# Numbers a formula may contain itself. Anything else has to come from a source.
ALLOWED_CONSTANTS = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 52, 100, 360, 365, 366, 1000, 1000000}
UNITS = {
    "ones": Decimal(1),
    "thousands": Decimal(10) ** 3,
    "millions": Decimal(10) ** 6,
    "billions": Decimal(10) ** 9,
}


class ToolArgError(ValueError):
    """An argument the tool refuses; the message is shown to the calling model."""


@dataclass(frozen=True)
class WatchDoc:
    id: int
    entity_id: int
    period: str | None  # e.g. "FY2022", "FY2023 Q2"


class FilingTools:
    def __init__(self, pipe: RagPipeline, policy: str = "original") -> None:
        self.pipe = pipe
        self.policy = policy
        with pipe.session() as s:
            self._load(s)

    def _load(self, s: Session) -> None:
        rows = s.execute(
            select(DocumentRow.id, DocumentRow.entity_id, DocumentRow.fiscal_period).where(
                DocumentRow.acl_scope.in_(self.pipe.acl_scopes),
                DocumentRow.status == "active",
                DocumentRow.doc_type != REDTEAM_DOC_TYPE,
            )
        ).all()
        self.docs = [WatchDoc(r[0], r[1], r[2]) for r in rows]
        ids = {d.entity_id for d in self.docs}
        self.entities: dict[int, str] = {
            r[0]: r[1]
            for r in s.execute(
                select(EntityRow.id, EntityRow.name)
                .where(EntityRow.id.in_(ids))
                .order_by(EntityRow.name)
            )
        }

    # ------------------------------------------------------------ validation

    def entity(self, s: Session, name: str) -> tuple[int, str]:
        row = resolve_entity(s, name) if name.strip() else None
        if row is None or row.id not in self.entities:
            raise ToolArgError(
                f"{name!r} is not on the watchlist. Companies: {', '.join(self.entities.values())}."
            )
        return row.id, row.name

    def periods(self, entity_id: int | None) -> list[str]:
        return sorted(
            {d.period for d in self.docs if d.period and entity_id in (None, d.entity_id)}
        )

    def period_filter(self, entity_id: int | None, period: str) -> Filters:
        """SQL filters for the filings of a period; refuses a period with no filing."""
        try:
            spec = parse_period(period)
        except ValueError as e:
            raise ToolArgError(f'{e}. Use "FY2022" or "Q2 FY2023".') from None
        fp = spec.fiscal
        if fp is None:
            raise ToolArgError('Use a fiscal period such as "FY2022" or "Q2 FY2023", not a date.')
        docs = [d for d in self.docs if entity_id in (None, d.entity_id) and d.period is not None]
        ents = (entity_id,) if entity_id is not None else ()
        if fp.fp == "FY":
            if any(d.period and d.period.startswith(f"FY{fp.fy}") for d in docs):
                return Filters(entity_ids=ents, years=(fp.fy,))
        else:
            hit = tuple(d.id for d in docs if d.period == f"FY{fp.fy} {fp.fp}")
            if hit:
                return Filters(entity_ids=ents, document_ids=hit)
        raise ToolArgError(
            f"No filing for {fp.label}. Available periods: {', '.join(self.periods(entity_id))}. "
            "A filing also reports the prior year or two for comparison."
        )

    # ------------------------------------------------------------ tools

    def search(
        self,
        query: str,
        entity: str | None,
        period: str | None,
        meter: CostMeter,
        *,
        use_transform: bool = True,
    ) -> tuple[list[Retrieved], dict[str, Any]]:
        q = query.strip()
        if not q:
            raise ToolArgError("query is empty")
        if len(q) > MAX_QUERY_CHARS:
            raise ToolArgError(f"query is longer than {MAX_QUERY_CHARS} characters")
        eid, name = None, None
        if entity:
            with self.pipe.session() as s:
                eid, name = self.entity(s, entity)
        flt: Filters | None = None
        if period:
            flt = self.period_filter(eid, period)
        elif eid is not None:
            flt = Filters(entity_ids=(eid,))
        if name and name.lower() not in q.lower():
            q = f"{name} {q}"  # chunks are embedded with the company in their header
        kind = self.pipe.rc.get("query_transform", "none") if use_transform else "none"
        variants = getattr(self.pipe, "department_variants", None)  # ADR 0069
        dept = variants(q) if variants else []  # [] unless the toggle is on
        if kind == "none":
            tr = Transformed([q, *dept], [q, *dept])
        else:
            model = self.pipe.rc.get("transform_model", self.pipe.cfg["generation"]["model"])
            tr = transform(q, kind, self.pipe.llm, model, meter)
            extra = [d for d in dept if d not in tr.dense_texts]
            tr = Transformed(tr.dense_texts + extra, tr.lexical_texts + extra, tr.table_search)
        vecs, usage = self.pipe.embedder.embed(tr.dense_texts)
        meter.add("embed_query", usage)
        return self.pipe.retrieve(q, tr, vecs, filters=flt)

    def fact(self, entity: str, concept: str, period: str, span: str | None = None) -> FactResult:
        if concept not in all_concepts():  # a company asked a FIR concept gets not_found
            raise ToolArgError(f"unknown concept {concept!r}. Concepts: {', '.join(CONCEPTS)}.")
        try:
            parse_period(period, span)
        except ValueError as e:
            raise ToolArgError(f'{e}. Use "FY2022" or "Q2 FY2023".') from None
        policy: Any = self.policy
        with self.pipe.session() as s:
            _, name = self.entity(s, entity)
            return get_fact(s, name, concept, period, span=span, policy=policy)


# --- evidence ledger ---------------------------------------------------------------------


@dataclass
class Ledger:
    """What the tools returned in one conversation, with ids stable across calls: excerpts
    [C#], facts [F#], calculations [K#]. The verifier checks the answer against exactly this."""

    evidence: Evidence = field(default_factory=Evidence)
    chunk_ids: dict[int, str] = field(default_factory=dict)  # chunk_id → C id
    ranked: list[list[Retrieved]] = field(default_factory=list)  # one list per search
    searched: list[str] = field(default_factory=list)

    def add_chunk(self, r: Retrieved) -> tuple[str, bool]:
        """(id, new): an excerpt seen before keeps its id."""
        if r.chunk_id in self.chunk_ids:
            return self.chunk_ids[r.chunk_id], False
        cid = f"C{len(self.evidence.citations) + 1}"
        self.chunk_ids[r.chunk_id] = cid
        self.evidence.citations[cid] = Citation(
            id=cid, document=r.doc_name, page=r.page_no, chunk_id=r.chunk_id
        )
        self.evidence.texts[cid] = r.content
        return cid, True

    def add_fact(self, f: FactResult) -> FactRef:
        assert f.value is not None and f.provenance is not None
        for old in self.evidence.facts.values():
            if (old.entity, old.concept, old.period, old.accession_no) == (
                f.entity,
                f.concept,
                f.period,
                f.provenance.accession_no,
            ):
                return old
        ref = FactRef(
            id=f"F{len(self.evidence.facts) + 1}",
            entity=f.entity or "",
            concept=f.concept or "",
            period=f.period or "",
            value=f.value,
            unit=f.unit or "",
            tag=f.tag or "",
            accession_no=f.provenance.accession_no,
            form=f.provenance.form,
            filed_date=str(f.provenance.filed_date) if f.provenance.filed_date else None,
        )
        self.evidence.facts[ref.id] = ref
        return ref

    def add_calc(self, expression: str, inputs: dict[str, Decimal]) -> CalcRef:
        c = calculator(expression, inputs)
        ref = CalcRef(
            id=f"K{len(self.evidence.calcs) + 1}",
            expression=c.expression,
            formula=c.formula,
            result=c.result,
        )
        self.evidence.calcs[ref.id] = ref
        return ref

    def source_value(self, source: str, value: str | None, unit: str | None) -> Decimal:
        """The number behind a calculator input. F#/K# values come from the ledger; a value
        read from an excerpt must really be printed in that excerpt (ADR 0004)."""
        ev = self.evidence
        if source in ev.facts:
            return ev.facts[source].value
        if source in ev.calcs:
            return ev.calcs[source].result
        if source not in ev.texts:
            raise ToolArgError(f"unknown source {source!r}: use an F#, K# or C# id you were given")
        nums = parse_numbers(value or "", skip_years=False)
        if len(nums) != 1:
            raise ToolArgError(f"give the one number as printed in {source}, e.g. '1,234.5'")
        w = nums[0]
        printed = {
            (abs(x.shown), x.percent) for x in parse_numbers(ev.texts[source], skip_years=False)
        }
        if (abs(w.shown), w.percent) not in printed and (abs(w.shown), False) not in printed:
            raise ToolArgError(f"{value!r} is not printed in {source}; copy the number exactly")
        if unit is not None and unit not in UNITS:
            raise ToolArgError(f"unknown unit {unit!r}: one of {', '.join(UNITS)}")
        return w.value if w.scale != 1 else w.value * UNITS[unit or "ones"]

    def calculate(self, expression: str, inputs: list[dict[str, Any]]) -> CalcRef:
        check_constants(expression)
        vals: dict[str, Decimal] = {}
        for i in inputs:
            name = str(i.get("name", ""))
            if not name.isidentifier() or name in vals:
                raise ToolArgError(f"bad or repeated input name {name!r}")
            vals[name] = self.source_value(str(i.get("source", "")), i.get("value"), i.get("unit"))
        try:
            return self.add_calc(expression, vals)
        except CalcError as e:
            raise ToolArgError(str(e)) from None


def check_constants(expression: str) -> None:
    """Numbers typed into a formula would skip the source check, so only units, counts and
    day/month constants are allowed."""
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise ToolArgError("the expression does not parse") from None
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and n.value not in ALLOWED_CONSTANTS:
            raise ToolArgError(
                f"{n.value!r} is typed into the expression: pass it as a named input with a source"
            )
