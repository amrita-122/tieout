"""FastAPI app serving the watchlist, change reports and evidence (stage 4).

    uv run uvicorn tieout.api.app:app --reload

ACL (ADR 0003, ADR 0044): every query filters documents.acl_scope in SQL with the
scopes of the session role, which comes from a signed cookie (`api/session.py`); no
login, demo roles only. The model never chooses a scope. Data endpoints are read-only;
POST /session/role is the role switcher.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from queue import Queue
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tieout.api import render
from tieout.api.session import COOKIE, ROLE_SCOPES, Role, Scopes, sign
from tieout.config import get_settings
from tieout.db import ChangeRow, ChunkRow, DocumentRow, EntityRow, PageRow, session_factory
from tieout.guard.limits import BudgetExceeded, BudgetMeter, TokenBucket
from tieout.index.versions import REDTEAM_DOC_TYPE
from tieout.obs import progress
from tieout.obs.metrics import METRICS

BADGES = {"verified": "✓", "unverified": "⚠", "unexplained": "—", "pending": "·"}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    from tieout.obs.logs import setup

    setup()  # JSON logs with redaction for the served app
    yield


app = FastAPI(title="TieOut", version="0.5.0", lifespan=lifespan)
log = logging.getLogger("tieout.api")


@app.middleware("http")
async def observe(request: Request, call_next: Any) -> Any:
    """Request id, timing, one JSON log line and route metrics per request."""
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    request.state.request_id = rid
    t0 = time.perf_counter()
    status = 500
    try:
        resp = await call_next(request)
        status = resp.status_code
        resp.headers["x-request-id"] = rid
        return resp
    finally:
        dt = time.perf_counter() - t0
        route = getattr(request.scope.get("route"), "path", request.url.path)
        METRICS.record_request(f"{request.method} {route}", status, dt)
        log.info(
            "request",
            extra={
                "request_id": rid,
                "method": request.method,
                "route": route,
                "status": status,
                "latency_s": round(dt, 4),
            },
        )


@app.get("/metrics")
def metrics() -> dict[str, Any]:
    """Cost, latency, cache and outcome metrics of this API process (since start)."""
    return METRICS.snapshot()


def db() -> Iterator[Session]:
    with session_factory()() as s:
        yield s


DB = Annotated[Session, Depends(db)]


# --- response models ------------------------------------------------------------------


class Filing(BaseModel):
    id: int
    title: str
    doc_type: str
    fiscal_period: str | None
    period_end: date | None
    filed_date: date | None
    status: str
    source_url: str | None
    changes: int = 0
    has_report: bool = False


class Entity(BaseModel):
    id: int
    name: str
    ticker: str | None
    entity_type: str
    n_filings: int
    latest_filing: Filing | None
    flagged_changes: int  # lines in the latest filing's change report


class ChangeLine(BaseModel):
    id: int
    change_type: str
    concept_or_item: str
    old_value: Decimal | None
    new_value: Decimal | None
    pct_change: Decimal | None
    unit: str | None
    status: str
    badge: str
    explanation: str | None
    new_doc_id: int
    old_doc_id: int | None


class Report(BaseModel):
    document: Filing
    previous: Filing | None
    entity: str
    changes: list[ChangeLine]


class PageRef(BaseModel):
    page_id: int
    document: str
    page_no: int  # 0-based
    width: float  # PDF points; boxes use this space, top-left origin
    height: float
    image_url: str
    boxes: list[dict[str, Any]]


class CitationOut(BaseModel):
    id: str
    document: str
    page: int
    page_id: int | None
    boxes: list[dict[str, Any]]


class Evidence(BaseModel):
    change: ChangeLine
    entity: str
    old_document: Filing | None
    new_document: Filing
    old_page: PageRef | None
    new_page: PageRef | None
    explanation: str | None
    citations: list[CitationOut]
    claims: list[dict[str, Any]]
    facts: list[dict[str, Any]]
    calculations: list[dict[str, Any]]
    detail: dict[str, Any]


class PageOut(PageRef):
    text: str


# --- helpers ----------------------------------------------------------------------------


def _visible_doc(s: Session, doc_id: int, sc: tuple[str, ...]) -> DocumentRow:
    d = s.scalar(select(DocumentRow).where(DocumentRow.id == doc_id, DocumentRow.acl_scope.in_(sc)))
    if d is None:
        raise HTTPException(404, "document not found")
    return d


def _filing(d: DocumentRow, n_changes: int = 0, has_report: bool = False) -> Filing:
    return Filing(
        id=d.id,
        title=d.title,
        doc_type=d.doc_type,
        fiscal_period=d.fiscal_period,
        period_end=d.period_end,
        filed_date=d.filed_date,
        status=d.status,
        source_url=d.source_url,
        changes=n_changes,
        has_report=has_report,
    )


def _line(c: ChangeRow) -> ChangeLine:
    return ChangeLine(
        id=c.id,
        change_type=c.change_type,
        concept_or_item=c.concept_or_item,
        old_value=c.old_value,
        new_value=c.new_value,
        pct_change=c.pct_change,
        unit=(c.meta or {}).get("unit"),
        status=c.status,
        badge=BADGES.get(c.status, "·"),
        explanation=c.explanation,
        new_doc_id=c.new_doc_id,
        old_doc_id=c.old_doc_id,
    )


def _change_counts(s: Session, doc_ids: list[int]) -> dict[int, int]:
    if not doc_ids:
        return {}
    rows = s.execute(
        select(ChangeRow.new_doc_id, func.count())
        .where(ChangeRow.new_doc_id.in_(doc_ids))
        .group_by(ChangeRow.new_doc_id)
    )
    return {r[0]: r[1] for r in rows}


def _page_ref(
    s: Session, page_id: int | None, boxes: list[dict[str, Any]], sc: tuple[str, ...]
) -> PageRef | None:
    if page_id is None:
        return None
    row = s.execute(
        select(PageRow, DocumentRow)
        .join(DocumentRow, DocumentRow.id == PageRow.document_id)
        .where(PageRow.id == page_id, DocumentRow.acl_scope.in_(sc))
    ).first()
    if row is None:
        return None
    p, d = row
    w, h = render.page_size(d.title, d.raw_hash, p.page_no)
    return PageRef(
        page_id=p.id,
        document=d.title,
        page_no=p.page_no,
        width=w,
        height=h,
        image_url=f"/pages/{p.id}/image",
        boxes=[b for b in boxes if b.get("page_no") == p.page_no],
    )


# --- endpoints --------------------------------------------------------------------------


class RoleIn(BaseModel):
    role: str


@app.get("/session")
def session_info(role: Role) -> dict[str, Any]:
    return {
        "role": role,
        "roles": list(ROLE_SCOPES),
        "switching": bool(get_settings().session_secret),
    }


@app.post("/session/role")
def set_role(body: RoleIn, response: Response) -> dict[str, str]:
    """Role switcher (demo roles, no login; ADR 0044). Sets the signed role cookie."""
    secret = get_settings().session_secret
    if body.role not in ROLE_SCOPES:
        raise HTTPException(422, f"unknown role {body.role!r}")
    if not secret:
        raise HTTPException(503, "role switching needs SESSION_SECRET in .env")
    response.set_cookie(
        COOKIE,
        sign(body.role, secret),
        httponly=True,
        samesite="lax",
        secure=get_settings().cookie_secure,
        max_age=7 * 24 * 3600,
    )
    return {"role": body.role}


@app.get("/health")
def health(role: Role) -> dict[str, str]:
    return {"status": "ok", "role": role}


@app.get("/entities", response_model=list[Entity])
def entities(s: DB, sc: Scopes) -> list[Entity]:
    docs = s.scalars(
        select(DocumentRow)
        .where(
            DocumentRow.acl_scope.in_(sc),
            DocumentRow.status == "active",
            DocumentRow.doc_type != REDTEAM_DOC_TYPE,
        )
        .order_by(DocumentRow.period_end.desc().nulls_last())
    ).all()
    counts = _change_counts(s, [d.id for d in docs])
    by_ent: dict[int, list[DocumentRow]] = {}
    for d in docs:
        by_ent.setdefault(d.entity_id, []).append(d)
    out = []
    for e in s.scalars(
        select(EntityRow).where(EntityRow.id.in_(list(by_ent))).order_by(EntityRow.name)
    ):
        ds = by_ent[e.id]
        reported = [d for d in ds if d.id in counts]
        latest = reported[0] if reported else ds[0]
        out.append(
            Entity(
                id=e.id,
                name=e.name,
                ticker=e.ticker,
                entity_type=e.entity_type,
                n_filings=len(ds),
                latest_filing=_filing(latest, counts.get(latest.id, 0), latest.id in counts),
                flagged_changes=counts.get(latest.id, 0),
            )
        )
    return out


@app.get("/entities/{entity_id}/documents", response_model=list[Filing])
def entity_documents(entity_id: int, s: DB, sc: Scopes) -> list[Filing]:
    docs = s.scalars(
        select(DocumentRow)
        .where(
            DocumentRow.entity_id == entity_id,
            DocumentRow.acl_scope.in_(sc),
            DocumentRow.status != "deleted",  # superseded filings stay listed (marked)
            DocumentRow.doc_type != REDTEAM_DOC_TYPE,  # eval-only documents (ADR 0045)
        )
        .order_by(DocumentRow.period_end.desc().nulls_last())
    ).all()
    if not docs:
        raise HTTPException(404, "entity not found")
    counts = _change_counts(s, [d.id for d in docs])
    return [_filing(d, counts.get(d.id, 0), d.id in counts) for d in docs]


@app.get("/documents/{doc_id}/changes", response_model=Report)
def document_changes(doc_id: int, s: DB, sc: Scopes) -> Report:
    d = _visible_doc(s, doc_id, sc)
    rows = s.scalars(
        select(ChangeRow).where(ChangeRow.new_doc_id == d.id).order_by(ChangeRow.id)
    ).all()
    prev = None
    if rows and rows[0].old_doc_id is not None:
        od = s.scalar(
            select(DocumentRow).where(
                DocumentRow.id == rows[0].old_doc_id, DocumentRow.acl_scope.in_(sc)
            )
        )
        prev = _filing(od) if od else None
    ent = s.get(EntityRow, d.entity_id)
    return Report(
        document=_filing(d, len(rows), bool(rows)),
        previous=prev,
        entity=ent.name if ent else "",
        changes=[_line(c) for c in rows],
    )


@app.get("/changes/{change_id}/evidence", response_model=Evidence)
def change_evidence(change_id: int, s: DB, sc: Scopes) -> Evidence:
    c = s.get(ChangeRow, change_id)
    if c is None:
        raise HTTPException(404, "change not found")
    nd = _visible_doc(s, c.new_doc_id, sc)  # ACL: the change is visible only with its filing
    od = None
    if c.old_doc_id is not None:
        od = s.scalar(
            select(DocumentRow).where(DocumentRow.id == c.old_doc_id, DocumentRow.acl_scope.in_(sc))
        )
    ev = c.evidence or {}
    sides = {}
    for side in ("old", "new"):
        e = ev.get(side) or {}
        sides[side] = _page_ref(s, e.get("page_id"), e.get("boxes") or [], sc)
    inv = (c.meta or {}).get("investigator") or {}
    cites = []
    chunk_ids = [x["chunk_id"] for x in (c.citations or []) if x.get("chunk_id")]
    boxes: dict[int, list[dict[str, Any]] | None] = (
        dict(
            s.execute(
                select(ChunkRow.id, ChunkRow.bbox).where(
                    ChunkRow.id.in_(chunk_ids), ChunkRow.acl_scope.in_(sc)
                )
            ).all()
        )
        if chunk_ids
        else {}
    )
    for x in c.citations or []:
        if x.get("chunk_id") and int(x["chunk_id"]) not in boxes:
            continue  # cited chunk outside the role's scopes (or gone): not shown
        cites.append(
            CitationOut(
                id=x["id"],
                document=x["document"],
                page=x["page"],
                page_id=x.get("page_id"),
                boxes=[
                    b
                    for b in (boxes.get(int(x.get("chunk_id") or 0)) or [])
                    if b.get("page_no") == x["page"]
                ],
            )
        )
    ent = s.get(EntityRow, c.entity_id)
    detail = {k: v for k, v in (c.meta or {}).items() if k != "investigator"}
    # ADR 0070: the highlighted figure equals the FIR value within rounding, not exactly
    detail["approx"] = {side: bool((ev.get(side) or {}).get("approx")) for side in ("old", "new")}
    detail["investigator"] = (
        {
            k: inv.get(k)
            for k in (
                "mode",
                "outcome",
                "stop_reason",
                "attempts",
                "queries",
                "cost_usd",
                "latency_s",
            )
        }
        if inv
        else None
    )
    return Evidence(
        change=_line(c),
        entity=ent.name if ent else "",
        old_document=_filing(od) if od else None,
        new_document=_filing(nd),
        old_page=sides["old"],
        new_page=sides["new"],
        explanation=c.explanation,
        citations=cites,
        claims=inv.get("claims") or [],
        facts=inv.get("facts") or [],
        calculations=inv.get("calculations") or [],
        detail=detail,
    )


def _visible_page(s: Session, page_id: int, sc: tuple[str, ...]) -> tuple[PageRow, DocumentRow]:
    row = s.execute(
        select(PageRow, DocumentRow)
        .join(DocumentRow, DocumentRow.id == PageRow.document_id)
        .where(PageRow.id == page_id, DocumentRow.acl_scope.in_(sc))
    ).first()
    if row is None:
        raise HTTPException(404, "page not found")
    return row[0], row[1]


@app.get("/pages/{page_id}", response_model=PageOut)
def page(page_id: int, s: DB, sc: Scopes, chunk_id: int | None = None) -> PageOut:
    """Page metadata + image URL; with `chunk_id`, that chunk's highlight boxes."""
    p, d = _visible_page(s, page_id, sc)
    boxes: list[dict[str, Any]] = []
    if chunk_id is not None:
        bb = s.scalar(
            select(ChunkRow.bbox).where(ChunkRow.id == chunk_id, ChunkRow.page_id == p.id)
        )
        boxes = [b for b in (bb or []) if b.get("page_no") == p.page_no]
    w, h = render.page_size(d.title, d.raw_hash, p.page_no)
    return PageOut(
        page_id=p.id,
        document=d.title,
        page_no=p.page_no,
        width=w,
        height=h,
        image_url=f"/pages/{p.id}/image",
        boxes=boxes,
        text=p.text_clean,
    )


