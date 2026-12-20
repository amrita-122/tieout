"""Municipal numeric question generator: gold formatting, tie-out matching, sampling."""

import random
from decimal import Decimal

from tieout.evals.financebench import Evidence, Question
from tieout.evals.metrics import numeric_match
from tieout.evals.municipal import Item, _page_has, make_split, money, pct, printed_forms, sample
from tieout.evals.run import aggregate, score_question
from tieout.llm.base import CostMeter


def test_money_four_significant_figures() -> None:
    assert money(Decimal("331621952")) == "$331.6 million"
    assert money(Decimal("28767902")) == "$28.77 million"
    assert money(Decimal("607557")) == "$0.6076 million"
    assert money(Decimal("-1500500")) == "-$1.501 million"
    assert money(Decimal("3000123456")) == "$3,000 million"
    assert pct(Decimal("12.349")) == "12.3%" and pct(Decimal("-0.05")) == "-0.1%"


def test_gold_matches_answers_in_dollars_thousands_or_millions() -> None:
    gold = money(Decimal("331621952"))
    for pred in (
        "Total revenues were $331,621,952.",
        "$331,622 thousand",
        "about $331.6 million",
    ):
        assert numeric_match(pred, gold), pred
    # known strictness of the (unchanged) metric: the scale word must follow the number
    assert not numeric_match("331,621 (in thousands of dollars)", gold)
    assert not numeric_match("$327.7 million", gold)
    assert numeric_match("$608 thousand", money(Decimal("607557")))


def test_printed_forms_and_page_matching() -> None:
    assert set(printed_forms(Decimal("331621952"))) == {"331,621", "331,622", "331,621,952"}
    assert _page_has("Total revenues 331,622 327,702", "331,622", False)
    assert not _page_has("1,331,622", "331,622", False)
    assert not _page_has("331,622,000", "331,622", False)
    assert not _page_has("331,622.5", "331,622", False)
    assert _page_has("Annual deficit (1,501)", "1,501", True)
    assert _page_has("Annual deficit $ (1,501)", "1,501", True)
    assert not _page_has("Annual surplus 1,501", "1,501", True)


def _item(i: int, template: str, concept: str) -> Item:
    return Item(
        id=f"q{i:02d}",
        entity="TEST Town",
        template=template,
        question="?",
        answer="1",
        gold_value="1",
        formula=None,
        facts=[{"concept": concept}],
    )


def test_sample_is_deterministic_and_one_value_per_concept() -> None:
    pool = {
        "value": [_item(i, "value", f"C{i % 5}") for i in range(20)],
        "yoy": [_item(20 + i, "yoy", "Revenue") for i in range(6)],
        "ratio": [_item(30 + i, "ratio", "UserFees") for i in range(2)],
    }
    a = sample(pool, random.Random(1))
    b = sample(pool, random.Random(1))
    assert [i.id for i in a] == [i.id for i in b]
    values = [i for i in a if i.template == "value"]
    assert len(values) == 5  # only 5 distinct concepts available (cap 8)
    assert len({i.facts[0]["concept"] for i in values}) == 5
    assert sum(i.template == "yoy" for i in a) == 4
    assert sum(i.template == "ratio" for i in a) == 2  # pool smaller than the cap


# --- harness ------------------------------------------------------------------------


def _q(i: int, qtype: str, city: str, pages: tuple[Evidence, ...] = ()) -> Question:
    return Question(f"m{i:03d}", city, "X_2023_FS", qtype, None, "?", "$331.6 million", None, pages)


def test_numeric_items_get_no_page_metrics_and_aggregate_skips_them() -> None:
    num = score_question(_q(1, "numeric-value", "A"), "It was $331.6 million.", [("X", 1)])
    assert num["page_recall@5"] is None and num["mrr"] is None and num["numeric_match"] is True
    narr = _q(2, "narrative", "A", (Evidence("X_2023_FS", 4, "", ""),))
    nar = score_question(narr, "text", [("X_2023_FS", 4)])
    assert nar["page_recall@5"] == 1.0
    rows = [
        {"scores": s, "verdict": "correct", "latency_s": 1.0, "question_type": t}
        for s, t in ((num, "numeric-value"), (nar, "narrative"))
    ]
    agg = aggregate(rows, CostMeter())
    assert agg["page_n"] == 1 and agg["page_recall@5"] == 1.0 and agg["mrr"] == 1.0
    assert agg["numeric_n"] == 2 and agg["correct"] == 1.0


def test_municipal_split_is_balanced_per_stratum() -> None:
    qs = [
        _q(i, t, c)
        for i, (t, c) in enumerate(
            (t, c)
            for t in ("numeric-value", "numeric-yoy", "narrative")
            for c in ("A", "B", "C", "D")
            for _ in range(3 if t != "numeric-value" else 8)
        )
    ]
    sp = make_split(qs)
    assert len(sp["dev"]) + len(sp["test"]) == len(qs)
    assert not set(sp["dev"]) & set(sp["test"])
    assert abs(len(sp["dev"]) - len(sp["test"])) <= 1
    by_id = {q.id: q for q in qs}
    for t in ("numeric-value", "numeric-yoy", "narrative"):
        for c in "ABCD":
            n_dev = sum(by_id[i].question_type == t and by_id[i].company == c for i in sp["dev"])
            total = sum(q.question_type == t and q.company == c for q in qs)
            assert abs(2 * n_dev - total) <= 1
    assert make_split(qs) == sp  # deterministic
