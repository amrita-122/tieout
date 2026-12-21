"""Stage 3: output contract, router plan validation, numeric checks, claim verifier."""

from decimal import Decimal
from typing import Any, TypeVar

import pytest
from pydantic import BaseModel, ValidationError

from tieout.llm.base import CostMeter, LLMResponse, Usage
from tieout.pipelines.router import FactRequest, Plan, PlanError, route, validate
from tieout.verify.contract import Answer, CalcRef, Citation, Claim, FactRef
from tieout.verify.numeric import matches, parse_numbers, rewrite
from tieout.verify.verifier import (
    WARN,
    Evidence,
    check_citations,
    check_numeric,
    sweep_numbers,
    verify,
)

T = TypeVar("T", bound=BaseModel)


class ScriptedLLM:
    """Returns a scripted output per schema class name, in call order."""

    def __init__(self, outputs: dict[str, list[dict[str, Any] | None]]) -> None:
        self.outputs = {k: list(v) for k, v in outputs.items()}
        self.calls: list[str] = []

    def complete(self, **kw: Any) -> LLMResponse:  # pragma: no cover - unused here
        raise AssertionError

    def parse(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        max_tokens: int = 4096,
        effort: str | None = None,
        cache_prefix: str | None = None,
    ) -> tuple[T | None, LLMResponse]:
        self.calls.append(schema.__name__)
        out = self.outputs[schema.__name__].pop(0)
        return (
            None if out is None else schema.model_validate(out),
            LLMResponse("", Usage(model=model, cost_usd=0.001)),
        )


def _fact(fid: str, value: str) -> FactRef:
    return FactRef(
        id=fid,
        entity="Nike",
        concept="Revenue",
        period="2022-06-01/2023-05-31",
        value=Decimal(value),
        unit="USD",
        tag="us-gaap:Revenues",
        accession_no="A-1",
        form="10-K",
    )


def _evidence() -> Evidence:
    return Evidence(
        citations={"C1": Citation(id="C1", document="NIKE_2023_10K", page=30)},
        texts={"C1": "Revenues increased 10% to $51.2 billion. Nike operates in 4 segments."},
        facts={"F1": _fact("F1", "51217000000"), "F2": _fact("F2", "46710000000")},
        calcs={
            "K1": CalcRef(
                id="K1",
                expression="(a - b) / b * 100",
                formula="(51217000000 - 46710000000) / 46710000000 * 100 = 9.648897",
                result=Decimal("9.648897452"),
            )
        },
    )


# --- contract ----------------------------------------------------------------------


def test_contract_rejects_unverified_number_without_warning() -> None:
    bad = Claim(text="Revenue was $9 billion", kind="numeric", status="unverified")
    with pytest.raises(ValidationError):
        Answer(answer="x", route="numeric", claims=[bad])
    ok = bad.model_copy(update={"warning": True})
    assert Answer(answer="x", route="numeric", claims=[ok]).claims[0].warning


def test_contract_rejects_unknown_ids_and_unwarned_unsupported() -> None:
    c = Claim(text="t", kind="numeric", status="verified", checked_against=["F9"])
    with pytest.raises(ValidationError):
        Answer(answer="x", route="numeric", claims=[c])
    u = Claim(text="t", kind="narrative", status="unsupported")
    with pytest.raises(ValidationError):
        Answer(answer="x", route="narrative", claims=[u])


# --- router ------------------------------------------------------------------------


def _plan(**kw: Any) -> Plan:
    base: dict[str, Any] = {
        "route": "numeric",
        "facts": [
            FactRequest(name="a", entity="Nike", concept="Revenue", period="FY2023"),
            FactRequest(name="b", entity="Nike", concept="Revenue", period="FY2022"),
        ],
        "calculation": "(a - b) / b * 100",
    }
    base.update(kw)
    return Plan(**base)


def test_validate_accepts_good_plan() -> None:
    assert validate(_plan()).calculation == "(a - b) / b * 100"


@pytest.mark.parametrize(
    "kw",
    [
        {"calculation": "(a - c) / c"},  # unknown name
        {"calculation": "a +"},  # syntax
        {
            "facts": [FactRequest(name="a", entity="Nike", concept="Vibes", period="FY2023")],
            "calculation": None,
        },
        {
            "facts": [
                FactRequest(name="a", entity="Nike", concept="Revenue", period="FY2023"),
                FactRequest(name="a", entity="Nike", concept="Revenue", period="FY2022"),
            ]
        },
        {
            "facts": [
                FactRequest(name="Bad Name", entity="Nike", concept="Revenue", period="FY23")
            ],
            "calculation": None,
        },
    ],
)
def test_validate_rejects(kw: dict[str, Any]) -> None:
    with pytest.raises(PlanError):
        validate(_plan(**kw))


