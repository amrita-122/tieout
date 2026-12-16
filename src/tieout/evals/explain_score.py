"""Explanation metrics: plain pipeline vs bounded agent on the change set (ADR 0036).

Reads the change rows of one change-set split after `changes.report --explain <mode>`
(each row's `meta.investigator` holds the trace) and reports:
- ✓ rate (verified), ⚠ rate (unverified), unexplained rate;
- faithfulness: the stage-3 Sonnet claim judge over each explanation and the context it
  was given (facts block + excerpts); optional, on a seeded sample to bound cost;
- $/report: investigator spend per filing; $/change; p50/p95 latency per change.
Logged to eval_runs / runs.jsonl with eval_set "change-explain".

    uv run python -m tieout.evals.explain_score --split dev --mode plain [--faith-sample 40]
"""

from __future__ import annotations

import random
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.db import ChangeRow, DocumentRow
from tieout.evals import metrics as M
from tieout.evals.changes import load_split


def split_rows(s: Session, split: str) -> list[ChangeRow]:
    new_titles = {p.split("__vs__")[0] for p in load_split()[split]["pairs"]}
    q = (
        select(ChangeRow)
        .join(DocumentRow, DocumentRow.id == ChangeRow.new_doc_id)
        .where(DocumentRow.title.in_(new_titles))
        .order_by(ChangeRow.id)
    )
    return list(s.scalars(q))


def context_of(inv: dict[str, Any]) -> str:
    lines = [
        f"[{f['id']}] {f['entity']} {f['concept']} {f['period']}: {f['value']} {f['unit']}"
        for f in inv.get("facts") or []
    ]
    lines += [f"[{k['id']}] {k['formula']}" for k in inv.get("calculations") or []]
    parts = ["<facts>\n" + "\n".join(lines) + "\n</facts>"] if lines else []
    for i, c in enumerate(inv.get("context") or [], 1):
        parts.append(
            f'<document id="C{i}" source="{c["doc_name"]}" page="{c["page_no"]}">\n{c["content"]}\n</document>'
        )
    return "\n\n".join(parts)


def aggregate(rows: list[ChangeRow], mode: str) -> dict[str, Any]:
    traces = [(r, (r.meta or {}).get("investigator") or {}) for r in rows]
    missing = [r.id for r, inv in traces if inv.get("mode") != mode]
    if missing:
        raise SystemExit(
            f"{len(missing)} rows were not explained in mode {mode!r} (e.g. {missing[:5]})"
        )
    n = len(traces)
    by_status: dict[str, int] = defaultdict(int)
    per_doc: dict[int, float] = defaultdict(float)
    lat, attempts = [], []
    for r, inv in traces:
        by_status[r.status] += 1
        per_doc[r.new_doc_id] += float(inv.get("cost_usd") or 0)
        lat.append(float(inv.get("latency_s") or 0))
        attempts.append(int(inv.get("attempts") or 1))
    ok = [1.0 if r.status == "verified" else 0.0 for r, _ in traces]
    return {
        "n_changes": n,
        "n_reports": len(per_doc),
        "verified_rate": by_status["verified"] / n if n else None,
        "verified_rate_ci": M.bootstrap_ci(ok),
        "unverified_rate": by_status["unverified"] / n if n else None,
        "unexplained_rate": by_status["unexplained"] / n if n else None,
        "mean_attempts": sum(attempts) / n if n else None,
        "usd_per_report": sum(per_doc.values()) / len(per_doc) if per_doc else None,
        "usd_per_change": sum(per_doc.values()) / n if n else None,
        "usd_investigator_total": sum(per_doc.values()),
        "p50_latency_s": M.percentile(lat, 50),
        "p95_latency_s": M.percentile(lat, 95),
        "by_type": {
            t: sum(1 for r, _ in traces if r.change_type == t)
            for t in sorted({r.change_type for r, _ in traces})
        },
    }


def faithfulness_sample(
    rows: list[ChangeRow], llm: Any, model: str, meter: Any, k: int, seed: int = 0
) -> dict[str, Any]:
    from tieout.evals.faithfulness import faithfulness

    explained = [r for r in rows if r.explanation]
    sample = sorted(
        random.Random(seed).sample(explained, min(k, len(explained))), key=lambda r: r.id
    )
    scores = []
    for r in sample:
        inv = (r.meta or {}).get("investigator") or {}
        f, _, usage = faithfulness(llm, model, r.explanation or "", context_of(inv))
        meter.add("judge_faithfulness", usage)
        if f is not None:
            scores.append(f)
    return {
        "faithfulness": sum(scores) / len(scores) if scores else None,
        "faithfulness_ci": M.bootstrap_ci(scores),
        "faithfulness_n": len(scores),
        "faithfulness_sample_of": len(explained),
    }


def main() -> None:
    import argparse
    import json

    from tieout.db import session_factory
    from tieout.evals.change_score import log_run

    ap = argparse.ArgumentParser(description="explanation metrics, plain vs agent (ADR 0036)")
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--mode", choices=["plain", "agent"], required=True)
    ap.add_argument(
        "--faith-sample", type=int, default=0, help="explanations to judge (Sonnet, paid)"
    )
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args()
    with session_factory()() as s:
        rows = split_rows(s, a.split)
        m = aggregate(rows, a.mode)
        cost = 0.0
        if a.faith_sample:
            from tieout.config import get_settings
            from tieout.llm.anthropic_provider import AnthropicProvider
            from tieout.llm.base import CostMeter

            meter = CostMeter()
            m |= faithfulness_sample(
                rows, AnthropicProvider(), get_settings().judge_model, meter, a.faith_sample
            )
            m["usd_judge_total"] = meter.total_usd()
            cost = meter.total_usd()
    print(json.dumps(m, indent=1, default=str))
    if not a.no_log:
        rid = log_run(
            f"change-explain-{a.mode}",
            a.split,
            m,
            {"mode": a.mode, "faith_sample": a.faith_sample},
            cost + m["usd_investigator_total"],
            eval_set="change-explain",
        )
        print(f"logged run {rid}")


if __name__ == "__main__":
    main()
