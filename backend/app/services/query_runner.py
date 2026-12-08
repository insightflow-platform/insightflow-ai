"""Run agent SQL through the guard, on the read-only role, and audit every attempt."""
from __future__ import annotations

import datetime as dt
import decimal
import json
import time
from dataclasses import dataclass
from typing import Any

from psycopg import errors as pg_errors

from app.core import db
from app.core.config import get_settings
from app.services.sql_guard import GuardError, validate_sql

_coverage: dict | None = None


@dataclass
class QueryContext:
    request_id: str | None = None
    user_id: str | None = None
    session_id: str | None = None
    channel: str | None = None
    question: str | None = None


def to_jsonable(v: Any) -> Any:
    if isinstance(v, decimal.Decimal):
        return int(v) if v == v.to_integral_value() and v.as_tuple().exponent >= 0 else round(float(v), 4)
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return v.days if v.seconds == 0 else round(v.total_seconds() / 86400, 3)
    return v


def data_coverage() -> dict:
    """Full date range of the dataset (used when a query has no explicit date filter)."""
    global _coverage
    if _coverage is None:
        row = db.fetch_one("SELECT min(kpi_date) AS start, max(kpi_date) AS end FROM analytics.daily_kpis")
        _coverage = {"start": row["start"].isoformat(), "end": row["end"].isoformat()} if row and row["start"] else {}
    return _coverage


def _audit(ctx: QueryContext, sql_text: str, executed: str | None, status: str, *, reason: str | None = None,
           error: str | None = None, rows: int | None = None, ms: int | None = None, tables: list[str] | None = None,
           period: dict | None = None) -> None:
    db.execute(
        """INSERT INTO app.audit_log (request_id, user_id, session_id, channel, question, sql_text, executed_sql, status,
                                      block_reason, error_message, row_count, duration_ms, tables_used, data_period)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (ctx.request_id, ctx.user_id, ctx.session_id, ctx.channel, ctx.question, sql_text, executed, status, reason,
         (error or "")[:2000] or None, rows, ms, tables, json.dumps(period) if period else None),
    )


MAX_CELL_CHARS = 1000


def _cap(v: Any) -> Any:
    """Bound the payload: long text cells are cut (analytics answers never need more)."""
    return v[:MAX_CELL_CHARS] + "…" if isinstance(v, str) and len(v) > MAX_CELL_CHARS else v


def failed_attempts(request_id: str | None) -> int:
    if not request_id:
        return 0
    row = db.fetch_one("SELECT count(*) AS n FROM app.audit_log WHERE request_id = %s AND status <> 'ok'", (request_id,))
    return int(row["n"]) if row else 0


def run_query(sql_text: str, ctx: QueryContext, timeout_ms: int | None = None) -> dict:
    """timeout_ms: only for fixed server-side templates; agent SQL always uses SQL_TIMEOUT_MS."""
    s = get_settings()
    if failed_attempts(ctx.request_id) >= s.max_sql_attempts:
        _audit(ctx, sql_text, None, "retry_limit", reason="retry_limit", error="maximum attempts reached")
        return {"ok": False, "error_type": "retry_limit", "attempts_left": 0,
                "message": f"Stop: {s.max_sql_attempts} failed attempts for this question. Tell the user the question "
                           "could not be answered reliably and ask them to rephrase it."}
    try:
        guarded = validate_sql(sql_text, max_rows=s.max_rows, max_length=s.max_sql_length)
    except GuardError as ge:
        _audit(ctx, sql_text, None, "blocked", reason=ge.reason, error=ge.message)
        left = max(s.max_sql_attempts - failed_attempts(ctx.request_id), 0)
        return {"ok": False, "error_type": "blocked", "reason": ge.reason, "message": ge.message, "attempts_left": left,
                "hint": "Write one read-only SELECT over the allowed analytics views. Never request personal data."}

    t0 = time.perf_counter()
    try:
        with db.readonly_conn() as conn:
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute(f"SET LOCAL statement_timeout = {int(timeout_ms or s.sql_timeout_ms)}")
                cur = conn.execute(guarded.sql)
                columns = [d.name for d in cur.description] if cur.description else []
                raw = cur.fetchall()
    except pg_errors.QueryCanceled as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        _audit(ctx, sql_text, guarded.sql, "timeout", error=str(exc), ms=ms, tables=guarded.tables)
        return {"ok": False, "error_type": "timeout", "attempts_left": max(s.max_sql_attempts - failed_attempts(ctx.request_id), 0),
                "message": f"Query exceeded the {s.sql_timeout_ms // 1000}s limit. Aggregate more (GROUP BY) or use "
                           "analytics.daily_kpis for daily totals."}
    except Exception as exc:  # noqa: BLE001 - every DB error goes back to the agent for a retry
        ms = int((time.perf_counter() - t0) * 1000)
        msg = str(exc).splitlines()[0][:500]
        _audit(ctx, sql_text, guarded.sql, "error", error=msg, ms=ms, tables=guarded.tables)
        return {"ok": False, "error_type": "sql_error", "message": msg,
                "attempts_left": max(s.max_sql_attempts - failed_attempts(ctx.request_id), 0),
                "hint": "Fix the SQL using the schema from get_schema and try again."}

    ms = int((time.perf_counter() - t0) * 1000)
    truncated = len(raw) > s.max_rows
    rows = [[_cap(to_jsonable(v)) for v in r] for r in raw[: s.max_rows]]
    period = guarded.data_period or {**data_coverage(), "source": "full_dataset"}
    _audit(ctx, sql_text, guarded.sql, "ok", rows=len(rows), ms=ms, tables=guarded.tables, period=period)
    return {"ok": True, "columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated,
            "executed_sql": guarded.sql, "tables": guarded.tables, "data_period": period, "duration_ms": ms}
