"""Alias map, period normalization, get_fact (DB, synthetic facts) and calculator."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import ConceptAliasRow, EntityRow, FactRow, get_engine
from tieout.facts.aliases import CONCEPTS, SYNONYMS, all_concepts, canonical, sync_aliases
from tieout.facts.periods import FiscalPeriod, parse_period, span_of
from tieout.facts.tools import CalcError, calculator, get_fact

# --- aliases -------------------------------------------------------------------


def test_alias_map_is_consistent() -> None:
    seen: dict[str, str] = {}
    for c in CONCEPTS.values():
        assert c.kind in ("duration", "instant")
        assert c.unit in ("USD", "USD/shares", "shares")
        assert c.tags, c.name
        for t in c.tags:
            assert ":" in t
            assert t not in seen, f"{t} under {seen.get(t)} and {c.name}"
            seen[t] = c.name
    assert all(v in CONCEPTS for v in SYNONYMS.values())
    assert all(k == k.lower() for k in SYNONYMS)


def test_canonical_by_name_synonym_and_tag() -> None:
    assert canonical("Revenue") is CONCEPTS["Revenue"]
    assert canonical("Net Sales") is CONCEPTS["Revenue"]
    assert canonical("capex") is CONCEPTS["CapitalExpenditure"]
    assert (
        canonical("us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax")
        is CONCEPTS["Revenue"]
    )
    assert canonical("vibes") is None


# --- periods -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end", "span"),
    [
        (None, date(2022, 12, 31), "instant"),
        (date(2023, 4, 3), date(2023, 7, 2), "3M"),
        (date(2023, 1, 1), date(2023, 7, 2), "6M"),
        (date(2022, 1, 1), date(2022, 9, 30), "9M"),
        (date(2022, 1, 30), date(2023, 1, 28), "FY"),  # 52-week year
        (date(2022, 1, 1), date(2022, 2, 15), "other"),
    ],
)
def test_span_of(start: date | None, end: date, span: str) -> None:
    assert span_of(start, end) == span


def test_parse_period() -> None:
    assert parse_period("FY2022").fiscal == FiscalPeriod(2022, "FY")
    assert parse_period("FY 22").fiscal == FiscalPeriod(2022, "FY")
    assert parse_period("2019").fiscal == FiscalPeriod(2019, "FY")
    q = parse_period("Q2 FY2023")
    assert q.fiscal == FiscalPeriod(2023, "Q2") and q.span == "3M"
    assert parse_period("FY23 Q2", span="6M").span == "6M"
    assert parse_period("2022-12-31").span == "instant"
    r = parse_period("2022-01-01/2022-12-31")
    assert r.start == date(2022, 1, 1) and r.end == date(2022, 12, 31)
    with pytest.raises(ValueError):
        parse_period("last year")
    with pytest.raises(ValueError):
        parse_period("FY2022", span="weekly")


# --- get_fact (synthetic facts, rolled back) -------------------------------------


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


def _fact(
    ent: EntityRow, concept: str, start: date | None, end: date, val: str, **kw: object
) -> FactRow:
    period = f"{start}/{end}" if start else str(end)
    base: dict[str, object] = {
        "unit": "USD",
        "accession_no": "A-1",
        "form": "10-K",
        "fy": 2023,
        "fp": "FY",
        "filed_date": date(2023, 7, 20),
    }
    base.update(kw)
    return FactRow(
        entity_id=ent.id,
        concept=concept,
        period=period,
        period_start=start,
        period_end=end,
        value=Decimal(val),
        scale=1,
        source="xbrl",
        **base,
    )


@pytest.fixture
def shoe_co(session: Session) -> EntityRow:
    """Fiscal year ends May 31 (non-calendar), with a 10-Q and a restatement."""
    ent = EntityRow(name="TEST Shoe Co", entity_type="company", ticker="TSHOE")
    session.add(ent)
    session.flush()
    rev = "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    session.add_all(
        [
            # FY2023 10-K: FY2023 and comparative FY2022
            _fact(ent, rev, date(2022, 6, 1), date(2023, 5, 31), "51217"),
            _fact(ent, rev, date(2021, 6, 1), date(2022, 5, 31), "46710"),
            _fact(ent, "us-gaap:Assets", None, date(2023, 5, 31), "37531"),
            # FY2024 10-K restates FY2023
            _fact(
                ent,
                rev,
                date(2022, 6, 1),
                date(2023, 5, 31),
                "51000",
                accession_no="A-2",
                fy=2024,
                filed_date=date(2024, 7, 25),
            ),
            _fact(
                ent,
                rev,
                date(2023, 6, 1),
                date(2024, 5, 31),
                "51362",
                accession_no="A-2",
                fy=2024,
                filed_date=date(2024, 7, 25),
            ),
            # Q2 FY2023 10-Q: 3-month and YTD
            _fact(
                ent,
                rev,
                date(2022, 9, 1),
                date(2022, 11, 30),
                "13315",
                accession_no="Q-2",
                form="10-Q",
                fy=2023,
                fp="Q2",
            ),
            _fact(
                ent,
                rev,
                date(2022, 6, 1),
                date(2022, 11, 30),
                "26002",
                accession_no="Q-2",
                form="10-Q",
                fy=2023,
                fp="Q2",
            ),
        ]
    )
    session.flush()
    return ent


@pytest.mark.db
def test_get_fact_non_calendar_fy_original_and_latest(session: Session, shoe_co: EntityRow) -> None:
    r = get_fact(session, "TEST Shoe Co", "revenue", "FY2023")
    assert r.status == "found"
    assert r.value == Decimal("51217") and r.period == "2022-06-01/2023-05-31"
    assert r.provenance is not None and r.provenance.accession_no == "A-1"
    assert r.other_values == 1
    latest = get_fact(session, "tshoe", "Revenue", "FY2023", policy="latest")
    assert latest.value == Decimal("51000")
    pinned = get_fact(session, "TSHOE", "Revenue", "FY2023", as_reported_in="A-2")
    assert pinned.value == Decimal("51000")
    assert get_fact(session, "TSHOE", "Revenue", "FY2024").value == Decimal("51362")


@pytest.mark.db
def test_get_fact_quarter_spans_and_instants(session: Session, shoe_co: EntityRow) -> None:
    assert get_fact(session, "TSHOE", "Revenue", "Q2 FY2023").value == Decimal("13315")
    assert get_fact(session, "TSHOE", "Revenue", "Q2 FY2023", span="6M").value == Decimal("26002")
    a = get_fact(session, "TSHOE", "total assets", "FY2023")
    assert a.value == Decimal("37531") and a.period == "2023-05-31"
    assert get_fact(session, "TSHOE", "Assets", "2023-05-31").value == Decimal("37531")


@pytest.mark.db
def test_get_fact_not_found_reasons(session: Session, shoe_co: EntityRow) -> None:
    assert (get_fact(session, "Nobody Inc", "Revenue", "FY2023").reason or "").startswith(
        "unknown entity"
    )
    assert (get_fact(session, "TSHOE", "vibes", "FY2023").reason or "").startswith(
        "unknown concept"
    )
    assert "no filing" in (get_fact(session, "TSHOE", "Revenue", "FY2010").reason or "")
    miss = get_fact(session, "TSHOE", "Goodwill", "FY2023")
    assert miss.status == "not_found" and miss.searched == list(CONCEPTS["Goodwill"].tags)
    assert get_fact(session, "TSHOE", "Revenue", "sometime").status == "not_found"


@pytest.mark.db
def test_sync_aliases(session: Session) -> None:
    n = sync_aliases(session)
    fir = sum(len(c.fir) for c in all_concepts().values())
    assert n == sum(len(c.tags) for c in CONCEPTS.values()) + fir
    rows = session.scalars(
        select(ConceptAliasRow).where(ConceptAliasRow.source.in_(("xbrl", "fir")))
    ).all()
    assert len(rows) == n
    assert sum(r.source == "fir" for r in rows) == fir
    assert sync_aliases(session) == n  # idempotent


# --- calculator ------------------------------------------------------------------


def test_calculator_basic_and_formula() -> None:
    r = calculator(
        "(rev_2023 - rev_2022) / rev_2022 * 100", {"rev_2023": 51217, "rev_2022": "46710"}
    )
    assert round(r.result, 4) == Decimal("9.6489")
    assert r.formula.startswith("(51217 - 46710) / 46710 * 100 = 9.648897")


def test_calculator_functions_and_exactness() -> None:
    assert calculator("0.1 + 0.2").result == Decimal("0.3")
    assert calculator("avg(a, b, c)", {"a": 1, "b": 2, "c": 6}).result == Decimal(3)
    assert calculator("round(a / b, 2)", {"a": 2, "b": 3}).result == Decimal("0.67")
    assert calculator("max(a, -b)", {"a": -5, "b": 2}).result == Decimal(-2)
    assert calculator("abs(x)", {"x": "-3.5"}).result == Decimal("3.5")


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os')",
        "a ** 2",
        "open('x')",
        "a.real",
        "[1, 2]",
        "1 if a else 2",
        "a / 0",
        "unknown + 1",
        "1 +",
        "x" * 600,
        "True + 1",
        "round(a, n=2)",
    ],
)
def test_calculator_rejects(expr: str) -> None:
    with pytest.raises(CalcError):
        calculator(expr, {"a": 1})


def test_calculator_rejects_non_numeric_input() -> None:
    with pytest.raises(CalcError):
        calculator("a + 1", {"a": "twelve"})
