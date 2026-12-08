"""Dead-letter queue: work that could not be completed is parked (redacted) with a reason, never lost, never retried
blindly. Retry is only offered for entries marked retry_eligible, and only through a registered handler."""
from __future__ import annotations

from typing import Any, Callable

from psycopg.types.json import Jsonb

from app.core import db
from app.services.reliability import store
from app.services.reliability.classifier import HARD_NO_RETRY, classify
from app.services.reliability.redact import redact_obj

# operation -> handler(payload) that re-performs the work; raises on failure
_handlers: dict[str, Callable[[dict], Any]] = {}


class DLQError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def register_handler(operation: str, fn: Callable[[dict], Any]) -> None:
    _handlers[operation] = fn


def unregister_handler(operation: str) -> None:
    _handlers.pop(operation, None)


def enqueue(*, service: str, operation: str, payload: dict | None, error_code: str, correlation_id: str,
            attempts: int = 0, error_id: str | None = None, idempotency_key: str | None = None,
            retry_eligible: bool | None = None, injected: bool = False) -> dict:
    """Insert (idempotent on idempotency_key). Security/auth/validation/unknown-state entries are never retry-eligible."""
    injected = store.inj(injected)
    if retry_eligible is None:
        retry_eligible = error_code not in HARD_NO_RETRY
    elif error_code in HARD_NO_RETRY:
        retry_eligible = False
    row = db.fetch_one(
        """INSERT INTO app.dead_letter_queue (correlation_id, error_id, service, operation, payload, error_code, attempts,
                                              retry_eligible, idempotency_key, injected)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING RETURNING *""",
        (correlation_id, error_id, service, operation, Jsonb(redact_obj(payload or {})), error_code, attempts, retry_eligible,
         idempotency_key, injected))
    created = row is not None
    if row is None:
        row = db.fetch_one("SELECT * FROM app.dead_letter_queue WHERE idempotency_key = %s", (idempotency_key,))
    if created:
        if error_id:
            store.mark_error(error_id, "dead_lettered")
        store.record_recovery(correlation_id, "dead_letter", "succeeded", {"dlq_id": row["dlq_id"], "error_code": error_code,
                                                                          "retry_eligible": retry_eligible}, error_id, injected=injected)
    return {**store.to_json(row), "created": created}


def list_entries(status: str | None = None, service: str | None = None, limit: int = 100, offset: int = 0) -> list[dict]:
    rows = db.fetch_all("""SELECT * FROM app.dead_letter_queue WHERE (%s::text IS NULL OR status = %s::text)
                           AND (%s::text IS NULL OR service = %s::text) ORDER BY dlq_id DESC LIMIT %s OFFSET %s""",
                        (status, status, service, service, limit, offset))
    return store.to_json(rows)


def get(dlq_id: int) -> dict | None:
    return store.to_json(db.fetch_one("SELECT * FROM app.dead_letter_queue WHERE dlq_id = %s", (dlq_id,)))


def _require(dlq_id: int) -> dict:
    row = db.fetch_one("SELECT * FROM app.dead_letter_queue WHERE dlq_id = %s", (dlq_id,))
    if not row:
        raise DLQError(404, "DLQ entry not found")
    return row


def eligible(row: dict) -> tuple[bool, str]:
    if row["status"] != "pending":
        return False, f"entry is already {row['status']}"
    if not row["retry_eligible"]:
        return False, f"not retry-eligible ({row['error_code']}): security, auth, validation and unknown-state failures are never retried"
    if row["operation"] not in _handlers:
        return False, f"no retry handler registered for operation '{row['operation']}'"
    return True, "ok"


def retry(dlq_id: int, actor: str, role: str | None = None) -> dict:
    """Re-run the parked work through its handler. Success -> status retried; failure -> stays pending, attempts+1."""
    row = _require(dlq_id)
    ok, why = eligible(row)
    if not ok:
        store.audit(actor, "dlq_retry", "dlq", str(dlq_id), outcome="refused", role=role, correlation_id=row["correlation_id"],
                    details={"reason": why})
        raise DLQError(409, why)
    claimed = db.fetch_one("UPDATE app.dead_letter_queue SET status = 'retried', updated_at = now() "
                           "WHERE dlq_id = %s AND status = 'pending' RETURNING dlq_id", (dlq_id,))
    if not claimed:                                   # lost a race with another retry: do not run twice
        raise DLQError(409, "entry is no longer pending")
    try:
        _handlers[row["operation"]](row["payload"])
    except Exception as exc:  # noqa: BLE001
        db.execute("UPDATE app.dead_letter_queue SET status = 'pending', attempts = attempts + 1, updated_at = now() WHERE dlq_id = %s",
                   (dlq_id,))
        cl = classify(exc, service=row["service"])
        if cl.code in HARD_NO_RETRY:
            db.execute("UPDATE app.dead_letter_queue SET retry_eligible = false WHERE dlq_id = %s", (dlq_id,))
        store.audit(actor, "dlq_retry", "dlq", str(dlq_id), outcome="failed", role=role, correlation_id=row["correlation_id"],
                    details={"error_code": cl.code})
        store.record_recovery(row["correlation_id"], "manual_retry", "failed", {"dlq_id": dlq_id, "error_code": cl.code},
                              row["error_id"], actor=actor)
        raise DLQError(502, f"retry failed ({cl.code}); entry stays in the queue") from exc
    db.execute("UPDATE app.dead_letter_queue SET resolved_by = %s, resolved_at = now() WHERE dlq_id = %s", (actor, dlq_id))
    if row["error_id"]:
        store.mark_error(row["error_id"], "recovered")
    store.audit(actor, "dlq_retry", "dlq", str(dlq_id), outcome="ok", role=role, correlation_id=row["correlation_id"])
    store.record_recovery(row["correlation_id"], "manual_retry", "succeeded", {"dlq_id": dlq_id}, row["error_id"], actor=actor)
    return get(dlq_id)


def _close(dlq_id: int, status: str, actor: str, role: str | None, note: str | None) -> dict:
    row = _require(dlq_id)
    if row["status"] in ("resolved", "archived"):
        raise DLQError(409, f"entry is already {row['status']}")
    db.execute("UPDATE app.dead_letter_queue SET status = %s, resolved_by = %s, resolved_at = now(), updated_at = now() WHERE dlq_id = %s",
               (status, actor, dlq_id))
    if status == "resolved" and row["error_id"]:
        store.mark_error(row["error_id"], "resolved")
    store.audit(actor, f"dlq_{status}", "dlq", str(dlq_id), role=role, correlation_id=row["correlation_id"], details={"note": note})
    return get(dlq_id)


def resolve(dlq_id: int, actor: str, role: str | None = None, note: str | None = None) -> dict:
    return _close(dlq_id, "resolved", actor, role, note)


def archive(dlq_id: int, actor: str, role: str | None = None, note: str | None = None) -> dict:
    return _close(dlq_id, "archived", actor, role, note)


def size() -> int:
    r = db.fetch_one("SELECT count(*) AS n FROM app.dead_letter_queue WHERE status = 'pending'")
    return int(r["n"]) if r else 0
