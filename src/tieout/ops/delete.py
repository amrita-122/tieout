"""Delete a document everywhere, in one transaction, with a tombstone (BRIEF › Freshness).

Removed together: its chunks and vectors, pages, change lines on either side, cached
answers that used it, and the document row. Facts keep their values but lose the link
(FK SET NULL). If it was an amendment, its original becomes active again; if an
amendment pointed at it, that link is cleared. The tombstone records what went.
Derived files (units, quarantine, rendered PDF/PNGs, Docling cache) are removed after
the commit; raw files are immutable and stay.

    uv run python -m tieout.ops.delete --doc ID --reason "…"
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from tieout.config import DERIVED_DIR
from tieout.db import (
    CacheEntryRow,
    ChangeRow,
    ChunkRow,
    DocumentRow,
    FactRow,
    PageRow,
    TombstoneRow,
)


@dataclass
class Deleted:
    tombstone_id: int
    raw_hash: str
    counts: dict[str, int]


def delete_document(s: Session, doc_id: int, reason: str) -> Deleted:
    """Delete in the caller's transaction; the caller commits (then `remove_derived`)."""
    doc = s.get(DocumentRow, doc_id, with_for_update=True)
    if doc is None:
        raise ValueError(f"document {doc_id} not found")

    def n(q: object) -> int:
        return int(s.scalar(q) or 0)  # type: ignore[call-overload]

    counts = {
        "chunks": n(
            select(func.count()).select_from(ChunkRow).where(ChunkRow.document_id == doc_id)
        ),
        "pages": n(select(func.count()).select_from(PageRow).where(PageRow.document_id == doc_id)),
        "changes": n(
            select(func.count())
            .select_from(ChangeRow)
            .where(or_(ChangeRow.new_doc_id == doc_id, ChangeRow.old_doc_id == doc_id))
        ),
        "facts_unlinked": n(
            select(func.count()).select_from(FactRow).where(FactRow.document_id == doc_id)
        ),
    }
    counts["cache_entries"] = len(
        s.execute(
            delete(CacheEntryRow)
            .where(CacheEntryRow.source_doc_ids.contains([doc_id]))
            .returning(CacheEntryRow.id)
        ).all()
    )
    if doc.supersedes_doc_id is not None:  # deleting an amendment revives its original
        s.execute(
            update(DocumentRow)
            .where(DocumentRow.id == doc.supersedes_doc_id, DocumentRow.status == "superseded")
            .values(status="active")
        )
        counts["original_restored"] = doc.supersedes_doc_id
    counts["amendments_unlinked"] = len(
        s.execute(
            update(DocumentRow)
            .where(DocumentRow.supersedes_doc_id == doc_id)
            .values(supersedes_doc_id=None)
            .returning(DocumentRow.id)
        ).all()
    )
    tomb = TombstoneRow(
        document_id=doc.id,
        raw_hash=doc.raw_hash,
        title=doc.title,
        entity_id=doc.entity_id,
        reason=reason,
        counts=counts,
    )
    s.add(tomb)
    raw_hash = doc.raw_hash
    s.delete(doc)  # cascades: chunks, pages, changes; facts.document_id → NULL
    s.flush()
    return Deleted(tomb.id, raw_hash, counts)


def remove_derived(raw_hash: str) -> list[str]:
    """Derived artifacts of a deleted document (call after the commit)."""
    gone = []
    for p in (
        DERIVED_DIR / "units" / f"{raw_hash}.jsonl",
        DERIVED_DIR / "quarantine" / f"{raw_hash}.jsonl",
        DERIVED_DIR / "html_pdf" / f"{raw_hash}.pdf",
    ):
        if p.exists():
            p.unlink()
            gone.append(str(p))
    for d in (DERIVED_DIR / "renders" / raw_hash[:16],):
        if d.is_dir():
            shutil.rmtree(d)
            gone.append(str(d))
    for p in (DERIVED_DIR / "docling").glob(f"{raw_hash}*"):
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()
        gone.append(str(p))
    return gone


def main() -> None:
    import argparse
    import json

    from tieout.db import session_factory

    ap = argparse.ArgumentParser(description="delete a document everywhere (with tombstone)")
    ap.add_argument("--doc", type=int, required=True)
    ap.add_argument("--reason", required=True)
    a = ap.parse_args()
    with session_factory()() as s:
        d = delete_document(s, a.doc, a.reason)
        s.commit()
    files = remove_derived(d.raw_hash)
    print(json.dumps({"tombstone": d.tombstone_id, "counts": d.counts, "files": files}, indent=1))


if __name__ == "__main__":
    main()
