"""Risk-factor splitting, matching and classification (offline)."""

from typing import Any

from test_verify import ScriptedLLM

from tieout.changes.risk import (
    RiskItem,
    classify_matches,
    is_category,
    match_items,
    split_items,
)
from tieout.llm.base import CostMeter

P = "PART I > ITEM 1A. RISK FACTORS"


def u(kind: str, text: str, page: int = 5, path: str = P) -> dict[str, Any]:
    return {
        "kind": kind,
        "text": text,
        "page_no": page,
        "section_path": path,
        "boxes": [{"page_no": page}],
    }


LONG = (
    "Our operations depend on many factors that are discussed at some length in this paragraph. "
    * 3
)

UNITS = [
    u("heading", "ITEM 1A. RISK FACTORS"),
    u("text", "We operate in an environment that involves significant risks described below."),
    u("heading", "Operational Risks"),
    u("text", "Cyber attacks impacting our networks could have an adverse effect on our business."),
    u("text", LONG),
    u("list_item", "loss of data;"),
    u("text", "In any of these cases, our results may be adversely affected."),  # body, not a title
    u("heading", "Legal, Tax, Regulatory, Compliance, Reputational and Other Risks"),
    u("heading", "Changes in and/or failure to comply with other laws and regulations"),
    u("heading", "could materially adversely affect our financial performance"),  # 2nd half
    u("text", LONG, page=6),
    u("heading", "Special Note Regarding Forward-Looking Statements"),
    u("text", LONG, page=6),
    u("heading", "ITEM 1B. UNRESOLVED STAFF COMMENTS", path="PART I > ITEM 1B"),
    u("text", LONG, path="PART I > ITEM 1B"),
]


def test_category_headings() -> None:
    assert is_category("Operational Risks")
    assert is_category("Risks Related to Our Industry and Business Operations")
    assert is_category("Legal, Tax, Regulatory, Compliance, Reputational and Other Risks")
    assert is_category("General Risk Factors")
    assert not is_category("Our products face intense competition")
    assert not is_category("Cyber attacks could harm our business and increase our risks")


def test_split_items() -> None:
    items = split_items(UNITS)
    assert [i.title for i in items] == [
        "Cyber attacks impacting our networks could have an adverse effect on our business.",
        "Changes in and/or failure to comply with other laws and regulations "
        "could materially adversely affect our financial performance",
    ]
    first, second = items
    assert first.category == "Operational Risks"
    assert "loss of data;" in first.body and "In any of these cases" in first.body
    assert (second.category or "").startswith("Legal, Tax")
    assert second.page_no == 5 and second.body  # forward-looking note and Item 1B dropped
    assert "ITEM 1B" not in second.body


def item(i: int, title: str, body: str) -> RiskItem:
    return RiskItem(i, title, body, None, 0)


def test_hungarian_match_added_removed() -> None:
    old = [item(0, "Competition is intense", "a"), item(1, "Pandemic risk", "b")]
    new = [item(0, "Competition is intense", "a2"), item(1, "War in Ukraine", "c")]
    vec = {
        old[0].content_hash: [1.0, 0.0, 0.0],
        old[1].content_hash: [0.0, 1.0, 0.0],
        new[0].content_hash: [0.99, 0.1, 0.0],
        new[1].content_hash: [0.0, 0.0, 1.0],
    }
    ms = match_items(old, new, vec)
    kinds = sorted((m.kind, m.change_type) for m in ms)
    assert kinds == [("added", "risk_added"), ("matched", None), ("removed", "risk_removed")]
    matched = next(m for m in ms if m.kind == "matched")
    assert matched.old is old[0] and matched.new is new[0] and (matched.score or 0) > 0.9


def test_classify_rule_then_llm_with_cache() -> None:
    a = item(0, "Supply risk", "We rely on suppliers in Asia for components. " * 5)
    same = item(0, "Supply risk", "We rely on suppliers in Asia for components. " * 5)
    edited = item(1, "Supply risk", "We rely on suppliers in Asia and on new sanctions rules.")
    vec = {x.content_hash: [1.0, 0.0] for x in (a, edited)}
    ms = match_items([a], [same], vec) + match_items([a], [edited], vec)
    llm = ScriptedLLM({"_Label": [{"label": "material", "reason": "adds sanctions exposure"}]})
    meter = CostMeter()
    cache: dict[str, dict[str, str]] = {}
    classify_matches(ms, llm, meter, "claude-haiku-5-5", cache=cache)
    assert (ms[0].label, ms[0].labelled_by) == ("unchanged", "rule")
    assert (ms[1].label, ms[1].labelled_by, ms[1].change_type) == (
        "material",
        "llm",
        "risk_changed",
    )
    assert llm.calls == ["_Label"]
    # second pass hits the cache: no new LLM call
    classify_matches(match_items([a], [edited], vec), llm, meter, "claude-haiku-5-5", cache=cache)
    assert llm.calls == ["_Label"]
