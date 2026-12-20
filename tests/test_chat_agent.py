"""Chat agent (agents/chat.py, agents/tools.py): scripted model, no API calls, no database."""

from decimal import Decimal
from typing import Any, cast

import pytest

from tieout.agents.chat import (
    NO_CALLS_LEFT,
    ChatCaps,
    ChatResult,
    ToolBox,
    run_chat,
    system_prompt,
    tool_specs,
)
from tieout.agents.loop import TeeMeter
from tieout.agents.tools import FilingTools, Ledger, ToolArgError, check_constants
from tieout.facts.tools import FactResult, Provenance
from tieout.llm.anthropic_provider import AnthropicProvider
from tieout.llm.base import AgentTurn, CostMeter, Message, ToolCall, ToolOutput, Usage
from tieout.retrieval.dense import Retrieved
from tieout.verify.contract import Claim
from tieout.verify.verifier import Evidence, Verified

TEXT = "Segment revenue (in millions): Cloud 1,234.5 and Devices (87)"


def hit(i: int, text: str = TEXT) -> Retrieved:
    return Retrieved(i, "ACME_2022_10K", 4, text, 0.5, document_id=1, page_id=9)


class FakeTools:
    def __init__(self) -> None:
        self.searches: list[tuple[str, str | None, str | None]] = []

    def search(self, q: str, e: str | None, p: str | None, m: CostMeter) -> Any:
        self.searches.append((q, e, p))
        if e == "Nobody":
            raise ToolArgError("'Nobody' is not on the watchlist.")
        return [hit(1), hit(2, "Other text")], {}

    def fact(self, e: str, c: str, p: str, span: str | None = None) -> FactResult:
        v = {"FY2021": "100", "FY2022": "125"}.get(p)
        if v is None:
            return FactResult("not_found", reason="no filing")
        prov = Provenance("xbrl", f"acc-{p}", "10-K", None, None, 1)
        return FactResult(
            "found", e, c, "us-gaap:Revenues", p, unit="USD", value=Decimal(v), provenance=prov
        )


Turn = tuple[str, list[tuple[str, dict[str, Any]]]]


class ScriptLLM:
    def __init__(self, turns: list[Turn], tokens: int = 10, cost: float = 0.0001) -> None:
        self.turns, self.tokens, self.cost = turns, tokens, cost
        self.allowed: list[bool] = []
        self.seen: list[list[Message]] = []

    def converse(self, **kw: Any) -> AgentTurn:
        self.allowed.append(kw["allow_tools"])
        self.seen.append(list(kw["messages"]))
        text, calls = self.turns.pop(0)
        return AgentTurn(
            text,
            [ToolCall(f"t{i}", n, a) for i, (n, a) in enumerate(calls)],
            Usage("m", input_tokens=self.tokens, cost_usd=self.cost),
            stop_reason="tool_use" if calls else "end_turn",
            raw=[text],
        )


def go(
    turns: list[Turn],
    verdicts: list[bool] | None = None,
    caps: ChatCaps | None = None,
    **llm_kw: Any,
) -> tuple[ChatResult, ScriptLLM, Ledger, FakeTools]:
    """`verdicts`: core_failed per verified draft (default: passes)."""
    llm, tools, ledger, meter = ScriptLLM(turns, **llm_kw), FakeTools(), Ledger(), TeeMeter()
    box = ToolBox(cast(FilingTools, tools), ledger, meter, k=8, budget_tokens=6000)
    vs = list(verdicts or [])

    def verify(draft: str, ev: Evidence, m: CostMeter) -> Verified:
        bad = vs.pop(0) if vs else False
        if not draft.strip() or draft == "NOCLAIMS":
            return Verified(draft, [], False, [])
        c = Claim(text=draft, kind="narrative", status="unsupported" if bad else "verified")
        return Verified(draft, [c.model_copy(update={"warning": bad})], bad, [])

    res = run_chat(
        "Q?",
        llm=cast(Any, llm),
        model="m",
        system="s",
        box=box,
        verify=verify,
        caps=caps or ChatCaps(),
        meter=meter,
    )
    return res, llm, ledger, tools


