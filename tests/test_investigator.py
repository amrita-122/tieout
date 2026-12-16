"""Change investigator end to end with a scripted LLM and a fake retriever (no API calls)."""

from decimal import Decimal
from typing import Any, TypeVar

from pydantic import BaseModel

from tieout.agents.investigator import ChangeCase, apply_result, case_from_row, investigate
from tieout.db import ChangeRow
from tieout.llm.base import CostMeter, LLMResponse, Usage
from tieout.retrieval.dense import Filters, Retrieved
from tieout.retrieval.transforms import Transformed

T = TypeVar("T", bound=BaseModel)
CFG: dict[str, Any] = {
    "generation": {"model": "claude-haiku-5-5", "context_headers": True},
    "verifier": {"model": "claude-haiku-5-5"},
    "context": {"budget_tokens": 6000, "order": "rank"},
    "agent": {"max_retries": 2, "budget_usd": 1.0, "timeout_s": 30},
}
EXCERPT = "Net income decreased due to a $447 million translated earnings contract loss."


class FakeLLM:
    def __init__(self, drafts: list[str], splits: list[dict[str, Any]], entails: list[list[str]]):
        self.drafts, self.splits, self.entails = drafts, splits, entails
        self.calls: list[str] = []
        self.users: list[str] = []

    def complete(self, *, model: str, system: str, user: str, **kw: Any) -> LLMResponse:
        self.calls.append("complete")
        self.users.append(user)
        return LLMResponse(self.drafts.pop(0), Usage(model=model, cost_usd=0.001))

    def parse(self, *, model: str, system: str, user: str, schema: type[T], **kw: Any) -> Any:
        self.calls.append(schema.__name__)
        if schema.__name__ == "_Queries":
            out: dict[str, Any] = {
                "queries": ["net income decrease drivers", "translated earnings"]
            }
        elif schema.__name__ == "_Split":
            out = self.splits.pop(0)
        else:
            out = {"verdicts": self.entails.pop(0)}
        return schema.model_validate(out), LLMResponse("", Usage(model=model, cost_usd=0.001))


class FakeEmbedder:
    def embed(self, texts: list[str]) -> tuple[list[list[float]], Usage]:
        return [[0.0] for _ in texts], Usage(model="e")


class FakePipe:
    def __init__(self, llm: FakeLLM) -> None:
        self.llm, self.embedder = llm, FakeEmbedder()
        self.filters: list[Filters | None] = []

    def retrieve(
        self,
        question: str,
        tr: Transformed,
        vecs: list[list[float]],
        filters: Filters | None = None,
    ) -> tuple[list[Retrieved], dict[str, Any]]:
        self.filters.append(filters)
        return [Retrieved(11, "CORNING_2022_10K", 23, EXCERPT, 0.9, 39, 501)], {}


def corning_row() -> ChangeRow:
    ref = {"tag": "us-gaap:NetIncomeLoss", "accession_no": "A"}
    return ChangeRow(
        id=7,
        entity_id=1,
        new_doc_id=39,
        old_doc_id=38,
        change_type="numeric",
        concept_or_item="NetIncome",
        old_value=Decimal(1906e6),
        new_value=Decimal(1316e6),
        meta={
            "unit": "USD",
            "new_current": ref | {"value": "1316000000", "period": "2022-01-01/2022-12-31"},
            "new_prior": ref | {"value": "1906000000", "period": "2021-01-01/2021-12-31"},
        },
    )


class FakeSession:
    def get(self, cls: Any, i: int) -> Any:
        from tieout.db import DocumentRow, EntityRow

        if cls is EntityRow:
            return EntityRow(id=1, name="Corning", entity_type="company")
        return DocumentRow(
            id=i,
            entity_id=1,
            title=f"CORNING_{2022 if i == 39 else 2021}_10K",
            doc_type="10-K",
            raw_hash="x",
        )


def test_case_has_code_computed_facts() -> None:
    case = case_from_row(FakeSession(), corning_row())
    assert [f.value for f in case.facts] == [Decimal(1906e6), Decimal(1316e6)]
    assert case.calcs[0].result == Decimal(-590e6)
    assert case.calcs[1].result == Decimal("-31.0")


def _run(llm: FakeLLM, mode: str = "agent") -> tuple[ChangeCase, Any, FakePipe]:
    case = case_from_row(FakeSession(), corning_row())
    pipe = FakePipe(llm)
    res = investigate(case, pipe, CFG, mode, CostMeter())  # type: ignore[arg-type]
    return case, res, pipe


GOOD = "Net income fell from $1,906,000,000 [F1] to $1,316,000,000 [F2], down 31.0% [K2]. It fell due to a translated earnings contract loss [C1]."
SPLIT_GOOD = {
    "claims": [
        {
            "quote": "Net income fell from $1,906,000,000 [F1] to $1,316,000,000 [F2]",
            "kind": "numeric",
            "refs": ["F1", "F2"],
            "core": True,
        },
        {"quote": "down 31.0% [K2]", "kind": "comparative", "refs": ["K2"]},
        {
            "quote": "It fell due to a translated earnings contract loss [C1].",
            "kind": "narrative",
            "refs": ["C1"],
        },
    ]
}


def test_verified_first_try_and_filters_set_by_code() -> None:
    llm = FakeLLM([GOOD], [SPLIT_GOOD], [["yes"]])
    case, res, pipe = _run(llm)
    assert (res.outcome, res.attempts) == ("verified", 1)
    assert pipe.filters == [Filters(document_ids=(39, 38))]
    assert "<facts>" in llm.users[0] and "[K2] percent change" in llm.users[0]
    row = corning_row()
    apply_result(row, case, res, "agent")
    assert row.status == "verified" and row.explanation and "⚠" not in row.explanation
    assert row.citations == [
        {"id": "C1", "document": "CORNING_2022_10K", "page": 23, "chunk_id": 11, "page_id": 501}
    ]
    assert row.meta is not None and row.meta["investigator"]["attempts"] == 1


def test_unsupported_driver_retries_then_unverified_in_plain_mode() -> None:
    llm = FakeLLM([GOOD], [SPLIT_GOOD], [["unclear"]])
    _, res, _ = _run(llm, mode="plain")
    assert (res.outcome, res.attempts) == ("unverified", 1)


def test_no_explanation_ends_unexplained_with_retries() -> None:
    llm = FakeLLM(["NO_EXPLANATION"] * 3, [], [])
    case, res, _ = _run(llm)
    assert (res.outcome, res.stop_reason, res.attempts) == ("unexplained", "no_answer", 3)
    assert llm.calls.count("_Queries") == 3
    row = corning_row()
    apply_result(row, case, res, "agent")
    assert row.status == "unexplained" and row.explanation is None
