"""Persistence helpers. Recording failures must never break the caller, so every writer is best-effort:
if the database itself is the thing that failed, the event is logged (with its id) and the caller carries on."""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from psycopg.types.json import Jsonb

from app.core import db
from app.services.reliability import config as rcfg
from app.services.reliability.classifier import Classification, classify
from app.services.reliability.redact import redact_obj, redact_text

log = logging.getLogger("insightflow.reliability")

FORCE_INJECTED = False      # fault-injection test runs set this so every row they cause is flagged injected = true


def inj(flag: bool) -> bool:
    return bool(flag or FORCE_INJECTED)


def new_error_id() -> str:
    return "err_" + uuid.uuid4().hex[:12]


def new_correlation_id() -> str:
    return "cor_" + uuid.uuid4().hex[:16]


def best_effort(fn: Callable) -> Callable:
    @functools.wraps(fn)
    def wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as exc:  # noqa: BLE001 - reliability bookkeeping must not raise
            log.warning("reliability store %s failed: %s", fn.__name__, redact_text(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, 200))
            return None
    return wrap


@dataclass
class ErrorRecord:
    error_id: str
    correlation_id: str
    classification: Classification
    persisted: bool
    occurrences: int = 1
    message: str = ""


def fingerprint(code: str, exc_type: str, service: str, operation: str | None, message: str, injected: bool) -> str:
    norm = re.sub(r"\b[0-9a-f]{8,}\b|\d+", "N", redact_text(message, 300).lower())
    return hashlib.sha1(f"{code}|{exc_type}|{service}|{operation}|{norm}|{injected}".encode()).hexdigest()


def record_error(exc: BaseException | None = None, *, message: str | None = None, service: str = "api",
                 operation: str | None = None, correlation_id: str | None = None, context: dict | None = None,
                 source: str = "backend", status: int | None = None, category: str | None = None,
                 injected: bool = False, event_status: str = "open", occurred_at: str | None = None,
                 persist: bool = True) -> ErrorRecord:
    """Classify, redact, dedup-insert. Always returns an ErrorRecord (persisted=False if the DB write failed)."""
    injected = inj(injected)
    cl = classify(exc, status=status, message=message, service=service)
    if category:
        from app.services.reliability.classifier import _mk
        cl = _mk(category)
    cid = correlation_id or new_correlation_id()
    raw_msg = message if message is not None else (str(exc) if exc is not None else "")
    msg = redact_text(raw_msg, 1000) or (type(exc).__name__ if exc else "")
    etype = type(exc).__name__ if exc is not None else None
    fp = fingerprint(cl.code, etype or "", service, operation, raw_msg, injected)
    eid = new_error_id()
    persisted, occ = False, 1
    try:
        if not persist:
            raise RuntimeError("not persisted by request (database unreachable)")
        row = db.fetch_one(
            """INSERT INTO app.error_events (error_id, correlation_id, source, service, operation, category, severity,
                   retryable, exception_type, message, http_status, context, fingerprint, window_start, occurred_at,
                   injected, status)
               VALUES (%(eid)s, %(cid)s, %(src)s, %(svc)s, %(op)s, %(cat)s, %(sev)s, %(ret)s, %(et)s, %(msg)s, %(st)s,
                       %(ctx)s, %(fp)s, to_timestamp(floor(extract(epoch FROM now()) / %(w)s) * %(w)s),
                       COALESCE(%(occ)s::timestamptz, now()), %(inj)s, %(es)s)
               ON CONFLICT (fingerprint, window_start)
               DO UPDATE SET occurrences = app.error_events.occurrences + 1, last_seen_at = now()
               RETURNING error_id, occurrences, correlation_id""",
            {"eid": eid, "cid": cid, "src": source, "svc": service, "op": operation, "cat": cl.code, "sev": cl.severity,
             "ret": cl.retryable, "et": etype, "msg": msg, "st": status or cl.http_status,
             "ctx": Jsonb(redact_obj(context or {})), "fp": fp, "w": rcfg.error_dedup_window_s(), "occ": occurred_at,
             "inj": injected, "es": event_status})
        if row:
            eid, occ, persisted = row["error_id"], row["occurrences"], True
    except Exception as dbexc:  # noqa: BLE001
        log.error("error event %s (%s/%s) could not be stored: %s", eid, cl.code, service, redact_text(str(dbexc).splitlines()[0], 200))
    log.error("error_id=%s correlation_id=%s category=%s service=%s operation=%s msg=%s", eid, cid, cl.code, service, operation, msg[:300])
    return ErrorRecord(eid, cid, cl, persisted, occ, msg)


