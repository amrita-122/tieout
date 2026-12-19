"""Observability (stage 5): redaction, JSON log lines, metrics, /metrics endpoint."""

import json
import logging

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
