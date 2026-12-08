"""Retry policy: delays 5/15/30/60/120 s with +-20% jitter, honours Retry-After, per-category max retries,
and NEVER retries security violations, auth failures, validation failures, duplicates or unknown-state actions."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable

from app.services.reliability import config as rcfg
from app.services.reliability.circuit import CircuitBreaker
from app.services.reliability.classifier import HARD_NO_RETRY, Classification, classify
from app.services.reliability.clock import Clock, get_clock
from app.services.reliability.errors import CircuitOpen
from app.services.reliability.store import ErrorRecord, record_error, record_retry, record_recovery, mark_error, new_correlation_id


@dataclass
class RetryPolicy:
    delays: tuple[float, ...] | None = None
    jitter: float | None = None
    max_retries: int | None = None          # overrides the category default (never above len(delays) + 1 retries of last delay)
    max_wait_s: float | None = None         # a single wait above this is refused (caller fails over / dead-letters)
    rng: random.Random = field(default_factory=random.Random)

    def _delays(self) -> tuple[float, ...]:
        return self.delays or rcfg.retry_delays()

    def base_delay(self, retry_no: int) -> float:
        d = self._delays()
        return d[min(retry_no - 1, len(d) - 1)]

    def delay_for(self, retry_no: int, retry_after: float | None = None) -> float:
        """Seconds to wait before retry number `retry_no` (1-based): jittered base, never below Retry-After."""
        j = rcfg.retry_jitter() if self.jitter is None else self.jitter
        base = self.base_delay(retry_no)
        wait = base * (1 + self.rng.uniform(-j, j))
        if retry_after is not None:
            wait = max(wait, retry_after)
        return round(wait, 3)

    def allowed_retries(self, cl: Classification) -> int:
        if not cl.retryable or cl.code in HARD_NO_RETRY or cl.unknown_state:
            return 0
        return cl.max_retries if self.max_retries is None else min(self.max_retries, cl.max_retries)

    def wait_limit(self) -> float:
        return self.max_wait_s if self.max_wait_s is not None else rcfg.max_retry_after_s()


@dataclass
class RetryResult:
    ok: bool
    value: Any = None
    error: BaseException | None = None
    attempts: int = 0
    waits: list[float] = field(default_factory=list)
    classification: Classification | None = None
    error_id: str | None = None
    correlation_id: str = ""
    reason: str = ""               # success | not_retryable | exhausted | circuit_open | wait_too_long

    def unwrap(self) -> Any:
        if self.ok:
            return self.value
        assert self.error is not None
        raise self.error


def execute(fn: Callable[[], Any], *, service: str, operation: str, correlation_id: str | None = None,
            policy: RetryPolicy | None = None, breaker: CircuitBreaker | None = None, clock: Clock | None = None,
            injected: bool = False, record: bool = True, context: dict | None = None,
            classify_fn: Callable[[BaseException], Classification] | None = None) -> RetryResult:
    """Run fn with retries. Never raises Exception subclasses (returns RetryResult); BaseException (kill) propagates."""
    policy = policy or RetryPolicy()
    clock = clock or get_clock()
    cid = correlation_id or new_correlation_id()
    res = RetryResult(ok=False, correlation_id=cid)
    attempt = 0
    first_error: ErrorRecord | None = None
    while True:
        attempt += 1
        res.attempts = attempt
        if breaker is not None and not breaker.allow():
            res.error = CircuitOpen(service)
            res.classification = classify(res.error, service=service)
            res.reason = "circuit_open"
            if record:
                record_retry(cid, service, operation, attempt, 0, None, "circuit_open", "timeout", injected=injected)
            return res
        try:
            value = fn()
        except Exception as exc:  # noqa: BLE001
            cl = (classify_fn or (lambda e: classify(e, service=service)))(exc)
            if breaker is not None and cl.code not in ("sql_security", "schema_change", "sql_syntax", "duplicate_data", "permission"):
                breaker.record_failure(f"{type(exc).__name__}: {exc}")
            elif breaker is not None:
                breaker.record_success()       # caller error, not a dependency failure: releases a half-open probe
            res.error, res.classification = exc, cl
            if first_error is None and record:
                first_error = record_error(exc, service=service, operation=operation, correlation_id=cid,
                                           context=context, injected=injected)
                res.error_id = first_error.error_id
            retries_done = attempt - 1
            allowed = policy.allowed_retries(cl)
            if allowed == 0:
                res.reason = "not_retryable"
                if record:
                    record_retry(cid, service, operation, attempt, 0, None, "not_retryable", cl.code, res.error_id, injected)
                return res
            if retries_done >= allowed:
                res.reason = "exhausted"
                if record:
                    record_retry(cid, service, operation, attempt, 0, None, "exhausted", cl.code, res.error_id, injected)
                return res
            wait = policy.delay_for(retries_done + 1, cl.retry_after)
            if cl.retry_after is not None and cl.retry_after > policy.wait_limit():
                res.reason = "wait_too_long"
                if record:
                    record_retry(cid, service, operation, attempt, 0, cl.retry_after, "exhausted", cl.code, res.error_id, injected)
                return res
            if record:
                record_retry(cid, service, operation, attempt, wait, cl.retry_after, "failed", cl.code, res.error_id, injected)
            res.waits.append(wait)
            clock.sleep(wait)
            continue
        if breaker is not None:
            breaker.record_success()
        res.ok, res.value, res.reason, res.error = True, value, "success", None
        if attempt > 1 and record:
            record_retry(cid, service, operation, attempt, 0, None, "success", None, res.error_id, injected)
            if res.error_id:
                mark_error(res.error_id, "recovered")
            record_recovery(cid, "retry", "succeeded", {"attempts": attempt, "waits": res.waits, "service": service,
                                                        "operation": operation}, res.error_id, injected=injected)
        return res
