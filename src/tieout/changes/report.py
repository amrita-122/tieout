"""Change report builder (BRIEF.md › Change detection engine; TASKS.md stage 4).

For each (new, old) comparable pair: numeric YoY moves that pass the materiality rule,
restatements, and (10-K → 10-K only, ADR 0032) risk factors added / removed /
materially changed. Each line gets evidence (page id, page number and highlight boxes
on both sides) and goes to `changes` with status `pending`; explanations are added by
the investigator (agents/investigator.py).

Idempotent: a filing's rows are replaced in one transaction.

    uv run python -m tieout.changes.report --all [--no-risk]
    uv run python -m tieout.changes.report --doc 39
    uv run python -m tieout.changes.report --all --explain agent [--split dev]

`--explain plain|agent` runs the investigator (agents/investigator.py) on every line
of the rebuilt reports (paid: Haiku plan/draft/verify calls + query embeddings).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from tieout.changes.comparable import Filing, load_filings, pairs
from tieout.changes.locate import Located, locate
from tieout.changes.numeric import DEFAULT_MATERIALITY, NumericChange, concept_values, diff
from tieout.changes.risk import RiskItem, RiskMatch
from tieout.db import ChangeRow, DocumentRow, EntityRow, FactRow, PageRow
from tieout.facts.aliases import CONCEPTS, concepts_for
from tieout.ingest.pipeline import load_units


@dataclass
class ReportConfig:
    materiality: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_MATERIALITY))
    concepts: tuple[str, ...] = tuple(CONCEPTS)
    municipal_concepts: tuple[str, ...] = field(
        default_factory=lambda: concepts_for("municipality")
    )
    risk: bool = True
    risk_match: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> ReportConfig:
        d = d or {}
        c = cls()
        if "materiality" in d:
            c.materiality = DEFAULT_MATERIALITY | d["materiality"]
        if "concepts" in d:
            c.concepts = tuple(d["concepts"])
        c.risk = bool(d.get("risk", True))
        c.risk_match = dict(d.get("risk_match") or {})
        return c


def _page_ids(s: Session, doc_id: int) -> dict[int, int]:
    rows = s.execute(select(PageRow.page_no, PageRow.id).where(PageRow.document_id == doc_id))
    return {r.page_no: r.id for r in rows}


def _side(loc: Located | None, pages: dict[int, int]) -> dict[str, Any] | None:
    if loc is None:
        return None
    return {
        "page_id": pages.get(loc.page_no),
        "page_no": loc.page_no,
        "boxes": loc.boxes,
        "row_label": loc.row_label,
        "cell": loc.cell,
        **({"approx": True} if loc.approx else {}),
    }


def _risk_side(it: RiskItem | None, pages: dict[int, int]) -> dict[str, Any] | None:
    if it is None:
        return None
    return {
        "page_id": pages.get(it.page_no),
        "page_no": it.page_no,
        "boxes": [b for b in it.boxes if b.get("page_no") == it.page_no],
    }


@dataclass
class PairContext:
    new: Filing
    old: Filing
    new_doc: DocumentRow
    old_doc: DocumentRow
    new_units: list[dict[str, Any]]
    old_units: list[dict[str, Any]]
    new_pages: dict[int, int]
    old_pages: dict[int, int]


def pair_context(s: Session, new: Filing, old: Filing) -> PairContext:
    nd, od = s.get(DocumentRow, new.id), s.get(DocumentRow, old.id)
    assert nd is not None and od is not None
    return PairContext(
        new,
        old,
        nd,
        od,
        load_units(nd.raw_hash),
        load_units(od.raw_hash),
        _page_ids(s, nd.id),
        _page_ids(s, od.id),
    )


def facts_accession(s: Session, doc: DocumentRow) -> str | None:
    """The accession whose facts belong to this document: an SEC filing's own; for a
    municipal FS, the FIR return linked to it (FIR{year}-{MUNID}, ADR 0065)."""
    if doc.accession_no:
        return doc.accession_no
    accns = s.scalars(
        select(FactRow.accession_no).where(FactRow.document_id == doc.id).distinct()
    ).all()
    return accns[0] if len(accns) == 1 else None


def numeric_changes(s: Session, ctx: PairContext, cfg: ReportConfig) -> list[NumericChange]:
    """Every YoY diff and restatement for the configured concepts (material or not)."""
    ent = s.get(EntityRow, ctx.new.entity_id)
    municipal = ent is not None and ent.entity_type == "municipality"
    accn_new, accn_old = facts_accession(s, ctx.new_doc), facts_accession(s, ctx.old_doc)
    out: list[NumericChange] = []
    for c in cfg.municipal_concepts if municipal else cfg.concepts:
        out += diff(concept_values(s, ctx.new, ctx.old, c, accn_new, accn_old), cfg.materiality)
    return out


def numeric_rows(ctx: PairContext, changes: list[NumericChange]) -> list[ChangeRow]:
    rows = []
    for ch in changes:
        if not ch.material:
            continue
        if ch.change_type == "numeric":
            new_loc = locate(ctx.new_units, ch.new_value, ch.concept, ch.unit)
            old_loc = locate(ctx.old_units, ch.old_value, ch.concept, ch.unit)
            old_side = _side(old_loc, ctx.old_pages)
            if old_side is None:  # prior value as the new filing shows it
                old_side = _side(
                    locate(ctx.new_units, ch.old_value, ch.concept, ch.unit), ctx.new_pages
                )
                if old_side is not None:
                    old_side["in_new_doc"] = True
        else:  # restatement: old filing's figure vs the new filing's comparative
            new_loc = locate(ctx.new_units, ch.new_value, ch.concept, ch.unit)
            old_side = _side(
                locate(ctx.old_units, ch.old_value, ch.concept, ch.unit), ctx.old_pages
            )
        rows.append(
            ChangeRow(
                entity_id=ctx.new.entity_id,
                new_doc_id=ctx.new.id,
                old_doc_id=ctx.old.id,
                change_type=ch.change_type,
                concept_or_item=ch.concept,
                old_value=ch.old_value,
                new_value=ch.new_value,
                pct_change=ch.pct_change,
                status="pending",
                evidence={"old": old_side, "new": _side(new_loc, ctx.new_pages)},
                meta=ch.meta,
            )
        )
    return rows


def risk_rows(ctx: PairContext, matches: list[RiskMatch]) -> list[ChangeRow]:
    rows = []
    for m in matches:
        ct = m.change_type
        if ct is None:
            continue
        it = m.new or m.old
        assert it is not None
        rows.append(
            ChangeRow(
                entity_id=ctx.new.entity_id,
                new_doc_id=ctx.new.id,
                old_doc_id=ctx.old.id,
                change_type=ct,
                concept_or_item=it.title,
                status="pending",
                evidence={
                    "old": _risk_side(m.old, ctx.old_pages),
                    "new": _risk_side(m.new, ctx.new_pages),
                },
                meta={
                    "category": it.category,
                    "score": m.score,
                    "cosine": m.cosine,
                    "title_sim": m.title_sim,
                    "text_sim": m.text_sim,
                    "label": m.label,
                    "reason": m.reason,
                    "labelled_by": m.labelled_by,
                    "old_title": m.old.title if m.old else None,
                    "new_title": m.new.title if m.new else None,
                },
            )
        )
    return rows


@dataclass
class RiskDeps:
    embedder: Any
    llm: Any
    meter: Any
    model: str


def risk_matches(ctx: PairContext, cfg: ReportConfig, deps: RiskDeps) -> list[RiskMatch]:
    from tieout.changes.risk import (
        classify_matches,
        embed_items,
        load_label_cache,
        match_items,
        save_label_cache,
        split_items,
    )

    old, new = split_items(ctx.old_units), split_items(ctx.new_units)
    vectors = embed_items(old + new, deps.embedder, deps.meter)
    ms = match_items(old, new, vectors, cfg.risk_match)
    cache = load_label_cache()
    classify_matches(ms, deps.llm, deps.meter, deps.model, cfg.risk_match, cache)
    save_label_cache(cache)
    return ms


def build_pair(
    s: Session, new: Filing, old: Filing, cfg: ReportConfig, deps: RiskDeps | None
) -> list[ChangeRow]:
    ctx = pair_context(s, new, old)
    rows = numeric_rows(ctx, numeric_changes(s, ctx, cfg))
    if cfg.risk and deps is not None and new.base_form == "10-K":  # ADR 0032
        rows += risk_rows(ctx, risk_matches(ctx, cfg, deps))
    return rows


def write_rows(s: Session, new_doc_id: int, rows: list[ChangeRow]) -> int:
    """Replace a filing's change rows (caller commits: one transaction per filing)."""
    s.execute(delete(ChangeRow).where(ChangeRow.new_doc_id == new_doc_id))
    s.add_all(rows)
    s.flush()
    return len(rows)


