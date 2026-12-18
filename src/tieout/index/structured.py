"""Structure-aware index (stage 2 retrieval rows).

Builds chunks from ingestion units (data/derived/units/), per index version:
- text is packed within one (page, section) group up to `size` tokens, never crossing a
  section or page boundary (each chunk keeps one page_id);
- each table part (row-group split with repeated headers) is its own chunk, with the
  table metadata in chunks.meta (ADR 0018);
- optional context header "<company> | <doc type> <period> | <section> [| Table: …]",
  prepended to the text that is embedded and indexed;
- optional parent–child: parents are whole (page, section) groups (stored, not
  embedded); children of `child_size` tokens are embedded and point to their parent.
Docling boxes go to chunks.bbox (ADR 0015). Idempotent per (document, index version).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, DocumentRow, EntityRow, IndexVersionRow, PageRow, session_factory
from tieout.index.embeddings import Embedder, EmbedderLike, encoding
from tieout.index.naive import ensure_index_version, sha256_text
from tieout.ingest.pipeline import load_units
from tieout.ingest.tables import Table, split_table
from tieout.llm.base import CostMeter


def ntok(s: str) -> int:
    return len(encoding().encode(s, disallowed_special=()))


@dataclass(frozen=True)
class ChunkingConfig:
    size: int = 384  # text chunk budget (tokens)
    table_tokens: int = 400  # table part budget (tokens)
    context_headers: bool = True
    parent_child: bool = False
    child_size: int = 128
    parent_max: int = 1500

    def as_dict(self) -> dict[str, Any]:
        return {"method": "structure", "parser": "docling", **self.__dict__}


@dataclass
class Draft:
    page_no: int
    section_path: str
    chunk_type: str  # text | table
    content: str
    boxes: list[dict[str, Any]]
    meta: dict[str, Any] = field(default_factory=dict)
    children: list[Draft] = field(default_factory=list)


def _split_long(text: str, size: int) -> list[str]:
    """Split text over `size` tokens at sentence ends where possible."""
    if ntok(text) <= size:
        return [text]
    import re

    sents = re.split(r"(?<=[.;:!?])\s+", text)
    out, cur = [], ""
    for s in sents:
        if ntok(s) > size:  # one huge sentence: hard token cut
            if cur:
                out.append(cur)
                cur = ""
            toks = encoding().encode(s, disallowed_special=())
            out += [encoding().decode(toks[i : i + size]) for i in range(0, len(toks), size)]
            continue
        cand = f"{cur} {s}".strip()
        if ntok(cand) > size and cur:
            out.append(cur)
            cur = s
        else:
            cur = cand
    if cur:
        out.append(cur)
    return out


def _pack(
    units: list[dict[str, Any]], size: int
) -> list[tuple[str, list[dict[str, Any]], list[int]]]:
    """Pack consecutive text units into pieces of at most `size` tokens."""
    pieces: list[tuple[str, list[dict[str, Any]], list[int]]] = []
    cur: list[str] = []
    boxes: list[dict[str, Any]] = []
    uids: list[int] = []
    used = 0
    for u in units:
        for part in _split_long(u["text"], size):
            n = ntok(part) + 1
            if cur and used + n > size:
                pieces.append(("\n".join(cur), boxes, uids))
                cur, boxes, uids, used = [], [], [], 0
            cur.append(part)
            boxes = boxes + [b for b in u["boxes"] if b["page_no"] == u["page_no"]]
            uids = uids + [u["uid"]]
            used += n
    if cur:
        pieces.append(("\n".join(cur), boxes, uids))
    return pieces


def chunk_units(units: list[dict[str, Any]], cfg: ChunkingConfig) -> list[Draft]:
    """Drafts in reading order. With parent_child, text drafts are parents with children."""
    live = [u for u in units if not u.get("skip")]
    drafts: list[Draft] = []
    group: list[dict[str, Any]] = []

    def flush() -> None:
        if not group:
            return
        page, sec = group[0]["page_no"], group[0]["section_path"]
        if cfg.parent_child:
            for text, boxes, uids in _pack(group, cfg.parent_max):
                parent = Draft(page, sec, "text", text, boxes, {"role": "parent", "unit_ids": uids})
                sub = [u for u in group if u["uid"] in set(uids)]
                for ctext, cboxes, cuids in _pack(sub, cfg.child_size):
                    parent.children.append(
                        Draft(
                            page, sec, "text", ctext, cboxes, {"role": "child", "unit_ids": cuids}
                        )
                    )
                drafts.append(parent)
        else:
            for text, boxes, uids in _pack(group, cfg.size):
                drafts.append(
                    Draft(page, sec, "text", text, boxes, {"role": "leaf", "unit_ids": uids})
                )
        group.clear()

    for u in live:
        if u["kind"] == "table":
            flush()
            m = u["meta"]
            t = Table(
                m["columns"], u["table"]["rows"], m["caption"], None, m["period_columns"], True
            )
            parts = split_table(t, cfg.table_tokens, ntok)
            for p in parts:
                meta = {
                    **m,
                    "role": "leaf",
                    "unit_ids": [u["uid"]],
                    "row_range": [p.row_start, p.row_end],
                    "part": p.part,
                    "n_parts": p.n_parts,
                }
                drafts.append(
                    Draft(u["page_no"], u["section_path"], "table", p.text, u["boxes"], meta)
                )
            continue
        if group and (
            u["page_no"] != group[0]["page_no"] or u["section_path"] != group[0]["section_path"]
        ):
            flush()
        group.append(u)
    flush()
    return drafts


def context_header(company: str, doc: DocumentRow, d: Draft) -> str:
    parts = [company, f"{doc.doc_type} {doc.fiscal_period or ''}".strip()]
    if d.section_path:
        parts.append(d.section_path)
    if d.chunk_type == "table":
        cap = d.meta.get("caption")
        if cap:
            parts.append(f"Table: {cap}")
        if d.meta.get("scale_phrase"):
            parts.append(d.meta["scale_phrase"])
        if d.meta.get("n_parts", 1) > 1:
            parts.append(f"part {d.meta['part']}/{d.meta['n_parts']}")
    parts.append(f"page {d.page_no + 1}")
    return " | ".join(parts)


def embed_text(header: str | None, content: str) -> str:
    return f"{header}\n\n{content}" if header else content


def build(
    version: str,
    cfg: ChunkingConfig,
    *,
    meter: CostMeter | None = None,
    embedder: Embedder | None = None,
) -> dict[str, int]:
    """Index every ingested FinanceBench document into `version`."""
    from tieout.evals.financebench import FB_DIR, MANIFEST, load_questions, needed_docs

    embedder = embedder or Embedder()
    manifest = json.loads(MANIFEST.read_text())["files"]
    names = sorted(needed_docs(load_questions(FB_DIR)))
    stats = {"documents": 0, "chunks_added": 0, "skipped_docs": 0, "embedded": 0}
    Session_ = session_factory()
    with Session_() as s:
        ensure_index_version(s, version, embedder.model, cfg.as_dict())
        s.commit()
    for name in names:
        h = manifest[f"pdfs/{name}.pdf"]["sha256"]
        with Session_() as s:
            stats["documents"] += 1
            added, embedded = index_document(s, h, version, cfg, embedder, meter)
            stats["chunks_added"] += added
            stats["embedded"] += embedded
            stats["skipped_docs"] += added == 0
            s.commit()
    return stats


def index_document(
    s: Session,
    raw_hash: str,
    version: str,
    cfg: ChunkingConfig,
    embedder: EmbedderLike,
    meter: CostMeter | None,
    *,
    replace: bool = False,
    include_quarantined: bool = False,
) -> tuple[int, int]:
    """Index one document into `version`. Returns (chunks added, texts embedded).
    `include_quarantined` is for the red-team "scan off" version only (ADR 0045).

    Incremental (BRIEF › Freshness): a document already in the version is skipped
    unless `replace` (its units changed), and any chunk whose content, context header
    and embedding model match an existing chunk reuses that embedding, so only new or
    changed chunks are embedded.
    """
    doc = s.scalar(select(DocumentRow).where(DocumentRow.raw_hash == raw_hash))
    if doc is None:
        raise RuntimeError(f"document not ingested: {raw_hash}")
    in_version = (ChunkRow.document_id == doc.id, ChunkRow.index_version == version)
    exists = s.scalar(select(ChunkRow.id).where(*in_version).limit(1))
    if exists is not None and not replace:
        return 0, 0
    company = s.scalar(select(EntityRow.name).where(EntityRow.id == doc.entity_id)) or ""
    page_ids = dict(
        s.execute(select(PageRow.page_no, PageRow.id).where(PageRow.document_id == doc.id)).all()
    )
    drafts = chunk_units(load_units(raw_hash, include_quarantined), cfg)

    # Embed every searchable draft (leaves and children; parents are context only).
    searchable: list[tuple[Draft, str | None]] = []
    for d in drafts:
        for x in d.children or [d]:
            hdr = context_header(company, doc, x) if cfg.context_headers else None
            searchable.append((x, hdr))
    known = reusable_embeddings(s, embedder.model, {sha256_text(x.content) for x, _ in searchable})
    todo = [(x, h) for x, h in searchable if (sha256_text(x.content), h or "") not in known]
    fresh: list[list[float]] = []
    if todo:
        fresh, usage = embedder.embed([embed_text(h, x.content) for x, h in todo])
        if meter:
            meter.add("embed_index", usage)
    new_vec = {id(x): v for (x, _), v in zip(todo, fresh, strict=True)}
    vec_of = {
        id(x): (new_vec.get(id(x)) or known[(sha256_text(x.content), h or "")], h)
        for x, h in searchable
    }
    if exists is not None:  # replace: drop the old chunks only once the new ones are ready
        s.execute(delete(ChunkRow).where(*in_version))

    def row(d: Draft, parent_id: int | None) -> ChunkRow:
        v, h = vec_of.get(id(d), (None, None))
        if h is None and cfg.context_headers:
            h = context_header(company, doc, d)
        return ChunkRow(
            document_id=doc.id,
            page_id=page_ids[d.page_no],
            parent_id=parent_id,
            section_path=d.section_path or None,
            chunk_type=d.chunk_type,
            content=d.content,
            context_header=h,
            content_hash=sha256_text(d.content),
            acl_scope=doc.acl_scope,
            index_version=version,
            embedding=v,
            bbox=d.boxes,
            meta=d.meta,
        )

    n = 0
    for d in drafts:
        r = row(d, None)
        s.add(r)
        n += 1
        if d.children:
            s.flush()
            for c in d.children:
                s.add(row(c, r.id))
                n += 1
    s.flush()
    return n, len(todo)


def reusable_embeddings(
    s: Session, model: str, hashes: set[str]
) -> dict[tuple[str, str], list[float]]:
    """(content_hash, context header) → embedding, from any index version built with
    `model`. The header is part of the embedded text, so it is part of the key."""
    if not hashes:
        return {}
    rows = s.execute(
        select(ChunkRow.content_hash, ChunkRow.context_header, ChunkRow.embedding)
        .join(IndexVersionRow, IndexVersionRow.id == ChunkRow.index_version)
        .where(
            IndexVersionRow.embedding_model == model,
            ChunkRow.content_hash.in_(hashes),
            ChunkRow.embedding.is_not(None),
        )
    ).all()
    return {(h, hdr or ""): list(v) for h, hdr, v in rows if v is not None}
