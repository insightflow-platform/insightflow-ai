"""Circuit breakers: CLOSED -> OPEN (after N consecutive failures) -> HALF_OPEN (after cool-down, one probe) -> CLOSED.

State is persisted in app.circuit_breaker_states so a restart does not forget an open breaker.
"""
from __future__ import annotations

import datetime as dt
import threading

from app.core import db
from app.services.reliability import config as rcfg
from app.services.reliability.clock import Clock, get_clock
from app.services.reliability.errors import CircuitOpen
from app.services.reliability.redact import redact_text
from app.services.reliability.store import best_effort, record_recovery

CLOSED, OPEN, HALF_OPEN = "CLOSED", "OPEN", "HALF_OPEN"


class CircuitBreaker:
    def __init__(self, service: str, *, failure_threshold: int | None = None, cooldown_s: float | None = None,
                 half_open_successes: int | None = None, clock: Clock | None = None, persist: bool = True):
        self.service = service
        self._threshold = failure_threshold
        self._cooldown = cooldown_s
        self._need = half_open_successes
        self._clock = clock
        self.persist = persist
        self.state = CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.opened_at: dt.datetime | None = None
        self.last_failure_at: dt.datetime | None = None
        self.last_error: str | None = None
        self._probe_inflight = False
        self._lock = threading.RLock()
        self._load()

    # configuration is read lazily so env changes (and tests) apply
    @property
    def threshold(self) -> int:
        return self._threshold if self._threshold is not None else rcfg.breaker_failure_threshold()

    @property
    def cooldown_s(self) -> float:
        return self._cooldown if self._cooldown is not None else rcfg.breaker_cooldown_s()

    @property
    def half_open_needed(self) -> int:
        return self._need if self._need is not None else rcfg.breaker_half_open_successes()

    @property
    def clock(self) -> Clock:
        return self._clock or get_clock()

    # ---------------------------------------------------------------- persistence
    @best_effort
    def _load(self) -> None:
        if not self.persist:
            return
        r = db.fetch_one("SELECT * FROM app.circuit_breaker_states WHERE service = %s", (self.service,))
        if r:
            self.state, self.failure_count, self.success_count = r["state"], r["failure_count"], r["success_count"]
            self.opened_at, self.last_failure_at, self.last_error = r["opened_at"], r["last_failure_at"], r["last_error"]

    @best_effort
    def _save(self) -> None:
        if not self.persist:
            return
        db.execute("""INSERT INTO app.circuit_breaker_states (service, state, failure_count, success_count, opened_at,
                                                              last_failure_at, last_error, updated_at)
                      VALUES (%s,%s,%s,%s,%s,%s,%s, now())
                      ON CONFLICT (service) DO UPDATE SET state = EXCLUDED.state, failure_count = EXCLUDED.failure_count,
                          success_count = EXCLUDED.success_count, opened_at = EXCLUDED.opened_at,
                          last_failure_at = EXCLUDED.last_failure_at, last_error = EXCLUDED.last_error, updated_at = now()""",
                   (self.service, self.state, self.failure_count, self.success_count, self.opened_at, self.last_failure_at,
                    self.last_error))

    # ---------------------------------------------------------------- state machine
    def _transition(self, new: str, why: str) -> None:
        old, self.state = self.state, new
        if new == OPEN:
            self.opened_at = self.clock.now()
            self.success_count = 0
        if new == CLOSED:
            self.failure_count = 0
            self.success_count = 0
            self.opened_at = None
        if new == HALF_OPEN:
            self.success_count = 0
            self._probe_inflight = False
        self._save()
        record_recovery("circuit:" + self.service, "circuit_" + new.lower(), "succeeded", {"from": old, "to": new, "why": why})

    def allow(self) -> bool:
        """May a call go through right now? In HALF_OPEN only one probe at a time."""
        with self._lock:
            if self.state == CLOSED:
                return True
            if self.state == OPEN:
                if self.opened_at and (self.clock.now() - self.opened_at).total_seconds() >= self.cooldown_s:
                    self._transition(HALF_OPEN, "cooldown elapsed")
                else:
                    return False
            if self._probe_inflight:           # HALF_OPEN with a probe already running
                return False
            self._probe_inflight = True
            return True

    def check(self) -> None:
        if not self.allow():
            raise CircuitOpen(self.service)

    def record_success(self) -> None:
        with self._lock:
            self._probe_inflight = False
            if self.state == HALF_OPEN:
                self.success_count += 1
                if self.success_count >= self.half_open_needed:
                    self._transition(CLOSED, "probe succeeded")
                else:
                    self._save()
            elif self.state == CLOSED and self.failure_count:
                self.failure_count = 0
                self._save()

    def record_failure(self, error: str = "") -> None:
        with self._lock:
            self._probe_inflight = False
            self.last_failure_at = self.clock.now()
            self.last_error = redact_text(error, 300)
            if self.state == HALF_OPEN:
                self._transition(OPEN, "probe failed")
            elif self.state == CLOSED:
                self.failure_count += 1
                if self.failure_count >= self.threshold:
                    self._transition(OPEN, f"{self.failure_count} consecutive failures")
                else:
                    self._save()
            else:
                self._save()

    def force(self, state: str, actor: str = "admin") -> None:
        with self._lock:
            self._transition(state, f"forced by {actor}")

    def reset(self, actor: str = "admin") -> None:
        self.force(CLOSED, actor)
        self.last_error = None
        self._save()

    def snapshot(self) -> dict:
        retry_in = None
        if self.state == OPEN and self.opened_at:
            retry_in = max(0.0, round(self.cooldown_s - (self.clock.now() - self.opened_at).total_seconds(), 1))
        return {"service": self.service, "state": self.state, "failure_count": self.failure_count,
                "failure_threshold": self.threshold, "cooldown_s": self.cooldown_s, "retry_in_s": retry_in,
                "opened_at": self.opened_at.isoformat() if self.opened_at else None,
                "last_failure_at": self.last_failure_at.isoformat() if self.last_failure_at else None,
                "last_error": self.last_error}


_registry: dict[str, CircuitBreaker] = {}
_reg_lock = threading.Lock()


def get_breaker(service: str) -> CircuitBreaker:
    with _reg_lock:
        if service not in _registry:
            _registry[service] = CircuitBreaker(service)
        return _registry[service]


def reset_registry() -> None:
    """Forget in-memory breakers (simulates a process restart: state is reloaded from the database)."""
    with _reg_lock:
        _registry.clear()


def all_breakers() -> list[dict]:
    for s in rcfg.SERVICES:
        get_breaker(s)
    return [b.snapshot() for b in sorted(_registry.values(), key=lambda b: b.service)]
