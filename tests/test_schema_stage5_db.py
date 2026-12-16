"""Stage-5 tables (ADR 0048) against local Postgres. Rolled back."""

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from tieout.db import CacheEntryRow, EntityRow, JobRow, TombstoneRow, get_engine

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


def test_jobs_defaults_and_unique_dedupe_key(session: Session) -> None:
    session.add(JobRow(kind="poll_edgar", payload={"entity_id": 1}, dedupe_key="TEST-k"))
    session.flush()
    j = session.scalar(select(JobRow).where(JobRow.dedupe_key == "TEST-k"))
    assert j is not None and (j.status, j.attempts, j.max_attempts) == ("queued", 0, 5)
    assert j.run_after is not None
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(JobRow(kind="poll_edgar", dedupe_key="TEST-k"))
        session.flush()


def test_tombstone_cache_and_entity_cursor(session: Session) -> None:
    session.add(
        TombstoneRow(
            document_id=9, raw_hash="a" * 64, title="x", reason="test", counts={"chunks": 3}
        )
    )
    session.add(
        CacheEntryRow(
            key_hash="b" * 64,
            query_norm="q",
            acl_scope="public",
            index_version="struct-v1",
            answer={"answer": "a"},
            source_doc_ids=[1, 2],
        )
    )
    ent = EntityRow(name="TEST-stage5", entity_type="company", poll_cursor=date(2024, 1, 1))
    session.add(ent)
    session.flush()
    hit = session.scalar(select(CacheEntryRow).where(CacheEntryRow.source_doc_ids.contains([2])))
    assert hit is not None and hit.key_hash == "b" * 64
    assert session.get(EntityRow, ent.id).poll_cursor == date(2024, 1, 1)  # type: ignore[union-attr]
