"""Dense top-k retrieval over pgvector (cosine distance)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, DocumentRow, PageRow


@dataclass(frozen=True)
class Retrieved:
    chunk_id: int
    doc_name: str
    page_no: int
    content: str
    score: float  # cosine similarity


def dense_search(
    s: Session,
    query_vec: list[float],
    *,
    index_version: str,
    k: int = 5,
    acl_scopes: tuple[str, ...] = ("public",),
    ef_search: int = 100,
) -> list[Retrieved]:
    # ACL is always a SQL pre-filter (ADR 0003), even in the naive baseline.
    s.execute(text(f"SET LOCAL hnsw.ef_search = {int(ef_search)}"))
    dist = ChunkRow.embedding.cosine_distance(query_vec)
    rows = s.execute(
        select(ChunkRow.id, DocumentRow.title, PageRow.page_no, ChunkRow.content, dist.label("d"))
        .join(DocumentRow, DocumentRow.id == ChunkRow.document_id)
        .join(PageRow, PageRow.id == ChunkRow.page_id)
        .where(
            ChunkRow.index_version == index_version,
            ChunkRow.acl_scope.in_(acl_scopes),
            DocumentRow.status == "active",
        )
        .order_by(dist)
        .limit(k)
    ).all()
    return [Retrieved(r[0], r[1], r[2], r[3], 1.0 - float(r[4])) for r in rows]
