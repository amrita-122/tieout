"""Deletion (stage 5 step 8): one transaction + tombstone. Rolled back."""

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import (
    CacheEntryRow,
    ChangeRow,
    ChunkRow,
    DocumentRow,
    EntityRow,
    FactRow,
    IndexVersionRow,
    PageRow,
    TombstoneRow,
    get_engine,
)
from tieout.ops.delete import delete_document

pytestmark = pytest.mark.db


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


def test_delete_removes_everything_and_leaves_a_tombstone(session: Session) -> None:
    s = session
    ent = EntityRow(name="TEST-delete", entity_type="company")
    s.add(ent)
    s.add(IndexVersionRow(id="TEST-del-v", embedding_model="m", chunking_config={}))
    s.flush()
    old = DocumentRow(
        entity_id=ent.id,
        title="D_2022",
        doc_type="10-K",
        raw_hash="1" * 64,
        period_end=date(2022, 12, 31),
        status="superseded",
    )
    s.add(old)
    s.flush()
    doc = DocumentRow(
        entity_id=ent.id,
        title="D_2022_A",
        doc_type="10-K/A",
        raw_hash="2" * 64,
        period_end=date(2022, 12, 31),
        supersedes_doc_id=old.id,
    )
    s.add(doc)
    s.flush()
    page = PageRow(document_id=doc.id, page_no=0, page_hash="h", text_clean="t")
    s.add(page)
    s.flush()
    s.add(
        ChunkRow(
            document_id=doc.id,
            page_id=page.id,
            content="c",
            content_hash="h",
            index_version="TEST-del-v",
        )
    )
    s.add(
        ChangeRow(
            entity_id=ent.id,
            new_doc_id=doc.id,
            old_doc_id=None,
            change_type="numeric",
            concept_or_item="Revenue",
        )
    )
    s.add(
        FactRow(
            entity_id=ent.id,
            concept="us-gaap:Revenues",
            period="2022-12-31",
            unit="USD",
            value=1,
            source="xbrl",
            period_end=date(2022, 12, 31),
            accession_no="TEST-acc",
            document_id=doc.id,
        )
    )
    s.add(
        CacheEntryRow(
            key_hash="c" * 64,
            query_norm="q",
            acl_scope="public",
            index_version="TEST-del-v",
            answer={},
            source_doc_ids=[doc.id, 999],
        )
    )
    s.add(
        CacheEntryRow(
            key_hash="d" * 64,
            query_norm="q2",
            acl_scope="public",
            index_version="TEST-del-v",
            answer={},
            source_doc_ids=[999],
        )
    )
    s.flush()
    did = doc.id

    d = delete_document(s, did, "test: wrong filing")
    assert d.counts == {
        "chunks": 1,
        "pages": 1,
        "changes": 1,
        "facts_unlinked": 1,
        "cache_entries": 1,
        "original_restored": old.id,
        "amendments_unlinked": 0,
    }
    s.expire_all()
    assert s.get(DocumentRow, did) is None
    assert s.scalar(select(ChunkRow.id).where(ChunkRow.document_id == did)) is None
    assert s.scalar(select(PageRow.id).where(PageRow.document_id == did)) is None
    assert s.scalar(select(ChangeRow.id).where(ChangeRow.new_doc_id == did)) is None
    assert s.scalar(select(FactRow.document_id).where(FactRow.accession_no == "TEST-acc")) is None
    assert [
        c.key_hash
        for c in s.scalars(select(CacheEntryRow).where(CacheEntryRow.index_version == "TEST-del-v"))
    ] == ["d" * 64]
    assert s.get(DocumentRow, old.id).status == "active"  # type: ignore[union-attr]
    t = s.get(TombstoneRow, d.tombstone_id)
    assert t is not None and t.document_id == did and t.reason == "test: wrong filing"


def test_delete_original_unlinks_its_amendment(session: Session) -> None:
    s = session
    ent = EntityRow(name="TEST-delete2", entity_type="company")
    s.add(ent)
    s.flush()
    orig = DocumentRow(entity_id=ent.id, title="E", doc_type="10-K", raw_hash="3" * 64)
    s.add(orig)
    s.flush()
    amd = DocumentRow(
        entity_id=ent.id,
        title="E_A",
        doc_type="10-K/A",
        raw_hash="4" * 64,
        supersedes_doc_id=orig.id,
    )
    s.add(amd)
    s.flush()
    d = delete_document(s, orig.id, "test")
    assert d.counts["amendments_unlinked"] == 1 and amd.supersedes_doc_id is None
