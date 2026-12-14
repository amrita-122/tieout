from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from tieout.ingest.fetch import FetchError, RateLimiter, fetch, sha256_file

URL = "https://raw.githubusercontent.com/x/y/main/a.pdf"


def _client(calls: list[str], body: bytes = b"%PDF-1.7 hello") -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        return httpx.Response(200, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_downloads_once_then_skips(tmp_path: Path) -> None:
    calls: list[str] = []
    dest = tmp_path / "raw" / "a.pdf"
    with _client(calls) as c:
        r1 = fetch(URL, dest, c)
        r2 = fetch(URL, dest, c)
    assert calls == [URL]
    assert r1.downloaded and not r2.downloaded
    assert r1.raw_hash == r2.raw_hash == sha256_file(dest)
    assert not dest.with_suffix(".pdf.part").exists()


def test_existing_file_keeps_recorded_retrieval_date(tmp_path: Path) -> None:
    dest = tmp_path / "a.pdf"
    dest.write_bytes(b"x")
    when = datetime(2026, 12, 7, tzinfo=UTC)
    with _client([]) as c:
        r = fetch(URL, dest, c, retrieved_at=when)
    assert r.retrieved_at == when and not r.downloaded


def test_rejects_non_allowlisted_host(tmp_path: Path) -> None:
    with _client([]) as c, pytest.raises(FetchError):
        fetch("https://evil.example.com/a.pdf", tmp_path / "a.pdf", c)


def test_http_error_leaves_no_file(tmp_path: Path) -> None:
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with c, pytest.raises(httpx.HTTPStatusError):
        fetch(URL, tmp_path / "a.pdf", c)
    assert not (tmp_path / "a.pdf").exists()


def test_rate_limiter_spaces_requests_per_host() -> None:
    t = [0.0]
    slept: list[float] = []

    def sleep(d: float) -> None:
        slept.append(d)

    rl = RateLimiter(per_second=10, clock=lambda: t[0])
    for _ in range(3):
        rl.wait("www.sec.gov", sleep=sleep)
    rl.wait("data.sec.gov", sleep=sleep)
    assert slept == pytest.approx([0.1, 0.2])
