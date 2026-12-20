"""Municipal numeric question generator: gold formatting, tie-out matching, sampling."""

import random
from decimal import Decimal

from tieout.evals.financebench import Evidence, Question
from tieout.evals.metrics import numeric_match
from tieout.evals.municipal import (
    Item,
    gold_tolerance,
    make_split,
    money,
    page_numbers,
    pct,
    sample,
    supports,
)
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


def test_supports_within_gold_precision() -> None:
    v = Decimal("2718396672")  # gold "$2,718 million", tolerance $0.5M
    assert gold_tolerance(v) == Decimal("500000")
    assert supports("| Accumulated surplus | 2718398 | 2535655 |", v)  # FS in $000s, off $1.3k
    assert supports("Accumulated surplus 2,718,396,672", v)
    assert not supports("| Accumulated surplus | 2719398 |", v)  # off $1.0M
    assert not supports("| 12718398 |", v)
    assert supports("| Annual deficit | (1,501) |", Decimal("-1500500"))
    assert supports("| Equity in loss | -1501 |", Decimal("-1500500"))
    assert not supports("| Annual surplus | 1,501 |", Decimal("-1500500"))
    assert not supports("| 2,718.4 |", v)  # decimals are not read as thousands
    assert page_numbers("Total (note 5) 331,622 (1,501)") == [
        (Decimal(5), False),
        (Decimal(331622), False),
        (Decimal(1501), True),
    ]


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
    assert sum(i.template == "yoy" for i in a) == 4
    assert sum(i.template == "ratio" for i in a) == 2  # pool smaller than the cap
    # 5 distinct concepts first, then topped up to 15 in total with repeat concepts
    assert len(a) == 15 and len(values) == 9
    assert len({i.facts[0]["concept"] for i in values[:5]}) == 5
    assert len({i.id for i in a}) == 15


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


def test_question_wording() -> None:
    from tieout.evals.municipal import value_question

    assert value_question("City of Niagara Falls", "Revenue", 2023) == (
        "According to its audited consolidated financial statements, what were the City of "
        "Niagara Falls' total revenues for 2023?"
    )
    assert value_question("Town of Oakville", "DepreciationAndAmortization", 2022).endswith(
        "what was the Town of Oakville's amortization expense for 2022?"
    )
    assert value_question("City of St. Catharines", "LongTermDebt", 2024).endswith(
        "what was the City of St. Catharines' long-term debt as at December 31, 2024?"
    )


def test_narrative_from_sheet() -> None:
    from tieout.evals.municipal import narrative_from_sheet

    base = {
        "id": "n1",
        "entity": "Town of Oakville",
        "doc_title": "OAKVILLE_2024_FS",
        "pdf_page": "32",
        "more_pages": "OAKVILLE_2024_BUDGET:14",
        "source": "FS",
        "question": "Q draft",
        "draft_answer": "A draft",
        "question_final": "",
        "answer_final": "",
        "page_final": "",
        "note": "",
    }
    rows = [
        base | {"decision": "approve"},
        base | {"id": "n2", "decision": "edit", "answer_final": "A fixed", "page_final": "33"},
        base | {"id": "n3", "decision": "reject"},
        base | {"id": "n4", "decision": ""},
    ]
    a, b = narrative_from_sheet(rows)
    # 1-based sheet pages become 0-based evidence pages, like FinanceBench's
    assert a["evidence"] == [["OAKVILLE_2024_FS", 31], ["OAKVILLE_2024_BUDGET", 13]]
    assert (a["question"], a["answer"], a["review"]) == (
        "Q draft",
        "A draft",
        "approved as drafted",
    )
    assert (b["question"], b["answer"], b["evidence"][0][1]) == ("Q draft", "A fixed", 32)
