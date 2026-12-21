"""Incremental indexing (stage 5 step 6): only new or changed chunks are embedded."""

import hashlib
import json
from collections.abc import Iterator, Sequence

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, DocumentRow, EntityRow, IndexVersionRow, PageRow, session_factory
from tieout.index.naive import ensure_index_version
from tieout.index.structured import ChunkingConfig, index_document
from tieout.ingest.pipeline import UNITS_DIR
from tieout.llm.base import Usage

pytestmark = pytest.mark.db
RAW = "e" * 63 + "1"
VERSIONS = ("TEST-incr-a", "TEST-incr-b")


class FakeEmbedder:
    model = "TEST-fake-embedder"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed(self, texts: Sequence[str]) -> tuple[list[list[float]], Usage]:
        self.texts += texts
        return [[b / 255 for b in hashlib.sha256(t.encode()).digest()] * 48 for t in texts], Usage(
            model=self.model
        )


def write_units(sections: list[str]) -> None:
    lines = [json.dumps({"doc_name": "TEST", "ingest_version": "t", "raw_hash": RAW})]
    for i, body in enumerate(sections):
        lines.append(
            json.dumps(
                {
                    "uid": i,
                    "kind": "text",
                    "page_no": 0,
                    "section_path": f"Item {i}",
                    "text": body,
                    "boxes": [],
                    "meta": {},
                }
            )
        )
    UNITS_DIR.mkdir(parents=True, exist_ok=True)  # data/ is gitignored: absent in CI
    (UNITS_DIR / f"{RAW}.jsonl").write_text("\n".join(lines) + "\n")


@pytest.fixture
def s() -> Iterator[Session]:
    sf = session_factory()
    try:
        with sf() as s0:
            s0.execute(text("select 1"))
    except OperationalError:
        pytest.skip("local Postgres not running")
    with sf() as s:
        ent = EntityRow(name="TEST-incremental", entity_type="company")
        s.add(ent)
        s.flush()
        doc = DocumentRow(entity_id=ent.id, title="TEST-INCR", doc_type="10-K", raw_hash=RAW)
        s.add(doc)
        s.flush()
        s.add(PageRow(document_id=doc.id, page_no=0, page_hash="x", text_clean="x"))
        cfg = ChunkingConfig().as_dict()
        for v in VERSIONS:
            ensure_index_version(s, v, FakeEmbedder.model, cfg)
        s.commit()
        try:
            yield s
        finally:
            s.rollback()
            s.execute(delete(DocumentRow).where(DocumentRow.id == doc.id))
            s.execute(delete(EntityRow).where(EntityRow.id == ent.id))
            s.execute(delete(IndexVersionRow).where(IndexVersionRow.id.in_(VERSIONS)))
            s.commit()
            (UNITS_DIR / f"{RAW}.jsonl").unlink(missing_ok=True)


def test_only_changed_chunks_are_embedded(s: Session) -> None:
    emb, cfg = FakeEmbedder(), ChunkingConfig()
    write_units(["Revenue grew on demand.", "Costs were flat.", "Risk: supply chain."])
    added, embedded = index_document(s, RAW, VERSIONS[0], cfg, emb, None)
    s.commit()
    assert added == 3 and embedded == 3

    assert index_document(s, RAW, VERSIONS[0], cfg, emb, None) == (0, 0)  # unchanged: skip

    write_units(["Revenue grew on demand.", "Costs rose 4%.", "Risk: supply chain."])
    added, embedded = index_document(s, RAW, VERSIONS[0], cfg, emb, None, replace=True)
    s.commit()
    assert added == 3 and embedded == 1 and "Costs rose 4%" in emb.texts[-1]
    contents = s.scalars(
        select(ChunkRow.content).where(ChunkRow.index_version == VERSIONS[0]).order_by(ChunkRow.id)
    ).all()
    assert len(contents) == 3 and "Costs were flat." not in " ".join(contents)

    # a new index version with the same chunking + model embeds nothing (blue-green reuse)
    added, embedded = index_document(s, RAW, VERSIONS[1], cfg, emb, None)
    s.commit()
    assert added == 3 and embedded == 0
