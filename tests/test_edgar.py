"""EDGAR poller (ADR 0041/0047) on a SYNTHETIC submissions fixture. No SEC traffic."""

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import OperationalError

from tieout.db import DocumentRow, EntityRow, JobRow, session_factory
from tieout.ingest.edgar import (
    CorpusDoc,
    EdgarFiling,
    fixture_fetcher,
    parse_submissions,
    poll_entity,
    select_new,
)

FIX = Path(__file__).parent / "fixtures" / "edgar"
CIK = "0000099999"


def filings() -> list[EdgarFiling]:
    return parse_submissions(fixture_fetcher(FIX)(CIK))


def test_parse_keeps_periodic_forms_sorted_with_archive_urls() -> None:
    fs = filings()
    assert [f.form for f in fs] == ["10-K", "10-K", "10-K", "10-Q", "10-Q", "10-K"]  # no 8-K
    assert fs[0].filed == date(2022, 2, 14) and fs[0].report_date == date(2021, 12, 31)
    assert fs[-1].url == (
        "https://www.sec.gov/Archives/edgar/data/99999/000009999926000012/synx-20251231.htm"
    )


def test_first_poll_picks_only_the_next_comparable_10k_and_jumps_cursor() -> None:
    corpus = [
        CorpusDoc("0000099999-22-000011", "10-K", date(2021, 12, 31)),
        CorpusDoc("0000099999-23-000015", "10-K", date(2022, 12, 31)),
    ]
    picked, cursor = select_new(filings(), corpus, None)
    assert [f.accession for f in picked] == ["0000099999-24-000007"]  # FY2023 10-K
    assert cursor == date(2026, 2, 10)  # newest in the feed: no backlog flood later


def test_first_poll_without_corpus_10k_ingests_nothing() -> None:
    picked, cursor = select_new(filings(), [], None)
    assert picked == [] and cursor == date(2026, 2, 10)


def test_later_polls_take_everything_after_the_cursor() -> None:
    picked, cursor = select_new(filings(), [], date(2024, 3, 1))
    assert [f.accession for f in picked] == [
        "0000099999-24-000031",
        "0000099999-25-000044",
        "0000099999-26-000012",
    ]
    assert cursor == date(2026, 2, 10)
    assert select_new(filings(), [], cursor) == ([], cursor)  # nothing new → cursor stays


@pytest.mark.db
def test_poll_entity_enqueues_once_and_moves_cursor() -> None:
    sf = session_factory()
    try:
        with sf() as s:
            s.execute(text("select 1"))
    except OperationalError:
        pytest.skip("local Postgres not running")
    name = "SYNTHETIC Example Corp (TEST)"
    with sf() as s:
        ent = EntityRow(name=name, entity_type="company", cik=CIK, on_watchlist=True)
        s.add(ent)
        s.flush()
        s.add(
            DocumentRow(
                entity_id=ent.id,
                title="TEST-SYNX-2022-10K",
                doc_type="10-K",
                period_end=date(2022, 12, 31),
                accession_no="0000099999-23-000015",
                raw_hash="9" * 64,
            )
        )
        s.commit()
        try:
            r1 = poll_entity(s, ent, fixture_fetcher(FIX))
            assert r1.picked == ["0000099999-24-000007"] and len(r1.enqueued) == 1
            job = s.get(JobRow, r1.enqueued[0])
            assert job is not None and job.kind == "ingest_filing"
            assert job.payload["form"] == "10-K" and job.payload["entity_id"] == ent.id
            assert ent.poll_cursor == date(2026, 2, 10) and ent.last_polled_at is not None
            r2 = poll_entity(s, ent, fixture_fetcher(FIX))
            assert r2.picked == [] and r2.enqueued == []
            ent.poll_cursor = None  # a reset cursor re-picks it, but the queue dedupes
            r3 = poll_entity(s, ent, fixture_fetcher(FIX))
            assert r3.picked == ["0000099999-24-000007"] and r3.enqueued == []
        finally:
            s.rollback()
            s.execute(delete(JobRow).where(JobRow.dedupe_key.like("ingest:0000099999-%")))
            s.execute(delete(DocumentRow).where(DocumentRow.entity_id == ent.id))
            s.execute(delete(EntityRow).where(EntityRow.id == ent.id))
            s.commit()
            assert s.scalar(select(EntityRow.id).where(EntityRow.name == name)) is None
