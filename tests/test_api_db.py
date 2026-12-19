"""REST API against the local DB (stage 4). Needs the corpus and the numeric change
reports (`python -m tieout.changes.report --all --no-risk`); skips otherwise. Rolled back."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.api.app import app, db
from tieout.db import ChangeRow, DocumentRow, EntityRow, PageRow, get_engine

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


@pytest.fixture
def client(session: Session) -> Iterator[TestClient]:
    # pin to the FinanceBench corpus: hide live-ingested filings (EDGAR, stage 5) inside
    # this test's transaction, which is rolled back
    session.execute(
        text("update documents set status = 'deleted' where source_url like :u"),
        {"u": "https://www.sec.gov/Archives/%"},
    )
    corning = session.scalar(select(DocumentRow).where(DocumentRow.title == "CORNING_2022_10K"))
    if (
        corning is None
        or session.scalar(select(ChangeRow.id).where(ChangeRow.new_doc_id == corning.id).limit(1))
        is None
    ):
        pytest.skip("needs the corpus and the change reports")
    app.dependency_overrides[db] = lambda: session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _corning(session: Session) -> DocumentRow:
    d = session.scalar(select(DocumentRow).where(DocumentRow.title == "CORNING_2022_10K"))
    assert d is not None
    return d


def test_health_and_watchlist(client: TestClient, session: Session) -> None:
    assert client.get("/health").json() == {"status": "ok", "role": "public"}
    ents = {e["name"]: e for e in client.get("/entities").json()}
    c = ents["Corning"]
    assert c["latest_filing"]["title"] == "CORNING_2022_10K"
    assert c["latest_filing"]["has_report"] and c["flagged_changes"] > 0
    docs = client.get(f"/entities/{c['id']}/documents").json()
    assert [d["title"] for d in docs][:2] == ["CORNING_2022_10K", "CORNING_2021_10K"]


def test_report_and_evidence(client: TestClient, session: Session) -> None:
    rep = client.get(f"/documents/{_corning(session).id}/changes").json()
    assert rep["previous"]["title"] == "CORNING_2021_10K"
    line = next(x for x in rep["changes"] if x["concept_or_item"] == "NetIncome")
    assert line["change_type"] == "numeric" and line["badge"] in ("·", "✓", "⚠", "—")
    ev = client.get(f"/changes/{line['id']}/evidence").json()
    assert ev["new_page"]["page_no"] == 23 and ev["new_page"]["width"] > 0
    assert ev["new_page"]["image_url"] == f"/pages/{ev['new_page']['page_id']}/image"
    assert ev["old_page"]["document"] == "CORNING_2021_10K"


def test_page_image_renders_png(client: TestClient, session: Session) -> None:
    page_id = session.scalar(
        select(PageRow.id).where(PageRow.document_id == _corning(session).id, PageRow.page_no == 23)
    )
    meta = client.get(f"/pages/{page_id}").json()
    assert meta["page_no"] == 23 and meta["text"]
    img = client.get(f"/pages/{page_id}/image")
    assert img.status_code == 200 and img.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert session.get(PageRow, page_id).render_path.startswith("data/derived/renders/")  # type: ignore[union-attr]


def test_acl_hides_non_public_documents(client: TestClient, session: Session) -> None:
    ent = EntityRow(name="TEST-acl", entity_type="company")
    session.add(ent)
    session.flush()
    doc = DocumentRow(
        entity_id=ent.id,
        title="SYNTHETIC_MEMO",
        doc_type="memo",
        raw_hash="e" * 64,
        acl_scope="internal",
    )
    session.add(doc)
    session.flush()
    pg = PageRow(document_id=doc.id, page_no=0, page_hash="0" * 64, text_clean="SYNTHETIC secret")
    ch = ChangeRow(entity_id=ent.id, new_doc_id=doc.id, change_type="numeric", concept_or_item="X")
    session.add_all([pg, ch])
    session.flush()
    assert client.get(f"/documents/{doc.id}/changes").status_code == 404
    assert client.get(f"/changes/{ch.id}/evidence").status_code == 404
    assert client.get(f"/pages/{pg.id}").status_code == 404
    assert client.get(f"/entities/{ent.id}/documents").status_code == 404
    assert "TEST-acl" not in {e["name"] for e in client.get("/entities").json()}
