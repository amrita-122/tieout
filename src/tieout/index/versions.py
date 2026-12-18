"""Index versions (BRIEF › Freshness): blue-green builds with an eval gate and an atomic
switch of the active-version pointer.

- `build(version, cfg)` indexes every live document into a new version next to the
  active one. Embeddings are reused by content hash (step 6), so a version that only
  changes chunking re-embeds only the chunks whose text changed.
- `gate(candidate)` runs the dev retrieval eval (ADR 0030: retrieval-only, no judge)
  for the candidate and the active version and refuses the switch if page R@5 drops by
  more than `margin`. Dev only: the test split is never used for this.
- `activate(version)` flips the pointer in one UPDATE, so readers always see exactly
  one active version; rollback is `activate(<previous>)`.
Eval configs pin their own versions; the API and the worker use the active one.

    uv run python -m tieout.index.versions build NEW --size 384 [--table-tokens 400]
    uv run python -m tieout.index.versions gate NEW [--margin 0.02]     # small paid run
    uv run python -m tieout.index.versions activate NEW | rollback --to OLD | show
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tieout.config import get_settings
from tieout.db import ChunkRow, DocumentRow, IndexVersionRow
from tieout.index.embeddings import EmbedderLike
from tieout.index.structured import ChunkingConfig
from tieout.llm.base import CostMeter

REDTEAM_DOC_TYPE = "redteam"


def active_version(s: Session) -> str:
    v = s.scalar(select(IndexVersionRow.id).where(IndexVersionRow.active.is_(True)))
    return v or get_settings().default_index_version


def chunking_of(s: Session, version: str) -> ChunkingConfig:
    row = s.get(IndexVersionRow, version)
    if row is None:
        raise ValueError(f"unknown index version {version}")
    cfg = {k: v for k, v in row.chunking_config.items() if k not in ("method", "parser")}
    return ChunkingConfig(**cfg)


def build(
    s: Session,
    version: str,
    cfg: ChunkingConfig,
    embedder: EmbedderLike,
    meter: CostMeter | None = None,
    *,
    doc_ids: list[int] | None = None,
    include_redteam: bool = False,
    scan_off_for: set[int] | None = None,
) -> dict[str, int]:
    """Index every active document (or `doc_ids`) into `version`; resumable.

    Red-team attack documents (doc_type "redteam") enter only versions built with
    `include_redteam` (ADR 0045); `scan_off_for` indexes those documents' quarantined
    units too (the "scan off" condition)."""
    from tieout.index.naive import ensure_index_version
    from tieout.index.structured import index_document
    from tieout.ingest.pipeline import UNITS_DIR

    ensure_index_version(s, version, embedder.model, cfg.as_dict())
    s.commit()
    q = select(DocumentRow.id, DocumentRow.raw_hash).where(DocumentRow.status == "active")
    if not include_redteam:
        q = q.where(DocumentRow.doc_type != REDTEAM_DOC_TYPE)
    if doc_ids is not None:
        q = q.where(DocumentRow.id.in_(doc_ids))
    stats = {"documents": 0, "skipped_no_units": 0, "chunks_added": 0, "embedded": 0}
    for doc_id, raw_hash in s.execute(q.order_by(DocumentRow.id)).all():
        if not (UNITS_DIR / f"{raw_hash}.jsonl").exists():
            stats["skipped_no_units"] += 1
            continue
        added, embedded = index_document(
            s,
            raw_hash,
            version,
            cfg,
            embedder,
            meter,
            include_quarantined=doc_id in (scan_off_for or set()),
        )
        s.commit()
        stats["documents"] += 1
        stats["chunks_added"] += added
        stats["embedded"] += embedded
    return stats


@dataclass(frozen=True)
class GateResult:
    candidate: str
    base: str
    candidate_score: float
    base_score: float
    margin: float

    @property
    def ok(self) -> bool:
        return self.candidate_score >= self.base_score - self.margin


def gate(
    candidate: str, base: str, score: Callable[[str], float], margin: float = 0.02
) -> GateResult:
    """`score(version)` → dev page R@5 for that version (see `dev_page_recall`)."""
    return GateResult(candidate, base, score(candidate), score(base), margin)


def dev_page_recall(version: str, config: str = "configs/facts_verifier_final.yaml") -> float:
    """Dev retrieval-only run of the final stack against `version` (logged like any run)."""
    import tempfile
    from pathlib import Path

    import yaml

    from tieout.evals.run import run

    cfg: dict[str, Any] = yaml.safe_load(Path(config).read_text())
    cfg["index_version"] = version
    cfg["name"] = f"{cfg['name']}@{version}"
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
        yaml.safe_dump(cfg, fh)
    rec = run(Path(fh.name), "dev", None, 6, with_faithfulness=False, retrieval_only=True)
    return float(rec["metrics"]["page_recall@5"])


def activate(s: Session, version: str) -> str | None:
    """Make `version` the only active one (single UPDATE). Returns the previous one."""
    row = s.get(IndexVersionRow, version)
    if row is None:
        raise ValueError(f"unknown index version {version}")
    n = s.scalar(
        select(func.count()).select_from(ChunkRow).where(ChunkRow.index_version == version)
    )
    if not n:
        raise ValueError(f"index version {version} has no chunks; build it first")
    prev = s.scalar(select(IndexVersionRow.id).where(IndexVersionRow.active.is_(True)))
    s.execute(update(IndexVersionRow).values(active=IndexVersionRow.id == version))
    s.commit()
    return prev


def main() -> None:
    import argparse
    import json

    from tieout.db import session_factory

    ap = argparse.ArgumentParser(description="blue-green index versions")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("version")
    b.add_argument("--size", type=int, default=384)
    b.add_argument("--table-tokens", type=int, default=400)
    g = sub.add_parser("gate")
    g.add_argument("version")
    g.add_argument("--margin", type=float, default=0.02)
    a = sub.add_parser("activate")
    a.add_argument("version")
    r = sub.add_parser("rollback")
    r.add_argument("--to", required=True)
    sub.add_parser("show")
    args = ap.parse_args()
    with session_factory()() as s:
        if args.cmd == "build":
            from tieout.index.embeddings import Embedder

            meter = CostMeter()
            st = build(
                s, args.version, ChunkingConfig(args.size, args.table_tokens), Embedder(), meter
            )
            print(json.dumps(st | {"usd": round(meter.total_usd(), 4)}))
        elif args.cmd == "gate":
            res = gate(args.version, active_version(s), dev_page_recall, args.margin)
            print(json.dumps(res.__dict__ | {"ok": res.ok}))
        elif args.cmd in ("activate", "rollback"):
            v = args.version if args.cmd == "activate" else args.to
            print(f"active: {v} (was {activate(s, v)})")
        else:
            for row in s.scalars(select(IndexVersionRow).order_by(IndexVersionRow.created_at)):
                n = s.scalar(
                    select(func.count())
                    .select_from(ChunkRow)
                    .where(ChunkRow.index_version == row.id)
                )
                print(
                    f"{'*' if row.active else ' '} {row.id:18s} {n:7d} chunks  {row.embedding_model}"
                )


if __name__ == "__main__":
    main()