def test_route_falls_back_to_narrative() -> None:
    meter = CostMeter()
    llm = ScriptedLLM({"Plan": [None]})
    plan, info = route("q", llm, "m", meter)
    assert plan.route == "narrative" and info["fallback"] == "parse"
    bad = _plan(calculation="zzz * 2").model_dump()
    plan, info = route("q", ScriptedLLM({"Plan": [bad]}), "m", meter)
    assert plan.route == "narrative" and "unknown names" in str(info["fallback"])
    adv = {"route": "advice", "facts": [], "calculation": "x"}
    plan, _ = route("should I buy?", ScriptedLLM({"Plan": [adv]}), "m", meter)
    assert plan.route == "advice"
    assert meter.summary()["route"]["calls"] == 3


# --- numeric -----------------------------------------------------------------------


def test_parse_numbers_skips_years_and_ids() -> None:
    ws = parse_numbers("In FY2023 [C2] revenue in 2023 was $51.2 billion, Q2 up 9.6%.")
    assert [w.text for w in ws] == ["$51.2 billion", "9.6%"]


def test_matches_tolerance_by_shown_digits() -> None:
    w = parse_numbers("$51.2 billion")[0]
    assert matches(w, Decimal("51217000000"))
    assert not matches(w, Decimal("51300000000"))
    exact = parse_numbers("$51,217 million")[0]
    assert matches(exact, Decimal("51217000000"))
    assert not matches(exact, Decimal("51218000000"))
    pct = parse_numbers("9.6%")[0]
    assert matches(pct, Decimal("9.6489")) and matches(pct, Decimal("0.096489"))
    bare = parse_numbers("revenue of 51,217")[0]  # unit implied by the question
    assert matches(bare, Decimal("51217000000"))
    assert not matches(bare, Decimal("51217000000"), allow_unit_scales=False)


def test_rewrite_keeps_written_form() -> None:
    assert rewrite(parse_numbers("$51.2 billion")[0], Decimal("52345000000")) == "$52.3 billion"
    assert rewrite(parse_numbers("$46,710 million")[0], Decimal("46000000000")) == "$46,000 million"
    assert rewrite(parse_numbers("9.6%")[0], Decimal("0.1234")) == "12.3%"


# --- verifier pieces ------------------------------------------------------------------


def test_check_citations_drops_unknown_markers() -> None:
    text, bad = check_citations("Up 10% [C1][C7] per [F1] and [K3].", _evidence())
    assert bad == ["C7", "K3"] and "[C7]" not in text and "[C1]" in text


def test_check_numeric_statuses() -> None:
    ev = _evidence()
    st, ids, corr, _ = check_numeric("Revenue was $51.2 billion [F1]", ["F1"], ev)
    assert (st, ids, corr) == ("verified", ["F1"], None)
    st, ids, corr, note = check_numeric("Revenue was $53.0 billion [F1]", ["F1"], ev)
    assert st == "corrected" and corr == "Revenue was $51.2 billion [F1]" and ids == ["F1"]
    st, _, _, _ = check_numeric("Growth was 9.6% [K1]", ["K1"], ev)
    assert st == "verified"
    st, ids, _, _ = check_numeric("It has 4 segments [C1]", ["C1"], ev)
    assert st == "verified" and ids == ["C1"]  # matched in the cited excerpt
    st, _, _, _ = check_numeric("Margin was 44.1%", [], ev)
    assert st == "unverified"
    st, ids, _, _ = check_numeric("Revenue was $46.7 billion", [], ev)
    assert st == "verified" and ids == ["F2"]  # uncited, but equals a known fact


def test_sweep_warns_every_uncovered_number() -> None:
    text = "Revenue was $51.2 billion [F1]. Margin was 44.1% in 2023."
    out = sweep_numbers(text, ["Revenue was $51.2 billion [F1]"])
    assert out == f"Revenue was $51.2 billion [F1]. Margin was 44.1% {WARN} in 2023."
    assert sweep_numbers(out, ["Revenue was $51.2 billion [F1]"]) == out  # idempotent


