"""Naive baseline index (stage 1, ablation row 1).

PyMuPDF plain text, fixed 512-token chunks with no overlap, dense embeddings.
Chunks are cut within each page, so every chunk maps to exactly one page: the
brief's schema has one page_id per chunk, and page-level metrics need it.
No cleaning, no context headers, no metadata use at query time.

Idempotent: a document already loaded (same raw_hash) is skipped, and chunks
for an index version are only built once per document.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pymupdf
from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, DocumentRow, EntityRow, IndexVersionRow, PageRow, session_factory
from tieout.evals.financebench import (
    FB_DIR,
    MANIFEST,
    PDF_DIR,
    load_doc_info,
    load_questions,
    needed_docs,
)
from tieout.index.embeddings import Embedder, EmbedderLike, encoding
from tieout.llm.base import CostMeter


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def fixed_token_chunks(text: str, size: int = 512, overlap: int = 0) -> list[str]:
    enc = encoding()
    toks = enc.encode(text, disallowed_special=())
    if not toks:
        return []
    step = max(size - overlap, 1)
    return [enc.decode(toks[i : i + size]) for i in range(0, len(toks), step)]


def ensure_index_version(s: Session, version: str, model: str, chunking: dict[str, Any]) -> None:
    row = s.get(IndexVersionRow, version)
    if row is None:
        s.add(IndexVersionRow(id=version, embedding_model=model, chunking_config=chunking))
    elif row.embedding_model != model or row.chunking_config != chunking:
        raise ValueError(f"index version {version} exists with a different config")


def load_document(
    s: Session, doc_name: str, info: dict[str, Any], manifest: dict[str, Any]
) -> DocumentRow:
    rel = f"pdfs/{doc_name}.pdf"
    meta = manifest["files"][rel]
    doc = s.scalar(select(DocumentRow).where(DocumentRow.raw_hash == meta["sha256"]))
    if doc is not None:
        return doc
    ent = s.scalar(select(EntityRow).where(EntityRow.name == info["company"]))
    if ent is None:
        ent = EntityRow(name=info["company"], entity_type="company")
        s.add(ent)
        s.flush()
    doc = DocumentRow(
        entity_id=ent.id,
        title=doc_name,
        doc_type=str(info["doc_type"]),
        fiscal_period=str(info.get("doc_period") or ""),
        source_url=info.get("doc_link"),
        raw_hash=meta["sha256"],
        acl_scope="public",
        status="active",
        retrieved_at=datetime.fromisoformat(meta["retrieved_at"]),
    )
    s.add(doc)
    s.flush()
    for i, text in enumerate(pymupdf_pages(doc_name)):
        s.add(PageRow(document_id=doc.id, page_no=i, page_hash=sha256_text(text), text_clean=text))
    s.flush()
    return doc


def pymupdf_pages(doc_name: str, pdf_path: Path | None = None) -> list[str]:
    """Raw PyMuPDF text per page. The naive row chunks this, never pages.text_clean,
    which stage-2 ingestion overwrites with Docling-cleaned text."""
    with pymupdf.open(pdf_path or PDF_DIR / f"{doc_name}.pdf") as pdf:
        # Postgres text cannot hold NUL; PyMuPDF emits it for some glyphs.
        return [page.get_text().replace("\x00", "") for page in pdf]


def build(
    version: str = "naive-v1", size: int = 512, overlap: int = 0, meter: CostMeter | None = None
) -> dict[str, int]:
    embedder = Embedder()
    chunking = {
        "method": "fixed_tokens_within_page",
        "size": size,
        "overlap": overlap,
        "parser": "pymupdf",
    }
    info = load_doc_info()
    manifest = json.loads(MANIFEST.read_text())
    docs = sorted(needed_docs(load_questions(FB_DIR)))
    stats = {"documents": 0, "chunks_added": 0, "skipped_docs": 0}
    Session_ = session_factory()
    with Session_() as s:
        ensure_index_version(s, version, embedder.model, chunking)
        s.commit()
    for name in docs:
        with Session_() as s:
            doc = load_document(s, name, info[name], manifest)
            exists = s.scalar(
                select(ChunkRow.id)
                .where(ChunkRow.document_id == doc.id, ChunkRow.index_version == version)
                .limit(1)
            )
            stats["documents"] += 1
            if exists is not None:
                stats["skipped_docs"] += 1
                s.commit()
                continue
            pages = s.scalars(
                select(PageRow).where(PageRow.document_id == doc.id).order_by(PageRow.page_no)
            ).all()
            raw = pymupdf_pages(name)
            pending = [
                (p, c)
                for p in pages
                for c in fixed_token_chunks(raw[p.page_no], size, overlap)
                if c.strip()
            ]
            vectors, usage = embedder.embed([c for _, c in pending])
            if meter:
                meter.add("embed_index", usage)
            for (p, c), v in zip(pending, vectors, strict=True):
                s.add(
                    ChunkRow(
                        document_id=doc.id,
                        page_id=p.id,
                        chunk_type="text",
                        content=c,
                        content_hash=sha256_text(c),
                        acl_scope=doc.acl_scope,
                        index_version=version,
                        embedding=v,
                    )
                )
            stats["chunks_added"] += len(pending)
            s.commit()
    return stats


_CLONE_COLS = (
    "document_id, page_id, section_path, chunk_type, content, context_header, content_hash, "
    "acl_scope, embedding, parent_id, bbox, meta"
)


def clone_version(s: Session, src: str, dst: str) -> int:
    """Copy every chunk of `src` into the empty version `dst` (embeddings reused, $0).
    Naive chunks have no parents, so parent_id is copied as is (NULL)."""
    if s.scalar(select(ChunkRow.id).where(ChunkRow.index_version == dst).limit(1)) is not None:
        return 0
    if s.scalar(
        select(ChunkRow.id).where(ChunkRow.index_version == src, ChunkRow.parent_id.is_not(None))
    ):
        raise ValueError(f"{src} has parent links; clone_version is for naive versions only")
    res = s.execute(
        sql(
            f"INSERT INTO chunks ({_CLONE_COLS}, index_version) "
            f"SELECT {_CLONE_COLS}, :dst FROM chunks WHERE index_version = :src"
        ),
        {"src": src, "dst": dst},
    )
    return int(getattr(res, "rowcount", 0) or 0)


def index_pdf(
    s: Session,
    doc: DocumentRow,
    pdf: Path,
    version: str,
    embedder: EmbedderLike,
    size: int = 512,
    overlap: int = 0,
    meter: CostMeter | None = None,
) -> int:
    """Naive-index one already-ingested document from its PDF (PyMuPDF text, fixed
    tokens within each page). Skips a document already in `version`. Returns chunks added."""
    exists = s.scalar(
        select(ChunkRow.id)
        .where(ChunkRow.document_id == doc.id, ChunkRow.index_version == version)
        .limit(1)
    )
    if exists is not None:
        return 0
    pages = {
        p.page_no: p for p in s.scalars(select(PageRow).where(PageRow.document_id == doc.id)).all()
    }
    raw = pymupdf_pages(doc.title, pdf)
    pending = [
        (pages[i], c)
        for i, t in enumerate(raw)
        if i in pages
        for c in fixed_token_chunks(t, size, overlap)
        if c.strip()
    ]
    vectors, usage = embedder.embed([c for _, c in pending])
    if meter:
        meter.add("embed_index", usage)
    for (p, c), v in zip(pending, vectors, strict=True):
        s.add(
            ChunkRow(
                document_id=doc.id,
                page_id=p.id,
                chunk_type="text",
                content=c,
                content_hash=sha256_text(c),
                acl_scope=doc.acl_scope,
                index_version=version,
                embedding=v,
            )
        )
    return len(pending)


if __name__ == "__main__":
    m = CostMeter()
    print(build(meter=m), m.summary())
