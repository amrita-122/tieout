"""eval run aggregation: retrieval-only runs report no judge metrics (ADR 0030)."""

from typing import Any

from tieout.evals.run import aggregate
from tieout.llm.base import CostMeter


def _row(verdict: str | None, retrieval_only: bool) -> dict[str, Any]:
    scores = {"page_recall@5": 1.0, "numeric_applicable": False, "numeric_match": None}
    return {
        "scores": scores,
        "verdict": verdict,
        "latency_s": 1.0,
        "retrieval_only": retrieval_only,
    }


def test_retrieval_only_has_no_correctness() -> None:
    out = aggregate([_row(None, True), _row(None, True)], CostMeter())
    assert out["correct"] is None and out["abstained"] is None
    assert out["judge_failures"] == 0
    assert out["page_recall@5"] == 1.0


def test_full_run_counts_judge_failures() -> None:
    out = aggregate([_row("correct", False), _row(None, False)], CostMeter())
    assert out["correct"] == 0.5 and out["judge_failures"] == 1
