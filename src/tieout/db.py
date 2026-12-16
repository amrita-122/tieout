"""Database models and session helpers.

Tables follow the data model in docs/BRIEF.md (Data model section). Stage 1
created entities, documents, pages, chunks, index_versions, eval_runs. Stage 2
adds concept_aliases, the ADR 0015 columns (chunks.bbox, chunks.parent_id,
pages.render_path) and chunks.meta (ADR 0018). Stage 3 adds facts (ADR 0023).
Stage 4 adds changes (ADR 0037). Stage 5 adds jobs, tombstones, cache_entries and
entities.poll_cursor / last_polled_at (ADR 0048).
"""

from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from tieout.config import get_settings

EMBED_DIM = 1536  # text-embedding-3-small


class Base(DeclarativeBase):
    pass


class EntityRow(Base):
    __tablename__ = "entities"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    entity_type: Mapped[str] = mapped_column(String)  # company | municipality
    cik: Mapped[str | None] = mapped_column(String)
    ticker: Mapped[str | None] = mapped_column(String)
    on_watchlist: Mapped[bool] = mapped_column(Boolean, default=False)
    # ADR 0048: EDGAR poller cursor (filings filed after this date are new) and last poll.
    poll_cursor: Mapped[date | None] = mapped_column(Date)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentRow(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entities.id"))
    title: Mapped[str] = mapped_column(String)
    doc_type: Mapped[str] = mapped_column(String)
    fiscal_period: Mapped[str | None] = mapped_column(String)
    period_end: Mapped[date | None] = mapped_column(Date)
    filed_date: Mapped[date | None] = mapped_column(Date)
    accession_no: Mapped[str | None] = mapped_column(String)
    source_url: Mapped[str | None] = mapped_column(Text)
    raw_hash: Mapped[str] = mapped_column(String(64), unique=True)
    acl_scope: Mapped[str] = mapped_column(String, default="public")
    status: Mapped[str] = mapped_column(String, default="active")
    supersedes_doc_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PageRow(Base):
    __tablename__ = "pages"
    __table_args__ = (UniqueConstraint("document_id", "page_no"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    page_no: Mapped[int] = mapped_column(Integer)  # 0-based, matches FinanceBench
    page_hash: Mapped[str] = mapped_column(String(64))
    text_clean: Mapped[str] = mapped_column(Text)
    render_path: Mapped[str | None] = mapped_column(Text)  # ADR 0015, under data/derived/


class IndexVersionRow(Base):
    __tablename__ = "index_versions"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # e.g. "naive-v1"
    embedding_model: Mapped[str] = mapped_column(String)
    chunking_config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChunkRow(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
        Index("ix_chunks_index_version", "index_version"),
        Index("ix_chunks_parent_id", "parent_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"))
    # ADR 0015: parent-child retrieval; null for top-level chunks.
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"))
    section_path: Mapped[str | None] = mapped_column(Text)
    chunk_type: Mapped[str] = mapped_column(String, default="text")  # text | table
    content: Mapped[str] = mapped_column(Text)
    context_header: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    acl_scope: Mapped[str] = mapped_column(String, default="public")
    index_version: Mapped[str] = mapped_column(ForeignKey("index_versions.id"))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))
    # ADR 0015: [{page_no, l, t, r, b}] in PDF points, top-left origin (Docling provenance).
    bbox: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # ADR 0018: structured metadata, e.g. table {caption, units, scale, period_columns, row_range}.
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        # ADR 0021: the context header is indexed too.
        Computed(
            "to_tsvector('english', coalesce(context_header, '') || ' ' || content)",
            persisted=True,
        ),
    )


