from typing import Any, TypeVar

import pytest
from pydantic import BaseModel

from tieout.llm.base import CostMeter, LLMResponse, Usage
from tieout.retrieval.context import assemble, edges_order
from tieout.retrieval.dense import Retrieved
from tieout.retrieval.transforms import transform
from tieout.retrieval.two_stage import doc_page_chunk

T = TypeVar("T", bound=BaseModel)


def r(cid: int, doc: int, page: int, score: float, content: str = "") -> Retrieved:
    return Retrieved(
        cid, f"D{doc}", page, content or f"c{cid}", score, document_id=doc, page_id=page
    )


def test_two_stage_keeps_top_docs_and_diversifies_pages() -> None:
    hits = [
        r(1, 1, 10, 0.90),
        r(2, 1, 10, 0.89),
        r(3, 1, 11, 0.85),
        r(4, 2, 20, 0.80),
        r(5, 3, 30, 0.70),
        r(6, 1, 12, 0.60),
    ]
    out = doc_page_chunk(hits, docs=2, pages=3)
    assert {h.document_id for h in out} <= {1, 2}
    assert [h.page_id for h in out[:3]] == [10, 11, 20]  # one chunk per page first
    assert [h.chunk_id for h in out] == [1, 3, 4, 2]
    assert doc_page_chunk([], docs=1) == []


def test_two_stage_page_with_several_hits_rises() -> None:
    hits = [r(1, 1, 10, 0.80), r(2, 1, 11, 0.78), r(3, 1, 11, 0.77)]
    assert doc_page_chunk(hits, pages=2)[0].page_id == 11


def test_edges_order() -> None:
    items = [r(i, 1, i, 1.0) for i in range(1, 6)]
    assert [x.chunk_id for x in edges_order(items)] == [1, 3, 5, 4, 2]


def test_assemble_dedupes_budgets_and_cites() -> None:
    ranked = [
        r(1, 1, 1, 0.9, "Revenue was 10."),
        r(2, 1, 2, 0.8, "revenue  was 10."),
        r(3, 1, 3, 0.7, "word " * 400),
        r(4, 1, 4, 0.6, "Short."),
    ]
    ctx = assemble("Q?", ranked, budget_tokens=100, order="rank")
    assert [c.chunk_id for c in ctx.used] == [1, 4]
    assert ctx.dropped_dupes == 1 and ctx.dropped_budget == 1
    assert '<document id="C1" source="D1" page="1">' in ctx.prompt
    assert ctx.prompt.endswith("Question: Q?")
    with pytest.raises(ValueError):
        assemble("Q", ranked, order="nope")


class FakeLLM:
    def __init__(self, out: BaseModel | None) -> None:
        self.out = out
        self.calls: list[str] = []

    def complete(self, **kw: Any) -> LLMResponse:  # pragma: no cover - unused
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
        self.calls.append(system)
        out = self.out if self.out is None else schema.model_validate(self.out.model_dump())
        return out, LLMResponse("", Usage(model=model, cost_usd=0.001))


class Q(BaseModel):
    queries: list[str]


def test_transforms() -> None:
    m = CostMeter()
    q = "What is 3M's FY2018 capex? Round to two decimals."
    assert transform(q, "none", FakeLLM(None), "h", m).dense_texts == [q]
    mq = transform(
        q, "multi_query", FakeLLM(Q(queries=["3M capex 2018", "3M PP&E purchases"])), "h", m
    )
    assert mq.dense_texts == [q, "3M capex 2018", "3M PP&E purchases"]
    dq = transform(q, "decompose", FakeLLM(Q(queries=["a", "b"])), "h", m)
    assert dq.dense_texts == ["a", "b"]

    class H(BaseModel):
        passage: str

    hy = transform(q, "hyde", FakeLLM(H(passage="Purchases of PP&E were $X")), "h", m)
    assert hy.dense_texts == ["Purchases of PP&E were $X"] and hy.lexical_texts == [q]

    class Rt(BaseModel):
        route: str

    assert transform(q, "route", FakeLLM(Rt(route="numeric")), "h", m).table_search
    assert not transform(q, "route", FakeLLM(Rt(route="narrative")), "h", m).table_search
    fb = transform(q, "rewrite", FakeLLM(None), "h", m)
    assert fb.dense_texts == [q] and fb.detail == {"fallback": True}
    assert m.summary()["query_transform"]["calls"] == 6
    with pytest.raises(ValueError):
        transform(q, "magic", FakeLLM(None), "h", m)
