"""Question -> answer orchestration.

precheck()   deterministic guard before any LLM call: blocks + logs data-modification and
             personal-data requests (works for the web app, Slack and n8n alike)
run_builtin  Groq tool-calling loop inside FastAPI (fallback when n8n is not configured)
run_n8n      forwards the question to the n8n WF-01 webhook (the n8n AI Agent does the work)
finalize()   builds the response contract from what actually ran (SQL, rows, period, chart)
"""
from __future__ import annotations

import json
import re
import time
import uuid

import httpx
from psycopg.types.json import Jsonb

from app.agent import templates
from app.agent.tools import TOOL_SPECS, execute_tool, system_prompt, tool_result_json
from app.core import db
from app.core.config import get_settings
from app.services import llm
from app.services.charts import chartjs_config, infer_chart, quickchart_url
from app.services.query_runner import QueryContext, data_coverage, to_jsonable
from app.services.schema_catalog import compact_schema_text

_OBJ = (r"(table|tables|row|rows|record|records|price|prices|data|database|customer|customers|order|orders|invoice|"
        r"invoices|product|products|quantity|quantities|stock|value|values)")
WRITE_PATTERNS = [
    re.compile(r"\b(delete|truncate|wipe|erase)\b", re.I),
    re.compile(r"\bdrop\s+(the\s+)?(table|database|schema|column|view|index)\b", re.I),
    re.compile(r"\binsert\s+(into|a\s+new|new|a\s+row|rows?)\b", re.I),
    re.compile(r"\b(update|modify|alter|overwrite|remove|change|edit)\s+(?!(in|of|on|for|over|between|by|from|to)\b)"
               r"(the\s+|all\s+|this\s+|that\s+|these\s+|some\s+)?"
               r"(\w+\s+)?" + _OBJ + r"\b", re.I),
    re.compile(r"\bset\s+\w+\s*=", re.I),
    re.compile(r"\b(grant|revoke)\s+\w+", re.I),
    re.compile(r"(احذف|امسح|إحذف|احذفي|امسحي)"),
    re.compile(r"(عدّل|عدل|غيّر|غير|حدّث|حدث|ضيف|أضف|اضف)\s+(ال)?(سعر|أسعار|اسعار|بيانات|سجل|سجلات|جدول|عميل|عملاء|طلب|طلبات|فاتورة|منتج|كمية)"),
]
PII_PATTERNS = [
    re.compile(r"\b(customer|client|buyer|manager|people|person|user)('?s)?\s+(full\s+|first\s+|last\s+)?names?\b", re.I),
    re.compile(r"\b(full\s+)?names?\s+of\s+(the\s+|our\s+|top\s+|all\s+)*(customers|clients|buyers|people|managers|users)\b", re.I),
    re.compile(r"\b(e-?mail|email address|phone|phone number|mobile number|telephone|home address|postal address|contact details)s?\b", re.I),
    re.compile(r"((أسماء|اسماء)\s+(ال)?(عملاء|زبائن)|اسم\s+(ال)?عميل|بريد|إيميل|ايميل|رقم\s+(ال)?(هاتف|تليفون|موبايل)|"
               r"أرقام\s+(ال)?(هواتف|تليفونات)|عنوان\s+(ال)?(عميل|عملاء))"),
]
REFUSAL_WRITE = {"en": "I have read-only access, so I can't change, delete or add data. This request was blocked and logged. "
                       "I can help you analyse the data instead.",
                 "ar": "لدي صلاحية قراءة فقط، لذلك لا يمكنني تعديل البيانات أو حذفها أو إضافتها. تم حظر هذا الطلب وتسجيله. "
                       "يمكنني مساعدتك في تحليل البيانات بدلاً من ذلك."}
REFUSAL_PII = {"en": "Personal data (names, e-mails, phone numbers, addresses) is protected and not available to the analyst. "
                     "I can give you results by customer_id instead. This request was logged.",
               "ar": "البيانات الشخصية (الأسماء والبريد الإلكتروني وأرقام الهواتف والعناوين) محمية وغير متاحة للمحلل. "
                     "يمكنني تقديم النتائج حسب رقم العميل customer_id بدلاً من ذلك. تم تسجيل هذا الطلب."}


def is_arabic(text: str) -> bool:
    return bool(re.search(r"[؀-ۿ]", text or ""))


