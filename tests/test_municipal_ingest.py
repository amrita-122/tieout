"""Stage-7 municipal corpus: source manifest, document metadata, FIR fact linking."""

from collections import Counter
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import DocumentRow, EntityRow, FactRow, get_engine
from tieout.facts.fir import MUNICIPALITIES, Municipality
from tieout.ingest.fetch import ALLOWED_HOSTS
from tieout.ingest.municipal import Source, link_fir_facts, load_sources


def test_sources_cover_the_approved_corpus() -> None:
    src = load_sources()
    assert len(src) == 20
    by_entity = Counter(s.entity for s in src)
    assert set(by_entity) == set(MUNICIPALITIES) and set(by_entity.values()) == {5}
    for e in MUNICIPALITIES:
        got = sorted((s.year, s.kind) for s in src if s.entity == e)
        assert got == [(2022, "FS"), (2023, "FS"), (2024, "BUDGET"), (2024, "FS"), (2025, "BUDGET")]
    for s in src:
        u = urlparse(s.url)
        assert u.scheme == "https" and u.hostname in ALLOWED_HOSTS, s.url


def test_source_metadata() -> None:
    s = Source("City of Burlington", 2023, "FS", "https://www.burlington.ca/media/a/b.pdf")
    assert s.title == "BURLINGTON_2023_FS"
    assert s.dest.parts[-2:] == ("burlington", "b.pdf")
    m = s.meta()
    assert m["doc_type"] == "FS" and m["fiscal_period"] == "FY2023"
    assert m["period_end"] == date(2023, 12, 31) and m["source_url"] == s.url


def test_bad_source_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "s.yaml"
    p.write_text(
        "documents:\n  - {entity: City of Burlington, year: 2023, kind: MEMO, url: https://x}\n"
    )
    with pytest.raises(ValueError):
        load_sources(p)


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


def test_link_fir_facts_only_for_statements(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "tieout.ingest.municipal.MUNICIPALITIES", {"TEST Town": Municipality("90001", "TEST T")}
    )
    ent = EntityRow(name="TEST Town", entity_type="municipality")
    session.add(ent)
    session.flush()
    doc = DocumentRow(entity_id=ent.id, title="TEST_2023_FS", doc_type="FS", raw_hash="f" * 64)
    session.add(doc)
    session.add(
        FactRow(
            entity_id=ent.id,
            concept="slc.10X.L9910.C01.01",
            period="2023-01-01/2023-12-31",
            unit="CAD",
            value=Decimal(1),
            scale=1,
            source="fir",
            period_start=date(2023, 1, 1),
            period_end=date(2023, 12, 31),
            accession_no="FIR2023-90001",
        )
    )
    session.flush()
    budget = Source("TEST Town", 2023, "BUDGET", "https://x/b.pdf")
    assert link_fir_facts(session, doc, budget) == 0
    fs = Source("TEST Town", 2023, "FS", "https://x/f.pdf")
    assert link_fir_facts(session, doc, fs) == 1
    assert link_fir_facts(session, doc, fs) == 0  # already linked


def test_renderer_finds_municipal_pdfs() -> None:
    """Evidence page images for municipal documents come from data/raw/municipal."""
    from tieout.api import render
    from tieout.ingest.municipal import load_sources

    src = next(s for s in load_sources() if s.title == "OAKVILLE_2024_FS")
    assert render._municipal_pdfs()["OAKVILLE_2024_FS"] == src.dest
    if src.dest.exists():  # raw files are local only; the hash check still applies
        import pytest

        with pytest.raises(ValueError, match="does not match"):
            render.raw_pdf("OAKVILLE_2024_FS", "0" * 64)
