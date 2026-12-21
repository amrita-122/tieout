"""Exact query cache ablation row (ADR 0031): replay the dev questions through the final
stack with the cache on.

- pass 1: cold cache (every question a miss: the normal pipeline cost, no judge);
- pass 2: the same questions (expected: all hits, $0);
- pass 3: surface variants (case, spacing, trailing "?") of the same questions, which
  the normalizer should map to the same keys.
Correctness equals the uncached row by construction (a hit returns the stored answer),
so no judge runs; the row reports hit rate, latency on hit vs miss, identical-answer
rate and cost. Dev only.

    uv run python -m tieout.evals.cache_replay [--limit N]     # paid: pass 1 only
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import delete

from tieout.db import CacheEntryRow, session_factory
from tieout.evals.financebench import load_questions
from tieout.evals.split import load_split
from tieout.llm.base import CostMeter
from tieout.retrieval.cache import CachedPipeline

CONFIG = Path("configs/facts_verifier_final.yaml")


def variant(q: str) -> str:
    """Same words, different surface: what a second user typing it might send."""
    return "  " + q.rstrip("?").lower().replace(" ", "  ") + " "


def summarize(passes: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    def rate(rows: list[dict[str, Any]]) -> float:
        return sum(r["cache"] == "hit" for r in rows) / len(rows) if rows else 0.0

    def p50(rows: list[dict[str, Any]], kind: str) -> float | None:
        xs = [r["latency_s"] for r in rows if r["cache"] == kind]
        return round(statistics.median(xs), 4) if xs else None

    every = [r for rows in passes.values() for r in rows]
    first = {r["id"]: r["answer"] for r in passes["cold"]}
    later = [r for k in ("repeat", "variant") for r in passes[k]]
    return {
        "n": len(passes["cold"]),
        "hit_rate_cold": rate(passes["cold"]),
        "hit_rate_repeat": rate(passes["repeat"]),
        "hit_rate_variant": rate(passes["variant"]),
        "identical_answers": (
            sum(r["answer"] == first[r["id"]] for r in later) / len(later) if later else None
        ),
        "latency_p50_miss_s": p50(every, "miss"),
        "latency_p50_hit_s": p50(every, "hit"),
    }


def main(argv: list[str] | None = None) -> None:  # pragma: no cover - paid run
    from tieout.evals.change_score import log_run
    from tieout.evals.run import PIPELINES
    from tieout.index.embeddings import Embedder
    from tieout.llm.anthropic_provider import AnthropicProvider

    ap = argparse.ArgumentParser(description="exact-cache replay on dev (ADR 0031)")
    ap.add_argument("--config", type=Path, default=CONFIG)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(a.config.read_text())
    ids = set(load_split()["dev"])
    qs = sorted((q for q in load_questions() if q.id in ids), key=lambda q: q.id)[: a.limit]
    meter = CostMeter()
    pipe = PIPELINES[cfg["pipeline"]](cfg, AnthropicProvider(), Embedder(), meter)
    sessions = session_factory()
    cp = CachedPipeline(pipe, sessions)
    with sessions() as s, s.begin():  # a cold start for exactly these keys
        keys = [cp.key_parts(t)[0] for q in qs for t in (q.question, variant(q.question))]
        s.execute(delete(CacheEntryRow).where(CacheEntryRow.key_hash.in_(keys)))
    passes: dict[str, list[dict[str, Any]]] = {}
    usd: dict[str, float] = {}
    for name in ("cold", "repeat", "variant"):
        before = meter.total_usd()
        rows = []
        for q in qs:
            res = cp.run(variant(q.question) if name == "variant" else q.question)
            rows.append(
                {
                    "id": q.id,
                    "answer": res.answer,
                    "cache": res.info["cache"],
                    "latency_s": res.latency_s,
                }
            )
        passes[name] = rows
        usd[name] = round(meter.total_usd() - before, 4)
    out = summarize(passes) | {"usd_by_pass": usd}
    print(json.dumps(out, indent=1))
    log_run(
        "cache-replay",
        "dev",
        out,
        cfg | {"cache": {"kind": "exact"}},
        meter.total_usd(),
        eval_set="cache",
    )


if __name__ == "__main__":
    main()
