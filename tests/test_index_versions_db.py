"""Index versions (stage 5 step 9): atomic activate/rollback and the eval gate."""

from collections.abc import Iterator

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, DocumentRow, EntityRow, IndexVersionRow, PageRow, get_engine
from tieout.index.versions import activate, active_version, gate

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


def test_activate_and_rollback_keep_exactly_one_active(session: Session) -> None:
    s = session
    s.commit = s.flush  # type: ignore[method-assign]  # stay inside the rolled-back transaction
    ent = EntityRow(name="TEST-versions", entity_type="company")
    s.add(ent)
    s.flush()
    doc = DocumentRow(entity_id=ent.id, title="V", doc_type="10-K", raw_hash="7" * 64)
    s.add(doc)
    s.flush()
    page = PageRow(document_id=doc.id, page_no=0, page_hash="h", text_clean="t")
    s.add(page)
    for v in ("TEST-blue", "TEST-green", "TEST-empty"):
        s.add(IndexVersionRow(id=v, embedding_model="m", chunking_config={}))
    s.flush()
    for v in ("TEST-blue", "TEST-green"):
        s.add(
            ChunkRow(
                document_id=doc.id, page_id=page.id, content="c", content_hash="h", index_version=v
            )
        )
    s.flush()

    def actives() -> list[str]:
        return list(s.scalars(select(IndexVersionRow.id).where(IndexVersionRow.active.is_(True))))

    activate(s, "TEST-blue")
    assert actives() == ["TEST-blue"] and active_version(s) == "TEST-blue"
    assert activate(s, "TEST-green") == "TEST-blue"
    assert actives() == ["TEST-green"]
    assert activate(s, "TEST-blue") == "TEST-green"  # rollback
    assert actives() == ["TEST-blue"]
    with pytest.raises(ValueError, match="no chunks"):
        activate(s, "TEST-empty")
    with pytest.raises(ValueError, match="unknown"):
        activate(s, "TEST-missing")
    assert (
        s.scalar(
            select(func.count())
            .select_from(IndexVersionRow)
            .where(IndexVersionRow.active.is_(True))
        )
        == 1
    )


def test_gate_refuses_a_recall_drop_beyond_the_margin() -> None:
    scores = {"new": 0.74, "old": 0.756}
    assert gate("new", "old", scores.__getitem__, margin=0.02).ok
    scores["new"] = 0.70
    r = gate("new", "old", scores.__getitem__, margin=0.02)
    assert not r.ok and (r.candidate_score, r.base_score) == (0.70, 0.756)