def test_verify_end_to_end_with_correction_entailment_and_sweep() -> None:
    answer = (
        "Nike's FY2023 revenue was $53.0 billion [F1], up 9.6% [K1]. "
        "Nike operates in 4 segments [C1]. Demand was strong in China [C1]. "
        "Gross margin was 43.5%."
    )
    split = {
        "claims": [
            {
                "quote": "Nike's FY2023 revenue was $53.0 billion [F1]",
                "kind": "numeric",
                "refs": ["F1"],
                "core": True,
            },
            {"quote": "up 9.6% [K1]", "kind": "comparative", "refs": ["K1"]},
            {"quote": "Nike operates in 4 segments [C1]", "kind": "narrative", "refs": ["C1"]},
            {"quote": "Demand was strong in China [C1]", "kind": "narrative", "refs": ["C1"]},
        ]
    }
    llm = ScriptedLLM({"_Split": [split], "_Entail": [{"verdicts": ["yes", "no"]}]})
    meter = CostMeter()
    v = verify(answer, "What was Nike's FY2023 revenue?", _evidence(), llm, "m", meter)
    by = {c.text: c for c in v.claims}
    assert by["Nike's FY2023 revenue was $53.0 billion [F1]"].status == "corrected"
    assert by["up 9.6% [K1]"].status == "verified"
    assert by["Nike operates in 4 segments [C1]"].status == "verified"
    china = by["Demand was strong in China [C1]"]
    assert china.status == "unsupported" and china.warning
    assert "$51.2 billion [F1]" in v.answer and "$53.0" not in v.answer
    assert f"Demand was strong in China [C1] {WARN}" in v.answer
    assert f"43.5% {WARN}" in v.answer  # never claimed, so swept
    assert not v.core_failed
    assert llm.calls == ["_Split", "_Entail"]  # entailment batched in one call
    Answer(
        answer=v.answer,
        route="numeric",
        claims=v.claims,
        citations=list(_evidence().citations.values()),
        facts=list(_evidence().facts.values()),
        calculations=list(_evidence().calcs.values()),
    )


def test_verify_unclear_keeps_answer_contradiction_fails() -> None:
    split = {
        "claims": [
            {"quote": "Nike sells shoes [C1]", "kind": "narrative", "refs": ["C1"], "core": True}
        ]
    }
    llm = ScriptedLLM({"_Split": [split], "_Entail": [None]})  # parse failure → unclear
    v = verify("Nike sells shoes [C1].", "q", _evidence(), llm, "m", CostMeter())
    assert not v.core_failed and v.claims[0].status == "unsupported" and v.claims[0].warning
    assert "entailment: unclear" in (v.claims[0].note or "")
    llm = ScriptedLLM({"_Split": [split], "_Entail": [{"verdicts": ["no"]}]})
    assert verify("Nike sells shoes [C1].", "q", _evidence(), llm, "m", CostMeter()).core_failed


def test_uncheckable_core_number_fails() -> None:
    split = {"claims": [{"quote": "Margin was 44.1%", "kind": "numeric", "core": True}]}
    v = verify(
        "Margin was 44.1%.",
        "q",
        _evidence(),
        ScriptedLLM({"_Split": [split], "_Entail": []}),
        "m",
        CostMeter(),
    )
    assert v.core_failed


# --- regressions from self-review --------------------------------------------------


def test_small_bare_number_never_matches_a_big_fact() -> None:
    ev = _evidence()
    ev.facts["F3"] = _fact("F3", "4100000000")
    st, ids, _, _ = check_numeric("Nike has 4 regions", [], ev)
    assert st == "unverified" and ids == []
    st, _, _, _ = check_numeric("Nike has 4 regions [F3]", ["F3"], ev)
    assert st != "verified"  # 1 significant digit: no unit guessing even when cited


def test_ambiguous_correction_is_not_applied() -> None:
    ev = _evidence()
    # a wrong percentage citing both a fact and a calculation: corrected only from K1
    st, _, corr, _ = check_numeric("revenue $51.2 billion [F1], up 12% [K1]", ["F1", "K1"], ev)
    assert (
        st == "corrected" and corr == "revenue $51.2 billion [F1], up 10% [K1]"
    )  # written precision
    # a wrong amount citing two facts: ambiguous, so ⚠ instead of a guess
    st, _, corr, _ = check_numeric("revenue was $60.0 billion [F1][F2]", ["F1", "F2"], ev)
    assert st == "unverified" and corr is None


@pytest.mark.parametrize(
    "text",
    [
        "See the 10-K and Form 8-K.",
        "Discussed in Item 7 and Note 12, page 45.",
        "As of December 31, 2022 and May 28.",
        "Part II, Section 3.",
    ],
)
def test_references_and_dates_are_not_quantities(text: str) -> None:
    assert parse_numbers(text) == []
    assert sweep_numbers(text, []) == text


def test_quantities_next_to_references_still_parse() -> None:
    ws = parse_numbers("Item 7 shows revenue of $51.2 billion and 12 stores on May 28.")
    assert [w.text for w in ws] == ["$51.2 billion", "12"]