@app.get("/pages/{page_id}/image")
def page_image(page_id: int, s: DB, sc: Scopes) -> FileResponse:
    p, d = _visible_page(s, page_id, sc)
    try:
        path = render.render_page(d.title, d.raw_hash, p.page_no)
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(404, str(e)) from None
    if p.render_path != render.rel(path):
        p.render_path = render.rel(path)  # ADR 0015
        s.commit()
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


# --- POST /ask (BRIEF › API; stage 5) ----------------------------------------------------
#
# role → ACL scopes (session) · input length cap · rate limit per IP + role · advice
# guardrail (rules → Haiku, ADR 0046) · final verified stack behind the exact cache
# (ADR 0031) with server-side output sanitization · per-request token budget · output
# advice check. Streamed as progress events, then the verified answer (ADR 0052).
# The request picks the mode (ADR 0059): "plain" runs `ask_config` (the verified stack),
# "agent" runs `ask_agent_config` (the chat agent). Both share every guard above.

BUDGET_MESSAGE = (
    "This question needed more work than one request allows, so no answer was produced. "
    "Try asking about one company and one period."
)


AskMode = Literal["plain", "agent"]


class AskIn(BaseModel):
    question: str
    mode: AskMode = "plain"


class AskOut(BaseModel):
    answer: str
    claims: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []  # with page_id, so the UI can open the page
    facts: list[dict[str, Any]] = []
    calculations: list[dict[str, Any]] = []
    abstained: bool = False
    refused: bool = False
    cached: bool = False
    guard: str | None = None
    cost_usd: float = 0.0
    mode: AskMode = "plain"


