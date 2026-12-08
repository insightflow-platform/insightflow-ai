"""Reliability endpoints (v2 section B): error intake, error log, metrics, service health, circuit breakers, DLQ,
fault injection."""
from __future__ import annotations

import datetime as dt
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from app.core import db
from app.core.security import Principal, ROLE_RANK, RateLimiter, get_principal, require_role, require_service
from app.services.reliability import config as rcfg
from app.services.reliability import dlq, faultinject, health, metrics, store
from app.services.reliability.circuit import all_breakers, get_breaker
from app.services.reliability.redact import redact_obj

router = APIRouter()

MAX_CONTEXT_BYTES = 20_000
report_limiter = RateLimiter(60, 60)          # per caller: error intake must not be a flooding vector


class ErrorReportIn(BaseModel):
    source: Literal["n8n", "frontend", "backend", "api"] = "n8n"
    service: str = Field("n8n", max_length=40)
    workflow: str | None = Field(None, max_length=120)
    operation: str | None = Field(None, max_length=120)
    message: str = Field(..., min_length=1, max_length=4000)
    error_type: str | None = Field(None, max_length=120)
    status_code: int | None = Field(None, ge=100, le=599)
    category: str | None = Field(None, max_length=40)
    correlation_id: str | None = Field(None, max_length=80)
    occurred_at: dt.datetime | None = None
    context: dict = Field(default_factory=dict)

    @field_validator("context")
    @classmethod
    def _context_size(cls, v: dict) -> dict:
        try:
            size = len(json.dumps(v, default=str))
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("context must be JSON-serialisable") from exc
        if size > MAX_CONTEXT_BYTES:
            raise ValueError(f"context is {size:,} bytes serialized; the limit is {MAX_CONTEXT_BYTES:,}")
        return v


class CircuitIn(BaseModel):
    service: str
    action: Literal["reset", "open", "half_open"] = "reset"


class DlqIn(BaseModel):
    workflow: str = Field(..., min_length=1, max_length=120)
    execution_id: str = Field(..., min_length=1, max_length=80)
    reason: str = Field(..., min_length=1, max_length=1000)
    workflow_id: str | None = Field(None, max_length=80)
    node: str | None = Field(None, max_length=120)
    category: str | None = Field(None, max_length=40)
    error_id: str | None = Field(None, max_length=40)
    correlation_id: str | None = Field(None, max_length=80)
    retry_history: list[dict] = Field(default_factory=list, max_length=50)
    required_action: str | None = Field(None, max_length=500)
    payload: dict = Field(default_factory=dict)


class RecoveryActionIn(BaseModel):
    error_id: str | None = Field(None, max_length=40)
    correlation_id: str | None = Field(None, max_length=80)
    strategy: str = Field(..., min_length=1, max_length=60)
    status: Literal["succeeded", "failed", "skipped"]
    attempts: int = Field(1, ge=0, le=100)
    details: dict = Field(default_factory=dict)


def admin_audited(action: str):
    """Admin (or service key) only; a denied attempt is written to the recovery audit trail."""
    def dep(request: Request, p: Principal = Depends(get_principal)) -> Principal:
        if not p.is_admin:
            try:
                store.audit(p.user_id, action, "endpoint", request.url.path, outcome="denied", role=p.role)
            except Exception:  # noqa: BLE001 - the 403 must be returned even if the audit write fails
                pass
            raise HTTPException(403, "Admin role required")
        return p
    return dep


