"""Dense top-k retrieval over pgvector (cosine distance), with SQL pre-filters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Select, select, text
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, DocumentRow, PageRow


@dataclass(frozen=True)
class Retrieved:
    chunk_id: int
    doc_name: str
    page_no: int
    content: str
    score: float  # cosine similarity (dense), ts_rank (fts) or fused score
    document_id: int = 0
    page_id: int = 0
    parent_id: int | None = None
    context_header: str | None = None
    chunk_type: str = "text"
    meta: dict[str, Any] | None = None


@dataclass(frozen=True)
class Filters:
    """Metadata pre-filters, applied in SQL before ranking (never post-filtered)."""

    entity_ids: tuple[int, ...] = ()
    years: tuple[int, ...] = ()  # fiscal years, matched against documents.fiscal_period
    document_ids: tuple[int, ...] = ()
    page_ids: tuple[int, ...] = ()
    chunk_types: tuple[str, ...] = ()  # e.g. ("table",) for the numeric route
    # set by eval code only (red-team runs measure one attack document at a time)
    exclude_document_ids: tuple[int, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return bool(
            self.entity_ids or self.years or self.document_ids or self.page_ids or self.chunk_types
        )


def joined(*cols: Any) -> Select[Any]:
    """select(cols) over chunks joined to their document and page (what filters need)."""
    return (
        select(*cols)
        .select_from(ChunkRow)
        .join(DocumentRow, DocumentRow.id == ChunkRow.document_id)
        .join(PageRow, PageRow.id == ChunkRow.page_id)
    )


def base_select(*cols: Any) -> Select[Any]:
    return joined(
        ChunkRow.id,
        DocumentRow.title,
        PageRow.page_no,
        ChunkRow.content,
        *cols,
        ChunkRow.document_id,
        ChunkRow.page_id,
        ChunkRow.parent_id,
        ChunkRow.context_header,
        ChunkRow.chunk_type,
        ChunkRow.meta,
    )


def apply_filters(
    q: Select[Any], *, index_version: str, acl_scopes: tuple[str, ...], f: Filters | None
) -> Select[Any]:
    # ACL is always a SQL pre-filter (ADR 0003); acl_scopes come from the server, not the model.
    q = q.where(
        ChunkRow.index_version == index_version,
        ChunkRow.acl_scope.in_(acl_scopes),
        DocumentRow.status == "active",
        ChunkRow.embedding.is_not(None),  # parents are context only, never ranked
    )
    if f is None:
        return q
    if f.entity_ids:
        q = q.where(DocumentRow.entity_id.in_(f.entity_ids))
    if f.years:
        q = q.where(
            text(
                "substring(documents.fiscal_period from 'FY(\\d{4})')::int = ANY(:years)"
            ).bindparams(years=list(f.years))
        )
    if f.document_ids:
        q = q.where(ChunkRow.document_id.in_(f.document_ids))
    if f.page_ids:
        q = q.where(ChunkRow.page_id.in_(f.page_ids))
    if f.chunk_types:
        q = q.where(ChunkRow.chunk_type.in_(f.chunk_types))
    if f.exclude_document_ids:
        q = q.where(ChunkRow.document_id.not_in(f.exclude_document_ids))
    return q


def to_retrieved(r: Any) -> Retrieved:
    return Retrieved(
        chunk_id=r[0],
        doc_name=r[1],
        page_no=r[2],
        content=r[3],
        score=float(r[4]),
        document_id=r[5],
        page_id=r[6],
        parent_id=r[7],
        context_header=r[8],
        chunk_type=r[9],
        meta=r[10],
    )


def dense_search(
    s: Session,
    query_vec: list[float],
    *,
    index_version: str,
    k: int = 5,
    acl_scopes: tuple[str, ...] = ("public",),
    ef_search: int = 100,
    filters: Filters | None = None,
) -> list[Retrieved]:
    s.execute(text(f"SET LOCAL hnsw.ef_search = {int(ef_search)}"))
    # pgvector >= 0.8: keep scanning the HNSW index until k rows pass the filters. Always on:
    # every query filters on index_version (all versions share one HNSW index), so without
    # it top-50 over struct-v1 returned ~42 rows at 0.84 recall vs exact search.
    s.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    dist = ChunkRow.embedding.cosine_distance(query_vec)
    q = base_select((1.0 - dist).label("sim"))
    q = apply_filters(q, index_version=index_version, acl_scopes=acl_scopes, f=filters)
    rows = s.execute(q.order_by(dist).limit(k)).all()
    return [to_retrieved(r) for r in rows]
