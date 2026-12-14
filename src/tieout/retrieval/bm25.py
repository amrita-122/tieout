"""Offline BM25 (bm25s) for the BM25-vs-FTS ablation row. Eval-only (ADR 0011, ADR 0019).

The index is built in memory per index_version at the start of an eval run, over the
same searchable chunks and text as Postgres FTS (context header + content, ADR 0021). Pre-filters, ACL
included, are applied before scoring: the allowed chunk ids come from the same SQL
filter as dense/FTS and become a bm25s weight mask, so nothing is post-filtered.
No stemmer (PyStemmer is not an approved dependency); FTS stems, so the row notes it.
"""

from __future__ import annotations

import threading
from dataclasses import replace

import bm25s
import numpy as np
from sqlalchemy import literal, select
from sqlalchemy.orm import Session

from tieout.db import ChunkRow
from tieout.retrieval.dense import (
    Filters,
    Retrieved,
    apply_filters,
    base_select,
    joined,
    to_retrieved,
)
from tieout.retrieval.fts import or_query

_cache: dict[str, BM25Index] = {}
_lock = threading.Lock()


class BM25Index:
    def __init__(self, s: Session, index_version: str) -> None:
        rows = s.execute(
            select(ChunkRow.id, ChunkRow.context_header, ChunkRow.content)
            .where(ChunkRow.index_version == index_version, ChunkRow.embedding.is_not(None))
            .order_by(ChunkRow.id)
        ).all()
        self.index_version = index_version
        self.ids = np.array([r[0] for r in rows], dtype=np.int64)
        self.pos = {int(c): i for i, c in enumerate(self.ids)}
        self.model = bm25s.BM25()
        self.model.index(
            bm25s.tokenize([f"{r[1] or ''} {r[2]}" for r in rows], show_progress=False),
            show_progress=False,
        )

    def search(
        self,
        s: Session,
        question: str,
        *,
        k: int = 50,
        acl_scopes: tuple[str, ...] = ("public",),
        filters: Filters | None = None,
    ) -> list[Retrieved]:
        terms = or_query(question).replace("'", "").replace(" | ", " ")
        tokens = bm25s.tokenize([terms], show_progress=False)
        if not tokens.vocab:
            return []
        allowed_q = apply_filters(
            joined(ChunkRow.id),
            index_version=self.index_version,
            acl_scopes=acl_scopes,
            f=filters,
        )
        allowed = [self.pos[i] for i in s.scalars(allowed_q) if i in self.pos]
        if not allowed:
            return []
        mask = np.zeros(len(self.ids), dtype=np.float32)
        mask[allowed] = 1.0
        n = min(k, len(allowed))
        docs, scores = self.model.retrieve(
            tokens, k=n, weight_mask=mask, show_progress=False, n_threads=1
        )
        picked = [
            (int(self.ids[d]), float(sc))
            for d, sc in zip(docs[0], scores[0], strict=True)
            if sc > 0
        ]
        if not picked:
            return []
        score_of = dict(picked)
        q = base_select(literal(0.0)).where(ChunkRow.id.in_(score_of))
        rows = {r[0]: to_retrieved(r) for r in s.execute(q).all()}
        out = []
        for cid, sc in picked:
            if cid in rows:
                out.append(replace(rows[cid], score=sc))
        return out


def get_index(s: Session, index_version: str) -> BM25Index:
    with _lock:
        if index_version not in _cache:
            _cache[index_version] = BM25Index(s, index_version)
        return _cache[index_version]
