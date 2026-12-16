"""Postgres job queue (ADR 0043): one `jobs` table, claimed with FOR UPDATE SKIP LOCKED.

Lifecycle: queued → running (claimed, leased) → done | queued again (failed, with
backoff) | dead (out of attempts). A running job whose lease expired belongs to a
worker that died: the next claim takes it over (stalled-job recovery); that counts as
an attempt. All times come from the database clock, so workers can't disagree.
Each function commits its own transaction.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tieout.db import JobRow

BACKOFF_BASE_S = 30
BACKOFF_MAX_S = 3600


def enqueue(
    s: Session,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    dedupe_key: str | None = None,
    delay_s: float = 0,
    max_attempts: int = 5,
) -> int | None:
    """Add a job; returns its id, or None when `dedupe_key` already exists (idempotent)."""
    stmt = (
        insert(JobRow)
        .values(
            kind=kind,
            payload=payload or {},
            dedupe_key=dedupe_key,
            max_attempts=max_attempts,
            run_after=func.now() + func.make_interval(0, 0, 0, 0, 0, 0, float(delay_s)),
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(JobRow.id)
    )
    jid = s.execute(stmt).scalar()
    s.commit()
    return jid


_CLAIM = text(
    """
    UPDATE jobs SET status = 'running', locked_by = :worker, attempts = attempts + 1,
           lease_until = now() + make_interval(secs => :lease), updated_at = now()
    WHERE id = (
        SELECT id FROM jobs
        WHERE kind = ANY(:kinds)
          AND ((status = 'queued' AND run_after <= now())
               OR (status = 'running' AND lease_until < now()))
        ORDER BY run_after, id
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id
    """
)


def claim(s: Session, worker: str, kinds: Sequence[str], lease_s: float = 300) -> JobRow | None:
    """Lease the next due job of one of `kinds`. A job reclaimed after a stall that
    has used up its attempts is marked dead instead, and the next one is tried."""
    while True:
        jid = s.execute(
            _CLAIM, {"worker": worker, "kinds": list(kinds), "lease": float(lease_s)}
        ).scalar()
        s.commit()
        if jid is None:
            return None
        job = s.get(JobRow, jid, populate_existing=True)
        assert job is not None
        if job.attempts > job.max_attempts:
            _finish(s, jid, worker, "dead", "stalled after the last attempt")
            continue
        return job


def heartbeat(s: Session, job_id: int, worker: str, lease_s: float = 300) -> bool:
    """Extend the lease; False if this worker no longer holds the job."""
    n = s.execute(
        text(
            "UPDATE jobs SET lease_until = now() + make_interval(secs => :lease), "
            "updated_at = now() WHERE id = :id AND locked_by = :w AND status = 'running' "
            "RETURNING id"
        ),
        {"id": job_id, "w": worker, "lease": float(lease_s)},
    ).scalar()
    s.commit()
    return n is not None


def _finish(s: Session, job_id: int, worker: str, status: str, error: str | None) -> bool:
    n = s.execute(
        text(
            "UPDATE jobs SET status = :st, locked_by = NULL, lease_until = NULL, "
            "last_error = :err, updated_at = now() "
            "WHERE id = :id AND locked_by = :w AND status = 'running' RETURNING id"
        ),
        {"id": job_id, "w": worker, "st": status, "err": error},
    ).scalar()
    s.commit()
    return n is not None


def complete(s: Session, job_id: int, worker: str) -> bool:
    return _finish(s, job_id, worker, "done", None)


def backoff_s(attempts: int) -> float:
    return float(min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** max(0, attempts - 1)))


def fail(s: Session, job_id: int, worker: str, error: str) -> str:
    """Requeue with exponential backoff, or mark dead after max_attempts.
    Returns the new status ('queued' | 'dead' | 'lost' if the lease was lost)."""
    job = s.get(JobRow, job_id, populate_existing=True)
    if job is None or job.locked_by != worker or job.status != "running":
        return "lost"
    err = error[-2000:]
    if job.attempts >= job.max_attempts:
        _finish(s, job_id, worker, "dead", err)
        return "dead"
    s.execute(
        text(
            "UPDATE jobs SET status = 'queued', locked_by = NULL, lease_until = NULL, "
            "last_error = :err, run_after = now() + make_interval(secs => :d), "
            "updated_at = now() WHERE id = :id AND locked_by = :w"
        ),
        {"id": job_id, "w": worker, "err": err, "d": backoff_s(job.attempts)},
    )
    s.commit()
    return "queued"