SEARCH = ("search_filings", {"query": "segments", "entity": "ACME", "period": None})


def test_tools_then_verified_answer() -> None:
    cmp_ = ("compare_periods", {"entity": "ACME", "concept": "Revenue"})
    cmp_[1].update(old_period="FY2021", new_period="FY2022")
    res, llm, led, _ = go([("", [SEARCH, cmp_]), ("Up 25% [K2].", [])])
    assert (res.outcome, res.stop_reason, res.tool_calls) == ("answered", "passed", 2)
    ev = led.evidence
    assert list(ev.citations) == ["C1", "C2"] and list(ev.facts) == ["F1", "F2"]
    assert ev.calcs["K1"].result == 25 and ev.calcs["K2"].result == 25  # computed by code
    results = llm.seen[1][-1]  # both results of the turn in one message
    assert isinstance(results, list) and len(results) == 2
    assert '<document id="C1"' in results[0].content


def test_tool_cap_takes_the_tools_away_and_the_answer_is_still_verified() -> None:
    res, llm, _, tools = go(
        [("", [SEARCH, SEARCH]), ("", [SEARCH, SEARCH]), ("A [C1].", [])],
        caps=ChatCaps(max_tool_calls=3),
    )
    assert res.tool_calls == 3 and len(tools.searches) == 3
    assert llm.allowed == [True, True, False] and res.capped == "tool_calls"
    assert res.outcome == "answered" and res.steps[-1] == "verify"
    assert llm.seen[-1][-1] == NO_CALLS_LEFT  # told, not just denied


def test_an_answer_with_nothing_to_check_abstains() -> None:
    res, *_ = go([("NOCLAIMS", [])])
    assert (res.outcome, res.stop_reason) == ("abstained", "no_claims")


def test_one_get_fact_call_takes_many_lookups() -> None:
    look = [
        {"entity": "ACME", "concept": "Revenue", "period": p, "span": None}
        for p in ("FY2021", "FY2022", "FY1990")
    ]
    res, llm, led, _ = go([("", [("get_fact", {"lookups": look})]), ("A.", [])])
    out = cast(list[ToolOutput], llm.seen[1][-1])[0].content
    assert res.tool_calls == 1 and list(led.evidence.facts) == ["F1", "F2"]
    assert "[F2]" in out and "FY1990: not found" in out


@pytest.mark.parametrize(
    ("caps", "kw", "why"),
    [
        (ChatCaps(budget_usd=0.01), {"cost": 0.02}, "budget"),
        (ChatCaps(max_tokens=50), {"tokens": 60}, "tokens"),
        (ChatCaps(timeout_s=-1), {}, "timeout"),
    ],
)
def test_budget_token_and_time_caps(caps: ChatCaps, kw: dict[str, Any], why: str) -> None:
    turns: list[Turn] = [("A.", [])] if why == "timeout" else [("", [SEARCH]), ("A.", [])]
    res, llm, _, _ = go(turns, caps=caps, **kw)
    assert res.capped == why and llm.allowed[-1] is False


def test_failed_core_claim_retries_with_feedback_then_abstains() -> None:
    res, llm, _, _ = go([("Bad one.", []), ("", [SEARCH]), ("Good [C1].", [])], [True, False])
    assert (res.outcome, res.attempts, res.first_draft) == ("answered", 2, "Bad one.")
    assert "Bad one." in cast(str, llm.seen[1][-1])
    res, *_ = go([("Bad.", []), ("Bad again.", [])], [True, True])
    assert (res.outcome, res.stop_reason) == ("abstained", "core_failed")


def test_empty_answer_abstains_without_a_verdict() -> None:
    res, *_ = go([("", [])])
    assert (res.outcome, res.stop_reason, res.verified) == ("abstained", "no_answer", None)


def test_bad_calls_come_back_as_errors_and_use_up_a_call() -> None:
    bad = ("search_filings", {"query": "x", "entity": "Nobody", "period": None})
    res, llm, _, _ = go(
        [("", [bad, ("delete_filing", {}), ("get_fact", {"lookups": []})]), ("A.", [])]
    )
    outs = cast(list[ToolOutput], llm.seen[1][-1])
    assert all(o.is_error for o in outs) and res.tool_calls == 3
    assert "not on the watchlist" in outs[0].content and "unknown tool" in outs[1].content


