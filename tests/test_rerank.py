"""Reranker: ordering, top_n boundary, score cache (no model download)."""

from collections.abc import Callable
from pathlib import Path

import pytest

from tieout.retrieval.dense import Retrieved
from tieout.retrieval.rerank import ScoreCache, cross_encoder_scorer, rerank


def _hit(i: int, text: str) -> Retrieved:
    return Retrieved(chunk_id=i, doc_name="D", page_no=i, content=text, score=1.0 / (i + 1))


def _scorer(calls: list[int]) -> Callable[[list[tuple[str, str]]], list[float]]:
    def score(pairs: list[tuple[str, str]]) -> list[float]:
        calls.append(len(pairs))
        return [float(len(p[1])) for p in pairs]  # longer passage = more relevant

    return score


def test_reorders_head_and_keeps_tail(tmp_path: Path) -> None:
    hits = [_hit(0, "a"), _hit(1, "ccc"), _hit(2, "bb"), _hit(3, "zzzzzz")]
    calls: list[int] = []
    out = rerank("q", hits, model="m", top_n=3, scorer=_scorer(calls))
    assert [h.chunk_id for h in out] == [1, 2, 0, 3]  # tail (beyond top_n) keeps its place
    assert out[0].score == 3.0 and calls == [3]


def test_cache_avoids_rescoring(tmp_path: Path) -> None:
    cache = ScoreCache(tmp_path / "c.sqlite")
    hits = [_hit(0, "a"), _hit(1, "ccc")]
    calls: list[int] = []
    first = rerank("q", hits, model="m", scorer=_scorer(calls), cache=cache)
    second = rerank("q", hits, model="m", scorer=_scorer(calls), cache=cache)
    assert calls == [2]  # second run fully cached
    assert [h.chunk_id for h in first] == [h.chunk_id for h in second] == [1, 0]
    rerank("other question", hits, model="m", scorer=_scorer(calls), cache=cache)
    assert calls == [2, 2]  # the question is part of the key


def test_context_header_is_scored() -> None:
    seen: list[str] = []

    def score(pairs: list[tuple[str, str]]) -> list[float]:
        seen.extend(p[1] for p in pairs)
        return [0.0] * len(pairs)

    h = Retrieved(1, "D", 0, "body", 0.5, context_header="3M | 10-K FY2022")
    rerank("q", [h], model="m", scorer=score)
    assert seen == ["3M | 10-K FY2022\nbody"]


def test_unknown_model_rejected() -> None:
    with pytest.raises(ValueError):
        cross_encoder_scorer("some/other-model")
