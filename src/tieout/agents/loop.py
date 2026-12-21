"""Bounded verify-or-retry loop as a LangGraph graph (BRIEF.md › Agents › Change investigator).

    plan → retrieve → draft → verify → decide ─┬─ done (verified / unverified)
      ▲                                         ├─ retry → plan (rewrite queries)
      └─────────────────────────────────────────┘└─ give up (unexplained)

The graph only decides *what to retrieve next and when to stop*; numbers come from
facts and the calculator, and every draft goes through the claim verifier. The node
functions are supplied by the caller (`LoopNodes`), so the change investigator and the
FinanceBench adapter share one loop. Caps (ADR 0005): retries, a dollar budget per run
(tracked on a private meter, so concurrent runs don't share it), and a wall-clock
timeout checked before every model step. The tools behind the nodes are read-only.

`max_retries = 0` is the plain pipeline: the same nodes, run once (ADR 0036).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph

from tieout.llm.base import CostMeter, Usage
from tieout.verify.verifier import WARN, Evidence, Verified


@dataclass
class Caps:
    max_retries: int = 2
    budget_usd: float = 0.05  # per run (one change, or one question)
    timeout_s: float = 90.0


@dataclass
class TeeMeter(CostMeter):
    """Records usage locally (for the per-run budget) and forwards it to a parent meter."""

    parent: CostMeter | None = field(default=None, repr=False)

    def add(self, stage: str, usage: Usage) -> None:
        super().add(stage, usage)
        if self.parent is not None:
            self.parent.add(stage, usage)


@dataclass
class Retrieval:
    evidence: Evidence
    prompt: str  # the <facts> block + <document> excerpts + the task
    info: dict[str, Any] = field(default_factory=dict)
    searched: list[str] = field(default_factory=list)


class LoopNodes(Protocol):
    def plan(self, attempt: int, previous: list[str], feedback: str, meter: CostMeter) -> list[str]:
        """Queries to search for; on a retry, rewritten from the previous ones + feedback."""
        ...

    def retrieve(self, queries: list[str], meter: CostMeter) -> Retrieval: ...

    def draft(self, r: Retrieval, feedback: str, meter: CostMeter) -> str: ...

    def verify(self, draft: str, r: Retrieval, meter: CostMeter) -> Verified: ...


class LoopState(TypedDict, total=False):
    attempt: int
    queries: list[str]
    history: list[list[str]]
    retrieval: Retrieval
    draft: str
    verified: Verified | None
    feedback: str
    outcome: str  # verified | unverified | unexplained
    stop_reason: str  # passed | warnings_after_retries | core_failed | budget | timeout | no_answer
    steps: list[str]


@dataclass
class LoopResult:
    outcome: str
    stop_reason: str
    attempts: int
    verified: Verified | None
    draft: str | None
    retrieval: Retrieval | None
    queries: list[list[str]]
    steps: list[str]
    cost_usd: float
    latency_s: float
    extra: dict[str, Any] = field(default_factory=dict)  # node-specific trace (e.g. stop reasons)


NO_ANSWER = "NO_EXPLANATION"
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def failed_claims_feedback(v: Verified) -> str:
    bad = [c for c in v.claims if c.status in ("unsupported", "unverified")]
    lines = [f"- {c.text} ({c.note or c.status})" for c in bad]
    if not lines:  # only the final sweep flagged numbers (ADR 0072)
        lines = [
            f"- {sent.strip()} (a number here is not stated by any fact or cited excerpt;"
            " cite one that states it, or leave the number out)"
            for sent in _SENTENCE.split(v.answer)
            if WARN in sent
        ]
    return "\n".join(lines)


def no_answer(draft: str) -> bool:
    """An empty draft counts as no answer: with no claims, it would otherwise pass."""
    d = draft.strip()
    return not d or d.startswith(NO_ANSWER)


def passed(v: Verified) -> bool:
    """✓: the core claim holds, no claim carries a ⚠, and the shown text has no ⚠.

    The final sweep can put ⚠ on a number the claim splitter never extracted (often in
    a hedging sentence); such a line is ⚠, not ✓ (ADR 0072).
    """
    return not v.core_failed and not any(c.warning for c in v.claims) and WARN not in v.answer


def build_loop(nodes: LoopNodes, caps: Caps, meter: TeeMeter, t0: float) -> Any:
    def over(state: LoopState) -> str | None:
        if time.perf_counter() - t0 > caps.timeout_s:
            return "timeout"
        if meter.total_usd() > caps.budget_usd:
            return "budget"
        return None

    def plan(state: LoopState) -> LoopState:
        if (why := over(state)) is not None:
            return {"outcome": "unexplained", "stop_reason": why}
        a = state.get("attempt", 0)
        q = nodes.plan(a, state.get("queries", []), state.get("feedback", ""), meter)
        return {
            "queries": q,
            "history": [*state.get("history", []), q],
            "steps": [*state.get("steps", []), f"plan#{a}"],
        }

    def retrieve(state: LoopState) -> LoopState:
        r = nodes.retrieve(state["queries"], meter)
        return {"retrieval": r, "verified": None, "steps": [*state["steps"], "retrieve"]}

    def draft(state: LoopState) -> LoopState:
        if (why := over(state)) is not None:
            return {"outcome": "unexplained", "stop_reason": why}
        d = nodes.draft(state["retrieval"], state.get("feedback", ""), meter)
        return {"draft": d, "steps": [*state["steps"], "draft"]}

    def verify(state: LoopState) -> LoopState:
        if (why := over(state)) is not None:
            return {"outcome": "unexplained", "stop_reason": why}
        if no_answer(state["draft"]):
            return {"steps": [*state["steps"], "verify(skipped: no answer)"]}
        v = nodes.verify(state["draft"], state["retrieval"], meter)
        return {"verified": v, "steps": [*state["steps"], "verify"]}

    def decide(state: LoopState) -> LoopState:
        v = state.get("verified")
        a = state.get("attempt", 0)
        none = no_answer(state["draft"])
        if v is not None and not none and passed(v):
            return {"outcome": "verified", "stop_reason": "passed"}
        if a < caps.max_retries and over(state) is None:
            fb = (
                "The excerpts did not explain the change."
                if none or v is None
                else failed_claims_feedback(v)
            )
            return {"attempt": a + 1, "feedback": fb, "steps": [*state["steps"], "retry"]}
        if v is not None and not none and not v.core_failed:
            return {"outcome": "unverified", "stop_reason": "warnings_after_retries"}
        reason = over(state) or ("no_answer" if none else "core_failed")
        return {"outcome": "unexplained", "stop_reason": reason}

    def stopped(state: LoopState) -> str:
        return "end" if state.get("outcome") else "go"

    g = StateGraph(LoopState)
    g.add_node("plan", plan)
    g.add_node("retrieve", retrieve)
    g.add_node("draft", draft)
    g.add_node("verify", verify)
    g.add_node("decide", decide)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", stopped, {"end": END, "go": "retrieve"})
    g.add_edge("retrieve", "draft")
    g.add_conditional_edges("draft", stopped, {"end": END, "go": "verify"})
    g.add_conditional_edges("verify", stopped, {"end": END, "go": "decide"})
    g.add_conditional_edges("decide", stopped, {"end": END, "go": "plan"})
    return g.compile()


def run_loop(nodes: LoopNodes, caps: Caps, parent: CostMeter | None = None) -> LoopResult:
    t0 = time.perf_counter()
    meter = TeeMeter(parent=parent)
    graph = build_loop(nodes, caps, meter, t0)
    # each attempt is ≤ 5 node visits; the limit is a backstop, the caps stop it first
    final: LoopState = graph.invoke(
        {"attempt": 0, "steps": []}, config={"recursion_limit": 5 * (caps.max_retries + 1) + 5}
    )
    return LoopResult(
        outcome=final.get("outcome", "unexplained"),
        stop_reason=final.get("stop_reason", "unknown"),
        attempts=final.get("attempt", 0) + 1,
        verified=final.get("verified"),
        draft=final.get("draft"),
        retrieval=final.get("retrieval"),
        queries=final.get("history", []),
        steps=final.get("steps", []),
        cost_usd=meter.total_usd(),
        latency_s=time.perf_counter() - t0,
    )
