"""Bounded verify-or-retry loop (agents/loop.py), with scripted nodes (no API calls)."""

import time
from dataclasses import dataclass, field

from tieout.agents.loop import NO_ANSWER, Caps, Retrieval, run_loop
from tieout.llm.base import CostMeter, Usage
from tieout.verify.contract import Claim
from tieout.verify.verifier import Evidence, Verified

OK = Claim(text="Sales rose on demand [C1].", kind="narrative", status="verified")
WARN = Claim(text="Margins fell [C1].", kind="narrative", status="unsupported", warning=True)


def verdict(*claims: Claim, core_failed: bool = False) -> Verified:
    return Verified("x", list(claims), core_failed, [])


@dataclass
class Script:
    verdicts: list[Verified]
    drafts: list[str] = field(default_factory=list)
    cost_per_call: float = 0.001
    sleep_s: float = 0.0
    calls: list[str] = field(default_factory=list)
    feedback_seen: list[str] = field(default_factory=list)

    def _spend(self, meter: CostMeter, stage: str) -> None:
        meter.add(stage, Usage(model="m", cost_usd=self.cost_per_call))

    def plan(self, attempt: int, previous: list[str], feedback: str, meter: CostMeter) -> list[str]:
        self.calls.append(f"plan{attempt}")
        self.feedback_seen.append(feedback)
        self._spend(meter, "plan")
        return [f"q{attempt}"]

    def retrieve(self, queries: list[str], meter: CostMeter) -> Retrieval:
        self.calls.append("retrieve")
        return Retrieval(Evidence(), "prompt")

    def draft(self, r: Retrieval, feedback: str, meter: CostMeter) -> str:
        self.calls.append("draft")
        self._spend(meter, "draft")
        time.sleep(self.sleep_s)
        return self.drafts.pop(0) if self.drafts else "An explanation [C1]."

    def verify(self, draft: str, r: Retrieval, meter: CostMeter) -> Verified:
        self.calls.append("verify")
        self._spend(meter, "verify")
        return self.verdicts.pop(0)


def test_passes_first_time() -> None:
    s = Script([verdict(OK)])
    parent = CostMeter()
    r = run_loop(s, Caps(max_retries=2), parent)
    assert (r.outcome, r.stop_reason, r.attempts) == ("verified", "passed", 1)
    assert s.calls == ["plan0", "retrieve", "draft", "verify"]
    assert abs(parent.total_usd() - r.cost_usd) < 1e-12  # forwarded to the run's meter


def test_fails_then_retries_with_feedback_and_passes() -> None:
    s = Script([verdict(OK, WARN), verdict(OK)])
    r = run_loop(s, Caps(max_retries=2))
    assert (r.outcome, r.attempts) == ("verified", 2)
    assert r.queries == [["q0"], ["q1"]]
    assert "Margins fell" in s.feedback_seen[1]  # rewrite sees the failed claim


def test_cap_reached_with_warnings_is_unverified() -> None:
    s = Script([verdict(OK, WARN)] * 3)
    r = run_loop(s, Caps(max_retries=2))
    assert (r.outcome, r.stop_reason, r.attempts) == ("unverified", "warnings_after_retries", 3)


def test_core_failure_after_cap_is_unexplained() -> None:
    s = Script([verdict(WARN, core_failed=True)] * 3)
    r = run_loop(s, Caps(max_retries=2))
    assert (r.outcome, r.stop_reason) == ("unexplained", "core_failed")


def test_plain_mode_runs_once() -> None:
    s = Script([verdict(OK, WARN)])
    r = run_loop(s, Caps(max_retries=0))
    assert (r.outcome, r.attempts) == ("unverified", 1)
    assert s.calls.count("draft") == 1


def test_no_explanation_skips_verify_and_does_not_reuse_old_verdict() -> None:
    s = Script([verdict(OK, WARN)], drafts=["An explanation [C1].", NO_ANSWER])
    r = run_loop(s, Caps(max_retries=1))
    assert (r.outcome, r.stop_reason) == ("unexplained", "no_answer")
    assert s.calls.count("verify") == 1


def test_budget_cap_stops_the_loop() -> None:
    s = Script([verdict(WARN, core_failed=True)] * 3, cost_per_call=0.02)
    r = run_loop(s, Caps(max_retries=2, budget_usd=0.05))
    assert (r.outcome, r.stop_reason) == ("unexplained", "budget")
    assert r.attempts < 3


def test_timeout_is_honoured() -> None:
    s = Script([verdict(WARN, core_failed=True)] * 3, sleep_s=0.05)
    r = run_loop(s, Caps(max_retries=2, timeout_s=0.03))
    assert (r.outcome, r.stop_reason) == ("unexplained", "timeout")
    assert s.calls.count("draft") == 1


def test_empty_draft_is_no_answer_not_verified() -> None:
    from tieout.agents.loop import no_answer

    assert no_answer("") and no_answer("  \n") and no_answer("NO_EXPLANATION")
    assert not no_answer("Revenue rose [C1].")


def test_empty_drafts_end_unexplained_even_if_verifier_would_pass() -> None:
    s = Script([verdict()] * 3, drafts=["", " ", ""])  # zero claims would "pass"
    r = run_loop(s, Caps(max_retries=2))
    assert (r.outcome, r.stop_reason, r.attempts) == ("unexplained", "no_answer", 3)
    assert "verify" not in s.calls


def test_sweep_warning_in_text_is_not_a_pass_and_feeds_back_the_sentence() -> None:
    """ADR 0072: every claim verified, but the sweep flagged a number the splitter missed."""
    swept = Verified(
        "Sales rose on demand [C1]. The excerpts do not say how much of the $304,000,000 ⚠ "
        "was due to price.",
        [OK],
        False,
        [],
    )
    s = Script([swept, verdict(OK)])
    r = run_loop(s, Caps(max_retries=2))
    assert (r.outcome, r.attempts) == ("verified", 2)
    assert "$304,000,000 ⚠" in s.feedback_seen[1] and "Sales rose" not in s.feedback_seen[1]


def test_sweep_warning_left_after_cap_is_unverified() -> None:
    swept = Verified("Up 3 ⚠ points [C1].", [OK], False, [])
    r = run_loop(Script([swept] * 3), Caps(max_retries=2))
    assert (r.outcome, r.stop_reason) == ("unverified", "warnings_after_retries")
