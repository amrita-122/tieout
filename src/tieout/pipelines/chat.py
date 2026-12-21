"""Chat-agent pipeline (ablation row "chat agent"; POST /ask when `ask_config` selects it).

    router (advice / out of scope only) → chat agent (agents/chat.py) → verified answer

Same retrieval, facts and verifier as the plain stack (pipelines/verified.py,
configs/facts_verifier_final.yaml); the agent chooses the lookups instead of the router's
plan. The router still runs first, so its advice and out-of-scope routes stay in place as
the second layer behind the input guardrail (ADR 0046).
"""

from __future__ import annotations

import time
from typing import Any, cast

from tieout.agents.chat import ChatCaps, ToolBox, run_chat, system_prompt
from tieout.agents.loop import TeeMeter
from tieout.agents.tools import FilingTools, Ledger
from tieout.guard.sanitize import sanitize_output
from tieout.llm.base import CostMeter, ToolUseProvider
from tieout.obs import trace
from tieout.pipelines.naive import PipelineResult
from tieout.pipelines.router import OUT_OF_SCOPE, REFUSAL, Plan, route
from tieout.pipelines.verified import NOT_FOUND, VerifiedPipeline
from tieout.retrieval.fusion import rrf
from tieout.verify.contract import Answer
from tieout.verify.verifier import Evidence, Verified, verify


class ChatPipeline(VerifiedPipeline):
    def __init__(self, cfg: dict[str, Any], *args: Any, **kw: Any) -> None:
        super().__init__(cfg, *args, **kw)
        self.agent_cfg: dict[str, Any] = cfg.get("agent") or {}
        self.tools = FilingTools(self, policy=self.facts_cfg.get("policy", "original"))

    def caps(self) -> ChatCaps:
        a = self.agent_cfg
        return ChatCaps(
            max_tool_calls=int(a.get("max_tool_calls", 6)),
            max_tokens=int(a.get("max_tokens", 80_000)),
            budget_usd=float(a.get("budget_usd", 0.05)),
            timeout_s=float(a.get("timeout_s", 90)),
            retries=int(a.get("retries", 1)),
        )

    def _run(self, question: str) -> PipelineResult:
        gc = self.cfg["generation"]
        t0 = time.perf_counter()
        with trace.span("route", input=question) as sp:
            plan, rinfo = (
                route(
                    question,
                    self.llm,
                    self.router_cfg.get("model", gc["model"]),
                    self.meter,
                    municipal=self.municipal(question),
                )
                if self.router_cfg.get("enabled")
                else (Plan(route="narrative"), {})
            )
            sp.update(output=plan.route)
        info: dict[str, Any] = {"route": plan.route, "plan": plan.model_dump(), **rinfo}
        t1 = time.perf_counter()
        if plan.route in ("advice", "out_of_scope"):
            text = REFUSAL if plan.route == "advice" else OUT_OF_SCOPE
            ans = Answer(answer=text, route=plan.route, abstained=True)
            info["answer"] = ans.model_dump(mode="json")
            return PipelineResult(
                answer=text,
                retrieved=[],
                latency_s=t1 - t0,
                stage_latency_s={"route": t1 - t0},
                refused=plan.route == "advice",
                info=info,
            )

        muni = self.municipal(question)
        info["municipal"] = muni
        caps = self.caps()
        meter = TeeMeter(parent=self.meter)
        ledger = Ledger()
        cc = self.cfg.get("context") or {}
        box = ToolBox(
            self.tools,
            ledger,
            meter,
            k=int(cc.get("k", 8)),
            budget_tokens=int(cc.get("budget_tokens", 6000)),
            forced=self.force_chunks,
        )
        vmodel = self.ver_cfg.get("model", gc["model"])

        def check(draft: str, ev: Evidence, m: CostMeter) -> Verified:
            return verify(
                draft,
                question,
                ev,
                self.llm,
                vmodel,
                m,
                entail_model=self.ver_cfg.get("entail_model", vmodel),
            )

        res = run_chat(
            question,
            llm=cast(ToolUseProvider, self.llm),
            model=gc["model"],
            system=system_prompt(
                list(self.tools.entities.values()), caps.max_tool_calls, municipal=muni
            ),
            box=box,
            verify=check,
            caps=caps,
            meter=meter,
            max_tokens=gc.get("max_tokens", 8192),
            effort=gc.get("effort"),
            municipal=muni,
        )
        v = res.verified
        abstained = res.outcome == "abstained" or v is None
        if abstained or v is None:
            final = NOT_FOUND + " Searched: " + ("; ".join(ledger.searched) or "nothing") + "."
        else:
            final = v.answer
        if self.sanitize:
            final = sanitize_output(final)
        ev = ledger.evidence
        ans = Answer(
            answer=final,
            route=plan.route,
            claims=[] if abstained or v is None else v.claims,
            citations=list(ev.citations.values()),
            facts=list(ev.facts.values()),
            calculations=list(ev.calcs.values()),
            abstained=abstained,
            searched=ledger.searched,
        )
        info["answer"] = ans.model_dump(mode="json")
        info["draft"] = res.first_draft or ""
        info["agent"] = {
            "outcome": res.outcome,
            "stop_reason": res.stop_reason,
            "capped": res.capped,
            "tool_calls": res.tool_calls,
            "attempts": res.attempts,
            "steps": res.steps,
            "log": res.log,
            "tokens": res.tokens,
            "cost_usd": round(res.cost_usd, 6),
        }
        if v is not None:
            info["verifier"] = {**v.info, "retries": res.attempts - 1}
        # every excerpt the model saw, best first across its searches (for the metrics)
        shown = [r for r in rrf(ledger.ranked) if r.chunk_id in ledger.chunk_ids]
        t2 = time.perf_counter()
        return PipelineResult(
            answer=final,
            retrieved=shown,
            latency_s=t2 - t0,
            stage_latency_s={"route": t1 - t0, "agent": t2 - t1},
            info=info,
        )
