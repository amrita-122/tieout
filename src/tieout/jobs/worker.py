"""Job worker (ADR 0043): claims jobs of the kinds it has handlers for, keeps the lease
alive while a handler runs, and records the outcome. A scheduler tick enqueues the
periodic EDGAR poll (on AWS, EventBridge does this instead; BRIEF).

    uv run python -m tieout.jobs.worker [--once] [--poll-every-h 6]

Handlers are `fn(payload, ctx) -> None` and must be idempotent: a job can run again
after a crash, a lost lease or a retry.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from tieout.jobs import queue

log = logging.getLogger("tieout.worker")


@dataclass
class Ctx:
    """What a handler gets besides its payload."""

    sessions: sessionmaker[Session]
    worker: str
    job_id: int
    enqueue: Callable[..., int | None]


Handler = Callable[[dict[str, Any], Ctx], None]


@dataclass
class Schedule:
    """Enqueue `kind` every `every_s` seconds; the dedupe key is the time window, so
    any number of workers enqueue it once per window."""

    kind: str
    every_s: float
    payload: dict[str, Any] = field(default_factory=dict)

    def key(self, now: float) -> str:
        return f"{self.kind}@{int(now // self.every_s)}"


class Worker:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        handlers: dict[str, Handler],
        *,
        name: str | None = None,
        lease_s: float = 300,
        schedules: list[Schedule] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.sessions = sessions
        self.handlers = handlers
        self.name = name or f"{socket.gethostname()}-{os.getpid()}-{id(self) % 10_000}"
        self.lease_s = lease_s
        self.schedules = schedules or []
        self.clock = clock
        self.stop = threading.Event()

    def tick_schedules(self) -> None:
        now = self.clock()
        with self.sessions() as s:
            for sc in self.schedules:
                queue.enqueue(s, sc.kind, sc.payload, dedupe_key=sc.key(now))

    def run_once(self) -> str | None:
        """Claim and run one job. Returns its final status, or None if nothing was due."""
        with self.sessions() as s:
            job = queue.claim(s, self.name, list(self.handlers), self.lease_s)
            if job is None:
                return None
            jid, kind, payload = job.id, job.kind, dict(job.payload or {})
        done = threading.Event()
        lost = threading.Event()

        def beat() -> None:
            while not done.wait(self.lease_s / 3):
                with self.sessions() as s2:
                    if not queue.heartbeat(s2, jid, self.name, self.lease_s):
                        lost.set()
                        return

        hb = threading.Thread(target=beat, daemon=True)
        hb.start()

        def enq(kind: str, payload: dict[str, Any] | None = None, **kw: Any) -> int | None:
            with self.sessions() as s3:
                return queue.enqueue(s3, kind, payload, **kw)

        try:
            self.handlers[kind](payload, Ctx(self.sessions, self.name, jid, enq))
        except Exception as e:  # noqa: BLE001 - every failure is recorded on the job
            done.set()
            err = "".join(traceback.format_exception_only(type(e), e)).strip()
            with self.sessions() as s:
                st = queue.fail(s, jid, self.name, err)
            log.warning("job %s (%s) failed → %s: %s", jid, kind, st, err)
            return st
        done.set()
        with self.sessions() as s:
            ok = queue.complete(s, jid, self.name)
        if not ok or lost.is_set():
            log.warning("job %s (%s) lost its lease; another worker may rerun it", jid, kind)
            return "lost"
        return "done"

    def run(self, idle_s: float = 2.0) -> None:
        while not self.stop.is_set():
            if self.schedules:
                self.tick_schedules()
            if self.run_once() is None:
                self.stop.wait(idle_s)


def default_handlers() -> dict[str, Handler]:
    """Handlers registered by later stage-5 steps (ingest, reports, polling)."""
    from tieout.jobs import handlers

    return handlers.REGISTRY


def main() -> None:
    from tieout.obs.logs import setup

    setup()
    import argparse

    from tieout.db import session_factory

    ap = argparse.ArgumentParser(description="TieOut job worker")
    ap.add_argument("--once", action="store_true", help="run due jobs, then exit")
    ap.add_argument("--poll-every-h", type=float, default=0, help="0 = no scheduled EDGAR poll")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    hs = default_handlers()
    sched = [Schedule("poll_edgar", a.poll_every_h * 3600)] if a.poll_every_h else []
    w = Worker(session_factory(), hs, schedules=sched)
    signal.signal(signal.SIGTERM, lambda *_: w.stop.set())
    signal.signal(signal.SIGINT, lambda *_: w.stop.set())
    log.info("worker %s: kinds %s", w.name, sorted(hs))
    if a.once:
        while w.run_once() is not None:
            pass
        return
    w.run()


if __name__ == "__main__":
    main()
