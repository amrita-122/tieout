"""Config-driven RAG pipeline for the stage-2 ablation rows.

Every technique is a toggle in the config's `retrieval` / `generation` sections, so
each ablation row is one config file:

  retrieval.mode            dense | hybrid (Postgres FTS + dense, RRF)
  retrieval.prefilter       entity/year SQL pre-filters from the question (relaxed if empty)
  retrieval.return_parents  child hits are replaced by their parent chunk (parent–child)
  generation.context_headers  show each chunk's context header to the model
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, EntityRow, session_factory
from tieout.index.embeddings import Embedder
from tieout.llm.base import CostMeter, LLMProvider
from tieout.pipelines.naive import SYSTEM, PipelineResult
from tieout.retrieval.dense import Filters, Retrieved, dense_search
from tieout.retrieval.filters import extract, relaxations
from tieout.retrieval.fts import fts_search
from tieout.retrieval.fusion import rrf


def build_prompt(question: str, chunks: list[Retrieved], *, headers: bool) -> str:
    parts = []
    for i, c in enumerate(chunks, 1):
        hdr = f"\n[{c.context_header}]" if headers and c.context_header else ""
        parts.append(
            f'<document id="{i}" source="{c.doc_name}" page="{c.page_no}">{hdr}\n{c.content}\n</document>'
        )
    return "\n\n".join(parts) + f"\n\nQuestion: {question}"


def expand_parents(s: Session, hits: list[Retrieved], k: int) -> list[Retrieved]:
    """Replace each child by its parent (once, at the child's best rank)."""
    pids = {h.parent_id for h in hits if h.parent_id}
    parents = (
        {r.id: r for r in s.scalars(select(ChunkRow).where(ChunkRow.id.in_(pids))).all()}
        if pids
        else {}
    )
    out: list[Retrieved] = []
    seen: set[int] = set()
    for h in hits:
        p = parents.get(h.parent_id) if h.parent_id else None
        key = p.id if p else h.chunk_id
        if key in seen:
            continue
        seen.add(key)
        if p:
            h = replace(
                h,
                chunk_id=p.id,
                content=p.content,
                context_header=p.context_header,
                parent_id=None,
                meta=p.meta,
            )
        out.append(h)
        if len(out) == k:
            break
    return out


class RagPipeline:
    def __init__(
        self, cfg: dict[str, Any], llm: LLMProvider, embedder: Embedder, meter: CostMeter
    ) -> None:
        self.cfg = cfg
        self.llm = llm
        self.embedder = embedder
        self.meter = meter
        self.session = session_factory()
        with self.session() as s:
            self.entities = [tuple(r) for r in s.execute(select(EntityRow.id, EntityRow.name))]

    def candidates(
        self, s: Session, question: str, qvec: list[float], f: Filters | None, n: int
    ) -> list[Retrieved]:
        rc = self.cfg["retrieval"]
        iv = self.cfg["index_version"]
        dense = dense_search(
            s, qvec, index_version=iv, k=n, filters=f, ef_search=rc.get("ef_search", 100)
        )
        if rc.get("mode", "dense") == "dense":
            return dense
        lex = fts_search(s, question, index_version=iv, k=n, filters=f)
        return rrf([dense, lex], k=rc.get("rrf_k", 60))

    def retrieve(self, question: str, qvec: list[float]) -> tuple[list[Retrieved], dict[str, Any]]:
        rc = self.cfg["retrieval"]
        k = rc["k"]
        parents = rc.get("return_parents", False)
        hybrid = rc.get("mode", "dense") != "dense"
        n = rc.get("candidates", 50) if (parents or hybrid) else k
        info: dict[str, Any] = {}
        tries: list[Filters | None] = [None]
        if rc.get("prefilter"):
            ext = extract(question, self.entities)
            tries = list(relaxations(ext))
            info["filters"] = {"entity_ids": ext.entity_ids, "years": ext.years}
        with self.session() as s, s.begin():
            hits: list[Retrieved] = []
            for i, flt in enumerate(tries):
                hits = self.candidates(s, question, qvec, flt, n)
                if hits:
                    info["relaxed"] = i
                    break
            hits = expand_parents(s, hits, k) if parents else hits[:k]
        return hits, info

    def run(self, question: str) -> PipelineResult:
        gc = self.cfg["generation"]
        t0 = time.perf_counter()
        [qvec], eu = self.embedder.embed([question])
        self.meter.add("embed_query", eu)
        t1 = time.perf_counter()
        chunks, info = self.retrieve(question, qvec)
        t2 = time.perf_counter()
        resp = self.llm.complete(
            model=gc["model"],
            system=SYSTEM,
            user=build_prompt(question, chunks, headers=gc.get("context_headers", False)),
            max_tokens=gc.get("max_tokens", 4096),
            effort=gc.get("effort"),
        )
        self.meter.add("generate", resp.usage)
        t3 = time.perf_counter()
        return PipelineResult(
            answer=resp.text,
            retrieved=chunks,
            latency_s=t3 - t0,
            stage_latency_s={"embed": t1 - t0, "retrieve": t2 - t1, "generate": t3 - t2},
            refused=resp.refused,
            info=info,
        )
