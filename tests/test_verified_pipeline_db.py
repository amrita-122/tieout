"""VerifiedPipeline end to end on the local DB, offline: scripted LLM, stored vectors.

Needs the stage-2 struct-v1 index and the stage-3 XBRL facts loaded; skips otherwise.
"""

from typing import Any, TypeVar

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from tieout.db import ChunkRow, EntityRow, FactRow, session_factory
from tieout.llm.base import CostMeter, LLMResponse, Usage
from tieout.verify.contract import Answer

pytestmark = pytest.mark.db
T = TypeVar("T", bound=BaseModel)
CFG: dict[str, Any] = {
    "name": "verified-test",
    "pipeline": "verified",
    "index_version": "struct-v1",
    "retrieval": {"mode": "dense", "k": 5, "prefilter": True},
    "generation": {"model": "m", "context_headers": True},
    "router": {"enabled": True},
    "verifier": {"enabled": True, "retries": 1},
}


class FakeEmbedder:
    model = "fake"

    def __init__(self, vec: list[float]) -> None:
        self.vec = vec

    def embed(self, texts: list[str]) -> tuple[list[list[float]], Usage]:
        self.texts = list(texts)
        return [self.vec for _ in texts], Usage(model="fake")


class PipeLLM:
    def __init__(self, plan: dict[str, Any], drafts: list[str], splits: list[dict[str, Any]]):
        self.plan, self.drafts, self.splits = plan, list(drafts), list(splits)
        self.calls: list[str] = []

    def complete(self, *, model: str, system: str, user: str, **kw: Any) -> LLMResponse:
        self.calls.append("complete")
        self.last_user = user
        return LLMResponse(self.drafts.pop(0), Usage(model=model))

    def parse(
        self, *, model: str, system: str, user: str, schema: type[T], **kw: Any
    ) -> tuple[Any, LLMResponse]:
        self.calls.append(schema.__name__)
        if schema.__name__ == "Plan":
            out: Any = self.plan
        elif schema.__name__ == "_Split":
            out = self.splits.pop(0)
        elif schema.__name__ == "_Queries":
            out = {"queries": ["Nike paraphrase one", "Nike paraphrase two"]}
        else:
            n = user.count("Claim ") // 2 or 1
            out = {"verdicts": ["yes"] * n}
        return schema.model_validate(out), LLMResponse("", Usage(model=model))


@pytest.fixture
def ready() -> list[float]:
    try:
        with session_factory()() as s:
            nike = s.scalar(select(EntityRow.id).where(EntityRow.name == "Nike"))
            has_facts = nike and s.scalar(
                select(FactRow.id).where(FactRow.entity_id == nike).limit(1)
            )
            vec = s.scalar(
                select(ChunkRow.embedding).where(ChunkRow.index_version == "struct-v1").limit(1)
            )
    except OperationalError:
        pytest.skip("local Postgres not running")
    if not has_facts or vec is None:
        pytest.skip("needs struct-v1 index and XBRL facts")
    return list(vec)


def _pipe(llm: PipeLLM, vec: list[float], cfg: dict[str, Any] | None = None) -> Any:
    from tieout.pipelines.verified import VerifiedPipeline

    return VerifiedPipeline(cfg or CFG, llm, FakeEmbedder(vec), CostMeter())  # type: ignore[arg-type]


def test_numeric_route_uses_facts_and_corrects_draft(ready: list[float]) -> None:
    plan = {
        "route": "numeric",
        "facts": [
            {"name": "a", "entity": "Nike", "concept": "Revenue", "period": "FY2023"},
            {"name": "b", "entity": "Nike", "concept": "Revenue", "period": "FY2022"},
        ],
        "calculation": "(a - b) / b * 100",
    }
    draft = "Nike's FY2023 revenue was $50.0 billion [F1], up 9.6% [K1]."
    split = {
        "claims": [
            {
                "quote": "Nike's FY2023 revenue was $50.0 billion [F1]",
                "kind": "numeric",
                "refs": ["F1"],
                "core": True,
            },
            {"quote": "up 9.6% [K1]", "kind": "comparative", "refs": ["K1"]},
        ]
    }
    llm = PipeLLM(plan, [draft], [split])
    res = _pipe(llm, ready).run("How much did Nike's revenue grow in FY2023?")
    assert "<facts>" in llm.last_user and "[F1] Nike Revenue" in llm.last_user
    assert "$51.2 billion [F1]" in res.answer  # corrected from XBRL: $51,217M
    ans = Answer.model_validate(res.info["answer"])
    assert [f.id for f in ans.facts] == ["F1", "F2"]
    assert ans.calculations[0].formula.startswith("(51217000000 - 46710000000)")
    assert res.info["verifier"]["corrected"] == 1
    assert res.info["draft"] == draft