def report_for_doc(
    s: Session, doc_id: int, cfg: ReportConfig, deps: RiskDeps | None
) -> list[ChangeRow] | None:
    """Build and store the change report of one filing (the `build_report` job).
    None when it has no consecutive comparable filing (ADR 0035); the caller commits."""
    from tieout.changes.comparable import is_consecutive, previous_comparable

    doc = s.get(DocumentRow, doc_id)
    if doc is None or doc.status != "active":
        return None
    filings = load_filings(s, doc.entity_id)
    new = next(f for f in filings if f.id == doc_id)
    old = previous_comparable(new, filings)
    if old is None or not is_consecutive(new, old):
        return None
    rows = build_pair(s, new, old, cfg, deps)
    write_rows(s, doc_id, rows)
    return rows


def explain_rows(
    rows: list[ChangeRow], cfg_path: str, mode: str, meter: Any, workers: int = 6
) -> dict[str, int]:
    """Run the investigator on stored rows (needs ids) and save outcomes. Returns counts."""
    from concurrent.futures import ThreadPoolExecutor

    import yaml

    from tieout.agents.investigator import apply_result, case_from_row, investigate
    from tieout.db import session_factory
    from tieout.index.embeddings import Embedder
    from tieout.llm.anthropic_provider import AnthropicProvider
    from tieout.pipelines.rag import RagPipeline

    with open(cfg_path) as fh:
        acfg = yaml.safe_load(fh)
    pipe = RagPipeline(acfg, AnthropicProvider(), Embedder(), meter)
    sf = session_factory()
    ids = [r.id for r in rows]

    def one(cid: int) -> str:
        with sf() as s:
            row = s.get(ChangeRow, cid)
            assert row is not None
            case = case_from_row(s, row)
            res = investigate(case, pipe, acfg, mode, meter)
            apply_result(row, case, res, mode)
            s.commit()
            return res.outcome

    counts: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for outcome in pool.map(one, ids):
            counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def _title(s: Session, doc_id: int) -> str:
    d = s.get(DocumentRow, doc_id)
    return d.title if d else str(doc_id)


