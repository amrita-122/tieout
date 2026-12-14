"""Reciprocal rank fusion (Cormack et al. 2009): score = Σ 1 / (k + rank)."""

from __future__ import annotations

from dataclasses import replace

from tieout.retrieval.dense import Retrieved


def rrf(lists: list[list[Retrieved]], k: int = 60, top: int | None = None) -> list[Retrieved]:
    score: dict[int, float] = {}
    first: dict[int, Retrieved] = {}
    for lst in lists:
        for rank, r in enumerate(lst, 1):
            score[r.chunk_id] = score.get(r.chunk_id, 0.0) + 1.0 / (k + rank)
            first.setdefault(r.chunk_id, r)
    order = sorted(score, key=lambda c: (-score[c], c))
    out = [replace(first[c], score=score[c]) for c in order]
    return out[:top] if top else out
