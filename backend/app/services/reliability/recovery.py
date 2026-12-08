"""Guarded business actions and model guards.

run_action   one execution per idempotency key. Persists `started` before running, so a crash mid-execution leaves a
             visible marker; on restart the action is NOT re-run (state unknown -> dead-letter, escalate, human decides).
             Failures are retried per policy; exhausted work goes to the DLQ and is escalated.
guard_model  records inference / training failures in model_failures with the classified error event.
"""
from __future__ import annotations

import contextlib
import json
from typing import Any, Callable

from psycopg.types.json import Jsonb

from app.core import db
from app.services.reliability import dlq, store
from app.services.reliability.circuit import get_breaker
from app.services.reliability.classifier import classify
from app.services.reliability.clock import Clock
from app.services.reliability.errors import UnknownState
from app.services.reliability.redact import redact_obj
from app.services.reliability.retry import RetryPolicy, execute


def _jsonable(v: Any) -> Any:
    try:
        return json.loads(json.dumps(v, default=str))
    except (TypeError, ValueError):
        return str(v)


def _latest(name: str, key: str) -> dict | None:
    return db.fetch_one("""SELECT action_id, status, details FROM app.recovery_actions
                           WHERE action = %s AND details->>'idempotency_key' = %s ORDER BY action_id DESC LIMIT 1""",
                        ("exec:" + name, key))


def _log(cid: str, name: str, key: str, status: str, details: dict, injected: bool, error_id: str | None = None) -> None:
    db.execute("""INSERT INTO app.recovery_actions (correlation_id, error_id, action, status, actor, details, injected)
                  VALUES (%s,%s,%s,%s,'system',%s,%s)""",
               (cid, error_id, "exec:" + name, status, Jsonb({"idempotency_key": key, **redact_obj(details)}), store.inj(injected)))


def run_action(*, name: str, idempotency_key: str, fn: Callable[[], Any], payload: dict | None = None,
               service: str = "workflow", policy: RetryPolicy | None = None, clock: Clock | None = None,
               correlation_id: str | None = None, injected: bool = False,
               dlq_handler: Callable[[dict], Any] | None = None) -> dict:
    cid = correlation_id or store.new_correlation_id()
    prev = _latest(name, idempotency_key)
    if prev:
        st = prev["details"].get("state")
        if prev["status"] == "succeeded":
            return {"status": "duplicate", "executed": False, "attempts": 0, "result": prev["details"].get("result"),
                    "correlation_id": cid}
        if prev["status"] == "started" or (prev["status"] == "failed" and st == "unknown"):
            entry = dlq.enqueue(service=service, operation=name, payload={**(payload or {}), "state": "unknown"},
                                error_code="workflow", correlation_id=cid, attempts=0, idempotency_key=f"unknown:{name}:{idempotency_key}",
                                retry_eligible=False, injected=injected)
            if entry["created"]:
                store.record_escalation(cid, f"action '{name}' has an unknown state (interrupted or timed out after send)", 2,
                                        injected=injected)
            _log(cid, name, idempotency_key, "skipped", {"state": "unknown", "reason": "not re-executed: previous run did not complete"},
                 injected)
            return {"status": "unknown_state", "executed": False, "attempts": 0, "dlq_id": entry["dlq_id"], "correlation_id": cid}
    if dlq_handler:
        dlq.register_handler(name, dlq_handler)

    _log(cid, name, idempotency_key, "started", {"state": "running"}, injected)
    res = execute(fn, service=service, operation=name, correlation_id=cid, policy=policy, clock=clock, injected=injected,
                  breaker=get_breaker(service) if service in _BREAKER_SERVICES else None,
                  context={"idempotency_key": idempotency_key})
    if res.ok:
        _log(cid, name, idempotency_key, "succeeded", {"state": "done", "result": _jsonable(res.value), "attempts": res.attempts},
             injected, res.error_id)
        return {"status": "succeeded", "executed": True, "attempts": res.attempts, "result": res.value, "waits": res.waits,
                "correlation_id": cid}
    cl = res.classification
    unknown = isinstance(res.error, UnknownState) or bool(cl and cl.unknown_state)
    _log(cid, name, idempotency_key, "failed", {"state": "unknown" if unknown else "failed", "error_code": cl.code if cl else None,
                                                "attempts": res.attempts}, injected, res.error_id)
    entry = dlq.enqueue(service=service, operation=name, payload={**(payload or {}), **({"state": "unknown"} if unknown else {})},
                        error_code=cl.code, correlation_id=cid, attempts=res.attempts, error_id=res.error_id,
                        idempotency_key=f"fail:{name}:{idempotency_key}", retry_eligible=False if unknown else None, injected=injected)
    store.record_escalation(cid, f"action '{name}' failed after {res.attempts} attempt(s): {cl.code}",
                            2 if cl.severity in ("high", "critical") or unknown else 1, res.error_id, injected=injected)
    return {"status": "unknown_state" if unknown else "failed", "executed": True, "attempts": res.attempts,
            "error_code": cl.code, "error_id": res.error_id, "dlq_id": entry["dlq_id"], "retry_eligible": entry["retry_eligible"],
            "waits": res.waits, "reason": res.reason, "correlation_id": cid}


_BREAKER_SERVICES = {"groq", "gemini", "postgres", "slack", "gmail", "quickchart", "ml_api", "n8n"}


@contextlib.contextmanager
def guard_model(model_name: str, kind: str, version: str | None = None, *, correlation_id: str | None = None,
                injected: bool = False):
    """Record a model failure (kind: inference | training | missing_artifact | invalid_input | rollback), then re-raise."""
    try:
        yield
    except Exception as exc:  # noqa: BLE001
        category = {"training": "ml_training", "inference": "ml_inference", "missing_artifact": "missing_data",
                    "invalid_input": "schema_change"}.get(kind)
        rec = store.record_error(exc, service="ml_api", operation=f"{model_name}.{kind}", correlation_id=correlation_id,
                                 category=category, injected=injected, context={"model": model_name, "version": version})
        store.record_model_failure(model_name, kind, str(exc), version=version, correlation_id=rec.correlation_id,
                                   error_id=rec.error_id, injected=injected)
        raise


def classify_for_response(exc: BaseException):
    return classify(exc)