class AskFactory:
    """Builds the per-request answer pipeline; one LLM client and embedder per process."""

    def __init__(self) -> None:
        self._llm: Any = None
        self._emb: Any = None

    @property
    def llm(self) -> Any:
        if self._llm is None:
            from tieout.llm.anthropic_provider import AnthropicProvider

            self._llm = AnthropicProvider()
        return self._llm

    def guard_model(self) -> str:
        import yaml

        cfg = yaml.safe_load(Path(get_settings().ask_config).read_text())
        return str(cfg["generation"]["model"])

    def pipeline(self, scopes: tuple[str, ...], meter: BudgetMeter, mode: AskMode = "plain") -> Any:
        import yaml

        from tieout.index.embeddings import Embedder
        from tieout.index.versions import active_version
        from tieout.pipelines.chat import ChatPipeline
        from tieout.pipelines.verified import VerifiedPipeline
        from tieout.retrieval.cache import CachedPipeline

        st = get_settings()
        path = st.ask_agent_config if mode == "agent" else st.ask_config
        cfg = yaml.safe_load(Path(path).read_text())
        with session_factory()() as s:
            cfg["index_version"] = active_version(s)
        cfg["security"] = {**(cfg.get("security") or {}), "sanitize": True}
        if self._emb is None:
            self._emb = Embedder()
        cls = {"verified": VerifiedPipeline, "chat": ChatPipeline}[cfg["pipeline"]]
        pipe = cls(cfg, self.llm, self._emb, meter, acl_scopes=scopes)
        return CachedPipeline(pipe, session_factory()) if st.ask_cache else pipe


