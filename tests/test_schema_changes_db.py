"""Stage-4 `changes` table (ADR 0037) against local Postgres. Rolled back."""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import ChangeRow, DocumentRow, EntityRow, get_engine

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


def test_change_row_round_trip_and_cascade(session: Session) -> None:
    ent = EntityRow(name="TEST-stage4", entity_type="company")
    session.add(ent)
    session.flush()
    old = DocumentRow(entity_id=ent.id, title="old", doc_type="10-K", raw_hash="1" * 64)
    new = DocumentRow(entity_id=ent.id, title="new", doc_type="10-K", raw_hash="2" * 64)
    session.add_all([old, new])
    session.flush()
    ch = ChangeRow(
        entity_id=ent.id,
        new_doc_id=new.id,
        old_doc_id=old.id,
        change_type="numeric",
        concept_or_item="Revenue",
        old_value=Decimal("100"),
        new_value=Decimal("125"),
        pct_change=Decimal("0.25"),
        evidence={"new": {"page_id": None, "page_no": 3, "boxes": []}},
        meta={"unit": "USD", "period": "2022-01-01/2022-12-31"},
    )
    session.add(ch)
    session.flush()
    got = session.scalar(select(ChangeRow).where(ChangeRow.id == ch.id))
    assert got is not None
    assert got.status == "pending"
    assert got.created_at is not None
    assert got.meta == {"unit": "USD", "period": "2022-01-01/2022-12-31"}

    cid = ch.id
    session.delete(new)
    session.flush()
    session.expire_all()
    assert session.scalar(select(ChangeRow).where(ChangeRow.id == cid)) is None
