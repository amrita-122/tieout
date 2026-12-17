"""Index versions (BRIEF › Freshness): which version is live, and its chunking config.
Blue-green build, eval gate and switching come in stage 5 step 9."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.config import get_settings
from tieout.db import IndexVersionRow
from tieout.index.structured import ChunkingConfig


def active_version(s: Session) -> str:
    v = s.scalar(select(IndexVersionRow.id).where(IndexVersionRow.active.is_(True)))
    return v or get_settings().default_index_version


def chunking_of(s: Session, version: str) -> ChunkingConfig:
    row = s.get(IndexVersionRow, version)
    if row is None:
        raise ValueError(f"unknown index version {version}")
    cfg = {k: v for k, v in row.chunking_config.items() if k not in ("method", "parser")}
    return ChunkingConfig(**cfg)
