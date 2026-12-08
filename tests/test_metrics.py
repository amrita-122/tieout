import math

import pytest

from tieout.evals.metrics import (
    bootstrap_ci,
    doc_recall_at_k,
    extract_numbers,
    mrr,
    ndcg_at_k,
    numeric_applicable,
    numeric_match,
    page_recall_at_k,
    percentile,
    precision_at_k,
)

GOLD = {("A_10K", 5), ("A_10K", 9)}
RET = [("B_10K", 1), ("A_10K", 5), ("A_10K", 5), ("A_10K", 7), ("A_10K", 9)]


def test_retrieval_metrics() -> None:
    assert doc_recall_at_k(RET, GOLD, 1) == 0.0
    assert doc_recall_at_k(RET, GOLD, 2) == 1.0
    assert page_recall_at_k(RET, GOLD, 3) == 0.5
    assert page_recall_at_k(RET, GOLD, 5) == 1.0
    assert precision_at_k(RET, GOLD, 5) == 3 / 5
    assert mrr(RET, GOLD) == 0.5
    assert mrr(RET, set()) == 0.0


def test_ndcg_counts_duplicate_page_once() -> None:
    dcg = 1 / math.log2(3) + 1 / math.log2(6)
    idcg = 1 / math.log2(2) + 1 / math.log2(3)
    assert ndcg_at_k(RET, GOLD, 5) == pytest.approx(dcg / idcg)
    assert ndcg_at_k([("A_10K", 5), ("A_10K", 9)], GOLD, 5) == pytest.approx(1.0)


def test_extract_numbers() -> None:
    ns = extract_numbers("Capex was $1,577 million, down (12.5%) from 2017.")
    assert [n.value for n in ns] == [1577.0, -12.5, 2017.0]
    assert ns[0].scale == 1e6 and ns[1].percent


@pytest.mark.parametrize(
    ("pred", "gold", "ok"),
    [
        ("$1,577 million", "$1577.00", True),
        ("The capex was 1577.", "$1577.00", True),
        ("about $1.58 billion", "$1577.00", True),
        ("about $1.6 billion", "$1577.00", True),  # 1.6B ± 0.05B covers 1.577B
        ("$1,600 million", "$1577.00", False),
        ("0.125", "12.5%", True),
        ("12.6%", "12.5%", False),
        ("a decrease of 5.2%", "-5.2%", True),
        ("in fiscal 2,018", "2", False),
        ("I could not find it.", "$1577.00", False),
    ],
)
def test_numeric_match(pred: str, gold: str, ok: bool) -> None:
    assert numeric_match(pred, gold) is ok


def test_numeric_applicable() -> None:
    assert numeric_applicable("$1577.00")
    assert not numeric_applicable("Yes, the company is capital intensive.")
    assert not numeric_applicable("x" * 70 + " 12")


def test_bootstrap_and_percentile() -> None:
    lo, hi = bootstrap_ci([1.0] * 10)
    assert lo == hi == 1.0
    lo, hi = bootstrap_ci([0.0, 1.0] * 50)
    assert 0.35 < lo < 0.5 < hi < 0.65
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95) == 10
    assert percentile([1, 2, 3, 4], 50) == 2
