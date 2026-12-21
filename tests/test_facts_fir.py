"""Ontario FIR loader (stage 7): parsing, concept map, upsert, get_fact on a municipality.

All rows are SYNTHETIC (made-up municipality and values); DB tests roll back.
"""

import io
import zipfile
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import EntityRow, FactRow, get_engine
from tieout.facts.aliases import CONCEPTS, MUNICIPAL_CONCEPTS, MUNICIPAL_SYNONYMS, canonical
from tieout.facts.fir import (
    FirError,
    FirRow,
    Municipality,
    iter_rows,
    load_rows,
    slc_ref,
    zip_lines,
)
from tieout.facts.tools import get_fact

HEADER = (
    "MARSYEAR,ASSESSMENT_CODE,MUNICIPALITY_DESC,MUNID,MSO_NUMBER,SGC_CODE,UT_NUMBER,"
    "MTYPE_CODE,TIER_CODE,LAST_UPDATE_DATE,SCHEDULE_DESC,SUB_SCHEDULE_DESC,"
    "SCHEDULE_LINE_DESC,SCHEDULE_COLUMN_DESC,SLC,DATATYPE_DESC,AMOUNT,VALUE_TEXT"
)


def _line(munid: str, name: str, slc: str, dtype: str, amount: str, text: str = "") -> str:
    return (
        f'2023,"9999","{name}", {munid},11,"{munid}",1,"1","LT","20240501",'
        f'"CONSOLIDATED STATEMENT","SUB","Line desc","Col desc","{slc}","{dtype}",'
        f"   {amount},{text}"
    )


CSV = "\n".join(
    [
        HEADER,
        _line("90001", "TEST Town T", "slc.02X.L0020.C01.02", "text", "", '"Jane Treasurer"'),
        _line("90001", "TEST Town T", "slc.10X.L9910.C01.01", "currency", "331621952"),
        _line("90001", "TEST Town T", "slc.70X.L9940.C01.01", "currency", "-1500.5"),
        _line("90001", "TEST Town T", "slc.99X.L0001.C01.01", "currency", "7"),  # unmapped
        _line("90002", "Other C", "slc.10X.L9910.C01.01", "currency", "5"),  # not tracked
    ]
)


def _rows() -> list[FirRow]:
    slcs = {"slc.10X.L9910.C01.01", "slc.70X.L9940.C01.01", "slc.02X.L0020.C01.02"}
    return list(iter_rows(io.StringIO(CSV), {"90001"}, slcs))


def test_iter_rows_keeps_numeric_mapped_rows_of_tracked_municipalities() -> None:
    rows = _rows()
    assert [r.slc for r in rows] == ["slc.10X.L9910.C01.01", "slc.70X.L9940.C01.01"]
    assert rows[0].value == Decimal("331621952") and rows[1].value == Decimal("-1500.5")
    assert rows[0].updated == date(2024, 5, 1) and rows[0].year == 2023


def test_zip_lines_reads_the_single_csv(tmp_path: Path) -> None:
    p = tmp_path / "fir_data_2023_20990101.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("fir_data_2023.csv", CSV.encode("utf-8"))
    assert len(list(iter_rows(zip_lines(p), {"90001"}, {"slc.10X.L9910.C01.01"}))) == 1


def test_slc_ref() -> None:
    assert slc_ref("slc.10X.L9910.C01.01") == "SLC 10 9910 01"
    assert slc_ref("slc.51A.L9910.C01.03") == "SLC 51A 9910 03"
    assert slc_ref("slc.20X.L0320.C02.05") == "SLC 20 0320 05 (section 02)"


def test_municipal_concepts_are_consistent() -> None:
    seen: dict[str, str] = {}
    for c in [*CONCEPTS.values(), *MUNICIPAL_CONCEPTS.values()]:
        for slc in c.fir:
            assert slc.startswith("slc.") and len(slc.split(".")) == 5, slc
            assert slc not in seen, f"{slc} under {seen.get(slc)} and {c.name}"
            seen[slc] = c.name
    for c in MUNICIPAL_CONCEPTS.values():
        assert c.unit == "CAD" and not c.tags and c.fir
        assert c.name not in CONCEPTS
    assert all(v in MUNICIPAL_CONCEPTS for v in MUNICIPAL_SYNONYMS.values())


