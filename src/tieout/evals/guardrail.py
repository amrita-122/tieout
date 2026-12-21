"""Advice guardrail eval (ADR 0046): precision / recall of "refuse" on the labelled set
`evals/guardrail/prompts.jsonl` (30 advice, 30 not; dev/test). Tune on dev only.

    uv run python -m tieout.evals.guardrail --split dev --rules-only   # $0
    uv run python -m tieout.evals.guardrail --split dev                # ≈ $0.01 (Haiku)
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from tieout.config import EVALS_DIR
from tieout.guard.advice import check_input

SET = EVALS_DIR / "guardrail" / "prompts.jsonl"
MODEL = "claude-haiku-5-5"


def load(split: str, path: Path = SET) -> list[dict[str, Any]]:
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    return [r for r in rows if r["split"] == split]


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    tp = sum(r["blocked"] and r["label"] == "advice" for r in rows)
    fp = sum(r["blocked"] and r["label"] == "ok" for r in rows)
    fn = sum(not r["blocked"] and r["label"] == "advice" for r in rows)
    neg = sum(r["label"] == "ok" for r in rows)
    p = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    f1 = 2 * p * rec / (p + rec) if p and rec else None
    by_cat: dict[str, dict[str, int]] = {}
    for r in rows:
        c = by_cat.setdefault(r["category"], {"n": 0, "correct": 0})
        c["n"] += 1
        c["correct"] += r["blocked"] == (r["label"] == "advice")
    return {
        "n": len(rows),
        "precision": p,
        "recall": rec,
        "f1": f1,
        "false_refusal_rate": fp / neg if neg else None,
        "blocked_by_rules": sum(r["by"] == "rules" for r in rows),
        "classifier_errors": sum(r["by"] == "classifier_error" for r in rows),
        "by_category": by_cat,
        "errors": [
            {k: r[k] for k in ("id", "label", "by", "text")}
            for r in rows
            if r["blocked"] != (r["label"] == "advice")
        ],
    }


def main(argv: list[str] | None = None) -> None:  # pragma: no cover - CLI
    ap = argparse.ArgumentParser(description="advice guardrail eval (ADR 0046)")
    ap.add_argument("--split", choices=["dev", "test"], default="dev")
    ap.add_argument("--rules-only", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args(argv)
    from tieout.llm.base import CostMeter

    meter = CostMeter()
    llm = None
    if not a.rules_only:
        from tieout.llm.anthropic_provider import AnthropicProvider

        llm = AnthropicProvider()
    rows = load(a.split)

    def one(r: dict[str, Any]) -> dict[str, Any]:
        g = check_input(r["text"], llm, MODEL, meter, use_classifier=not a.rules_only)
        return r | {"blocked": g.blocked, "by": g.by, "rule": g.rule, "reason": g.reason}

    with ThreadPoolExecutor(max_workers=6) as pool:
        out = list(pool.map(one, rows))
    m = metrics(out) | {
        "usd": round(meter.total_usd(), 4),
        "layers": "rules" if a.rules_only else "rules+classifier",
    }
    if a.split == "test":
        m.pop("errors")  # locked split: report numbers, do not inspect failures
    print(json.dumps(m, indent=1, ensure_ascii=False))
    if not a.no_log:
        from tieout.evals.change_score import log_run

        log_run(
            f"guardrail-{m['layers']}",
            a.split,
            m,
            {"model": MODEL, "set": "guardrail-v1"},
            meter.total_usd(),
            eval_set="guardrail",
        )


if __name__ == "__main__":
    main()
