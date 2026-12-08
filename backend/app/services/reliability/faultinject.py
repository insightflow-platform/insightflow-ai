"""Server-side fault injection for POST /reliability/fault-injection/{scenario}.

Every scenario really runs a failing callable through the production pipeline (classifier -> retry -> breaker -> DLQ ->
event store). Waits use a ManualClock (instant, recorded) and every row written is flagged injected = true."""
from __future__ import annotations

import httpx
import psycopg

from app.services.reliability import dlq, store
from app.services.reliability.circuit import CircuitBreaker
from app.services.reliability.clock import ManualClock
from app.services.reliability.errors import InvalidAIOutput, SecurityViolation, UnknownState
from app.services.reliability.recovery import run_action
from app.services.reliability.retry import execute

SVC = "fault_injection"


def _http(status: int, headers: dict | None = None):
    def fn():
        req = httpx.Request("POST", "http://injected.invalid/api")
        httpx.Response(status, headers=headers or {}, request=req).raise_for_status()
    return fn


def _raise(exc: BaseException):
    def fn():
        raise exc
    return fn


def _via_retry(fn, desc: str):
    def run(cid: str) -> dict:
        clock = ManualClock()
        res = execute(fn, service=SVC, operation=desc, correlation_id=cid, clock=clock, injected=True,
                      context={"injected": True})
        out = {"attempts": res.attempts, "waits_s": res.waits, "simulated_wait_s": clock.total_slept, "ok": res.ok,
               "reason": res.reason, "classification": res.classification.as_dict() if res.classification else None,
               "error_id": res.error_id}
        if not res.ok and res.classification:
            e = dlq.enqueue(service=SVC, operation=desc, payload={"injected": True}, error_code=res.classification.code,
                            correlation_id=cid, attempts=res.attempts, error_id=res.error_id,
                            idempotency_key=f"fi:{cid}", injected=True)
            out.update(dlq_id=e["dlq_id"], retry_eligible=e["retry_eligible"])
        return out
    return run


def _unknown_state(cid: str) -> dict:
    r = run_action(name="fi.action", idempotency_key=cid, fn=_raise(UnknownState("timed out after send")), service=SVC,
                   clock=ManualClock(), correlation_id=cid, injected=True)
    return {k: r.get(k) for k in ("status", "attempts", "dlq_id", "retry_eligible", "error_code")}


def _circuit(cid: str) -> dict:
    clock = ManualClock()
    br = CircuitBreaker(SVC, failure_threshold=3, cooldown_s=30, clock=clock, persist=False)
    calls = {"n": 0}

    def down():
        calls["n"] += 1
        raise httpx.ConnectError("injected: connection refused")
    for _ in range(3):
        execute(down, service=SVC, operation="fi.circuit", correlation_id=cid, breaker=br, clock=clock, injected=True)
    opened = br.state
    before = calls["n"]
    short = execute(down, service=SVC, operation="fi.circuit", correlation_id=cid, breaker=br, clock=clock, injected=True)
    clock.advance(31)
    probe_allowed = br.allow()
    br.record_success()
    return {"state_after_failures": opened, "short_circuited": calls["n"] == before and short.reason == "circuit_open",
            "half_open_probe_allowed": probe_allowed, "state_after_probe": br.state}


SCENARIOS = {
    "rate_limit": ("429 with Retry-After: 7 on every attempt", _via_retry(_http(429, {"Retry-After": "7"}), "fi.rate_limit")),
    "timeout": ("read timeout on every attempt", _via_retry(_raise(httpx.ReadTimeout("injected timeout")), "fi.timeout")),
    "db_connectivity": ("PostgreSQL connection refused", _via_retry(_raise(psycopg.OperationalError("connection refused")), "fi.db")),
    "invalid_ai_output": ("LLM returned invalid JSON", _via_retry(_raise(InvalidAIOutput("not valid JSON")), "fi.ai_json")),
    "sql_security": ("security violation (must never be retried)", _via_retry(_raise(SecurityViolation("blocked by sql guard")), "fi.sql_security")),
    "auth_failure": ("provider answers 401 (must never be retried)", _via_retry(_http(401), "fi.auth")),
    "unknown_state": ("action timed out after send: state unknown, never auto-retried", _unknown_state),
    "circuit_breaker": ("5xx burst opens the breaker, probe closes it", _circuit),
}


def run(name: str, correlation_id: str | None = None) -> dict:
    if name not in SCENARIOS:
        raise KeyError(name)
    desc, fn = SCENARIOS[name]
    cid = correlation_id or store.new_correlation_id()
    return {"scenario": name, "description": desc, "injected": True, "correlation_id": cid, **fn(cid)}
