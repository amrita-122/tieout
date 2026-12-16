"""Change report builder on a real pair (Corning FY2021 → FY2022). Rolled back."""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.changes.comparable import Filing, load_filings, pairs
from tieout.changes.report import ReportConfig, build_pair, write_rows
from tieout.db import ChangeRow, DocumentRow, get_engine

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


def _corning(s: Session) -> tuple[Filing, Filing]:
    doc = s.scalar(select(DocumentRow).where(DocumentRow.title == "CORNING_2022_10K"))
    if doc is None:
        pytest.skip("corpus not ingested")
    return next(p for p in pairs(load_filings(s, doc.entity_id)) if p[0].id == doc.id)


def test_corning_numeric_report_and_idempotent_write(session: Session) -> None:
    new, old = _corning(session)
    cfg = ReportConfig(risk=False)
    rows = build_pair(session, new, old, cfg, None)
    by = {(r.change_type, r.concept_or_item): r for r in rows}
    assert ("numeric", "Revenue") not in by  # +0.8%: not material
    ni = by[("numeric", "NetIncome")]
    assert ni.old_value == Decimal(1906e6) and ni.new_value == Decimal(1316e6)
    assert ni.evidence is not None
    assert ni.evidence["new"]["page_no"] == 23 and ni.evidence["new"]["page_id"] is not None
    assert ni.evidence["old"] is not None and ni.evidence["old"]["page_id"] is not None

    n1 = write_rows(session, new.id, rows)
    rows2 = build_pair(session, new, old, cfg, None)
    n2 = write_rows(session, new.id, rows2)
    stored = session.scalars(select(ChangeRow).where(ChangeRow.new_doc_id == new.id)).all()
    assert n1 == n2 == len(stored)
