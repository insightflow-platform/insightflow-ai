"""Agent endpoints: chat, the n8n agent's tools (schema, SQL, docs), precheck, finalize, history, audit."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from app.agent import engine
from app.core import db
from app.core.security import Principal, chat_limiter, get_principal, require_admin, require_service
from app.models import AgentContextIn, ChatIn, DocSearchIn, FinalizeIn, QueryIn
from app.services import rag, schema_catalog
from app.services.query_runner import QueryContext, run_query, to_jsonable

router = APIRouter(tags=["agent"])


def session_key(p: Principal, session_id: str | None) -> str:
    """Sessions are namespaced by user so one user can never load another user's memory."""
    sid = session_id or "default"
    if p.kind == "user":
        return f"web:{p.user_id}:{sid}"
    return p.session_id or sid


@router.post("/chat")
async def chat(body: ChatIn, request: Request, p: Principal = Depends(get_principal)):
    chat_limiter.check(p.user_id)
    ctx = QueryContext(request_id=(p.request_id if p.kind == "service" else None) or f"req_{uuid.uuid4().hex[:16]}",
                       user_id=p.user_id, session_id=session_key(p, body.session_id), channel=p.channel)
    return await run_in_threadpool(engine.ask, body.question.strip(), ctx)


# --------------------------------------------------------------- tools used by the n8n AI Agent
@router.get("/agent/schema")
def get_schema(_: Principal = Depends(get_principal)):
    # compact text only: the JSON copy doubled the tokens the n8n agent re-sends on every step
    return {"schema_text": schema_catalog.compact_schema_text()}


@router.post("/query")
def query(body: QueryIn, p: Principal = Depends(get_principal)):
    """Guarded read-only SQL. Errors are returned (HTTP 200, ok=false) so the agent can retry.

    Only the service (n8n agent) may group attempts under its own request id; a web user always gets a fresh id,
    so nobody can reset their own retry counter or burn another request's attempts."""
    if p.kind == "service":
        rid = body.request_id or p.request_id or f"adhoc_{uuid.uuid4().hex[:12]}"
    else:
        chat_limiter.check(p.user_id)
        rid = f"web_{uuid.uuid4().hex[:16]}"
    ctx = QueryContext(request_id=rid, user_id=p.user_id, session_id=p.session_id, channel=p.channel, question=body.question)
    return run_query(body.sql, ctx)


@router.post("/agent/docs/search")
def docs_search(body: DocSearchIn, _: Principal = Depends(get_principal)):
    return rag.search(body.query, body.k)


@router.post("/agent/precheck")
def agent_precheck(body: AgentContextIn, p: Principal = Depends(require_service)):
    """n8n only: identity fields in the body are trusted because only the service key can call this."""
    ctx = QueryContext(body.request_id, body.user_id or p.user_id, body.session_id, body.channel, body.question)
    return engine.precheck(body.question, ctx)


@router.post("/agent/finalize")
def agent_finalize(body: FinalizeIn, p: Principal = Depends(require_service)):
    """n8n only (see agent_precheck)."""
    ctx = QueryContext(body.request_id, body.user_id or p.user_id, body.session_id, body.channel, body.question)
    return engine.finalize(body.question, body.answer, ctx, body.engine, body.status, body.tools_used, body.latency_ms)


# --------------------------------------------------------------- history and audit
@router.get("/history")
def history(limit: int = Query(30, ge=1, le=200), session_id: str | None = None, all_users: bool = False,
            p: Principal = Depends(get_principal)):
    """A user sees only their own questions; admins may pass all_users=true."""
    where, params = [], []
    if not (all_users and p.is_admin):
        where.append("user_id = %s"); params.append(p.user_id)
    if session_id:
        where.append("session_id = %s"); params.append(session_key(p, session_id) if p.kind == "user" else session_id)
    sql = ("SELECT history_id, created_at, request_id, user_id, session_id, channel, question, answer, sql_text, data_period, "
           "row_count, result, chart, status, engine, latency_ms FROM app.query_history "
           + (f"WHERE {' AND '.join(where)} " if where else "") + "ORDER BY created_at DESC LIMIT %s")
    rows = db.fetch_all(sql, (*params, limit))
    return {"items": [{k: to_jsonable(v) for k, v in r.items()} for r in rows]}


@router.get("/audit")
def audit(limit: int = Query(100, ge=1, le=500), status: str | None = None, _: Principal = Depends(require_admin)):
    rows = db.fetch_all(
        """SELECT audit_id, created_at, request_id, user_id, channel, question, sql_text, status, block_reason,
                  error_message, row_count, duration_ms FROM app.audit_log
           WHERE (%s::text IS NULL OR status = %s::text) ORDER BY audit_id DESC LIMIT %s""", (status, status, limit))
    stats = db.fetch_all("SELECT status, count(*) AS n FROM app.audit_log GROUP BY 1")
    return {"items": [{k: to_jsonable(v) for k, v in r.items()} for r in rows], "stats": {r["status"]: r["n"] for r in stats}}


@router.get("/history/{request_id}")
def history_item(request_id: str, p: Principal = Depends(get_principal)):
    r = db.fetch_one("SELECT * FROM app.query_history WHERE request_id = %s", (request_id,))
    if not r or (r["user_id"] != p.user_id and not p.is_admin):
        raise HTTPException(404, "Not found")
    return {k: to_jsonable(v) for k, v in r.items()}