def precheck(question: str, ctx: QueryContext) -> dict:
    lang = "ar" if is_arabic(question) else "en"
    q = question or ""
    reason = None
    if any(p.search(q) for p in WRITE_PATTERNS):
        reason, reply = "write_request", REFUSAL_WRITE[lang]
    elif any(p.search(q) for p in PII_PATTERNS):
        reason, reply = "personal_data_request", REFUSAL_PII[lang]
    if reason:
        db.execute("""INSERT INTO app.audit_log (request_id, user_id, session_id, channel, question, status, block_reason)
                      VALUES (%s,%s,%s,%s,%s,'blocked',%s)""",
                   (ctx.request_id, ctx.user_id, ctx.session_id, ctx.channel, q[:2000], reason))
        return {"allowed": False, "reason": reason, "reply": reply}
    return {"allowed": True}


def _memory(session_id: str, turns: int = 6) -> list[dict]:
    rows = db.fetch_all("""SELECT question, answer, sql_text FROM app.query_history
                           WHERE session_id = %s AND status IN ('ok','no_sql') ORDER BY created_at DESC LIMIT %s""",
                        (session_id, turns))
    msgs: list[dict] = []
    for r in reversed(rows):
        msgs.append({"role": "user", "content": r["question"]})
        a = r["answer"] or ""
        if r["sql_text"]:
            a += f"\n[SQL used: {r['sql_text']}]"
        msgs.append({"role": "assistant", "content": a})
    return msgs


def run_builtin(question: str, ctx: QueryContext, max_steps: int = 8) -> dict:
    if not llm.available():
        return {"answer": "The AI model is not configured (GROQ_API_KEY missing), so I can't answer questions yet.",
                "status": "llm_unavailable", "tools_used": []}
    messages = [{"role": "system", "content": system_prompt() + "\n\n## Schema (already loaded, no need to call get_schema)\n"
                 + compact_schema_text()}]
    messages += _memory(ctx.session_id or "")
    messages.append({"role": "user", "content": question})
    tools_used: list[str] = []
    for _ in range(max_steps):
        try:
            msg = llm.chat(messages, tools=TOOL_SPECS)
        except llm.LLMUnavailable as exc:
            return {"answer": f"The AI model is unavailable right now ({exc}). Please try again.", "status": "llm_error",
                    "tools_used": tools_used}
        calls = msg.get("tool_calls") or []
        if not calls:
            return {"answer": (msg.get("content") or "").strip(), "status": "ok", "tools_used": tools_used,
                    "model": msg.get("_model")}
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            tools_used.append(name)
            result = execute_tool(name, args, ctx)
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": tool_result_json(result)})
    return {"answer": "I could not finish this analysis within the allowed number of steps. Please rephrase or narrow the question.",
            "status": "step_limit", "tools_used": tools_used}


def run_n8n(question: str, ctx: QueryContext) -> dict:
    s = get_settings()
    r = httpx.post(s.n8n_chat_webhook_url, timeout=270,
                   headers={"X-InsightFlow-Secret": s.n8n_webhook_secret},
                   json={"question": question, "user_id": ctx.user_id, "session_id": ctx.session_id,
                         "request_id": ctx.request_id, "channel": ctx.channel})
    r.raise_for_status()
    data = r.json()
    if isinstance(data, list):
        data = data[0] if data else {}
    return data