class ConceptAliasRow(Base):
    """Hand-maintained map from a reported concept tag to its canonical concept."""

    __tablename__ = "concept_aliases"
    __table_args__ = (UniqueConstraint("source", "alias"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    canonical: Mapped[str] = mapped_column(String)  # e.g. "Revenue"
    alias: Mapped[str] = mapped_column(String)  # e.g. "us-gaap:SalesRevenueNet"
    source: Mapped[str] = mapped_column(String)  # xbrl | fir
    note: Mapped[str | None] = mapped_column(Text)


class FactRow(Base):
    """Ground-truth number from XBRL company facts (or FIR later); ADR 0023 columns.

    `period` is canonical text: "YYYY-MM-DD/YYYY-MM-DD" (duration) or
    "YYYY-MM-DD" (instant). `value` is in base units (USD, shares, USD/shares);
    `scale` is the factor `value` must be multiplied by (1 for XBRL).
    """

    __tablename__ = "facts"
    __table_args__ = (
        UniqueConstraint("entity_id", "concept", "period", "unit", "accession_no"),
        Index("ix_facts_lookup", "entity_id", "concept", "period_end"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entities.id"))
    concept: Mapped[str] = mapped_column(String)  # e.g. "us-gaap:Revenues"
    period: Mapped[str] = mapped_column(String)
    unit: Mapped[str] = mapped_column(String)  # e.g. "USD", "shares", "USD/shares"
    value: Mapped[Any] = mapped_column(Numeric)
    scale: Mapped[Any] = mapped_column(Numeric, default=1)
    source: Mapped[str] = mapped_column(String)  # xbrl | fir
    source_ref: Mapped[str | None] = mapped_column(Text)
    filed_date: Mapped[date | None] = mapped_column(Date)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    period_start: Mapped[date | None] = mapped_column(Date)  # null for instants
    period_end: Mapped[date] = mapped_column(Date)
    form: Mapped[str | None] = mapped_column(String)  # 10-K, 10-Q, 8-K, ...
    accession_no: Mapped[str] = mapped_column(String)
    fy: Mapped[int | None] = mapped_column(Integer)
    fp: Mapped[str | None] = mapped_column(String)  # FY | Q1 | Q2 | Q3
    frame: Mapped[str | None] = mapped_column(String)  # e.g. CY2022, CY2022Q4I


class ChangeRow(Base):
    """One change-report line (BRIEF.md › Change detection; columns per ADR 0037).

    change_type: numeric | restatement | risk_added | risk_removed | risk_changed.
    status: pending (built, not explained) | verified | unverified | unexplained.
    evidence: {old: {page_id, page_no, boxes}, new: {page_id, page_no, boxes}}.
    meta: period(s), unit, tags, accessions, materiality inputs, similarity, reason.
    """

    __tablename__ = "changes"
    __table_args__ = (
        Index("ix_changes_new_doc_id", "new_doc_id"),
        Index("ix_changes_entity_id", "entity_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entities.id"))
    new_doc_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    old_doc_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    change_type: Mapped[str] = mapped_column(String)
    concept_or_item: Mapped[str] = mapped_column(Text)
    old_value: Mapped[Any | None] = mapped_column(Numeric)
    new_value: Mapped[Any | None] = mapped_column(Numeric)
    pct_change: Mapped[Any | None] = mapped_column(Numeric)
    status: Mapped[str] = mapped_column(String, default="pending")
    explanation: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvalRunRow(Base):
    __tablename__ = "eval_runs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    git_sha: Mapped[str] = mapped_column(String)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    eval_set: Mapped[str] = mapped_column(String)
    split: Mapped[str] = mapped_column(String)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class JobRow(Base):
    """Background job (ADR 0043/0048). status: queued | running | done | dead.

    A running job whose lease_until has passed is reclaimable (stalled worker)."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_run_after", "status", "run_after"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    dedupe_key: Mapped[str | None] = mapped_column(String, unique=True)
    status: Mapped[str] = mapped_column(String, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_by: Mapped[str | None] = mapped_column(String)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TombstoneRow(Base):
    """Audit record of a deleted document (BRIEF › Freshness; ADR 0048). No FKs: the
    document is gone."""

    __tablename__ = "tombstones"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(BigInteger)
    raw_hash: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String)
    entity_id: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(Text)
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CacheEntryRow(Base):
    """Exact normalized-query cache (ADR 0031/0048). key_hash covers query, entity,
    period, acl_scope and index_version; source_doc_ids drive invalidation."""

    __tablename__ = "cache_entries"
    __table_args__ = (
        Index("ix_cache_entries_source_doc_ids", "source_doc_ids", postgresql_using="gin"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    query_norm: Mapped[str] = mapped_column(Text)
    entity: Mapped[str | None] = mapped_column(String)
    period: Mapped[str | None] = mapped_column(String)
    acl_scope: Mapped[str] = mapped_column(String)
    index_version: Mapped[str] = mapped_column(String)
    answer: Mapped[dict[str, Any]] = mapped_column(JSONB)
    source_doc_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


def session_factory() -> sessionmaker[Any]:
    return sessionmaker(get_engine(), expire_on_commit=False)
