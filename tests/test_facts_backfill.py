"""Document metadata backfill from XBRL facts: verified on the cover page, never overwrites."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import DocumentRow, EntityRow, FactRow, PageRow, get_engine
from tieout.facts.backfill import backfill_document, cover_dates


def test_cover_dates() -> None:
    assert "May 31, 2023" in cover_dates(date(2023, 5, 31))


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


def _setup(s: Session, cover: str, accession: str | None = None) -> DocumentRow:
    ent = EntityRow(name="TEST-backfill", entity_type="company")
    s.add(ent)
    s.flush()
    doc = DocumentRow(
        entity_id=ent.id,
        title="TEST_2023_10K",
        doc_type="10-K",
        fiscal_period="FY2023",
        raw_hash="b" * 64,
        accession_no=accession,
        acl_scope="public",
        status="active",
    )
    s.add(doc)
    s.flush()
    s.add(PageRow(document_id=doc.id, page_no=0, page_hash="c" * 64, text_clean=cover))
    s.add(
        FactRow(
            entity_id=ent.id,
            concept="us-gaap:Revenues",
            period="2022-06-01/2023-05-31",
            period_start=date(2022, 6, 1),
            period_end=date(2023, 5, 31),
            unit="USD",
            value=Decimal(1),
            scale=1,
            source="xbrl",
            accession_no="ACC-1",
            form="10-K",
            fy=2023,
            fp="FY",
            filed_date=date(2023, 7, 20),
        )
    )
    s.flush()
    return doc


@pytest.mark.db
def test_backfill_fills_when_cover_page_confirms(session: Session) -> None:
    doc = _setup(session, "FOR THE FISCAL YEAR ENDED MAY 31, 2023")
    out = backfill_document(session, doc)
    assert out.status == "filled"
    assert doc.accession_no == "ACC-1" and doc.filed_date == date(2023, 7, 20)
    assert doc.period_end == date(2023, 5, 31)


@pytest.mark.db
def test_backfill_refuses_unverified_and_mismatch(session: Session) -> None:
    doc = _setup(session, "For the fiscal year ended June 30, 2023")
    assert backfill_document(session, doc).status == "unverified" and doc.accession_no is None


@pytest.mark.db
def test_backfill_never_overwrites(session: Session) -> None:
    doc = _setup(session, "fiscal year ended May 31, 2023", accession="OTHER")
    assert backfill_document(session, doc).status == "mismatch"
    assert doc.accession_no == "OTHER"