def main() -> None:
    ap = argparse.ArgumentParser(description="build change reports (stage 4)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--all", action="store_true")
    g.add_argument("--doc", type=int)
    ap.add_argument("--no-risk", action="store_true", help="skip risk factors (no API calls)")
    ap.add_argument("--explain", choices=["none", "plain", "agent"], default="none")
    ap.add_argument("--config", default="configs/agent_investigator.yaml")
    ap.add_argument("--split", choices=["dev", "test"], help="only this change-set split")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()

    from tieout.config import get_settings
    from tieout.db import session_factory
    from tieout.llm.base import CostMeter

    cfg = ReportConfig(risk=not a.no_risk)
    meter = CostMeter()
    deps = None
    if cfg.risk:
        from tieout.index.embeddings import Embedder
        from tieout.llm.anthropic_provider import AnthropicProvider

        deps = RiskDeps(Embedder(), AnthropicProvider(), meter, get_settings().generation_model)
    with session_factory()() as s:
        todo = pairs(load_filings(s))
        if a.doc is not None:
            todo = [p for p in todo if p[0].id == a.doc]
            if not todo:
                raise SystemExit(f"doc {a.doc} has no consecutive comparable filing (ADR 0035)")
        if a.split:
            from tieout.evals.changes import load_split, pair_id

            keep = set(load_split()[a.split]["pairs"])
            todo = [(n, o) for n, o in todo if pair_id(_title(s, n.id), _title(s, o.id)) in keep]
        for new, old in todo:
            rows = build_pair(s, new, old, cfg, deps)
            n = write_rows(s, new.id, rows)
            s.commit()
            by: dict[str, int] = {}
            for r in rows:
                by[r.change_type] = by.get(r.change_type, 0) + 1
            title = s.get(DocumentRow, new.id)
            print(f"{title.title if title else new.id}: {n} changes {by}")
            if a.explain != "none" and rows:
                counts = explain_rows(rows, a.config, a.explain, meter, a.workers)
                print(f"  explained ({a.explain}): {counts}")
    print(f"cost ${meter.total_usd():.4f}", meter.summary())


if __name__ == "__main__":
    main()