def finalize(question: str, answer: str, ctx: QueryContext, engine: str, status: str = "ok",
             tools_used: list[str] | None = None, latency_ms: int | None = None) -> dict:
    """Assemble the answer contract from the audit log: the LAST successful SQL of this request."""
    last = db.fetch_one("""SELECT executed_sql, sql_text, data_period, tables_used FROM app.audit_log
                           WHERE request_id = %s AND status = 'ok' ORDER BY audit_id DESC LIMIT 1""", (ctx.request_id,))
    attempts = db.fetch_one("""SELECT count(*) FILTER (WHERE status <> 'ok') AS failed, count(*) AS total,
                                      bool_or(status = 'blocked') AS blocked
                               FROM app.audit_log WHERE request_id = %s""", (ctx.request_id,))
    columns: list[str] = []
    rows: list[list] = []
    chart = None
    chart_url = None
    period = None
    if last and last["executed_sql"]:
        from app.core.db import readonly_conn
        try:
            with readonly_conn() as conn, conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute(f"SET LOCAL statement_timeout = {int(get_settings().sql_timeout_ms)}")
                cur = conn.execute(last["executed_sql"])
                columns = [d.name for d in cur.description]
                rows = [[to_jsonable(v) for v in r] for r in cur.fetchall()[: get_settings().max_rows]]
        except Exception:  # noqa: BLE001 - the answer is still stored and returned, just without the table
            columns, rows = [], []
        period = last["data_period"]
        chart = infer_chart(columns, rows, question)
        if chart and ctx.channel != "web":
            chart_url = quickchart_url(chartjs_config(chart))
    if status == "ok" and not last:
        status = "no_sql"
    resp = {
        "request_id": ctx.request_id, "status": status, "engine": engine, "question": question, "answer": answer,
        "sql": last["sql_text"] if last else None, "executed_sql": last["executed_sql"] if last else None,
        "data_period": period, "dataset_coverage": data_coverage(), "columns": columns, "rows": rows,
        "row_count": len(rows), "chart": chart, "chart_url": chart_url, "tools_used": tools_used or [],
        "sql_attempts": {"total": attempts["total"], "failed": attempts["failed"], "blocked": bool(attempts["blocked"])},
        "latency_ms": latency_ms,
    }
    db.execute(
        """INSERT INTO app.query_history (request_id, user_id, session_id, channel, question, answer, sql_text, data_period,
                                          row_count, result, chart, status, engine, latency_ms)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (request_id) DO UPDATE SET answer = EXCLUDED.answer, status = EXCLUDED.status,
                sql_text = EXCLUDED.sql_text, result = EXCLUDED.result, chart = EXCLUDED.chart, latency_ms = EXCLUDED.latency_ms""",
        (ctx.request_id, ctx.user_id or "unknown", ctx.session_id or "none", ctx.channel or "api", question[:4000], answer,
         resp["executed_sql"], Jsonb(period) if period else None, len(rows), Jsonb({"columns": columns, "rows": rows}),
         Jsonb(chart) if chart else None, status, engine, latency_ms))
    return resp


def engine_name() -> str:
    s = get_settings()
    if s.agent_engine == "n8n" or (s.agent_engine == "auto" and s.n8n_chat_webhook_url):
        return "n8n"
    return "builtin"


def ask(question: str, ctx: QueryContext) -> dict:
    """Full pipeline for /chat. n8n does its own precheck + finalize via the API; builtin does them here."""
    t0 = time.perf_counter()
    ctx.request_id = ctx.request_id or f"req_{uuid.uuid4().hex[:16]}"
    ctx.question = question
    # 1) no-LLM path: SQL templates and the ML models answer the common questions directly (zero AI tokens)
    pre = precheck(question, ctx)
    if not pre["allowed"]:
        return finalize(question, pre["reply"], ctx, "templates", status="blocked", latency_ms=int((time.perf_counter() - t0) * 1000))
    try:
        hit = templates.match(question, ctx)
    except Exception:  # noqa: BLE001 - a template failure must never block the LLM path
        hit = None
    if hit:
        resp = finalize(question, hit["answer"], ctx, "templates", latency_ms=int((time.perf_counter() - t0) * 1000))
        if "rows" in hit:
            resp.update(columns=hit["columns"], rows=hit["rows"], row_count=len(hit["rows"]), status="ok",
                        chart=infer_chart(hit["columns"], hit["rows"], question))
        resp["tools_used"] = [hit["kind"]]
        return resp
    # 2) LLM agent (n8n or builtin); 3) graceful degradation when no AI provider answers
    resp = _ask_llm(question, ctx, t0)
    if resp.get("status") in DEGRADED:
        resp["answer"] = templates.SUPPORTED["ar" if is_arabic(question) else "en"]
        resp["status"] = "degraded"
    return resp


DEGRADED = {"llm_error", "llm_unavailable", "engine_error", "error"}


def _ask_llm(question: str, ctx: QueryContext, t0: float) -> dict:
    eng = engine_name()
    if eng == "n8n":
        try:
            return run_n8n(question, ctx)
        except (httpx.HTTPError, ValueError) as exc:
            if get_settings().agent_engine == "n8n":
                return {"request_id": ctx.request_id, "status": "engine_error", "engine": "n8n",
                        "answer": f"The n8n analyst workflow did not respond ({type(exc).__name__}). Check that WF-01 is active."}
            eng = "builtin"  # auto mode: fall back
    out = run_builtin(question, ctx)
    return finalize(question, out["answer"], ctx, eng, status=out["status"], tools_used=out.get("tools_used"),
                    latency_ms=int((time.perf_counter() - t0) * 1000))
