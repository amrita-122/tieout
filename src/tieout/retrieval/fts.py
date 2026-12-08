"""Postgres full-text search (ADR 0002/0011): the production lexical path.

The question becomes an OR query over its lexemes (stop words dropped by the english
config), ranked with ts_rank_cd. Same SQL pre-filters as dense search.
"""

from __future__ import annotations

import re

from sqlalchemy import Text, func, literal, literal_column
from sqlalchemy.orm import Session

from tieout.db import ChunkRow
from tieout.retrieval.dense import Filters, Retrieved, apply_filters, base_select, to_retrieved

_WORD = re.compile(r"[A-Za-z0-9]+(?:[.'&-][A-Za-z0-9]+)*")


def or_query(question: str) -> str:
    """'What was 3M's FY2018 capex?' → "what | was | 3m's | fy2018 | capex" (tsquery text).
    Each term is quoted for to_tsquery, so punctuation cannot inject operators."""
    terms = []
    for w in _WORD.findall(question):
        w = re.sub(r"'s$", "", w.lower()).replace("'", "")
        if w and w not in terms:
            terms.append(w)
    return " | ".join(f"'{t}'" for t in terms)


def fts_search(
    s: Session,
    question: str,
    *,
    index_version: str,
    k: int = 50,
    acl_scopes: tuple[str, ...] = ("public",),
    filters: Filters | None = None,
) -> list[Retrieved]:
    qtext = or_query(question)
    if not qtext:
        return []
    tsq = func.to_tsquery(literal_column("'english'::regconfig"), literal(qtext, Text))
    rank = func.ts_rank_cd(ChunkRow.tsv, tsq)
    q = base_select(rank.label("rank")).where(ChunkRow.tsv.op("@@")(tsq))
    q = apply_filters(q, index_version=index_version, acl_scopes=acl_scopes, f=filters)
    rows = s.execute(q.order_by(rank.desc(), ChunkRow.id).limit(k)).all()
    return [to_retrieved(r) for r in rows]