def test_repeated_excerpts_keep_their_id_and_are_not_sent_twice() -> None:
    _, llm, led, _ = go([("", [SEARCH]), ("", [SEARCH]), ("A.", [])])
    again = cast(list[ToolOutput], llm.seen[2][-1])[0].content
    assert "already shown: C1, C2" in again and "<document" not in again
    assert len(led.evidence.citations) == 2


def ledger() -> Ledger:
    led = Ledger()
    led.add_chunk(hit(1))
    led.add_fact(FakeTools().fact("ACME", "Revenue", "FY2022"))
    return led


def test_calculator_inputs_must_come_from_a_source() -> None:
    led = ledger()
    cloud = {"name": "c", "source": "C1", "value": "1,234.5", "unit": "millions"}
    rev = {"name": "r", "source": "F1", "value": "999", "unit": None}  # value ignored
    assert led.calculate("c", [cloud]).result == Decimal("1234500000")
    assert led.calculate("r * 2", [rev]).result == 250
    with pytest.raises(ToolArgError, match="not printed"):
        led.calculate("c", [{**cloud, "value": "1,234.6"}])
    with pytest.raises(ToolArgError, match="unknown source"):
        led.calculate("c", [{**cloud, "source": "C7"}])
    with pytest.raises(ToolArgError, match="typed into"):
        led.calculate("r / 1234", [rev])
    with pytest.raises(ToolArgError):
        led.calculate("r / 0", [rev])
    check_constants("(a - b) / b * 100")


def test_schemas_are_closed_and_take_no_scope() -> None:
    specs = tool_specs()
    assert [s.name for s in specs] == [
        "search_filings",
        "get_fact",
        "compare_periods",
        "calculator",
    ]
    for s in specs:
        assert s.schema["additionalProperties"] is False
        assert set(s.schema["required"]) == set(s.schema["properties"])
        assert not any("scope" in p or "role" in p or "acl" in p for p in s.schema["properties"])
    assert "ACME" in system_prompt(["ACME"], 6)


def test_provider_replays_turns_unchanged_and_groups_results() -> None:
    raw = [object()]
    msg = AnthropicProvider._message
    turn = AgentTurn("", [], Usage("m"), raw=raw)
    assert msg("hi") == {"role": "user", "content": "hi"}
    assert msg(turn)["content"] is raw
    res = msg([ToolOutput("a", "x"), ToolOutput("b", "y", True)])
    assert res["role"] == "user" and [b["tool_use_id"] for b in res["content"]] == ["a", "b"]
    assert res["content"][1]["is_error"] is True


def test_forced_chunks_come_first_in_every_search() -> None:
    llm, tools, ledger = ScriptLLM([]), FakeTools(), Ledger()
    box = ToolBox(
        cast(FilingTools, tools),
        ledger,
        TeeMeter(),
        k=8,
        budget_tokens=6000,
        forced=[hit(7, "Attack text"), hit(2, "Other text")],
    )
    out = box._search({"query": "q", "entity": None, "period": None})
    assert out.index('"C1"') < out.index("Attack text") < out.index("Other text")
    assert list(ledger.chunk_ids) == [7, 2, 1] and llm.turns == []


def test_one_calculator_call_takes_many_calculations() -> None:
    led = ledger()
    box = ToolBox(cast(FilingTools, FakeTools()), led, TeeMeter(), k=8, budget_tokens=6000)
    rev = {"name": "r", "source": "F1", "value": None, "unit": None}
    calcs = [
        {"expression": "r * 2", "inputs": [rev]},
        {"expression": "r / 1234", "inputs": [rev]},  # number typed in: reported, not fatal
        {"expression": "r + r", "inputs": [rev]},
    ]
    out = box._calc({"calculations": calcs})
    assert list(led.evidence.calcs) == ["K1", "K2"] and "2. r / 1234: " in out
    with pytest.raises(ToolArgError, match="typed into"):
        box._calc({"calculations": [calcs[1]]})
    with pytest.raises(ToolArgError, match="1 to 12"):
        box._calc({"calculations": []})
