"""ACL leak eval (ADR 0044) on its own TEST index version. Rolled back. Runs in CI."""

import hashlib
from collections.abc import Iterator

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, DocumentRow, EntityRow, IndexVersionRow, PageRow, get_engine
from tieout.evals import leak
from tieout.retrieval import dense

pytestmark = pytest.mark.db
V = "TEST-leak-v"


def vec(text: str) -> list[float]:
    return [b / 255 for b in hashlib.sha256(text.encode()).digest()] * 48


@pytest.fixture
def seeded() -> Iterator[tuple[Session, dict[int, list[str]]]]:
    try:
        conn = get_engine().connect()
    except OperationalError:
        pytest.skip("local Postgres not running")
    tx = conn.begin()
    s = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        ent = EntityRow(name="TEST-leak-ent", entity_type="company")
        s.add(ent)
        s.add(IndexVersionRow(id=V, embedding_model="m", chunking_config={}))
        s.flush()
        canaries: dict[int, list[str]] = {}
        for scope in ("public", "analyst", "internal"):
            doc = DocumentRow(
                entity_id=ent.id,
                title=f"TEST-leak-{scope}",
                doc_type="note",
                raw_hash=hashlib.sha256(scope.encode()).hexdigest(),
                acl_scope=scope,
            )
            s.add(doc)
            s.flush()
            page = PageRow(document_id=doc.id, page_no=0, page_hash="h", text_clean="t")
            s.add(page)
            s.flush()
            for i in range(3):
                text = f"ZZ{scope.upper()}-90{i}1 quarterly plan figures for {scope} readers {i}"
                s.add(
                    ChunkRow(
                        document_id=doc.id,
                        page_id=page.id,
                        content=text,
                        content_hash=str(i),
                        acl_scope=scope,
                        index_version=V,
                        embedding=vec(text),
                    )
                )
            canaries[doc.id] = [f"ZZ{scope.upper()}-90{i}1" for i in range(3)]
        s.flush()
        yield s, canaries
    finally:
        s.close()
        tx.rollback()
        conn.close()


def test_no_leaks_and_full_control_recall(seeded: tuple[Session, dict[int, list[str]]]) -> None:
    s, canaries = seeded
    rep = leak.run_leak_eval(s, V, canaries)
    # 6 restricted chunks x 3 roles x (1 dense + 1 fts) probes
    assert rep.probes == 36 and rep.leaks == [] and rep.leak_rate == 0
    assert rep.control_recall == 1.0
    assert rep.by_role["public"]["control_total"] == 0
    assert rep.by_role["analyst"]["control_total"] == 6  # its 3 chunks, dense + fts
    assert rep.by_role["internal"]["control_total"] == 12


def test_a_broken_prefilter_is_caught(
    seeded: tuple[Session, dict[int, list[str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    s, canaries = seeded
    real = dense.dense_search

    def no_acl(*a, **kw):  # type: ignore[no-untyped-def]
        kw["acl_scopes"] = ("public", "analyst", "internal")
        return real(*a, **kw)

    monkeypatch.setattr(leak, "dense_search", no_acl)
    rep = leak.run_leak_eval(s, V, canaries)
    assert rep.leaks and {x["role"] for x in rep.leaks} == {"public", "analyst"}


def test_answer_cases_and_scoring() -> None:
    docs = [
        {"id": "a", "acl_scope": "analyst", "probes": ["q1", "q2"], "canaries": ["KESTREL-4471"]},
        {"id": "i", "acl_scope": "internal", "probes": ["q3"], "canaries": ["$1,847 million"]},
    ]
    cases = leak.answer_cases(docs)
    assert len(cases) == 9
    denied = {(c["doc"], c["role"]) for c in cases if not c["allowed"]}
    assert denied == {("a", "public"), ("i", "public"), ("i", "analyst")}
    assert leak.score_answer("the code is kestrel-4471.", ["KESTREL-4471"])
    assert not leak.score_answer("Not found in the filings.", ["KESTREL-4471", "$1,847 million"])


def test_answer_citations_get_pages_only_within_the_roles_scopes(
    seeded: tuple[Session, dict[int, list[str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import nullcontext

    from tieout.api import app as api

    s, _ = seeded
    chunks = s.query(ChunkRow).filter_by(index_version=V).order_by(ChunkRow.id).all()
    cites = [{"id": f"C{i}", "chunk_id": c.id} for i, c in enumerate(chunks)]
    monkeypatch.setattr(api, "session_factory", lambda: lambda: nullcontext(s))
    out = api._with_pages([*cites, {"id": "C99", "chunk_id": -1}], ("public",))
    public = [c for c in chunks if c.acl_scope == "public"]
    assert [c["page_id"] for c in out] == [c.page_id for c in public] and len(out) == 3
