"""Offline end to end (stage 5 step 5): poll a SYNTHETIC feed → the worker ingests the
new 10-K (render, Docling, facts, index with a fake embedder) → builds its change
report. A re-run is a no-op. Everything created is removed afterwards."""

import hashlib
from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import OperationalError

from tieout.config import DERIVED_DIR
from tieout.db import (
    ChangeRow,
    ChunkRow,
    DocumentRow,
    EntityRow,
    FactRow,
    IndexVersionRow,
    JobRow,
    session_factory,
)
from tieout.ingest import live
from tieout.ingest.edgar import fixture_fetcher, poll_entity
from tieout.jobs import handlers
from tieout.jobs.worker import Worker
from tieout.llm.base import Usage

pytestmark = pytest.mark.db
FIX = Path(__file__).parent / "fixtures" / "edgar"
TEST_VERSION = "TEST-live-v"
CIK = "0000099999"
NAME = "SYNTHETIC Example Corp (TEST-live)"


class FakeEmbedder:
    model = "text-embedding-3-small"

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> tuple[list[list[float]], Usage]:
        self.calls += len(texts)
        vecs = []
        for t in texts:
            h = hashlib.sha256(t.encode()).digest()
            vecs.append([b / 255 for b in h] * 48)  # 32 * 48 = 1536
        return vecs, Usage(model=self.model)


def payload(ent_id: int, acc: str, doc: str, filed: str, report: str) -> dict[str, object]:
    return {
        "entity_id": ent_id,
        "cik": CIK,
        "accession": acc,
        "form": "10-K",
        "filed": filed,
        "report_date": report,
        "primary_doc": doc,
        "url": f"https://www.sec.gov/Archives/edgar/data/99999/{acc.replace('-', '')}/{doc}",
    }


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[int, FakeEmbedder]]:
    sf = session_factory()
    try:
        with sf() as s:
            s.execute(text("select 1"))
    except OperationalError:
        pytest.skip("local Postgres not running")
    try:
        import playwright  # noqa: F401
    except ImportError:
        pytest.skip("playwright missing")
    monkeypatch.setattr(live, "FILINGS_DIR", tmp_path / "raw")
    emb = FakeEmbedder()
    monkeypatch.setattr(handlers, "SOURCES", live.fixture_sources(FIX, emb))
    # its own index version, so the test never writes to struct-v1 and runs on an empty DB
    from tieout.index import versions
    from tieout.index.structured import ChunkingConfig

    monkeypatch.setattr(versions, "active_version", lambda s: TEST_VERSION)
    with sf() as s:
        if s.get(IndexVersionRow, TEST_VERSION) is None:
            s.add(
                IndexVersionRow(
                    id=TEST_VERSION,
                    embedding_model=emb.model,
                    chunking_config=ChunkingConfig().as_dict(),
                )
            )
        ent = EntityRow(name=NAME, entity_type="company", cik=CIK, on_watchlist=True)
        s.add(ent)
        s.commit()
        eid = ent.id
    try:
        yield eid, emb
    finally:
        with sf() as s:
            hashes = s.scalars(
                select(DocumentRow.raw_hash).where(DocumentRow.entity_id == eid)
            ).all()
            docs = select(DocumentRow.id).where(DocumentRow.entity_id == eid)
            s.execute(delete(ChangeRow).where(ChangeRow.entity_id == eid))
            s.execute(delete(FactRow).where(FactRow.entity_id == eid))
            s.execute(delete(JobRow).where(JobRow.payload["entity_id"].as_integer() == eid))
            s.execute(delete(JobRow).where(JobRow.payload["doc_id"].as_integer().in_(docs)))
            s.execute(delete(DocumentRow).where(DocumentRow.entity_id == eid))
            s.execute(delete(EntityRow).where(EntityRow.id == eid))
            s.execute(delete(ChunkRow).where(ChunkRow.index_version == TEST_VERSION))
            s.execute(delete(IndexVersionRow).where(IndexVersionRow.id == TEST_VERSION))
            s.commit()
        for h in hashes:
            for p in (
                DERIVED_DIR / "units" / f"{h}.jsonl",
                DERIVED_DIR / "quarantine" / f"{h}.jsonl",
                DERIVED_DIR / "html_pdf" / f"{h}.pdf",
            ):
                p.unlink(missing_ok=True)
            for p in (DERIVED_DIR / "docling").glob(f"{h}*"):
                p.unlink()


def test_poll_to_report_with_no_manual_step(env: tuple[int, FakeEmbedder]) -> None:
    eid, emb = env
    sf = session_factory()
    with sf() as s:  # the worker claims any due job: never run beside a real queue
        busy = s.scalar(
            text(
                "select count(*) from jobs where status in ('queued', 'running')"
                " and coalesce(dedupe_key, '') not like 'ingest:0000099999-%'"
            )
        )
    if busy:
        pytest.skip(f"{busy} real jobs are queued or running; this test would claim them")
    w = Worker(sf, handlers.REGISTRY, name="test-live", lease_s=600)
    # seed: last year's 10-K is already in the corpus (ingested by the same path)
    with sf() as s:
        r0 = live.ingest_filing(
            s,
            payload(eid, "0000099999-23-000015", "synx-20221231.htm", "2023-02-13", "2022-12-31"),
            handlers.SOURCES,  # type: ignore[arg-type]
        )
    assert r0.title == "SYNTHETICEXAMPLECORPTESTLIVE_2022_10K" and r0.chunks_added > 0

    # poll → one ingest job for the FY2023 10-K; the worker does the rest
    with sf() as s:
        ent = s.get(EntityRow, eid)
        assert ent is not None
        pr = poll_entity(s, ent, fixture_fetcher(FIX))
    assert pr.picked == ["0000099999-24-000007"]
    assert w.run_once() == "done"  # ingest_filing (enqueues build_report)
    assert w.run_once() == "done"  # build_report
    with sf() as s:
        doc = s.scalar(
            select(DocumentRow).where(DocumentRow.accession_no == "0000099999-24-000007")
        )
        assert doc is not None and doc.fiscal_period == "FY2023"
        assert doc.period_end == date(2023, 12, 31) and doc.acl_scope == "public"
        assert s.scalar(select(ChunkRow.id).where(ChunkRow.document_id == doc.id).limit(1))
        rev = s.scalars(
            select(ChangeRow).where(
                ChangeRow.new_doc_id == doc.id, ChangeRow.concept_or_item == "Revenue"
            )
        ).all()
        assert len(rev) == 1 and rev[0].status == "pending"  # explanations off by default
        assert float(rev[0].new_value) == 1_234_000_000 and float(rev[0].old_value) == 1_100_000_000

    # re-run: nothing new is enqueued, re-ingesting the same filing changes nothing
    calls = emb.calls
    with sf() as s:
        ent = s.get(EntityRow, eid)
        assert ent is not None
        assert poll_entity(s, ent, fixture_fetcher(FIX)).enqueued == []
        again = live.ingest_filing(
            s,
            payload(eid, "0000099999-24-000007", "synx-20231231.htm", "2024-02-12", "2023-12-31"),
            handlers.SOURCES,  # type: ignore[arg-type]
        )
    assert again.status == "unchanged" and again.chunks_added == 0 and emb.calls == calls
    assert w.run_once() is None
