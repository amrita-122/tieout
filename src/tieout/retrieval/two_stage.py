"""Two-stage doc → page → chunk selection over a large candidate pool.

1. Documents are scored by their best chunk; keep the top `docs`.
2. Pages in those documents are scored by their best chunk plus `second_weight` × their
   second-best (several hits on one page are evidence the page is right); keep the top
   `pages`.
3. Output the best chunk of each kept page in page-score order, then the remaining
   chunks of kept pages by score. Diversifying pages first targets page recall.
Scores must come from one ranking (dense similarity or fused RRF score).
"""

from __future__ import annotations

from collections import defaultdict

from tieout.retrieval.dense import Retrieved


def doc_page_chunk(
    hits: list[Retrieved], *, docs: int = 3, pages: int = 10, second_weight: float = 0.5
) -> list[Retrieved]:
    if not hits:
        return []
    doc_best: dict[int, float] = {}
    for h in hits:
        doc_best[h.document_id] = max(doc_best.get(h.document_id, float("-inf")), h.score)
    keep_docs = set(sorted(doc_best, key=lambda d: -doc_best[d])[:docs])

    by_page: dict[int, list[Retrieved]] = defaultdict(list)
    for h in hits:
        if h.document_id in keep_docs:
            by_page[h.page_id].append(h)
    for lst in by_page.values():
        lst.sort(key=lambda h: -h.score)

    def page_score(pid: int) -> float:
        lst = by_page[pid]
        return lst[0].score + (second_weight * lst[1].score if len(lst) > 1 else 0.0)

    keep_pages = sorted(by_page, key=lambda p: (-page_score(p), p))[:pages]
    first = [by_page[p][0] for p in keep_pages]
    rest = sorted((h for p in keep_pages for h in by_page[p][1:]), key=lambda h: -h.score)
    return first + rest