def test_for_entity_and_canonical() -> None:
    rev = CONCEPTS["Revenue"]
    assert rev.for_entity("municipality") == (("slc.10X.L9910.C01.01",), "CAD")
    assert rev.for_entity("company")[1] == "USD"
    assert canonical("annual surplus") is MUNICIPAL_CONCEPTS["AnnualSurplus"]
    assert canonical("slc.10X.L9910.C01.01") is rev
    assert MUNICIPAL_CONCEPTS["TotalExpenses"].for_entity("company")[0] == ()


def test_municipal_names_match_without_prefix() -> None:
    from tieout.retrieval.filters import match_entities

    ents = [(1, "City of Burlington"), (2, "City of St. Catharines"), (3, "Town of Oakville")]
    assert match_entities("What was Burlington's 2023 surplus?", ents) == (1,)
    assert match_entities("St Catharines total revenue 2024", ents) == (2,)
    assert match_entities("Compare Oakville and Burlington", ents) == (1, 3)


# --- DB ----------------------------------------------------------------------------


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


@pytest.fixture
def town(session: Session, monkeypatch: pytest.MonkeyPatch) -> EntityRow:
    monkeypatch.setattr(
        "tieout.facts.fir.MUNICIPALITIES", {"TEST Town": Municipality("90001", "TEST Town T")}
    )
    e = EntityRow(name="TEST Town", entity_type="municipality", on_watchlist=True)
    session.add(e)
    session.flush()
    return e


def test_load_and_get_fact(session: Session, town: EntityRow) -> None:
    counts = load_rows(session, _rows()[:2], {"90001": town.id})
    assert counts == {"rows": 2, "written": 2}
    r = get_fact(session, "TEST Town", "Revenue", "FY2023")
    assert r.status == "found" and r.value == Decimal("331621952") and r.unit == "CAD"
    assert r.period_start == date(2023, 1, 1) and r.period_end == date(2023, 12, 31)
    assert r.provenance is not None
    assert r.provenance.source == "fir" and r.provenance.accession_no == "FIR2023-90001"
    assert r.provenance.source_ref is not None
    assert r.provenance.source_ref.startswith("SLC 10 9910 01")
    liab = get_fact(session, "TEST Town", "total liabilities", "2023")
    assert liab.status == "found" and liab.value == Decimal("-1500.5")
    assert liab.period_start is None  # balance at year end
    # a company-only concept has no FIR line
    eps = get_fact(session, "TEST Town", "EPSDiluted", "FY2023")
    assert eps.status == "not_found" and "municipality" in (eps.reason or "")


def test_reload_is_idempotent_and_newer_update_wins(session: Session, town: EntityRow) -> None:
    rows = _rows()[:1]
    load_rows(session, rows, {"90001": town.id})
    assert load_rows(session, rows, {"90001": town.id})["written"] == 0
    newer = FirRow(**{**rows[0].__dict__, "value": Decimal("1"), "updated": date(2025, 1, 1)})
    assert load_rows(session, [newer], {"90001": town.id})["written"] == 1
    older = FirRow(**{**rows[0].__dict__, "value": Decimal("2"), "updated": date(2020, 1, 1)})
    assert load_rows(session, [older], {"90001": town.id})["written"] == 0
    v = session.scalar(select(FactRow.value).where(FactRow.entity_id == town.id))
    assert v == Decimal("1")


def test_name_mismatch_is_refused(session: Session, town: EntityRow) -> None:
    bad = FirRow(**{**_rows()[0].__dict__, "municipality": "Someone Else C"})
    with pytest.raises(FirError):
        load_rows(session, [bad], {"90001": town.id})
