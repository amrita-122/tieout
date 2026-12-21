"""Config-driven RAG pipeline for the stage-2 ablation rows.

Every technique is a toggle, so each ablation row is one config file:

  retrieval.mode             dense | hybrid (Postgres FTS + dense, RRF k=rrf_k)
                             | hybrid_bm25 (bm25s + dense; eval-only, ADR 0011)
  retrieval.prefilter        entity/year SQL pre-filters from the question (relaxed if empty)
  retrieval.query_transform  none | rewrite | multi_query | hyde | decompose | route
  retrieval.two_stage        {docs, pages, second_weight}: doc → page → chunk
  retrieval.rerank           {model, top_n, before_two_stage}: bge cross-encoder on CPU (ADR 0019)
  retrieval.return_parents   child hits are replaced by their parent chunk (parent–child)
  context.assembly           false: plain prompt; true: dedupe, budget, ordering, citations
  generation.context_headers show each chunk's context header to the model

Metrics use the ranked list (`retrieved`); the prompt may reorder it.
"""

from __future__ import annotations

import re
import time
from dataclasses import replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.db import ChunkRow, EntityRow, session_factory
from tieout.index.embeddings import Embedder
from tieout.llm.base import CostMeter, LLMProvider
from tieout.pipelines.naive import SYSTEM, PipelineResult
from tieout.retrieval.bm25 import get_index as get_bm25
from tieout.retrieval.context import CITE_SYSTEM, assemble
from tieout.retrieval.dense import Filters, Retrieved, dense_search
from tieout.retrieval.filters import extract, relaxations
from tieout.retrieval.fts import fts_search
from tieout.retrieval.fusion import rrf
from tieout.retrieval.rerank import ScoreCache, rerank
from tieout.retrieval.transforms import Transformed, transform
from tieout.retrieval.two_stage import doc_page_chunk


