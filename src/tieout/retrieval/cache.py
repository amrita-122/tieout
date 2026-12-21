"""Exact normalized-query cache (ADR 0031; no semantic layer).

Key = sha256 over (normalized query, entity, period, acl scopes, index version, config
name): switching `ask_config` never serves the other pipeline's answers. Entity
and period come from code (`retrieval.filters.extract`), the scopes from the wrapped
pipeline (set by the server from the session role, ADR 0044): a role never gets an entry
written under other scopes, and a re-index never serves an answer from another version.
Every hit is the answer to the same question, by construction.

Invalidation (an entry can only get *staler*, never wrong for another question):
- a new filing for an entity drops that entity's entries and the entity-less ones;
- a superseded or deleted document drops every entry that used it (`source_doc_ids`,
  GIN overlap); deletion does this inside its own transaction (`ops/delete.py`).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from dataclasses import asdict
from typing import Any, Protocol

from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from tieout.db import CacheEntryRow, EntityRow
from tieout.pipelines.naive import PipelineResult
from tieout.retrieval.dense import Retrieved
from tieout.retrieval.filters import extract

_WS = re.compile(r"\s+")


def normalize(q: str) -> str:
    """Case, Unicode form, whitespace and trailing punctuation only: "What was X?" and
    "what was  x" share a key; any change of words does not."""
    q = unicodedata.normalize("NFKC", q).casefold()
    return _WS.sub(" ", q).strip().rstrip("?.! ").strip()


def scope_key(acl_scopes: tuple[str, ...]) -> str:
    return ",".join(sorted(set(acl_scopes)))


def cache_key(
    query_norm: str,
    entity: str,
    period: str,
    acl_scopes: tuple[str, ...],
    index_version: str,
    config: str = "",
) -> str:
    raw = json.dumps([query_norm, entity, period, scope_key(acl_scopes), index_version, config])
    return hashlib.sha256(raw.encode()).hexdigest()


class Answering(Protocol):
    cfg: dict[str, Any]
    acl_scopes: tuple[str, ...]
    entities: list[tuple[int, str]]

    def run(self, question: str) -> PipelineResult: ...


def _dump(res: PipelineResult) -> dict[str, Any]:
    return {
        "answer": res.answer,
        "refused": res.refused,
        "retrieved": [asdict(c) for c in res.retrieved],
        "info": res.info,
    }


def _load(d: dict[str, Any], latency: float) -> PipelineResult:
    return PipelineResult(
        answer=d["answer"],
        retrieved=[Retrieved(**c) for c in d["retrieved"]],
        latency_s=latency,
        stage_latency_s={"cache": latency},
        refused=d["refused"],
        info=d["info"] | {"cache": "hit"},
    )


class CachedPipeline:
    """Wraps an answer pipeline; the cache key uses the wrapped pipeline's own scopes."""

    def __init__(self, inner: Answering, sessions: sessionmaker[Session]) -> None:
        self.inner = inner
        self.sessions = sessions
        self.cfg = inner.cfg

    def key_parts(self, question: str) -> tuple[str, str, str, str]:
        f = extract(question, self.inner.entities)
        names = dict(self.inner.entities)
        entity = ",".join(sorted(names[i] for i in f.entity_ids))
        period = ",".join(str(y) for y in sorted(f.years))
        qn = normalize(question)
        key = cache_key(
            qn,
            entity,
            period,
            self.inner.acl_scopes,
            self.cfg["index_version"],
            str(self.cfg.get("name", "")),
        )
        return key, qn, entity, period

    def run(self, question: str) -> PipelineResult:
        t0 = time.perf_counter()
        key, qn, entity, period = self.key_parts(question)
        with self.sessions() as s:
            row = s.scalar(select(CacheEntryRow.answer).where(CacheEntryRow.key_hash == key))
        if row is not None:
            return _load(row, time.perf_counter() - t0)
        res = self.inner.run(question)
        res.info = res.info | {"cache": "miss"}
        if res.answer.strip():  # an empty answer is a failure, never cached
            with self.sessions() as s, s.begin():
                s.execute(
                    insert(CacheEntryRow)
                    .values(
                        key_hash=key,
                        query_norm=qn,
                        entity=entity or None,
                        period=period or None,
                        acl_scope=scope_key(self.inner.acl_scopes),
                        index_version=self.cfg["index_version"],
                        answer=_dump(res),
                        source_doc_ids=sorted({c.document_id for c in res.retrieved}),
                    )
                    .on_conflict_do_nothing(index_elements=["key_hash"])
                )
        return res


def invalidate_docs(s: Session, doc_ids: list[int]) -> int:
    """Drop entries built from any of these documents. Caller commits."""
    if not doc_ids:
        return 0
    ids = s.scalars(
        delete(CacheEntryRow)
        .where(CacheEntryRow.source_doc_ids.overlap(sorted(doc_ids)))
        .returning(CacheEntryRow.id)
    ).all()
    return len(ids)


def invalidate_entity(s: Session, entity_id: int) -> int:
    """A new filing for the entity: drop its entries and the entity-less ones (the new
    document may now answer them). Caller commits."""
    name = s.scalar(select(EntityRow.name).where(EntityRow.id == entity_id))
    conds: list[ColumnElement[bool]] = [CacheEntryRow.entity.is_(None)]
    if name:
        conds += [
            CacheEntryRow.entity == name,
            CacheEntryRow.entity.like(f"{name},%"),
            CacheEntryRow.entity.like(f"%,{name}"),
            CacheEntryRow.entity.like(f"%,{name},%"),
        ]
    ids = s.scalars(delete(CacheEntryRow).where(or_(*conds)).returning(CacheEntryRow.id)).all()
    return len(ids)