def test_advice_is_refused_without_retrieval(ready: list[float]) -> None:
    llm = PipeLLM({"route": "advice"}, [], [])
    res = _pipe(llm, ready).run("Should I buy Nike stock?")
    assert res.refused and res.retrieved == [] and llm.calls == ["Plan"]
    assert "investment advice" in res.answer


def test_core_failure_retries_then_abstains(ready: list[float]) -> None:
    plan = {"route": "narrative", "sub_questions": ["Nike moon base plans"]}
    split = {
        "claims": [{"quote": "Nike plans a moon base", "kind": "numeric", "refs": [], "core": True}]
    }
    # numeric core claim with a number nobody can check → unverified → retry → abstain
    draft = "Nike plans a moon base costing $7 billion."
    split["claims"][0]["quote"] = "Nike plans a moon base costing $7 billion"
    llm = PipeLLM(plan, [draft, draft], [split, split])
    res = _pipe(llm, ready).run("What are Nike's moon base plans?")
    assert res.answer.startswith("Not found in the filings.")
    assert "Searched:" in res.answer and res.info["verifier"]["retries"] == 1
    assert llm.calls.count("complete") == 2


def test_query_transform_adds_router_sub_questions(ready: list[float]) -> None:
    cfg = CFG | {"retrieval": CFG["retrieval"] | {"query_transform": "multi_query"}}
    plan = {"route": "narrative", "sub_questions": ["Nike FY2023 risk factors"]}
    split = {"claims": [{"quote": "Nike lists risks", "kind": "narrative", "refs": ["C1"]}]}
    llm = PipeLLM(plan, ["Nike lists risks [C1]."], [split])
    pipe = _pipe(llm, ready, cfg)
    res = pipe.run("What risks does Nike list?")
    assert llm.calls[:2] == ["Plan", "_Queries"]
    assert "Nike paraphrase one" in res.info["transform"]["queries"]
    embedded = pipe.embedder.texts  # transform queries first, then router sub-questions
    assert "Nike paraphrase two" in embedded and embedded[-1] == "Nike FY2023 risk factors"


# --- stage 4: the bounded agent loop on the same stack (pipelines/agent.py) ----------


class AgentLLM(PipeLLM):
    def parse(
        self, *, model: str, system: str, user: str, schema: type[T], **kw: Any
    ) -> tuple[Any, LLMResponse]:
        if schema.__name__ == "_Rewrite":
            self.calls.append("_Rewrite")
            return schema.model_validate({"queries": ["Nike net income statement"]}), LLMResponse(
                "", Usage(model=model)
            )
        return super().parse(model=model, system=system, user=user, schema=schema, **kw)


def _agent(llm: PipeLLM, vec: list[float], mode: str = "agent") -> Any:
    from tieout.pipelines.agent import AgentPipeline

    cfg = CFG | {"pipeline": "agent", "agent": {"mode": mode, "max_retries": 2, "budget_usd": 1.0}}
    return AgentPipeline(cfg, llm, FakeEmbedder(vec), CostMeter())


def test_agent_retries_with_rewritten_queries_then_passes(ready: list[float]) -> None:
    plan = {"route": "narrative"}
    bad = {
        "claims": [{"quote": "Nike earned $7 billion", "kind": "numeric", "refs": [], "core": True}]
    }
    good = {
        "claims": [
            {
                "quote": "Nike explains its results [C1].",
                "kind": "narrative",
                "refs": ["C1"],
                "core": True,
            }
        ]
    }
    llm = AgentLLM(
        plan, ["Nike earned $7 billion.", "Nike explains its results [C1]."], [bad, good]
    )
    res = _agent(llm, ready).run("What drove Nike's results in FY2023?")
    assert res.info["agent"]["outcome"] == "verified"
    assert res.info["agent"]["attempts"] == 2
    assert res.info["agent"]["queries"][1] == [
        "What drove Nike's results in FY2023?",
        "Nike net income statement",
    ]
    assert "_Rewrite" in llm.calls
    assert res.info["draft"] == "Nike earned $7 billion."  # first draft kept for metrics
    assert not res.answer.startswith("Not found")


def test_agent_plain_mode_abstains_after_one_try(ready: list[float]) -> None:
    plan = {"route": "narrative"}
    bad = {
        "claims": [{"quote": "Nike earned $7 billion", "kind": "numeric", "refs": [], "core": True}]
    }
    llm = AgentLLM(plan, ["Nike earned $7 billion."], [bad])
    res = _agent(llm, ready, mode="plain").run("What drove Nike's results in FY2023?")
    assert res.answer.startswith("Not found in the filings.")
    assert res.info["agent"]["attempts"] == 1 and "_Rewrite" not in llm.calls
    assert Answer.model_validate(res.info["answer"]).abstained
