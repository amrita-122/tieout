"""Amendments (stage 5 step 7) against local Postgres. Rolled back."""

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.changes.amend import apply_amendment
from tieout.changes.comparable import load_filings, previous_comparable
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


def doc(s: Session, eid: int, title: str, form: str, end: date, h: str) -> DocumentRow:
    d = DocumentRow(entity_id=eid, title=title, doc_type=form, period_end=end, raw_hash=h * 64)
    s.add(d)
    s.flush()
    return d


def test_amendment_supersedes_original_and_lists_reports_to_rerun(session: Session) -> None:
    ent = EntityRow(name="TEST-amend", entity_type="company")
    session.add(ent)
    session.flush()
    fy22 = doc(session, ent.id, "T_2022_10K", "10-K", date(2022, 12, 31), "a")
    fy23 = doc(session, ent.id, "T_2023_10K", "10-K", date(2023, 12, 31), "b")
    fy24 = doc(session, ent.id, "T_2024_10K", "10-K", date(2024, 12, 31), "c")
    session.add(
        ChangeRow(
            entity_id=ent.id,
            new_doc_id=fy24.id,
            old_doc_id=fy23.id,
            change_type="numeric",
            concept_or_item="Revenue",
        )
    )
    amd = doc(session, ent.id, "T_2023_10KA", "10-K/A", date(2023, 12, 31), "d")

    r = apply_amendment(session, amd)
    assert r.original_id == fy23.id and r.rerun_reports == sorted([amd.id, fy24.id])
    assert fy23.status == "superseded" and amd.supersedes_doc_id == fy23.id

    fs = load_filings(session, ent.id)
    new24 = next(f for f in fs if f.id == fy24.id)
    prev = previous_comparable(new24, fs)
    assert prev is not None and prev.id == amd.id  # FY2024 now compares against the 10-K/A
    a = next(f for f in fs if f.id == amd.id)
    assert previous_comparable(a, fs).id == fy22.id  # type: ignore[union-attr]

    again = apply_amendment(session, amd)  # idempotent
    assert again.original_id == fy23.id and fy23.status == "superseded"


def test_non_amendment_or_no_original_is_a_no_op(session: Session) -> None:
    ent = EntityRow(name="TEST-amend2", entity_type="company")
    session.add(ent)
    session.flush()
    k = doc(session, ent.id, "U_2023_10K", "10-K", date(2023, 12, 31), "e")
    assert apply_amendment(session, k).original_id is None
    lone = doc(session, ent.id, "U_2021_10KA", "10-K/A", date(2021, 12, 31), "f")
    assert apply_amendment(session, lone).original_id is None and k.status == "active"
