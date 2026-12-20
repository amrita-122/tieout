"""Fetch step (BRIEF.md › Ingestion pipeline › 1).

Download to raw storage, compute raw_hash (SHA-256 of the bytes), and skip work when
a document with the same raw_hash already exists. Raw files are immutable: an
existing file is hashed, never re-downloaded or overwritten. Only allowlisted hosts
are fetched (corpus-poisoning defense, BRIEF.md › Security), and requests are
rate-limited per host.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.db import DocumentRow

# Hosts the corpus may come from. SEC hosts also need the User-Agent from .env (stage 3/5).
ALLOWED_HOSTS = frozenset(
    {
        "raw.githubusercontent.com",  # FinanceBench (patronus-ai/financebench)
        "www.sec.gov",
        "data.sec.gov",
        "efis.fma.csc.gov.on.ca",  # Ontario FIR open data (ADR 0064)
        # stage-7 municipal statements and budget books (ADR 0064)
        "www.burlington.ca",
        "www.oakville.ca",
        "www.stcatharines.ca",
        "niagarafalls.ca",
    }
)


class FetchError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class RateLimiter:
    """At most `per_second` requests per host, shared across threads."""

    def __init__(self, per_second: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.interval = 1.0 / per_second
        self.clock = clock
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str, sleep: Callable[[float], None] = time.sleep) -> None:
        with self._lock:
            now = self.clock()
            at = max(now, self._next.get(host, now))
            self._next[host] = at + self.interval
        if at > now:
            sleep(at - now)


@dataclass(frozen=True)
class FetchResult:
    path: Path
    raw_hash: str
    source_url: str
    retrieved_at: datetime
    downloaded: bool  # False when the raw file was already on disk


def fetch(
    url: str,
    dest: Path,
    client: httpx.Client,
    *,
    limiter: RateLimiter | None = None,
    allowed_hosts: frozenset[str] = ALLOWED_HOSTS,
    retrieved_at: datetime | None = None,
) -> FetchResult:
    """Download `url` to `dest` unless it is already there; return its raw_hash.

    `retrieved_at` should be the recorded first-retrieval time when the file is
    already on disk (from a manifest); a fresh download records now.
    """
    host = urlparse(url).hostname or ""
    if host not in allowed_hosts:
        raise FetchError(f"host not allowlisted: {host}")
    if dest.exists():
        return FetchResult(
            dest, sha256_file(dest), url, retrieved_at or _mtime(dest), downloaded=False
        )
    if limiter:
        limiter.wait(host)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with client.stream("GET", url) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    tmp.rename(dest)
    return FetchResult(dest, sha256_file(dest), url, datetime.now(UTC), downloaded=True)


def _mtime(p: Path) -> datetime:
    return datetime.fromtimestamp(p.stat().st_mtime, UTC)


def existing_document(s: Session, raw_hash: str) -> DocumentRow | None:
    """Skip-on-same-hash: the document already ingested from identical bytes, if any."""
    return s.scalar(select(DocumentRow).where(DocumentRow.raw_hash == raw_hash))