# ------------------------------------------------------------------ errors
@router.post("/errors/report", tags=["reliability"])
def report_error(body: ErrorReportIn, request: Request, p: Principal = Depends(get_principal)):
    """n8n error workflow (service key) and the frontend error boundary (user token). Secrets/PII are redacted before storage."""
    report_limiter.check(f"{p.kind}:{p.user_id}")
    is_user = p.kind == "user"
    ctx = {**body.context, "reporter": p.user_id, "reporter_kind": p.kind, "workflow": body.workflow,
           "error_type": body.error_type}
    rec = store.record_error(message=body.message, service="frontend" if is_user else body.service,
                             operation=body.operation or body.workflow, correlation_id=body.correlation_id
                             or request.headers.get("x-correlation-id"), context=ctx,
                             source="frontend" if is_user else body.source, status=body.status_code,
                             category="frontend" if is_user else (body.category if body.category in _codes() else None),
                             occurred_at=body.occurred_at.isoformat() if body.occurred_at else None)
    if not rec.persisted:
        raise HTTPException(503, "Error store unavailable, please resend")
    return {"error_id": rec.error_id, "correlation_id": rec.correlation_id, "category": rec.classification.code,
            "severity": rec.classification.severity, "retryable": rec.classification.retryable, "occurrences": rec.occurrences}


def _codes() -> set[str]:
    from app.services.reliability.classifier import CATEGORIES
    return set(CATEGORIES)


@router.get("/errors", tags=["reliability"])
def list_errors(category: str | None = None, status: str | None = None, service: str | None = None,
                include_injected: bool = True, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                _: Principal = Depends(require_role("manager"))):
    rows = db.fetch_all(
        """SELECT error_id, correlation_id, created_at, last_seen_at, source, service, operation, category, severity, retryable,
                  exception_type, message, http_status, occurrences, status, injected, detected_at, recovered_at
           FROM app.error_events
           WHERE (%s::text IS NULL OR category = %s::text) AND (%s::text IS NULL OR status = %s::text)
             AND (%s::text IS NULL OR service = %s::text) AND (%s OR NOT injected)
           ORDER BY event_id DESC LIMIT %s OFFSET %s""",
        (category, category, status, status, service, service, include_injected, limit, offset))
    return {"items": store.to_json(rows), "limit": limit, "offset": offset}


@router.get("/errors/{error_id}", tags=["reliability"])
def get_error(error_id: str, _: Principal = Depends(require_role("manager"))):
    ev = db.fetch_one("SELECT * FROM app.error_events WHERE error_id = %s", (error_id,))
    if not ev:
        raise HTTPException(404, "Error event not found")
    cid = ev["correlation_id"]
    return {"error": store.to_json(ev),
            "retries": store.to_json(db.fetch_all("SELECT * FROM app.retry_attempts WHERE correlation_id = %s ORDER BY attempt_id", (cid,))),
            "recovery_actions": store.to_json(db.fetch_all("SELECT * FROM app.recovery_actions WHERE correlation_id = %s ORDER BY action_id", (cid,))),
            "dlq": store.to_json(db.fetch_all("SELECT * FROM app.dead_letter_queue WHERE correlation_id = %s ORDER BY dlq_id", (cid,))),
            "escalations": store.to_json(db.fetch_all("SELECT * FROM app.incident_escalations WHERE correlation_id = %s", (cid,)))}


@router.get("/reliability/metrics", tags=["reliability"])
def reliability_metrics(days: int = Query(7, ge=1, le=90), include_injected: bool = False,
                        _: Principal = Depends(require_role("manager"))):
    return metrics.compute(days, include_injected)


# ------------------------------------------------------------------ health
@router.get("/health/services", tags=["reliability"])
def health_services(refresh: bool = False, p: Principal = Depends(get_principal)):
    """Real checks. `unconfigured` (gray) = no credential; it is never shown as healthy.
    refresh=true runs live probes against providers, so it needs manager+; viewers and analysts get the cached result."""
    if refresh and ROLE_RANK.get(p.role, -1) < ROLE_RANK["manager"]:
        refresh = False
    items = health.check_all(refresh=refresh)
    counts: dict[str, int] = {}
    for i in items:
        counts[i["status"]] = counts.get(i["status"], 0) + 1
    return {"checked_at": dt.datetime.now(dt.UTC).isoformat(), "services": items, "summary": counts}


