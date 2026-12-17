"""Exact query cache (ADR 0031): normalization, scope/version isolation, invalidation."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from tieout.db import CacheEntryRow, DocumentRow, EntityRow, get_engine
from tieout.pipelines.naive import PipelineResult
from tieout.retrieval.cache import CachedPipeline, invalidate_docs, invalidate_entity, normalize
from tieout.retrieval.dense import Retrieved


def test_normalize_only_touches_case_space_and_trailing_punctuation() -> None:
    assert (
        normalize("  What was Corning's  REVENUE in 2022? ") == "what was corning's revenue in 2022"
    )
    assert normalize("what was corning's revenue in 2022") == normalize(
        "What was Corning's revenue in 2022?!"
    )
    assert normalize("gross margin 2022") != normalize("operating margin 2022")


class Fake:
    def __init__(
        self,
        entities: list[tuple[int, str]],
        doc_id: int,
        scopes: tuple[str, ...],
        version: str = "TEST-cache-v",
    ) -> None:
        self.cfg: dict[str, Any] = {"index_version": version}
        self.acl_scopes = scopes
        self.entities = entities
        self.doc_id = doc_id
        self.calls = 0

    def run(self, question: str) -> PipelineResult:
        self.calls += 1
        hit = Retrieved(
            chunk_id=1,
            doc_name="D",
            page_no=3,
            content="c",
            score=0.5,
            document_id=self.doc_id,
            meta={"k": 1},
        )
        return PipelineResult(
            answer=f"answer {self.calls} for {self.acl_scopes}", retrieved=[hit], latency_s=1.0
        )


@pytest.fixture
def db() -> Iterator[tuple[sessionmaker[Session], Session]]:
    try:
        conn = get_engine().connect()
    except OperationalError:
        pytest.skip("local Postgres not running")
    tx = conn.begin()
    sm = sessionmaker(bind=conn, join_transaction_mode="create_savepoint")
    s = sm()
    try:
        yield sm, s
    finally:
        s.close()
        tx.rollback()
        conn.close()


def _seed(s: Session) -> tuple[EntityRow, EntityRow, DocumentRow]:
    a = EntityRow(name="TESTCO Alpha", entity_type="company")
    b = EntityRow(name="TESTCO Beta", entity_type="company")
    s.add_all([a, b])
    s.flush()
    d = DocumentRow(entity_id=a.id, title="TEST-cache-doc", doc_type="10-K", raw_hash="c" * 64)
    s.add(d)
    s.flush()
    s.commit()
    return a, b, d


@pytest.mark.db
def test_hits_are_exact_and_never_cross_scopes_or_versions(
    db: tuple[sessionmaker[Session], Session],
) -> None:
    sm, s = db
    a, b, d = _seed(s)
    ents = [(a.id, a.name), (b.id, b.name)]
    pub = Fake(ents, d.id, ("public",))
    cp = CachedPipeline(pub, sm)
    q = "What was TESTCO Alpha revenue in 2022?"
    first = cp.run(q)
    assert first.info["cache"] == "miss" and pub.calls == 1
    again = cp.run("  what was testco alpha REVENUE in 2022 ")
    assert again.info["cache"] == "hit" and pub.calls == 1
    assert again.answer == first.answer and again.retrieved == first.retrieved
    cp.run("What was TESTCO Alpha revenue in 2023?")  # other period → miss
    assert pub.calls == 2

    internal = Fake(ents, d.id, ("public", "analyst", "internal"))
    ci = CachedPipeline(internal, sm)
    assert ci.run(q).info["cache"] == "miss" and internal.calls == 1  # no cross-role hit
    assert cp.run(q).answer == first.answer  # and the public entry is not overwritten

    v2 = Fake(ents, d.id, ("public",), version="TEST-cache-v2")
    assert CachedPipeline(v2, sm).run(q).info["cache"] == "miss"  # new index version

    row = s.scalar(
        select(CacheEntryRow).where(CacheEntryRow.acl_scope == "analyst,internal,public")
    )
    assert row is not None and row.entity == "TESTCO Alpha" and row.period == "2022"
    assert row.source_doc_ids == [d.id]


@pytest.mark.db
def test_invalidation_by_document_and_by_entity(db: tuple[sessionmaker[Session], Session]) -> None:
    sm, s = db
    a, b, d = _seed(s)
    ents = [(a.id, a.name), (b.id, b.name)]
    CachedPipeline(Fake(ents, d.id, ("public",)), sm).run("TESTCO Alpha revenue 2022")
    CachedPipeline(Fake(ents, d.id, ("public",)), sm).run("TESTCO Beta revenue 2022")
    CachedPipeline(Fake(ents, 0, ("public",)), sm).run("which company grew fastest")

    def n() -> int:
        return (
            s.scalar(
                select(func.count())
                .select_from(CacheEntryRow)
                .where(CacheEntryRow.index_version == "TEST-cache-v")
            )
            or 0
        )

    assert n() == 3
    # a new Beta filing drops Beta's entry and the entity-less one, keeps Alpha's
    assert invalidate_entity(s, b.id) >= 2
    s.flush()
    left = s.scalars(
        select(CacheEntryRow.entity).where(CacheEntryRow.index_version == "TEST-cache-v")
    ).all()
    assert left == ["TESTCO Alpha"]
    assert invalidate_docs(s, [d.id]) == 1
    assert n() == 0 and invalidate_docs(s, []) == 0


def test_replay_summary() -> None:
    from tieout.evals.cache_replay import summarize, variant

    assert variant("What was X?") != "What was X?"
    assert normalize(variant("What was X in FY2022?")) == normalize("What was X in FY2022?")
    cold = [
        {"id": "a", "answer": "1", "cache": "miss", "latency_s": 2.0},
        {"id": "b", "answer": "2", "cache": "miss", "latency_s": 4.0},
    ]
    rep = [
        {"id": "a", "answer": "1", "cache": "hit", "latency_s": 0.01},
        {"id": "b", "answer": "2", "cache": "hit", "latency_s": 0.03},
    ]
    var = [
        {"id": "a", "answer": "1", "cache": "hit", "latency_s": 0.02},
        {"id": "b", "answer": "9", "cache": "miss", "latency_s": 3.0},
    ]
    m = summarize({"cold": cold, "repeat": rep, "variant": var})
    assert (m["hit_rate_cold"], m["hit_rate_repeat"], m["hit_rate_variant"]) == (0.0, 1.0, 0.5)
    assert m["identical_answers"] == 0.75 and m["latency_p50_miss_s"] == 3.0
    assert m["latency_p50_hit_s"] == 0.02
