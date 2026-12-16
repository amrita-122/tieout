"""Explanation metrics aggregation (offline)."""

import pytest

from tieout.db import ChangeRow
from tieout.evals.explain_score import aggregate, context_of


def row(i: int, doc: int, status: str, cost: float, lat: float, mode: str = "agent") -> ChangeRow:
    inv = {
        "mode": mode,
        "cost_usd": cost,
        "latency_s": lat,
        "attempts": 2 if status != "verified" else 1,
    }
    return ChangeRow(
        id=i, new_doc_id=doc, change_type="numeric", status=status, meta={"investigator": inv}
    )


def test_aggregate_rates_cost_latency() -> None:
    rows = [
        row(1, 10, "verified", 0.01, 3),
        row(2, 10, "unverified", 0.02, 5),
        row(3, 11, "unexplained", 0.03, 9),
        row(4, 11, "verified", 0.02, 4),
    ]
    m = aggregate(rows, "agent")
    assert (
        m["verified_rate"] == 0.5 and m["unverified_rate"] == 0.25 and m["unexplained_rate"] == 0.25
    )
    assert m["n_reports"] == 2 and abs(m["usd_per_report"] - 0.04) < 1e-9
    assert m["p95_latency_s"] == 9 and m["mean_attempts"] == 1.5


def test_aggregate_refuses_mixed_modes() -> None:
    with pytest.raises(SystemExit):
        aggregate([row(1, 10, "verified", 0.01, 3, mode="plain")], "agent")


def test_context_of_rebuilds_what_the_model_saw() -> None:
    inv = {
        "facts": [
            {
                "id": "F1",
                "entity": "Corning",
                "concept": "NetIncome",
                "period": "p",
                "value": "1",
                "unit": "USD",
            }
        ],
        "calculations": [{"id": "K1", "formula": "a - b = 1"}],
        "context": [{"doc_name": "D", "page_no": 3, "content": "text"}],
    }
    c = context_of(inv)
    assert "[F1] Corning NetIncome p: 1 USD" in c and "[K1] a - b = 1" in c
    assert '<document id="C1" source="D" page="3">' in c