# ------------------------------------------------------------------ circuits
@router.get("/circuits", tags=["reliability"])
def list_circuits(_: Principal = Depends(require_role("manager"))):
    return {"circuits": all_breakers()}


def _breaker_or_404(service: str):
    if service not in rcfg.SERVICES:
        raise HTTPException(404, f"Unknown service '{service}'. Known: {', '.join(rcfg.SERVICES)}")
    return get_breaker(service)


@router.post("/circuits", tags=["reliability"])
def set_circuit(body: CircuitIn, p: Principal = Depends(admin_audited("circuit_set"))):
    br = _breaker_or_404(body.service)
    before = br.state
    if body.action == "reset":
        br.reset(p.user_id)
    else:
        br.force("OPEN" if body.action == "open" else "HALF_OPEN", p.user_id)
    store.audit(p.user_id, f"circuit_{body.action}", "circuit", body.service, role=p.role, details={"before": before, "after": br.state})
    return br.snapshot()


@router.post("/circuits/{service}/reset", tags=["reliability"])
def reset_circuit(service: str, p: Principal = Depends(admin_audited("circuit_reset"))):
    br = _breaker_or_404(service)
    before = br.state
    br.reset(p.user_id)
    store.audit(p.user_id, "circuit_reset", "circuit", service, role=p.role, details={"before": before, "after": br.state})
    return br.snapshot()


# ------------------------------------------------------------------ dead-letter queue
@router.get("/dlq", tags=["reliability"])
def list_dlq(status: Literal["pending", "retried", "resolved", "archived"] | None = None, service: str | None = None,
             limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0), _: Principal = Depends(require_role("manager"))):
    items = dlq.list_entries(status, service, limit, offset)
    for i in items:
        i["can_retry"] = dlq.eligible(i)[0]
    return {"items": items, "pending": dlq.size()}


@router.post("/dlq", tags=["reliability"])
def enqueue_dlq(body: DlqIn, response: Response, p: Principal = Depends(require_service)):
    """n8n WF-19: park a failure that could not be recovered. Idempotent on (workflow, execution_id). Payload is redacted."""
    code = body.category if body.category in _codes() else "workflow"
    cid = body.correlation_id or store.new_correlation_id()
    payload = {"workflow": body.workflow, "workflow_id": body.workflow_id, "execution_id": body.execution_id, "node": body.node,
               "reason": body.reason, "retry_history": body.retry_history, "required_action": body.required_action, **body.payload}
    row = dlq.enqueue(service="n8n", operation=f"n8n:{body.workflow}", payload=payload, error_code=code, correlation_id=cid,
                      attempts=len(body.retry_history), error_id=body.error_id, idempotency_key=f"n8n:{body.workflow}:{body.execution_id}",
                      retry_eligible=False)
    if not row["created"]:
        response.status_code = 200
    else:
        response.status_code = 201
    store.audit(p.user_id, "dlq_enqueue", "dlq", str(row["dlq_id"]), correlation_id=cid, role=p.role,
                details={"workflow": body.workflow, "execution_id": body.execution_id, "created": row["created"]})
    return {"created": row["created"], "duplicate": not row["created"], "dlq_id": row["dlq_id"], "status": row["status"],
            "retry_eligible": row["retry_eligible"]}


