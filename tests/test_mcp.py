"""MCP server: keys → roles, protocol surface, and ACL of the change tools."""

import asyncio
from contextlib import nullcontext
from typing import Any, cast

import pytest
from mcp import Client
from sqlalchemy.orm import Session
from test_filing_tools_db import make, s  # noqa: F401 - the seeded-session fixture

from tieout.agents.tools import ToolArgError
from tieout.db import ChangeRow, DocumentRow
from tieout.mcp import server
from tieout.mcp.keys import McpKeyError, hash_key, parse_keys, role_for
from tieout.retrieval.dense import Retrieved


def test_key_decides_the_role_and_there_is_no_fallback() -> None:
    setting = f"{hash_key('k1')}:analyst, {hash_key('k2')}:public"
    assert role_for("k1", setting) == "analyst" and role_for("k2", setting) == "public"
    for raw, conf in ((None, setting), ("", setting), ("k3", setting), ("k1", None)):
        with pytest.raises(McpKeyError):
            role_for(raw, conf)


@pytest.mark.parametrize("bad", ["k1:analyst", f"{'a' * 64}:root", f"{'a' * 64}"])
def test_malformed_settings_fail_closed_without_echoing_them(bad: str) -> None:
    with pytest.raises(McpKeyError) as e:
        parse_keys(bad)
    assert bad.split(":")[0] not in str(e.value)


class FakeService:
    role = "public"

    def search_filings(self, q: str, e: str | None, p: str | None, k: int) -> dict[str, Any]:
        if e == "Nobody":
            raise ToolArgError("'Nobody' is not on the watchlist.")
        if e == "Crash":
            raise RuntimeError("secret detail")
        return {"results": [{"rank": 1, "text": q}]}


def test_protocol_lists_four_read_only_tools_and_hides_internal_errors() -> None:
    async def go() -> None:
        async with Client(server.build(cast(Any, FakeService()))) as c:
            tools = (await c.list_tools()).tools
            assert {t.name for t in tools} == {
                "search_filings",
                "get_fact",
                "get_changes",
                "get_evidence",
            }
            for t in tools:
                assert t.annotations is not None and t.annotations.read_only_hint
                props = t.input_schema["properties"]
                assert not any("scope" in p or "role" in p for p in props)
            ok = await c.call_tool("search_filings", {"query": "sales"})
            assert not ok.is_error and "sales" in str(ok.content)
            bad = await c.call_tool("search_filings", {"query": "x", "entity": "Nobody"})
            assert bad.is_error and "watchlist" in str(bad.content)
            crash = await c.call_tool("search_filings", {"query": "x", "entity": "Crash"})
            assert crash.is_error and "secret detail" not in str(crash.content)

    asyncio.run(go())


def service(db: Session, monkeypatch: pytest.MonkeyPatch, role: str) -> server.Service:
    svc = server.Service(role, embedder=object())
    tools, pipe = make(db, *svc.scopes)
    pipe.cfg = {}  # type: ignore[attr-defined]
    monkeypatch.setattr(svc, "_tools", lambda: tools)
    monkeypatch.setattr(server, "session_factory", lambda: lambda: nullcontext(db))
    return svc


@pytest.mark.db
def test_restricted_changes_are_invisible_to_the_public_key(
    s: Session,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = s.query(DocumentRow).filter_by(title="TEST-tools-int-FY2022").one()
    ch = ChangeRow(
        entity_id=doc.entity_id,
        new_doc_id=doc.id,
        change_type="numeric",
        concept_or_item="Revenue",
        old_value=1,
        new_value=2,
        status="verified",
        explanation="Up [F1].",
    )
    s.add(ch)
    s.flush()
    pub = service(s, monkeypatch, "public")
    with pytest.raises(ToolArgError, match="not on the watchlist"):
        pub.get_changes("TEST-tools-int", None)
    with pytest.raises(ToolArgError, match="no change with id"):
        pub.get_evidence(ch.id)
    internal = service(s, monkeypatch, "internal")
    rep = internal.get_changes("TEST-tools-int", None)
    assert [c["id"] for c in rep["changes"]] == [ch.id]
    assert internal.get_evidence(ch.id)["explanation"] == "Up [F1]."


@pytest.mark.db
def test_search_limits(s: Session, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    svc = service(s, monkeypatch, "public")
    hits = [Retrieved(i, "D", 3, "t", 1.0) for i in range(5)]
    monkeypatch.setattr(svc._tools().pipe, "retrieve", lambda *a, **k: (hits, {}), raising=False)
    out = svc.search_filings("sales", "TEST-tools-pub", None, 2)
    assert len(out["results"]) == 2 and out["results"][0]["page"] == 4  # 1-based
    for k in (0, 21):
        with pytest.raises(ToolArgError):
            svc.search_filings("sales", None, None, k)
    svc.limiter.burst = 0
    svc.limiter._state.clear()
    with pytest.raises(ToolArgError, match="too many"):
        svc.search_filings("sales", None, None, 2)
