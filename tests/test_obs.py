"""Observability (stage 5): redaction, JSON log lines, metrics, /metrics endpoint."""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from tieout.obs.logs import JsonFormatter, redact
from tieout.obs.metrics import Metrics


def test_redaction_masks_secrets() -> None:
    raw = (
        "key sk-ant-api03-abcdefghijklmnop and sk-proj-ABCDEFGHIJKLMNOPQRST "
        "Authorization: Bearer abc.def.ghijkl api_key=supersecret1 "
        "cookie tieout_role=internal.0123abcd postgresql+psycopg://tieout:hunter2@db:5432/x"
    )
    out = redact(raw)
    for secret in (
        "abcdefghijklmnop",
        "ABCDEFGHIJKLMNOPQRST",
        "abc.def.ghijkl",
        "supersecret1",
        "internal.0123abcd",
        "hunter2",
    ):
        assert secret not in out, secret
    assert "postgresql+psycopg://tieout:***@db:5432/x" in out


def test_json_formatter_redacts_extra_fields() -> None:
    rec = logging.makeLogRecord(
        {
            "msg": "failed with sk-ant-api03-zzzzzzzzzzzz",
            "levelname": "ERROR",
            "name": "t",
            "detail": {"url": "x?token=abcd1234"},
        }
    )
    line = json.loads(JsonFormatter().format(rec))
    assert line["level"] == "error" and "zzzz" not in line["msg"]
    assert "abcd1234" not in line["detail"]["url"]


def test_metrics_snapshot() -> None:
    m = Metrics()
    m.record_request("GET /entities", 200, 0.01)
    for outcome, cached, cost, s in [
        ("answered", False, 0.002, 10.0),
        ("answered", True, 0.0, 0.01),
        ("refused", False, 0.0001, 0.5),
        ("abstained", False, 0.003, 12.0),
    ]:
        m.record_ask(outcome=outcome, cached=cached, cost_usd=cost, seconds=s)
    snap = m.snapshot()
    a = snap["ask"]
    assert a["total"] == 4 and a["cache_hit_rate"] == 0.25 and a["refusal_rate"] == 0.25
    assert a["abstention_rate"] == 0.25 and a["cost_usd_total"] == 0.0051
    assert snap["requests"] == {"GET /entities 200": 1}


def test_metrics_endpoint_and_request_id() -> None:
    from tieout.api.app import app

    c = TestClient(app)
    r = c.get("/health", headers={"x-request-id": "abc123"})
    assert r.headers["x-request-id"] == "abc123"
    snap = c.get("/metrics").json()
    assert snap["requests"].get("GET /health 200", 0) >= 1 and "ask" in snap


def test_tracing_is_a_noop_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    from tieout.config import get_settings
    from tieout.obs import trace

    monkeypatch.setattr(get_settings(), "langfuse_public_key", None)
    with trace.span("x", input="q") as s:
        s.update(output="a")
    assert not trace.enabled() and trace.current_trace_id() is None


def test_tracing_sends_spans_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    from contextlib import contextmanager
    from typing import Any

    from tieout.config import get_settings
    from tieout.obs import trace

    calls: list[dict[str, Any]] = []

    class Obs:
        def update(self, **kw: Any) -> None:
            calls.append({"update": kw})

    class FakeClient:
        @contextmanager
        def start_as_current_observation(self, **kw: Any) -> Any:
            calls.append(kw)
            yield Obs()

        def get_current_trace_id(self) -> str:
            return "t-123"

    st = get_settings()
    monkeypatch.setattr(st, "langfuse_public_key", "pk")
    monkeypatch.setattr(st, "langfuse_secret_key", "sk")
    monkeypatch.setattr(trace, "_client", FakeClient())
    with trace.span("retrieve", as_type="retriever", input=["q"]) as s:
        s.update(output=[1])
    assert calls[0] == {"name": "retrieve", "as_type": "retriever", "input": ["q"]}
    assert calls[1] == {"update": {"output": [1]}}
    assert trace.current_trace_id() == "t-123"
