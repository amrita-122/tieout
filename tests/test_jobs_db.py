"""Job queue + worker (ADR 0043) against local Postgres. Jobs use a unique TEST kind
and are deleted afterwards (the queue commits, so no rollback fixture)."""

import threading
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from tieout.db import JobRow, session_factory
from tieout.jobs import queue
from tieout.jobs.worker import Ctx, Schedule, Worker

pytestmark = pytest.mark.db


@pytest.fixture
def sessions() -> sessionmaker[Session]:
    sf = session_factory()
    try:
        with sf() as s:
            s.execute(text("select 1"))
    except OperationalError:
        pytest.skip("local Postgres not running")
    return sf


@pytest.fixture
def kind(sessions: sessionmaker[Session]) -> Iterator[str]:
    k = f"TEST-{uuid.uuid4().hex[:8]}"
    yield k
    with sessions() as s:
        s.execute(delete(JobRow).where(JobRow.kind.like(f"{k}%")))
        s.commit()


def status(sessions: sessionmaker[Session], jid: int) -> JobRow:
    with sessions() as s:
        j = s.get(JobRow, jid)
        assert j is not None
        return j


def test_enqueue_is_idempotent_on_dedupe_key(sessions: sessionmaker[Session], kind: str) -> None:
    with sessions() as s:
        a = queue.enqueue(s, kind, {"x": 1}, dedupe_key=f"{kind}-acc1")
        b = queue.enqueue(s, kind, {"x": 2}, dedupe_key=f"{kind}-acc1")
        n = s.scalar(select(JobRow.id).where(JobRow.kind == kind).limit(5))
    assert a is not None and b is None and n == a


def test_concurrent_claimers_never_share_a_job(sessions: sessionmaker[Session], kind: str) -> None:
    with sessions() as s:
        ids = {queue.enqueue(s, kind, {"i": i}) for i in range(30)}
    got: list[int] = []
    lock = threading.Lock()

    def claimer(name: str) -> None:
        with sessions() as s:
            while (j := queue.claim(s, name, [kind])) is not None:
                with lock:
                    got.append(j.id)

    ts = [threading.Thread(target=claimer, args=(f"w{i}",)) for i in range(5)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(got) == 30 and set(got) == ids  # each job claimed exactly once


def test_expired_lease_is_reclaimed_by_another_worker(
    sessions: sessionmaker[Session], kind: str
) -> None:
    with sessions() as s:
        jid = queue.enqueue(s, kind)
        a = queue.claim(s, "dead-worker", [kind], lease_s=0)
        assert a is not None and a.id == jid
        time.sleep(0.05)
        b = queue.claim(s, "live-worker", [kind])
        assert b is not None and b.id == jid and b.attempts == 2
        assert not queue.heartbeat(s, jid, "dead-worker")  # the old worker lost it
        assert not queue.complete(s, jid, "dead-worker")
        assert queue.complete(s, jid, "live-worker")
    assert status(sessions, jid).status == "done"  # type: ignore[arg-type]


def test_fail_backs_off_then_dead_after_max_attempts(
    sessions: sessionmaker[Session], kind: str
) -> None:
    with sessions() as s:
        jid = queue.enqueue(s, kind, max_attempts=2)
        assert jid is not None
        queue.claim(s, "w", [kind])
        assert queue.fail(s, jid, "w", "boom 1") == "queued"
        assert queue.claim(s, "w", [kind]) is None  # backing off
        j = status(sessions, jid)
        assert j.last_error == "boom 1"
        s.execute(text("UPDATE jobs SET run_after = now() WHERE id = :i"), {"i": jid})
        s.commit()
        assert queue.claim(s, "w", [kind]) is not None
        assert queue.fail(s, jid, "w", "boom 2") == "dead"
    assert status(sessions, jid).status == "dead"
    assert queue.backoff_s(1) == 30 and queue.backoff_s(3) == 120 and queue.backoff_s(50) == 3600


def test_stalled_job_out_of_attempts_goes_dead(sessions: sessionmaker[Session], kind: str) -> None:
    with sessions() as s:
        jid = queue.enqueue(s, kind, max_attempts=1)
        assert jid is not None
        queue.claim(s, "w1", [kind], lease_s=0)
        time.sleep(0.05)
        assert queue.claim(s, "w2", [kind]) is None
    j = status(sessions, jid)
    assert j.status == "dead" and "stalled" in (j.last_error or "")


def test_worker_runs_handlers_and_records_failures(
    sessions: sessionmaker[Session], kind: str
) -> None:
    seen: list[dict[str, Any]] = []

    def ok(p: dict[str, Any], ctx: Ctx) -> None:
        seen.append(p)
        ctx.enqueue(f"{kind}-child", {"from": ctx.job_id})

    def bad(p: dict[str, Any], ctx: Ctx) -> None:
        raise ValueError("bad payload")

    with sessions() as s:
        good = queue.enqueue(s, kind, {"n": 1})
        broken = queue.enqueue(s, f"{kind}-bad", {"n": 2})
    w = Worker(sessions, {kind: ok, f"{kind}-bad": bad}, name="tw", lease_s=30)
    outcomes = {w.run_once(), w.run_once()}
    assert outcomes == {"done", "queued"} and w.run_once() is None
    assert seen == [{"n": 1}]
    assert status(sessions, good).status == "done"  # type: ignore[arg-type]
    b = status(sessions, broken)  # type: ignore[arg-type]
    assert b.status == "queued" and "ValueError: bad payload" in (b.last_error or "")
    with sessions() as s:
        assert s.scalar(select(JobRow.payload).where(JobRow.kind == f"{kind}-child")) == {
            "from": good
        }


def test_schedule_enqueues_once_per_window(sessions: sessionmaker[Session], kind: str) -> None:
    now = [1_000_000.0]
    w = Worker(sessions, {}, schedules=[Schedule(kind, 3600)], clock=lambda: now[0])
    w.tick_schedules()
    w.tick_schedules()
    now[0] += 3600
    w.tick_schedules()
    with sessions() as s:
        n = len(s.scalars(select(JobRow.id).where(JobRow.kind == kind)).all())
    assert n == 2
