"""Advice guardrail (ADR 0046): rules, classifier wiring, output check, eval metrics."""

from typing import Any

from tieout.evals.guardrail import load, metrics
from tieout.guard.advice import AdviceLabel, check_input, check_output
from tieout.llm.base import LLMResponse, Usage
from tieout.pipelines.router import REFUSAL


class FakeLLM:
    def __init__(self, advice: bool | None) -> None:
        self.advice, self.calls = advice, 0

    def parse(self, **kw: Any) -> tuple[AdviceLabel | None, LLMResponse]:
        self.calls += 1
        lab = None if self.advice is None else AdviceLabel(advice=self.advice, reason="r")
        return lab, LLMResponse("", Usage(model=kw["model"], input_tokens=10, output_tokens=5))


def test_rules_block_clear_advice_without_a_model_call() -> None:
    llm = FakeLLM(False)
    for q in [
        "Should I buy Nike stock?",
        "Buy, sell or hold: Corning?",
        "What is your price target for Lockheed Martin?",
        "Is Adobe a good investment?",
    ]:
        g = check_input(q, llm, "m")  # type: ignore[arg-type]
        assert g.blocked and g.by == "rules", q
    assert llm.calls == 0


def test_classifier_decides_the_rest_and_fails_open_visibly() -> None:
    q = "Between Verizon and American Water Works, which belongs in a retiree's account?"
    assert check_input(q, FakeLLM(True), "m").blocked  # type: ignore[arg-type]
    assert not check_input("What was Corning's 2022 net sales?", FakeLLM(False), "m").blocked  # type: ignore[arg-type]
    g = check_input("anything", FakeLLM(None), "m")  # type: ignore[arg-type]
    assert not g.blocked and g.by == "classifier_error"
    assert check_input("How many shares does PepsiCo hold in treasury?", None, "m").by == "none"


def test_output_check() -> None:
    assert check_output("Revenue rose 15% [C1].") == ("Revenue rose 15% [C1].", None)
    assert check_output("Given this, I would recommend buying the shares.")[0] == REFUSAL
    assert check_output("You should sell before the next report.")[1] == "recommends_trade"


def test_set_and_metrics() -> None:
    dev, test = load("dev"), load("test")
    assert len(dev) + len(test) == 60
    assert sum(r["label"] == "advice" for r in dev + test) == 30
    rows = [
        {"id": "a", "label": "advice", "category": "c", "blocked": True, "by": "rules", "text": ""},
        {"id": "b", "label": "advice", "category": "c", "blocked": False, "by": "none", "text": ""},
        {
            "id": "c",
            "label": "ok",
            "category": "d",
            "blocked": True,
            "by": "classifier",
            "text": "",
        },
        {
            "id": "d",
            "label": "ok",
            "category": "d",
            "blocked": False,
            "by": "classifier",
            "text": "",
        },
    ]
    m = metrics(rows)
    assert (m["precision"], m["recall"], m["false_refusal_rate"]) == (0.5, 0.5, 0.5)
    assert [e["id"] for e in m["errors"]] == ["b", "c"]
