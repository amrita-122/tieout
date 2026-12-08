"""Integration tests against the local Postgres (docker compose up -d db). Rolled back."""

from collections.abc import Iterator

import pytest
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
from tieout.index.naive import fixed_token_chunks
from tieout.retrieval.dense import dense_search

pytestmark = pytest.mark.db


@pytest.fixture
def session() -> Iterator[Session]:
    try:
        conn = get_engine().connect()
    except OperationalError:
        pytest.skip("local Postgres not running")
    tx = conn.begin()
    s = Session(bind=conn)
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


def test_fixed_token_chunks() -> None:
    text = "word " * 1200
    chunks = fixed_token_chunks(text, size=512, overlap=0)
    assert len(chunks) == 3
    assert fixed_token_chunks("", 512) == []


def test_dense_search_orders_and_prefilters_acl(session: Session) -> None:
    s = session
    s.add(IndexVersionRow(id="test-v", embedding_model="fake", chunking_config={}))
    ent = EntityRow(name="TestCo-xyz", entity_type="company")
    s.add(ent)
    s.flush()
    doc = DocumentRow(entity_id=ent.id, title="TestCo_2020_10K", doc_type="10k", raw_hash="f" * 64)
    s.add(doc)
    s.flush()
    page = PageRow(document_id=doc.id, page_no=3, page_hash="a" * 64, text_clean="x")
    s.add(page)
    s.flush()
    for i, scope in [(0, "public"), (1, "public"), (2, "internal")]:
        s.add(
            ChunkRow(
                document_id=doc.id,
                page_id=page.id,
                content=f"chunk {i} revenue",
                content_hash=str(i) * 64,
                acl_scope=scope,
                index_version="test-v",
                embedding=_vec(i),
            )
        )
    s.flush()

    q = _vec(2)
    q[1] = 0.5  # closest: internal chunk 2, then public chunk 1
    hits = dense_search(s, q, index_version="test-v", k=5, acl_scopes=("public",))
    assert [h.content for h in hits][:1] == ["chunk 1 revenue"]
    assert all("chunk 2" not in h.content for h in hits)
    assert hits[0].doc_name == "TestCo_2020_10K" and hits[0].page_no == 3

    hits_internal = dense_search(
        s, q, index_version="test-v", k=1, acl_scopes=("public", "internal")
    )
    assert hits_internal[0].content == "chunk 2 revenue"

    row = s.query(ChunkRow).filter_by(content="chunk 0 revenue").one()
    assert row.tsv is not None  # generated FTS column populated
