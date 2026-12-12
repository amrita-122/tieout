"""XBRL companyfacts loader: parsing, CIK resolution, entity check, idempotent load."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import DocumentRow, EntityRow, FactRow, get_engine
from tieout.facts.xbrl import (
    COMPANIES,
    XbrlError,
    check_entity,
    iter_facts,
    load_entity,
    period_key,
    resolve_ciks,
)

FIXTURE: dict[str, Any] = {
    "cik": 66740,
    "entityName": "3M CO",
    "facts": {
        "us-gaap": {
            "Revenues": {
                "units": {
                    "USD": [
                        # FY2022 as first reported in the FY2022 10-K
                        {
                            "start": "2022-01-01",
                            "end": "2022-12-31",
                            "val": 34229000000,
                            "accn": "0000066740-23-000014",
                            "fy": 2022,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2023-02-08",
                            "frame": "CY2022",
                        },
                        # same period, restated in the FY2023 10-K
                        {
                            "start": "2022-01-01",
                            "end": "2022-12-31",
                            "val": 34229000001,
                            "accn": "0000066740-24-000016",
                            "fy": 2023,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-07",
                        },
                        # missing accn: skipped
                        {"start": "2021-01-01", "end": "2021-12-31", "val": 1},
                    ]
                }
            },
            "Assets": {
                "units": {
                    "USD": [
                        {
                            "end": "2022-12-31",
                            "val": 46455000000.0,
                            "accn": "0000066740-23-000014",
                            "fy": 2022,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2023-02-08",
                            "frame": "CY2022Q4I",
                        },
                    ]
                }
            },
        },
        "dei": {
            "EntityCommonStockSharesOutstanding": {
                "units": {
                    "shares": [
                        {
                            "end": "2023-01-31",
                            "val": 550000000,
                            "accn": "0000066740-23-000014",
                            "fy": 2022,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2023-02-08",
                        },
                    ]
                }
            }
        },
    },
}


def test_iter_facts_parses_durations_instants_and_skips_bad_rows() -> None:
    facts = list(iter_facts(FIXTURE))
    assert len(facts) == 4
    rev = [f for f in facts if f.concept == "us-gaap:Revenues"]
    assert rev[0].period == "2022-01-01/2022-12-31"
    assert rev[0].value == Decimal("34229000000")
    assert rev[0].filed == date(2023, 2, 8) and rev[0].frame == "CY2022"
    assets = next(f for f in facts if f.concept == "us-gaap:Assets")
    assert assets.period_start is None and assets.period == "2022-12-31"
    assert assets.value == Decimal("46455000000.0")
    assert any(f.concept == "dei:EntityCommonStockSharesOutstanding" for f in facts)


def test_period_key() -> None:
    assert period_key(None, date(2022, 12, 31)) == "2022-12-31"
    assert period_key(date(2022, 1, 1), date(2022, 3, 31)) == "2022-01-01/2022-03-31"


def test_resolve_ciks_uses_ticker_then_fallback() -> None:
    tickers = {
        str(i): {"cik_str": 1000 + i, "ticker": c.ticker}
        for i, c in enumerate(COMPANIES.values())
        if c.cik is None
    }
    tickers["x"] = {"cik_str": 66740, "ticker": "MMM"}
    ciks = resolve_ciks(tickers)
    assert ciks["3M"] == "0000066740"
    assert ciks["Activision Blizzard"] == "0000718877"  # fallback, delisted
    assert set(ciks) == set(COMPANIES)


def test_resolve_ciks_fails_without_cik(monkeypatch: pytest.MonkeyPatch) -> None:
    from tieout.facts import xbrl

    monkeypatch.setitem(xbrl.COMPANIES, "Nowhere", xbrl.Company("NOPE", "nowhere"))
    with pytest.raises(XbrlError):
        resolve_ciks({})


def test_check_entity() -> None:
    check_entity("3M", FIXTURE)
    with pytest.raises(XbrlError):
        check_entity("Boeing", FIXTURE)
    check_entity("Coca-Cola", {"entityName": "COCA COLA CO"})
    check_entity("Johnson & Johnson", {"entityName": "JOHNSON & JOHNSON"})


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


@pytest.mark.db
def test_load_entity_idempotent_keeps_restatements_links_documents(session: Session) -> None:
    ent = EntityRow(name="TEST-facts", entity_type="company")
    session.add(ent)
    session.flush()
    doc = DocumentRow(
        entity_id=ent.id,
        title="t",
        doc_type="10-K",
        raw_hash="e" * 64,
        accession_no="0000066740-23-000014",
        acl_scope="public",
        status="active",
    )
    session.add(doc)
    session.flush()

    assert load_entity(session, ent, FIXTURE) == 4
    assert load_entity(session, ent, FIXTURE) == 0  # re-run is a no-op

    rows = session.scalars(
        select(FactRow)
        .where(FactRow.entity_id == ent.id, FactRow.concept == "us-gaap:Revenues")
        .order_by(FactRow.filed_date)
    ).all()
    assert [r.value for r in rows] == [Decimal("34229000000"), Decimal("34229000001")]
    assert rows[0].document_id == doc.id and rows[1].document_id is None
    assert rows[0].period_start == date(2022, 1, 1) and rows[0].form == "10-K"
    n = session.scalar(select(func.count()).select_from(FactRow).where(FactRow.entity_id == ent.id))
    assert n == 4