@best_effort
def mark_error(error_id: str, status: str) -> None:
    ts = {"recovered": "recovered_at", "resolved": "resolved_at"}.get(status)
    db.execute(f"UPDATE app.error_events SET status = %s{', ' + ts + ' = now()' if ts else ''} WHERE error_id = %s", (status, error_id))


@best_effort
def record_retry(correlation_id: str, service: str, operation: str | None, attempt_no: int, delay_s: float,
                 retry_after_s: float | None, outcome: str, error_code: str | None, error_id: str | None = None,
                 injected: bool = False) -> None:
    injected = inj(injected)
    db.execute("""INSERT INTO app.retry_attempts (correlation_id, error_id, service, operation, attempt_no, delay_s,
                                                  retry_after_s, outcome, error_code, injected)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
               (correlation_id, error_id, service, operation, attempt_no, round(delay_s, 3), retry_after_s, outcome,
                error_code, injected))


@best_effort
def record_recovery(correlation_id: str, action: str, status: str, details: dict | None = None, error_id: str | None = None,
                    actor: str = "system", injected: bool = False) -> None:
    injected = inj(injected)
    db.execute("""INSERT INTO app.recovery_actions (correlation_id, error_id, action, status, actor, details, injected)
                  VALUES (%s,%s,%s,%s,%s,%s,%s)""",
               (correlation_id, error_id, action, status, actor, Jsonb(redact_obj(details or {})), injected))


def audit(actor: str, action: str, target_type: str, target_id: str | None, *, outcome: str = "ok",
          role: str | None = None, correlation_id: str | None = None, details: dict | None = None) -> None:
    """Recovery audit trail. Raises on failure: an admin action that cannot be audited should not silently proceed."""
    db.execute("""INSERT INTO app.recovery_audit_logs (correlation_id, actor, actor_role, action, target_type, target_id, outcome, details)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
               (correlation_id, actor, role, action, target_type, target_id, outcome, Jsonb(redact_obj(details or {}))))


@best_effort
def record_escalation(correlation_id: str, reason: str, level: int = 1, error_id: str | None = None,
                      escalated_to: str | None = None, injected: bool = False) -> None:
    injected = inj(injected)
    db.execute("""INSERT INTO app.incident_escalations (correlation_id, error_id, level, reason, escalated_to, injected)
                  VALUES (%s,%s,%s,%s,%s,%s)""", (correlation_id, error_id, level, redact_text(reason, 500), escalated_to, injected))


@best_effort
def record_model_failure(model_name: str, kind: str, message: str, *, version: str | None = None,
                         correlation_id: str | None = None, error_id: str | None = None, injected: bool = False) -> None:
    injected = inj(injected)
    db.execute("""INSERT INTO app.model_failures (correlation_id, error_id, model_name, model_version, kind, message, injected)
                  VALUES (%s,%s,%s,%s,%s,%s,%s)""", (correlation_id, error_id, model_name, version, kind, redact_text(message, 500), injected))


@best_effort
def record_notification_failure(channel: str, target: str | None, payload: Any, attempts: int, status: str,
                                correlation_id: str | None = None, error_id: str | None = None, injected: bool = False) -> None:
    injected = inj(injected)
    db.execute("""INSERT INTO app.notification_failures (correlation_id, error_id, channel, target, attempts, status, payload, injected)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
               (correlation_id, error_id, channel, redact_text(target or "", 200), attempts, status,
                Jsonb(redact_obj(payload if isinstance(payload, dict) else {"payload": payload})), injected))


@best_effort
def save_health(service: str, status: str, latency_ms: int | None, detail: str | None) -> None:
    db.execute("INSERT INTO app.service_health (service, status, latency_ms, detail) VALUES (%s,%s,%s,%s)",
               (service, status, latency_ms, redact_text(detail or "", 300)))


def json_default(o: Any) -> Any:
    return str(o)


def to_json(rows: list[dict] | dict | None) -> Any:
    return json.loads(json.dumps(rows, default=json_default))
