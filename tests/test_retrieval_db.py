"""Retrieval against local Postgres: pre-filters, parents, FTS. Rolled back."""

from collections.abc import Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import (
    EMBED_DIM,
    ChunkRow,
    DocumentRow,
    EntityRow,
    IndexVersionRow,
    PageRow,
    get_engine,
)
from tieout.pipelines.rag import expand_parents
from tieout.retrieval.dense import Filters, dense_search
from tieout.retrieval.fts import fts_search

pytestmark = pytest.mark.db
IV = "test-retrieval"


@pytest.fixture
def session() -> Iterator[Session]:
    try:
        conn = get_engine().connect()
    except OperationalError:
        pytest.skip("local Postgres not running")
    tx = conn.begin()
    s = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield s
    finally:
        s.close()
        tx.rollback()
        conn.close()


def _vec(i: int) -> list[float]:
    v = [0.0] * EMBED_DIM
    v[i] = 1.0
    return v


@pytest.fixture
def corpus(session: Session) -> dict[str, int]:
    s = session
    s.add(IndexVersionRow(id=IV, embedding_model="m", chunking_config={}))
    ids: dict[str, int] = {}
    for name, fy in (("TESTCO-A", "FY2022"), ("TESTCO-B", "FY2023")):
        e = EntityRow(name=name, entity_type="company")
        s.add(e)
        s.flush()
        d = DocumentRow(
            entity_id=e.id,
            title=f"{name}_10K",
            doc_type="10-K",
            fiscal_period=fy,
            raw_hash=(name[-1] * 64),
        )
        s.add(d)
        s.flush()
        p = PageRow(document_id=d.id, page_no=3, page_hash="x" * 64, text_clean="")
        s.add(p)
        s.flush()
        ids[name], ids[f"{name}-doc"], ids[f"{name}-page"] = e.id, d.id, p.id
    a_doc, a_page = ids["TESTCO-A-doc"], ids["TESTCO-A-page"]
    parent = ChunkRow(
        document_id=a_doc,
        page_id=a_page,
        content="PARENT full section on liquidity",
        content_hash="p" * 64,
        index_version=IV,
        embedding=None,
        meta={"role": "parent"},
    )
    s.add(parent)
    s.flush()
    s.add_all(
        [
            ChunkRow(
                document_id=a_doc,
                page_id=a_page,
                parent_id=parent.id,
                content="liquidity child one",
                content_hash="c" * 64,
                index_version=IV,
                embedding=_vec(0),
            ),
            ChunkRow(
                document_id=a_doc,
                page_id=a_page,
                parent_id=parent.id,
                content="liquidity child two",
                content_hash="d" * 64,
                index_version=IV,
                embedding=_vec(1),
            ),
            ChunkRow(
                document_id=ids["TESTCO-B-doc"],
                page_id=ids["TESTCO-B-page"],
                content="capital expenditures rose",
                context_header="TESTCO-B | 10-K FY2023 | Item 7. Liquidity",
                content_hash="e" * 64,
                index_version=IV,
                embedding=_vec(0),
            ),
        ]
    )
    s.flush()
    ids["parent"] = parent.id
    return ids


def test_parents_never_ranked_and_filters(session: Session, corpus: dict[str, int]) -> None:
    hits = dense_search(session, _vec(0), index_version=IV, k=10)
    assert len(hits) == 3 and all("PARENT" not in h.content for h in hits)
    only_b = dense_search(
        session, _vec(0), index_version=IV, k=10, filters=Filters(entity_ids=(corpus["TESTCO-B"],))
    )
    assert [h.doc_name for h in only_b] == ["TESTCO-B_10K"]
    fy22 = dense_search(session, _vec(0), index_version=IV, k=10, filters=Filters(years=(2022,)))
    assert {h.doc_name for h in fy22} == {"TESTCO-A_10K"}
    none = dense_search(session, _vec(0), index_version=IV, k=10, filters=Filters(years=(1999,)))
    assert none == []


def test_acl_prefilter(session: Session, corpus: dict[str, int]) -> None:
    assert dense_search(session, _vec(0), index_version=IV, k=10, acl_scopes=("internal",)) == []


def test_fts(session: Session, corpus: dict[str, int]) -> None:
    hits = fts_search(session, "What were capital expenditures?", index_version=IV)
    assert [h.content for h in hits] == ["capital expenditures rose"]
    assert (
        fts_search(
            session,
            "child",
            index_version=IV,
            filters=Filters(entity_ids=(corpus["TESTCO-B"],)),
        )
        == []
    )


def test_expand_parents_dedupes(session: Session, corpus: dict[str, int]) -> None:
    hits = dense_search(
        session, _vec(0), index_version=IV, k=10, filters=Filters(entity_ids=(corpus["TESTCO-A"],))
    )
    out = expand_parents(session, hits, k=5)
    assert [h.chunk_id for h in out] == [corpus["parent"]]
    assert out[0].content.startswith("PARENT") and out[0].page_no == 3


def test_bm25_respects_prefilters(session: Session, corpus: dict[str, int]) -> None:
    from tieout.retrieval.bm25 import BM25Index

    bm = BM25Index(session, IV)
    assert [h.content for h in bm.search(session, "capital expenditures")] == [
        "capital expenditures rose"
    ]
    only_a = Filters(entity_ids=(corpus["TESTCO-A"],))
    assert bm.search(session, "capital expenditures", filters=only_a) == []
    assert bm.search(session, "capital", acl_scopes=("internal",)) == []
    assert {h.content for h in bm.search(session, "liquidity", filters=only_a)} == {
        "liquidity child one",
        "liquidity child two",
    }


def test_fts_matches_context_header(session: Session, corpus: dict[str, int]) -> None:
    hits = fts_search(session, "liquidity item", index_version=IV)
    assert "capital expenditures rose" in [h.content for h in hits]  # header-only words (ADR 0021)


def test_iterative_scan_on_without_filters(session: Session, corpus: dict[str, int]) -> None:
    # index_version is always a filter (one shared HNSW index), so iterative scan must be on
    # even when no metadata pre-filter is active.
    dense_search(session, _vec(0), index_version=IV, k=5, filters=None)
    assert session.execute(text("SHOW hnsw.iterative_scan")).scalar() == "strict_order"
