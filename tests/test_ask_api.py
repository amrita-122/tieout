"""POST /ask (stage 5): limits, guardrail order, budget, output check, role scopes.
Fakes only: no model calls, no database."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tieout.api import app as A
from tieout.api import session as sess
from tieout.config import get_settings
from tieout.guard.advice import AdviceLabel
from tieout.guard.limits import BudgetExceeded, BudgetMeter, TokenBucket
from tieout.llm.base import LLMResponse, Usage
from tieout.pipelines.naive import PipelineResult
from tieout.pipelines.router import REFUSAL


class FakeLLM:
    def __init__(self) -> None:
        self.advice = False

    def parse(self, **kw: Any) -> tuple[AdviceLabel, LLMResponse]:
        return AdviceLabel(advice=self.advice, reason="r"), LLMResponse(
            "", Usage(model="m", input_tokens=100, output_tokens=10, cost_usd=0.0001)
        )


class FakePipe:
    def __init__(self, f: "FakeFactory", scopes: tuple[str, ...], meter: BudgetMeter) -> None:
        self.f, self.scopes, self.meter = f, scopes, meter

    def run(self, q: str) -> PipelineResult:
        self.f.calls.append((q, self.scopes))
        from tieout.obs import trace

        with trace.span("retrieve"), trace.span("not-a-stage"):
            pass
        with trace.span("verify"):
            pass
        if self.f.mode == "budget":
            self.meter.add("generate", Usage(model="m", input_tokens=10**6))
        text = "You should buy it." if self.f.mode == "advice_out" else "Revenue rose [C1]."
        info = {
            "answer": {
                "claims": [{"text": "Revenue rose"}],
                "citations": [{"id": "C1"}],
                "abstained": False,
            },
            "cache": "hit" if self.f.mode == "hit" else "miss",
        }
        return PipelineResult(answer=text, retrieved=[], latency_s=0.1, info=info)


class FakeFactory:
    def __init__(self) -> None:
        self.llm = FakeLLM()
        self.mode = "ok"
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.modes: list[str] = []

    def guard_model(self) -> str:
        return "m"

    def pipeline(
        self, scopes: tuple[str, ...], meter: BudgetMeter, mode: str = "plain"
    ) -> FakePipe:
        self.modes.append(mode)
        return FakePipe(self, scopes, meter)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, FakeFactory]]:
    f = FakeFactory()
    st = get_settings()
    monkeypatch.setattr(st, "session_secret", "s")
    monkeypatch.setattr(st, "ask_max_chars", 200)
    A.app.dependency_overrides[A.ask_factory] = lambda: f
    A.app.dependency_overrides[A.ask_limiter] = lambda: TokenBucket(0.0001, 100)
    try:
        yield TestClient(A.app), f
    finally:
        A.app.dependency_overrides.clear()


def test_answer_path_and_role_scopes(env: tuple[TestClient, FakeFactory]) -> None:
    c, f = env
    r = c.post("/ask", json={"question": "What was Corning's revenue in 2022?"}).json()
    assert r["answer"] == "Revenue rose [C1]." and r["claims"] and not r["refused"]
    assert f.calls[-1][1] == ("public",)
    c.post("/session/role", json={"role": "internal"})
    c.post("/ask", json={"question": "same?"})
    assert f.calls[-1][1] == sess.ROLE_SCOPES["internal"]  # scopes from the cookie, not the body
    f.mode = "hit"
    assert c.post("/ask", json={"question": "again"}).json()["cached"]


def test_input_limits(env: tuple[TestClient, FakeFactory]) -> None:
    c, f = env
    assert c.post("/ask", json={"question": "   "}).status_code == 422
    assert c.post("/ask", json={"question": "x" * 201}).status_code == 413
    assert f.calls == []


def test_rate_limit_per_ip_and_role(env: tuple[TestClient, FakeFactory]) -> None:
    c, _ = env
    bucket = TokenBucket(0.0001, 2)
    A.app.dependency_overrides[A.ask_limiter] = lambda: bucket
    codes = [c.post("/ask", json={"question": "q"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_guardrail_runs_before_the_pipeline(env: tuple[TestClient, FakeFactory]) -> None:
    c, f = env
    r = c.post("/ask", json={"question": "Should I buy Nike stock?"}).json()
    assert r["refused"] and r["answer"] == REFUSAL and r["guard"] == "input:rules:should_i_trade"
    f.llm.advice = True
    r = c.post("/ask", json={"question": "Is now a good entry point for Netflix?"}).json()
    assert r["refused"] and r["guard"] == "input:classifier:model"
    assert f.calls == []


def test_budget_and_output_check(env: tuple[TestClient, FakeFactory]) -> None:
    c, f = env
    f.mode = "budget"
    r = c.post("/ask", json={"question": "q"}).json()
    assert r["abstained"] and r["guard"] == "budget" and r["answer"] == A.BUDGET_MESSAGE
    f.mode = "advice_out"
    r = c.post("/ask", json={"question": "q"}).json()
    assert (
        r["refused"]
        and r["answer"] == REFUSAL
        and r["claims"] == []
        and r["guard"].startswith("output:")
    )


def test_token_bucket_and_budget_meter() -> None:
    t = [0.0]
    b = TokenBucket(rate=1.0, burst=2, clock=lambda: t[0])
    assert [b.allow("k")[0] for _ in range(3)] == [True, True, False]
    assert b.allow("other")[0]
    t[0] = 1.0
    assert b.allow("k")[0] and not b.allow("k")[0]
    m = BudgetMeter(max_tokens=100)
    m.add("a", Usage(model="m", input_tokens=60))
    with pytest.raises(BudgetExceeded):
        m.add("b", Usage(model="m", input_tokens=50))
    assert m.tokens == 110


def _events(body: str) -> list[tuple[str, Any]]:
    import json

    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(ln.split(": ", 1) for ln in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


SSE = {"accept": "text/event-stream"}


def test_streamed_ask_sends_stage_names_then_the_verified_answer(
    env: tuple[TestClient, FakeFactory],
) -> None:
    c, f = env
    r = c.post("/ask", json={"question": "What drove revenue?"}, headers=SSE)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    ev = _events(r.text)
    assert [e for e, _ in ev] == ["progress", "progress", "progress", "answer", "done"]
    assert [d["stage"] for e, d in ev if e == "progress"] == ["guard", "retrieve", "verify"]
    ans = ev[3][1]
    assert ans["answer"] == "Revenue rose [C1]." and ans["citations"] == [{"id": "C1"}]
    # same body as the JSON form
    j = c.post("/ask", json={"question": "What drove revenue?"}).json()
    assert {k: j[k] for k in ("answer", "claims", "citations", "refused")} == {
        k: ans[k] for k in ("answer", "claims", "citations", "refused")
    }


def test_streamed_ask_keeps_guards_and_limits(env: tuple[TestClient, FakeFactory]) -> None:
    c, f = env
    assert c.post("/ask", json={"question": ""}, headers=SSE).status_code == 422
    ev = _events(c.post("/ask", json={"question": "Should I buy Nike?"}, headers=SSE).text)
    assert ev[-2][0] == "answer" and ev[-2][1]["refused"] and f.calls == []
    f.mode = "advice_out"
    ev = _events(c.post("/ask", json={"question": "Revenue?"}, headers=SSE).text)
    assert ev[-2][1]["answer"] == REFUSAL and ev[-2][1]["guard"].startswith("output:")


def test_mode_picks_the_pipeline_and_is_echoed(env: tuple[TestClient, FakeFactory]) -> None:
    c, f = env
    assert c.post("/ask", json={"question": "q"}).json()["mode"] == "plain"
    assert c.post("/ask", json={"question": "q", "mode": "agent"}).json()["mode"] == "agent"
    assert f.modes == ["plain", "agent"]
    assert c.post("/ask", json={"question": "q", "mode": "anything"}).status_code == 422
    assert f.modes == ["plain", "agent"]