_FACTORY = AskFactory()
_LIMITER: TokenBucket | None = None


def ask_factory() -> AskFactory:
    return _FACTORY


def ask_limiter() -> TokenBucket:
    global _LIMITER
    if _LIMITER is None:
        st = get_settings()
        _LIMITER = TokenBucket(st.ask_rate_per_min / 60.0, st.ask_burst)
    return _LIMITER


@app.post("/ask", response_model=AskOut)
def ask(
    body: AskIn,
    request: Request,
    role: Role,
    sc: Scopes,
    factory: Annotated[AskFactory, Depends(ask_factory)],
    limiter: Annotated[TokenBucket, Depends(ask_limiter)],
) -> Any:
    """JSON by default; with `Accept: text/event-stream`, Server-Sent Events: progress
    events (stage names only), then the verified answer as one event (ADR 0052)."""
    t0 = time.perf_counter()
    q = _precheck(body, request, role, limiter)  # 422 / 413 / 429 before any stream
    if "text/event-stream" in request.headers.get("accept", ""):
        return StreamingResponse(
            _stream(q, body.mode, sc, factory, role, request, t0),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    try:
        out = _answer(q, body.mode, sc, factory)
    except Exception:
        _failed(t0)
        raise
    _finish(out, role, request, t0)
    return out


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _stream(
    q: str,
    mode: AskMode,
    sc: tuple[str, ...],
    factory: AskFactory,
    role: str,
    request: Request,
    t0: float,
) -> Iterator[str]:
    events: Queue[tuple[str, Any] | None] = Queue()

    def work() -> None:
        tok = progress.listen(lambda stage: events.put(("progress", {"stage": stage})))
        try:
            out = _answer(q, mode, sc, factory)
            _finish(out, role, request, t0)
            events.put(("answer", out.model_dump()))
        except Exception:  # noqa: BLE001 - reported as an event; details stay in the log
            _failed(t0)
            log.exception("ask stream failed")
            events.put(("error", {"detail": "internal error"}))
        finally:
            progress.reset(tok)
            events.put(None)

    threading.Thread(target=work, daemon=True).start()
    while (item := events.get()) is not None:
        yield _sse(*item)
    yield _sse("done", {})


def _failed(t0: float) -> None:
    METRICS.record_ask(
        outcome="error", cached=False, cost_usd=0.0, seconds=time.perf_counter() - t0
    )


def _finish(out: AskOut, role: str, request: Request, t0: float) -> None:
    outcome = (
        "budget"
        if out.guard == "budget"
        else "refused"
        if out.refused
        else "abstained"
        if out.abstained
        else "answered"
    )
    METRICS.record_ask(
        outcome=outcome, cached=out.cached, cost_usd=out.cost_usd, seconds=time.perf_counter() - t0
    )
    log.info(
        "ask",
        extra={
            "role": role,
            "outcome": outcome,
            "cached": out.cached,
            "cost_usd": out.cost_usd,
            "guard": out.guard,
            "mode": out.mode,
            "request_id": getattr(request.state, "request_id", None),
        },
    )


def _precheck(body: AskIn, request: Request, role: str, limiter: TokenBucket) -> str:
    st = get_settings()
    q = body.question.strip()
    if not q:
        raise HTTPException(422, "empty question")
    if len(q) > st.ask_max_chars:
        raise HTTPException(413, f"question longer than {st.ask_max_chars} characters")
    ok, wait = limiter.allow(f"{request.client.host if request.client else '-'}|{role}")
    if not ok:
        raise HTTPException(429, "too many questions; slow down", {"Retry-After": f"{wait:.0f}"})
    return q


def _with_pages(citations: list[dict[str, Any]], sc: tuple[str, ...]) -> list[dict[str, Any]]:
    """Add each cited chunk's page_id. Chunks outside the role's scopes, or deleted since
    the answer was cached, are dropped."""
    ids = [c["chunk_id"] for c in citations if c.get("chunk_id")]
    if not ids:
        return citations
    with session_factory()() as s:
        pages = {
            r[0]: r[1]
            for r in s.execute(
                select(ChunkRow.id, ChunkRow.page_id).where(
                    ChunkRow.id.in_(ids), ChunkRow.acl_scope.in_(sc)
                )
            )
        }
    return [
        c | {"page_id": pages[c["chunk_id"]]}
        for c in citations
        if c.get("chunk_id") and c["chunk_id"] in pages
    ]


def _answer(q: str, mode: AskMode, sc: tuple[str, ...], factory: AskFactory) -> AskOut:
    from tieout.guard.advice import check_input, check_output
    from tieout.pipelines.router import REFUSAL

    st = get_settings()
    meter = BudgetMeter(max_tokens=st.ask_max_tokens)
    try:
        if st.guard_advice:
            progress.emit("guard")
            g = check_input(q, factory.llm, factory.guard_model(), meter)
            if g.blocked:
                return AskOut(
                    answer=REFUSAL,
                    refused=True,
                    guard=f"input:{g.by}:{g.rule or 'model'}",
                    cost_usd=round(meter.total_usd(), 6),
                    mode=mode,
                )
        res = factory.pipeline(sc, meter, mode).run(q)
    except BudgetExceeded:
        return AskOut(
            answer=BUDGET_MESSAGE,
            abstained=True,
            guard="budget",
            cost_usd=round(meter.total_usd(), 6),
            mode=mode,
        )
    text, rule = check_output(res.answer)
    a: dict[str, Any] = res.info.get("answer") or {}
    return AskOut(
        answer=text,
        claims=[] if rule else a.get("claims", []),
        citations=[] if rule else _with_pages(a.get("citations", []), sc),
        facts=[] if rule else a.get("facts", []),
        calculations=[] if rule else a.get("calculations", []),
        abstained=bool(a.get("abstained", False)),
        refused=res.refused or bool(rule),
        cached=res.info.get("cache") == "hit",
        guard=f"output:{rule}" if rule else None,
        cost_usd=round(meter.total_usd(), 6),
        mode=mode,
    )


if get_settings().label_ui:  # local only: writes the eval sheets (api/labels.py)
    from tieout.api import labels

    @labels.router.get("/page/{title}/{pdf_page}")
    def label_page(title: str, pdf_page: int, s: DB) -> dict[str, Any]:
        return labels.page_lookup(s, title, pdf_page)

    app.include_router(labels.router)
