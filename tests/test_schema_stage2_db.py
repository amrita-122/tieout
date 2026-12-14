"""Stage-2 schema (ADR 0015 columns + concept_aliases) against local Postgres. Rolled back."""

from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from tieout.db import (
    ChunkRow,
    ConceptAliasRow,
    DocumentRow,
    EntityRow,
    IndexVersionRow,
    PageRow,
    get_engine,
)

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


def _page(s: Session) -> tuple[DocumentRow, PageRow]:
    ent = EntityRow(name="TEST-stage2", entity_type="company")
    s.add(ent)
    s.flush()
    doc = DocumentRow(entity_id=ent.id, title="t", doc_type="10-K", raw_hash="f" * 64)
    s.add(doc)
    s.flush()
    page = PageRow(
        document_id=doc.id,
        page_no=0,
        page_hash="a" * 64,
        text_clean="x",
        render_path="data/derived/renders/fff/0.png",
    )
    s.add_all([page, IndexVersionRow(id="test-stage2", embedding_model="m", chunking_config={})])
    s.flush()
    return doc, page


def _chunk(doc: DocumentRow, page: PageRow, **kw: object) -> ChunkRow:
    return ChunkRow(
        document_id=doc.id,
        page_id=page.id,
        content="c",
        content_hash="b" * 64,
        index_version="test-stage2",
        **kw,
    )


def test_parent_child_bbox_and_render_path(session: Session) -> None:
    doc, page = _page(session)
    box = [{"page_no": 0, "l": 72.0, "t": 100.5, "r": 540.0, "b": 180.25}]
    parent = _chunk(doc, page)
    session.add(parent)
    session.flush()
    meta = {"caption": "Income", "scale": 1000000, "period_columns": ["FY2023", "FY2022"]}
    child = _chunk(doc, page, parent_id=parent.id, bbox=box, meta=meta)
    session.add(child)
    session.flush()
    parent_id, child_id = parent.id, child.id
    session.expire_all()

    got = session.get(ChunkRow, child_id)
    assert got is not None and got.parent_id == parent_id and got.bbox == box and got.meta == meta
    assert session.get(PageRow, page.id).render_path.endswith("0.png")  # type: ignore[union-attr]

    # Deleting the parent cascades to its children.
    session.delete(session.get(ChunkRow, parent_id))
    session.flush()
    session.expunge_all()
    assert session.get(ChunkRow, child_id) is None


def test_concept_alias_unique_per_source(session: Session) -> None:
    # TEST-prefixed aliases, so the real alias map synced into the DB does not collide
    alias = "test-gaap:Revenues"
    session.add(ConceptAliasRow(canonical="TEST-Revenue", alias=alias, source="xbrl"))
    session.add(ConceptAliasRow(canonical="TEST-Revenue", alias=alias, source="fir"))
    session.flush()
    assert (
        len(
            session.scalars(
                select(ConceptAliasRow).where(ConceptAliasRow.canonical == "TEST-Revenue")
            ).all()
        )
        == 2
    )
    session.add(ConceptAliasRow(canonical="TEST-Sales", alias=alias, source="xbrl"))
    with pytest.raises(IntegrityError):
        session.flush()