def test_table_cells_support_claims_with_a_stated_unit() -> None:
    ev = _evidence()
    ev.texts["C2"] = "(In thousands) | Las Vegas Strip Resorts | 3,142,308 | Regional | 1,294,630"
    for claim in ("EBITDAR was $3,142,308 thousand [C2]", "EBITDAR was $3.1 billion [C2]"):
        st, ids, _, _ = check_numeric(claim, ["C2"], ev)
        assert (st, ids) == ("verified", ["C2"]), claim
    st, _, _, _ = check_numeric("EBITDAR was 3% [C2]", ["C2"], ev)
    assert st == "unverified"  # a percent never matches a bare table cell


def test_entailment_sees_facts_and_calculations() -> None:
    ev = _evidence()
    assert "Revenue for 2022-06-01/2023-05-31: 51217000000 USD" in ev.evidence_text("F1")
    assert ev.evidence_text("K1").startswith("Calculation: (51217000000")
    split = {
        "claims": [
            {
                "quote": "Revenue grew [F1][K1]",
                "kind": "narrative",
                "refs": ["F1", "K1"],
                "core": True,
            }
        ]
    }
    llm = ScriptedLLM({"_Split": [split], "_Entail": [{"verdicts": ["yes"]}]})
    v = verify("Revenue grew [F1][K1].", "q", ev, llm, "m", CostMeter())
    assert v.claims[0].status == "verified"


def test_schema_violation_is_a_parse_failure_not_a_crash() -> None:
    from pydantic import ValidationError

    from tieout.llm.anthropic_provider import AnthropicProvider

    class Messages:
        def parse(self, **kw: Any) -> Any:
            Plan.model_validate({"route": "nonsense"})  # raises ValidationError

    class Client:
        messages = Messages()

    out, resp = AnthropicProvider(client=Client()).parse(  # type: ignore[arg-type]
        model="claude-haiku-5-5", system="s", user="u", schema=Plan
    )
    assert out is None and resp.stop_reason == "schema_violation"
    with pytest.raises(ValidationError):
        Plan.model_validate({"route": "nonsense"})


def test_too_many_facts_falls_back() -> None:
    facts = [
        FactRequest(name=f"f{i}", entity="Nike", concept="Revenue", period=f"FY{2010 + i}")
        for i in range(13)
    ]
    with pytest.raises(PlanError):
        validate(Plan(route="multi_period", facts=facts))
    assert len(validate(Plan(route="multi_period", facts=facts[:9])).facts) == 9
    many = Plan(route="narrative", sub_questions=[str(i) for i in range(7)])
    assert len(validate(many).sub_questions) == 4


def test_dates_durations_and_formula_constants_are_never_corrected() -> None:
    ev = _evidence()
    ev.facts["F3"] = _fact("F3", "87896000000")
    for claim in (
        "Total assets were $87,896 million at 12/31/2017 [F3]",
        "Total assets at 2017-12-31: $87,896 million [F3]",
        "Growth: [K1] = 9.6, computed as (a − b) / b × 100",
    ):
        st, _, corr, _ = check_numeric(claim, ["F3", "K1"] if "K1" in claim else ["F3"], ev)
        assert corr is None and st == "verified", claim
    assert parse_numbers("The 3-year average over 4 quarters") == []


def test_threshold_is_flagged_not_rewritten() -> None:
    st, _, corr, _ = check_numeric("That is below 1.0 [K1]", ["K1"], _evidence())
    assert st == "unverified" and corr is None


def test_numeric_claim_without_amounts_is_checked_as_text() -> None:
    split = {
        "claims": [
            {
                "quote": "The 3-year average margin rose [C1]",
                "kind": "comparative",
                "refs": ["C1"],
                "core": True,
            }
        ]
    }
    llm = ScriptedLLM({"_Split": [split], "_Entail": [{"verdicts": ["yes"]}]})
    v = verify("The 3-year average margin rose [C1].", "q", _evidence(), llm, "m", CostMeter())
    assert v.claims[0].kind == "narrative" and v.claims[0].status == "verified"


def test_uncited_reasoning_is_labelled_not_warned() -> None:
    text = "Gross margin is not meaningful for a bank. Revenue was 51.2 billion [F1]."
    split = {
        "claims": [
            {
                "quote": "Gross margin is not meaningful for a bank",
                "kind": "narrative",
                "refs": [],
                "core": False,
            },
            {
                "quote": "Revenue was 51.2 billion [F1]",
                "kind": "numeric",
                "refs": ["F1"],
                "core": True,
            },
        ]
    }
    llm = ScriptedLLM({"_Split": [split], "_Entail": []})  # no entailment call needed
    v = verify(text, "q", _evidence(), llm, "m", CostMeter())
    assert v.claims[0].status == "reasoning" and not v.claims[0].warning
    assert WARN not in v.answer and v.info["reasoning"] == 1