def build_prompt(question: str, chunks: list[Retrieved], *, headers: bool) -> str:
    parts = []
    for i, c in enumerate(chunks, 1):
        hdr = f"\n[{c.context_header}]" if headers and c.context_header else ""
        parts.append(
            f'<document id="{i}" source="{c.doc_name}" page="{c.page_no}">{hdr}\n'
            f"{c.content}\n</document>"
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
        self,
        cfg: dict[str, Any],
        llm: LLMProvider,
        embedder: Embedder,
        meter: CostMeter,
        *,
        acl_scopes: tuple[str, ...] = ("public",),
    ) -> None:
        self.cfg = cfg
        self.rc: dict[str, Any] = cfg["retrieval"]
        # ACL (ADR 0003/0044): set by the server from the session role, never by a model
        # or the question; every search below pre-filters on these scopes in SQL.
        self.acl_scopes = acl_scopes
        # eval-only (red-team, ADR 0045): documents hidden from every search of this run
        self.exclude_doc_ids: tuple[int, ...] = ()
        self.llm = llm
        self.embedder = embedder
        self.meter = meter
        self.session = session_factory()
        self.rerank_cache = ScoreCache() if self.rc.get("rerank") else None
        with self.session() as s:
            self.entities = [(r[0], r[1]) for r in s.execute(select(EntityRow.id, EntityRow.name))]
            self.municipal_ids = frozenset(
                s.scalars(select(EntityRow.id).where(EntityRow.entity_type == "municipality"))
            )

    def department_variants(self, question: str, limit: int = 3) -> list[str]:
        """ADR 0069 (`retrieval.department_aliases`): copies of the question with each
        named department swapped for the names it had in other years (confirmed entries of
        evals/municipal/departments.yaml), so either year's pages can be found."""
        if not self.rc.get("department_aliases"):
            return []
        from tieout.changes.departments import load, names_for

        if not hasattr(self, "_dept_changes"):
            self._dept_changes = [c for c in load() if c.status == "confirmed"]
        ids = set(extract(question, self.entities).entity_ids) & self.municipal_ids
        names = {i: n for i, n in self.entities}
        out: list[str] = []
        for eid in sorted(ids):
            ent = names[eid]
            members = {m for c in self._dept_changes if c.entity == ent for m in c.old + c.new}
            # longest first, so "Parks and Open Space - Maintenance" wins over a shorter name
            for m in sorted(members, key=len, reverse=True):
                pat = re.compile(re.escape(m).replace("\\&", "(?:&|and)"), re.I)
                if not pat.search(question):
                    continue
                for other in sorted(names_for(self._dept_changes, ent, m) - {m}):
                    v = pat.sub(other, question)
                    if v not in out and v != question:
                        out.append(v)
                break  # one department per question
        return out[:limit]

    def municipal(self, question: str) -> bool:
        """ADR 0068: config toggle on and code matched a municipality in the question."""
        if not self.cfg.get("municipal"):
            return False
        return bool(set(extract(question, self.entities).entity_ids) & self.municipal_ids)

    # ------------------------------------------------------------------ retrieval

    def _lists(
        self, s: Session, tr: Transformed, vecs: list[list[float]], f: Filters | None, n: int
    ) -> list[list[Retrieved]]:
        iv, ef = self.cfg["index_version"], self.rc.get("ef_search", 100)
        acl = self.acl_scopes
        if self.exclude_doc_ids:
            f = replace(f or Filters(), exclude_document_ids=self.exclude_doc_ids)
        lists = [
            dense_search(s, v, index_version=iv, k=n, filters=f, ef_search=ef, acl_scopes=acl)
            for v in vecs
        ]
        mode = self.rc.get("mode", "dense")
        if mode == "hybrid":
            lists += [
                fts_search(s, t, index_version=iv, k=n, filters=f, acl_scopes=acl)
                for t in tr.lexical_texts
            ]
        elif mode == "hybrid_bm25":  # eval-only ablation row (ADR 0011)
            bm = get_bm25(s, iv)
            lists += [bm.search(s, t, k=n, filters=f, acl_scopes=acl) for t in tr.lexical_texts]
        elif mode != "dense":
            raise ValueError(f"unknown retrieval mode {mode!r}")
        if tr.table_search:
            tf = replace(f or Filters(), chunk_types=("table",))
            lists.append(
                dense_search(
                    s, vecs[0], index_version=iv, k=n, filters=tf, ef_search=ef, acl_scopes=acl
                )
            )
        return lists

    def _rerank(self, question: str, hits: list[Retrieved], rr: dict[str, Any]) -> list[Retrieved]:
        return rerank(
            question, hits, model=rr["model"], top_n=rr.get("top_n", 30), cache=self.rerank_cache
        )

    def retrieve(
        self,
        question: str,
        tr: Transformed,
        vecs: list[list[float]],
        filters: Filters | None = None,
    ) -> tuple[list[Retrieved], dict[str, Any]]:
        """Ranked chunks. `filters`, when given, are set by code (e.g. the investigator's
        two filings) and used as-is: no extraction from the question, no relaxation."""
        rc = self.rc
        k = rc["k"]
        two = rc.get("two_stage")
        rr = rc.get("rerank")
        parents = rc.get("return_parents", False)
        many = len(vecs) > 1 or rc.get("mode", "dense") != "dense" or tr.table_search
        n = rc.get("candidates", 50) if (parents or many or two or rr) else k
        info: dict[str, Any] = {}
        tries: list[Filters | None] = [None]
        if filters is not None:
            tries = [filters]
            info["filters"] = {"document_ids": list(filters.document_ids), "fixed": True}
        elif rc.get("prefilter"):
            ext = extract(question, self.entities)
            tries = list(relaxations(ext))
            info["filters"] = {"entity_ids": ext.entity_ids, "years": ext.years}
        keep = max(k, (self.cfg.get("context") or {}).get("k", k))
        with self.session() as s, s.begin():
            hits: list[Retrieved] = []
            for i, flt in enumerate(tries):
                lists = self._lists(s, tr, vecs, flt, n)
                hits = lists[0] if len(lists) == 1 else rrf(lists, k=rc.get("rrf_k", 60))
                if hits:
                    info["relaxed"] = i
                    break
        first = bool(rr and rr.get("before_two_stage"))
        if rr and first:  # CPU cross-encoder, outside the DB transaction
            hits = self._rerank(question, hits, rr)
        if two:
            hits = doc_page_chunk(
                hits,
                docs=two.get("docs", 3),
                pages=two.get("pages", 10),
                second_weight=two.get("second_weight", 0.5),
            )
        if rr and not first:
            hits = self._rerank(question, hits, rr)
        if not parents:
            return hits[:keep], info
        with self.session() as s, s.begin():
            return expand_parents(s, hits, keep), info

    # ------------------------------------------------------------------ run

    def _retrieval_stage(
        self, question: str
    ) -> tuple[list[Retrieved], dict[str, Any], dict[str, float]]:
        gc = self.cfg["generation"]
        t0 = time.perf_counter()
        kind = self.rc.get("query_transform", "none")
        model = self.rc.get("transform_model", gc["model"])
        tr = transform(question, kind, self.llm, model, self.meter)
        t1 = time.perf_counter()
        vecs, eu = self.embedder.embed(tr.dense_texts)
        self.meter.add("embed_query", eu)
        t2 = time.perf_counter()
        ranked, info = self.retrieve(question, tr, vecs)
        info["transform"] = tr.detail
        t3 = time.perf_counter()
        return ranked, info, {"transform": t1 - t0, "embed": t2 - t1, "retrieve": t3 - t2}

    def retrieve_only(self, question: str) -> PipelineResult:
        """Retrieval without generation (eval --retrieval-only, ADR 0030)."""
        ranked, info, lat = self._retrieval_stage(question)
        return PipelineResult(
            answer="",
            retrieved=ranked,
            latency_s=sum(lat.values()),
            stage_latency_s=lat,
            refused=False,
            info=info,
        )

    def run(self, question: str) -> PipelineResult:
        gc = self.cfg["generation"]
        cc = self.cfg.get("context") or {}
        t0 = time.perf_counter()
        ranked, info, lat = self._retrieval_stage(question)
        t3 = time.perf_counter()
        headers = gc.get("context_headers", False)
        if cc.get("assembly"):
            ctx = assemble(
                question,
                ranked,
                budget_tokens=cc.get("budget_tokens", 6000),
                order=cc.get("order", "edges"),
                headers=headers,
            )
            system, user = CITE_SYSTEM, ctx.prompt
            info["context"] = {
                "used": len(ctx.used),
                "dupes": ctx.dropped_dupes,
                "over_budget": ctx.dropped_budget,
                "tokens": ctx.tokens,
            }
        else:
            prompt_chunks = ranked[: self.rc["k"]]
            system, user = SYSTEM, build_prompt(question, prompt_chunks, headers=headers)
        resp = self.llm.complete(
            model=gc["model"],
            system=system,
            user=user,
            max_tokens=gc.get("max_tokens", 4096),
            effort=gc.get("effort"),
        )
        self.meter.add("generate", resp.usage)
        t4 = time.perf_counter()
        return PipelineResult(
            answer=resp.text,
            retrieved=ranked,  # ranked order; metrics cut at k themselves
            latency_s=t4 - t0,
            stage_latency_s=lat | {"generate": t4 - t3},
            refused=resp.refused,
            info=info,
        )