@router.post("/recovery/actions", tags=["reliability"], status_code=201)
def record_recovery_action(body: RecoveryActionIn, p: Principal = Depends(require_service)):
    """n8n WF-19: record what was tried and how it ended. A succeeded action marks the error event recovered (MTTR uses its timestamps)."""
    ev = None
    if body.error_id:
        ev = db.fetch_one("SELECT error_id, correlation_id, status FROM app.error_events WHERE error_id = %s", (body.error_id,))
        if not ev:
            raise HTTPException(404, "Error event not found")
    if not ev and not body.correlation_id:
        raise HTTPException(422, "error_id or correlation_id is required")
    cid = ev["correlation_id"] if ev else body.correlation_id
    details = {**body.details, "attempts": body.attempts}
    db.execute("""INSERT INTO app.recovery_actions (correlation_id, error_id, action, status, actor, details) VALUES (%s,%s,%s,%s,%s,%s)""",
               (cid, body.error_id, body.strategy, body.status, p.user_id, Jsonb(redact_obj(details))))
    resolved = False
    if ev and body.status == "succeeded":
        db.execute("UPDATE app.error_events SET status = 'recovered', recovered_at = now() WHERE error_id = %s AND status IN ('open', 'dead_lettered')",
                   (body.error_id,))
        resolved = True
    elif ev and body.status == "failed" and ev["status"] == "open" and body.strategy in ("dead_letter", "escalate"):
        db.execute("UPDATE app.error_events SET status = 'dead_lettered' WHERE error_id = %s", (body.error_id,))
    store.audit(p.user_id, "recovery_action", "error_event", body.error_id or cid, correlation_id=cid, role=p.role,
                details={"strategy": body.strategy, "status": body.status, "attempts": body.attempts})
    return {"recorded": True, "error_id": body.error_id, "correlation_id": cid, "event_marked_recovered": resolved}


@router.get("/dlq/{dlq_id}", tags=["reliability"])
def get_dlq(dlq_id: int, _: Principal = Depends(require_role("manager"))):
    row = dlq.get(dlq_id)
    if not row:
        raise HTTPException(404, "DLQ entry not found")
    ok, why = dlq.eligible(row)
    return {**row, "can_retry": ok, "retry_note": why}


def _dlq_call(fn, dlq_id: int, p: Principal, **kw):
    try:
        return fn(dlq_id, p.user_id, p.role, **kw)
    except dlq.DLQError as e:
        raise HTTPException(e.status, e.message) from e


@router.post("/dlq/{dlq_id}/retry", tags=["reliability"])
def retry_dlq(dlq_id: int, p: Principal = Depends(admin_audited("dlq_retry"))):
    return _dlq_call(dlq.retry, dlq_id, p)


class NoteIn(BaseModel):
    note: str | None = Field(None, max_length=500)


@router.post("/dlq/{dlq_id}/resolve", tags=["reliability"])
def resolve_dlq(dlq_id: int, body: NoteIn | None = None, p: Principal = Depends(admin_audited("dlq_resolve"))):
    return _dlq_call(dlq.resolve, dlq_id, p, note=body.note if body else None)


@router.post("/dlq/{dlq_id}/archive", tags=["reliability"])
def archive_dlq(dlq_id: int, body: NoteIn | None = None, p: Principal = Depends(admin_audited("dlq_archive"))):
    return _dlq_call(dlq.archive, dlq_id, p, note=body.note if body else None)


# ------------------------------------------------------------------ fault injection
def _gate() -> None:
    if not rcfg.fault_injection_allowed():
        raise HTTPException(403, "Fault injection is disabled (set APP_ENV != production or FAULT_INJECTION_ENABLED=true)")


@router.get("/reliability/fault-injection", tags=["reliability"])
def list_fault_scenarios(_: Principal = Depends(admin_audited("fault_injection_list"))):
    _gate()
    return {"scenarios": {k: v[0] for k, v in faultinject.SCENARIOS.items()}}


@router.post("/reliability/fault-injection/{scenario}", tags=["reliability"])
def inject_fault(scenario: str, p: Principal = Depends(admin_audited("fault_injection"))):
    _gate()
    if scenario not in faultinject.SCENARIOS:
        raise HTTPException(404, f"Unknown scenario. Available: {', '.join(faultinject.SCENARIOS)}")
    out = faultinject.run(scenario)
    store.audit(p.user_id, "fault_injection", "scenario", scenario, role=p.role, correlation_id=out["correlation_id"],
                details={"injected": True})
    return out