def test_uncited_claim_with_a_number_still_warns() -> None:
    split = {
        "claims": [
            {
                "quote": "Margins are about 12% in the industry",
                "kind": "narrative",
                "refs": [],
                "core": False,
            }
        ]
    }
    llm = ScriptedLLM({"_Split": [split], "_Entail": [{"verdicts": ["unclear"]}]})
    v = verify("Margins are about 12% in the industry.", "q", _evidence(), llm, "m", CostMeter())
    assert v.claims[0].status == "unsupported" and "12% ⚠" in v.answer


def test_sweep_accepts_a_number_equal_to_a_fact_cited_in_the_sentence() -> None:
    ev = _evidence()
    s = sweep_numbers(
        "Revenue was $51.2 billion (equivalent to $51,217,000,000) [F1]. "
        "Costs were $51,217,000,000.",
        [],
        ev,
    )
    assert s.count(WARN) == 1 and s.endswith("$51,217,000,000 ⚠.")


def test_contract_rejects_cited_reasoning() -> None:
    with pytest.raises(ValueError):
        Answer(
            answer="x",
            route="narrative",
            claims=[Claim(text="x", kind="narrative", status="reasoning", checked_against=["C1"])],
            citations=[Citation(id="C1", document="d", page=0)],
        )


def test_values_with_day_or_point_units_are_quantities() -> None:
    got = [w.text for w in parse_numbers("DPO was 93.86 days, DSO 45 days, up 50 basis points")]
    assert got == ["93.86", "45", "50"]
    assert parse_numbers("a 3-year average over 4 quarters and a 12-month period") == []
    assert parse_numbers("The excerpts do not include the FY2021 10-Ks or 10-Qs") == []


def test_sweep_covers_number_at_start_of_verified_claim() -> None:
    from tieout.verify.verifier import sweep_numbers

    text = "Costs rose, plus $257 million of severance charges [C8]. Other $9 million."
    out = sweep_numbers(text, ["$257 million of severance charges [C8]"])
    assert "$257 million of severance" in out and "$257 million ⚠" not in out
    assert "$9 million ⚠" in out  # uncovered numbers still get the warning


def test_an_input_of_a_cited_calculation_is_never_corrected_to_its_result() -> None:
    k = CalcRef(
        id="K1",
        expression="a - b",
        formula="1093000000 - 1874000000 = -781000000",
        result=Decimal("-781000000"),
    )
    ev = Evidence(calcs={"K1": k})
    st, ids, corr, note = check_numeric("to $1,093 million at July 29", ["K1"], ev)
    assert (st, ids, corr) == ("verified", ["K1"], None) and "input of K1" in note
    st, _, corr, _ = check_numeric("to $1,500 million at July 29", ["K1"], ev)
    assert st == "corrected" and corr is not None  # not an input: the old rule applies


def test_a_company_called_3m_is_not_three_million() -> None:
    got = [
        w.value for w in parse_numbers("3M's FY2018 capex was $1,577 million; 3M Company paid $3M.")
    ]
    assert got == [Decimal("1577000000"), Decimal("3000000")]


def test_hyphen_after_a_letter_is_a_name_not_a_minus_sign() -> None:
    """ADR 0072: "COVID-19" was read as -19 and got a ⚠."""
    assert parse_numbers("sales recovered after COVID-19 eased") == []
    assert parse_numbers("registered on Form S-8") == []
    tier = parse_numbers("a Tier-1 capital ratio of 12.5%")
    assert [str(w.value) for w in tier] == ["12.5"]
    assert [str(w.value) for w in parse_numbers("a change of -12.8%")] == ["-12.8"]


def test_rewrite_never_adds_decimals_the_target_lacks() -> None:
    """A draft's -12.760763% corrected to K2 = -12.8 reads -12.8%, not -12.800000%."""
    w = parse_numbers("a change of -12.760763%")[0]
    assert rewrite(w, Decimal("-12.8")) == "-12.8%"
    w = parse_numbers("$4,506.25 million")[0]
    assert rewrite(w, Decimal("4506000000.000000")) == "$4,506 million"
    w = parse_numbers("$51.2 billion")[0]
    assert rewrite(w, Decimal("51217000000")) == "$51.2 billion"
