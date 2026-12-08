"""Incident lifecycle: state machine, approvals, decisions and executions.

States: detected -> investigating -> awaiting_approval -> approved -> executing -> monitoring -> resolved,
side states rejected, failed, escalated. Every transition writes an incident_events row in the same transaction.

Rules enforced here (not only in the router):
  * illegal transitions raise 409; awaiting_approval / approved / executing are reached only through the approval and
    execution functions, never by a bare transition call
  * approving needs role manager or above, and nobody decides their own request
  * a repeated decision with the same outcome is ignored (idempotent); a conflicting one is 409
  * one pending approval per incident+strategy; idempotency keys are unique in the database
  * an execution only starts from an approved request; its state is pending/running/succeeded/failed/unknown and an
    'unknown' execution is NEVER retried automatically; a manager has to reconcile it
  * executions only write internal records (app.decision_artifacts); core data is never modified
"""
from __future__ import annotations

import datetime as dt
import logging

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core import db
from app.core.security import ROLE_RANK
from app.services.decisions import strategies as strat
from app.services.decisions.common import DecisionError, jo, jr
from app.services.reliability.redact import redact_text

log = logging.getLogger("insightflow.decisions")

TRANSITIONS: dict[str, set[str]] = {
    "detected": {"investigating", "escalated", "rejected"},
    "investigating": {"awaiting_approval", "escalated", "resolved", "rejected"},
    "awaiting_approval": {"approved", "rejected", "escalated"},
    "approved": {"executing", "escalated"},
    "executing": {"monitoring", "failed"},
    "monitoring": {"resolved", "failed", "escalated"},
    "escalated": {"investigating", "awaiting_approval", "resolved", "rejected"},
    "failed": {"investigating", "escalated"},
    "rejected": {"investigating"},
    "resolved": set(),
}
SYSTEM_ONLY = {"awaiting_approval", "approved", "executing"}      # reached via approvals / executions only
MANAGER_TARGETS = {"resolved", "rejected", "failed"}
STALE_RUNNING_MINUTES = 10


class ExecutionUnknown(Exception):
    """Raised by an action handler when it cannot tell whether its effect happened (e.g. a lost connection)."""


# ------------------------------------------------------------------ low-level helpers
def _one(conn, sql, params=None) -> dict | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def _event(conn, incident_id: int, event_type: str, actor: str, frm: str | None = None, to: str | None = None,
           note: str | None = None, payload: dict | None = None) -> None:
    _one(conn, """INSERT INTO app.incident_events (incident_id, event_type, from_status, to_status, actor, note, payload)
                  VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING event_id""",
         (incident_id, event_type, frm, to, actor, note, Jsonb(payload or {})))


def _lock_incident(conn, incident_id: int) -> dict:
    inc = _one(conn, "SELECT * FROM app.business_incidents WHERE incident_id = %s FOR UPDATE", (incident_id,))
    if not inc:
        raise DecisionError(404, "Incident not found", "not_found")
    return inc


def _lock_approval(conn, approval_id: int) -> tuple[dict, dict]:
    """Lock the incident first, then the approval row (the same order sweep_deadlines uses), and return both."""
    pre = _one(conn, "SELECT incident_id FROM app.approval_requests WHERE approval_id = %s", (approval_id,))
    if not pre:
        raise DecisionError(404, "Approval request not found", "not_found")
    inc = _lock_incident(conn, pre["incident_id"])
    a = _one(conn, "SELECT * FROM app.approval_requests WHERE approval_id = %s FOR UPDATE", (approval_id,))
    if not a:
        raise DecisionError(404, "Approval request not found", "not_found")
    return a, inc


def _move(conn, inc: dict, to: str, actor: str, note: str | None = None, payload: dict | None = None) -> dict:
    """State change on an already-locked incident row. Raises 409 when the edge is not in the state machine."""
    frm = inc["status"]
    if to not in TRANSITIONS.get(frm, set()):
        raise DecisionError(409, f"Illegal transition {frm} -> {to}", "illegal_transition",
                            {"from": frm, "to": to, "allowed": sorted(TRANSITIONS.get(frm, set()))})
    _one(conn, "UPDATE app.business_incidents SET status = %s, updated_at = now() WHERE incident_id = %s RETURNING incident_id",
         (to, inc["incident_id"]))
    _event(conn, inc["incident_id"], "transition", actor, frm, to, note, payload)
    inc["status"] = to
    return inc


# ------------------------------------------------------------------ incidents
def create_incident(*, incident_type: str, title: str, description: str | None = None, severity: str = "medium",
                    source: str = "manual", dedup_key: str | None = None, as_of: dt.date | None = None, scope: dict | None = None,
                    evidence: dict | None = None, impact_gbp: float | None = None, impact_note: str | None = None,
                    actor: str) -> tuple[dict, bool]:
    """Idempotent on dedup_key: a second call returns the existing incident with created=False."""
    if impact_gbp is None and not impact_note:
        impact_note = "no GBP figure: the data does not support one for this incident"
    with db.app_conn() as conn, conn.transaction():
        row = _one(conn, """INSERT INTO app.business_incidents (incident_type, title, description, severity, source, dedup_key,
                                as_of, scope, evidence, impact_gbp, impact_note, created_by)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (dedup_key) DO NOTHING RETURNING *""",
                   (incident_type, title, description, severity, source, dedup_key, as_of, Jsonb(scope or {}), Jsonb(evidence or {}),
                    impact_gbp, impact_note, actor))
        if row:
            _event(conn, row["incident_id"], "created", actor, None, "detected", title,
                   {"source": source, "dedup_key": dedup_key, "impact_gbp": impact_gbp})
            return jo(row), True
        return jo(_one(conn, "SELECT * FROM app.business_incidents WHERE dedup_key = %s", (dedup_key,))), False


def transition(incident_id: int, to: str, *, actor: str, role: str, note: str | None = None) -> dict:
    if to in SYSTEM_ONLY:
        raise DecisionError(409, f"'{to}' is reached through the approval/execution workflow, not by a manual transition",
                            "system_transition")
    if to in MANAGER_TARGETS and ROLE_RANK.get(role, -1) < ROLE_RANK["manager"]:
        raise DecisionError(403, f"Manager role required to move an incident to {to}", "forbidden")
    with db.app_conn() as conn, conn.transaction():
        inc = _lock_incident(conn, incident_id)
        if to == "monitoring" and to in TRANSITIONS.get(inc["status"], set()):
            ex = _one(conn, "SELECT state FROM app.action_executions WHERE incident_id = %s", (incident_id,))
            if not ex or ex["state"] != "succeeded":
                raise DecisionError(409, "monitoring needs a succeeded execution", "guard_failed")
        _move(conn, inc, to, actor, note)
    return get_incident(incident_id)


def list_incidents(status: str | None = None, incident_type: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    where, params = [], []
    if status:
        where.append("status = %s")
        params.append(status)
    if incident_type:
        where.append("incident_type = %s")
        params.append(incident_type)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    rows = db.fetch_all(f"""SELECT incident_id, incident_type, title, severity, status, source, as_of, impact_gbp, impact_note,
                                   created_by, created_at, updated_at FROM app.business_incidents {w}
                            ORDER BY incident_id DESC LIMIT %s OFFSET %s""", (*params, limit, offset))
    total = db.fetch_one(f"SELECT count(*) AS n FROM app.business_incidents {w}", params)["n"]
    by = db.fetch_all("SELECT status, count(*) AS n FROM app.business_incidents GROUP BY 1")
    return {"total": total, "items": jr(rows), "by_status": {r["status"]: r["n"] for r in by}}


def get_incident(incident_id: int) -> dict:
    inc = db.fetch_one("SELECT * FROM app.business_incidents WHERE incident_id = %s", (incident_id,))
    if not inc:
        raise DecisionError(404, "Incident not found", "not_found")
    out = jo(inc)
    out["allowed_transitions"] = sorted(t for t in TRANSITIONS[inc["status"]] if t not in SYSTEM_ONLY)
    out["events"] = jr(db.fetch_all("SELECT * FROM app.incident_events WHERE incident_id = %s ORDER BY event_id", (incident_id,)))
    out["strategies"] = jr(db.fetch_all("SELECT * FROM app.recovery_strategies WHERE incident_id = %s ORDER BY rank", (incident_id,)))
    out["approvals"] = jr(db.fetch_all(
        """SELECT a.*, d.decided_by, d.decision, d.comment, d.decided_at AS decision_at FROM app.approval_requests a
           LEFT JOIN app.decisions d USING (approval_id) WHERE a.incident_id = %s ORDER BY a.approval_id""", (incident_id,)))
    out["executions"] = jr(db.fetch_all("SELECT * FROM app.action_executions WHERE incident_id = %s ORDER BY execution_id", (incident_id,)))
    out["artifacts"] = jr(db.fetch_all(
        """SELECT artifact_id, execution_id, kind, status, created_at,
                  CASE WHEN kind = 'target_list' THEN jsonb_build_object('customers', jsonb_array_length(payload->'customer_ids'),
                                                                         'action', payload->'action') ELSE payload END AS summary
           FROM app.decision_artifacts WHERE incident_id = %s ORDER BY artifact_id""", (incident_id,)))
    out["outcomes"] = jr(db.fetch_all("SELECT * FROM app.business_outcomes WHERE incident_id = %s ORDER BY outcome_id", (incident_id,)))
    return out


# ------------------------------------------------------------------ strategies
def generate_strategies(incident_id: int, actor: str) -> dict:
    with db.app_conn() as conn, conn.transaction():
        inc = _lock_incident(conn, incident_id)
        if inc["status"] in ("approved", "executing", "monitoring", "resolved", "rejected"):
            raise DecisionError(409, f"Strategies cannot be regenerated while the incident is {inc['status']}", "illegal_state")
        cands = strat.build(inc)
        for s in cands:
            _one(conn, """INSERT INTO app.recovery_strategies (incident_id, strategy_key, title, description, action_type, score,
                              score_inputs, weights, expected_gbp, rank) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                          ON CONFLICT (incident_id, strategy_key) DO UPDATE SET title = EXCLUDED.title, description = EXCLUDED.description,
                              score = EXCLUDED.score, score_inputs = EXCLUDED.score_inputs, weights = EXCLUDED.weights,
                              expected_gbp = EXCLUDED.expected_gbp, rank = EXCLUDED.rank RETURNING strategy_id""",
                 (incident_id, s["strategy_key"], s["title"], s["description"], s["action_type"], s["score"],
                  Jsonb(s["score_inputs"]), Jsonb(s["weights"]), s["expected_gbp"], s["rank"]))
        if inc["status"] == "detected":
            _move(conn, inc, "investigating", actor, "strategies generated")
        _event(conn, incident_id, "strategies_generated", actor, note=f"{len(cands)} candidates",
               payload={"keys": [c["strategy_key"] for c in cands], "weights": strat.WEIGHTS})
    return {"incident_id": incident_id, "weights": strat.WEIGHTS,
            "items": jr(db.fetch_all("SELECT * FROM app.recovery_strategies WHERE incident_id = %s ORDER BY rank", (incident_id,)))}


# ------------------------------------------------------------------ approvals
def sweep_deadlines() -> int:
    """Expire pending approvals past their deadline: flag escalated and move the incident to 'escalated'."""
    n = 0
    due = db.fetch_all("SELECT approval_id, incident_id FROM app.approval_requests WHERE status = 'pending' AND deadline < now()")
    for d in due:
        with db.app_conn() as conn, conn.transaction():
            inc = _lock_incident(conn, d["incident_id"])
            a = _one(conn, """UPDATE app.approval_requests SET status = 'expired', escalated = true, decided_at = now()
                              WHERE approval_id = %s AND status = 'pending' RETURNING approval_id""", (d["approval_id"],))
            if not a:
                continue
            n += 1
            _event(conn, inc["incident_id"], "escalation", "system", note="approval deadline passed",
                   payload={"approval_id": d["approval_id"]})
            pending = _one(conn, "SELECT count(*) AS n FROM app.approval_requests WHERE incident_id = %s AND status = 'pending'",
                           (inc["incident_id"],))["n"]
            if inc["status"] == "awaiting_approval" and not pending:
                _move(conn, inc, "escalated", "system", "approval deadline passed without a decision")
    return n


def request_approval(*, incident_id: int, strategy_id: int, actor: str, idempotency_key: str, deadline_hours: int = 48,
                     reviewer_role: str = "manager", rationale: str | None = None) -> tuple[dict, bool]:
    """Returns (approval, created). Repeating the same key, or asking again while one is pending, returns the existing one."""
    with db.app_conn() as conn, conn.transaction():
        inc = _lock_incident(conn, incident_id)
        existing = _one(conn, "SELECT * FROM app.approval_requests WHERE idempotency_key = %s", (idempotency_key,))
        if existing:
            if existing["incident_id"] != incident_id or existing["strategy_id"] != strategy_id:
                raise DecisionError(409, "idempotency key already used for a different request", "idempotency_conflict")
            return jo(existing), False
        st = _one(conn, "SELECT strategy_id FROM app.recovery_strategies WHERE strategy_id = %s AND incident_id = %s",
                  (strategy_id, incident_id))
        if not st:
            raise DecisionError(422, "strategy does not belong to this incident", "bad_strategy")
        pend = _one(conn, "SELECT * FROM app.approval_requests WHERE incident_id = %s AND strategy_id = %s AND status = 'pending'",
                    (incident_id, strategy_id))
        if pend:
            return jo(pend), False
        if inc["status"] in ("approved", "executing", "monitoring", "resolved", "rejected"):
            raise DecisionError(409, f"Cannot request approval while the incident is {inc['status']}", "illegal_state")
        if inc["status"] == "detected":
            _move(conn, inc, "investigating", actor, "approval requested")
        if inc["status"] == "failed":
            _move(conn, inc, "investigating", actor, "new approval requested after failure")
        if inc["status"] in ("investigating", "escalated"):
            _move(conn, inc, "awaiting_approval", actor, "approval requested")
        row = _one(conn, """INSERT INTO app.approval_requests (incident_id, strategy_id, requested_by, reviewer_role, deadline,
                               idempotency_key, rationale)
                            VALUES (%s,%s,%s,%s, now() + make_interval(hours => %s), %s, %s) ON CONFLICT DO NOTHING RETURNING *""",
                   (incident_id, strategy_id, actor, reviewer_role, deadline_hours, idempotency_key, rationale))
        if not row:   # lost a race against an identical request
            row = _one(conn, """SELECT * FROM app.approval_requests WHERE idempotency_key = %s
                                OR (incident_id = %s AND strategy_id = %s AND status = 'pending') LIMIT 1""",
                       (idempotency_key, incident_id, strategy_id))
            return jo(row), False
        _event(conn, incident_id, "approval_requested", actor, note=rationale,
               payload={"approval_id": row["approval_id"], "strategy_id": strategy_id, "deadline": row["deadline"].isoformat(),
                        "reviewer_role": reviewer_role})
        return jo(row), True


def list_approvals(status: str | None = None, incident_id: int | None = None, limit: int = 50) -> dict:
    sweep_deadlines()
    where, params = [], []
    if status:
        where.append("a.status = %s")
        params.append(status)
    if incident_id:
        where.append("a.incident_id = %s")
        params.append(incident_id)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    rows = db.fetch_all(
        f"""SELECT a.*, i.title AS incident_title, i.incident_type, s.title AS strategy_title, s.strategy_key, s.action_type,
                   s.expected_gbp, d.decided_by, d.decision, d.comment,
                   round(extract(epoch FROM (a.deadline - now())) / 3600.0, 1) AS hours_left
            FROM app.approval_requests a JOIN app.business_incidents i USING (incident_id)
            JOIN app.recovery_strategies s USING (strategy_id) LEFT JOIN app.decisions d USING (approval_id)
            {w} ORDER BY a.approval_id DESC LIMIT %s""", (*params, limit))
    return {"total": len(rows), "items": jr(rows)}


def decide(approval_id: int, decision: str, *, actor: str, role: str, comment: str | None = None, via: str | None = None) -> tuple[dict, bool]:
    """Returns (approval, applied). applied=False means an identical earlier decision was kept (idempotent duplicate)."""
    if role == "service" or ROLE_RANK.get(role, -1) < ROLE_RANK["manager"]:     # a service principal has no rank of its own
        raise DecisionError(403, "Manager role required to decide approvals", "forbidden")
    sweep_deadlines()
    target = "approved" if decision == "approve" else "rejected"
    with db.app_conn() as conn, conn.transaction():
        a, inc = _lock_approval(conn, approval_id)          # lock order everywhere: incident, then approval
        if a["status"] != "pending":
            if a["status"] == target:                       # same outcome again: ignore, report the original
                return jo(a), False
            raise DecisionError(409, f"Approval already {a['status']}", "already_decided")
        if actor == a["requested_by"]:
            raise DecisionError(403, "You cannot decide your own approval request", "self_approval")
        if a["reviewer_role"] == "admin" and ROLE_RANK.get(role, -1) < ROLE_RANK["admin"]:
            raise DecisionError(403, "This request needs an admin reviewer", "forbidden")
        if decision == "approve" and inc["status"] != "awaiting_approval":
            raise DecisionError(409, f"Incident is {inc['status']}, not awaiting approval", "illegal_state")
        d = _one(conn, """INSERT INTO app.decisions (approval_id, decided_by, decision, comment, via) VALUES (%s,%s,%s,%s,%s)
                          ON CONFLICT (approval_id) DO NOTHING RETURNING decision_id""", (approval_id, actor, decision, comment, via))
        if not d:
            return jo(_one(conn, "SELECT * FROM app.approval_requests WHERE approval_id = %s", (approval_id,))), False
        a = _one(conn, "UPDATE app.approval_requests SET status = %s, decided_at = now() WHERE approval_id = %s RETURNING *",
                 (target, approval_id))
        _event(conn, inc["incident_id"], "decision", actor, note=comment, payload={"approval_id": approval_id, "decision": decision, **({"via": via} if via else {})})
        if decision == "approve":
            _one(conn, """UPDATE app.approval_requests SET status = 'cancelled', decided_at = now()
                          WHERE incident_id = %s AND status = 'pending' RETURNING approval_id""", (inc["incident_id"],))
            _move(conn, inc, "approved", actor, comment, {"approval_id": approval_id})
        else:
            left = _one(conn, "SELECT count(*) AS n FROM app.approval_requests WHERE incident_id = %s AND status = 'pending'",
                        (inc["incident_id"],))["n"]
            if not left and inc["status"] == "awaiting_approval":
                _move(conn, inc, "rejected", actor, comment, {"approval_id": approval_id})
        return jo(a), True


# ------------------------------------------------------------------ executions
def _artifact(conn, exec_id: int, inc: dict, kind: str, payload: dict) -> int:
    a = _one(conn, "INSERT INTO app.decision_artifacts (execution_id, incident_id, kind, payload) VALUES (%s,%s,%s,%s) RETURNING artifact_id",
             (exec_id, inc["incident_id"], kind, Jsonb(payload)))
    return a["artifact_id"]


def _h_target_list(conn, inc, strategy, exec_id):
    ev = inc["evidence"] or {}
    ids = ev.get("target_customer_ids") or []
    if not ids:
        raise DecisionError(422, "incident has no target customers", "no_targets")
    aid = _artifact(conn, exec_id, inc, "target_list", {"customer_ids": ids, "action": strategy["title"], "segments": ev.get("segments"),
                                                         "note": "internal target list; nothing was sent to customers"})
    return {"artifact_ids": [aid], "customers": len(ids)}


def _h_recommendation(conn, inc, strategy, exec_id):
    ev = inc["evidence"] or {}
    rec = ev.get("recommendation") or {"summary": inc["title"], "evidence": ev}
    aid = _artifact(conn, exec_id, inc, "recommendation", {"action": strategy["title"], "recommendation": rec, "applied": False,
                                                            "note": "internal record; no price or catalogue was changed"})
    return {"artifact_ids": [aid]}


def _h_notification(conn, inc, strategy, exec_id):
    aid = _artifact(conn, exec_id, inc, "notification",
                    {"channel": "internal", "recipients": ["managers"], "subject": f"[{inc['severity']}] {inc['title']}",
                     "body": f"{strategy['title']}. {strategy['description'] or ''}", "incident_id": inc["incident_id"]})
    return {"artifact_ids": [aid], "queued": True}


def _h_task(conn, inc, strategy, exec_id):
    aid = _artifact(conn, exec_id, inc, "investigation_task",
                    {"task": strategy["title"], "details": strategy["description"], "incident_id": inc["incident_id"],
                     "evidence": inc["evidence"]})
    return {"artifact_ids": [aid]}


ACTIONS = {"retention_target_list": _h_target_list, "pricing_recommendation": _h_recommendation,
           "notification": _h_notification, "investigation_task": _h_task}


def sweep_stale_executions() -> int:
    """A 'running' execution whose worker vanished has an unknown outcome. It is marked unknown, never re-run."""
    rows = db.fetch_all("""UPDATE app.action_executions SET state = 'unknown', finished_at = now(),
                               error = 'worker stopped before reporting a result; outcome unknown'
                           WHERE state = 'running' AND started_at < now() - make_interval(mins => %s)
                           RETURNING execution_id, incident_id""", (STALE_RUNNING_MINUTES,))
    for r in rows:
        db.execute("""INSERT INTO app.incident_events (incident_id, event_type, actor, note, payload)
                      VALUES (%s, 'execution', 'system', 'execution state unknown', %s)""",
                   (r["incident_id"], Jsonb({"execution_id": r["execution_id"], "state": "unknown"})))
    return len(rows)


def _execution_view(execution_id: int) -> dict:
    ex = jo(db.fetch_one("SELECT * FROM app.action_executions WHERE execution_id = %s", (execution_id,)))
    ex["auto_retry"] = False          # an execution is never retried automatically
    if ex["state"] == "unknown":
        ex["manual_action_required"] = ("The outcome is unknown. Check whether the effect happened, then reconcile with "
                                        "POST /executions/{id}/resolve. It will not be re-run automatically.")
    return ex


def execute(approval_id: int, idempotency_key: str, actor: str, via: str | None = None) -> tuple[dict, bool]:
    """Run the approved action once. Returns (execution, created)."""
    sweep_stale_executions()
    with db.app_conn() as conn, conn.transaction():
        a, inc = _lock_approval(conn, approval_id)          # lock order everywhere: incident, then approval
        by_key = _one(conn, "SELECT * FROM app.action_executions WHERE idempotency_key = %s", (idempotency_key,))
        if by_key and by_key["approval_id"] != approval_id:
            raise DecisionError(409, "idempotency key already used for a different approval", "idempotency_conflict")
        existing = by_key or _one(conn, "SELECT * FROM app.action_executions WHERE approval_id = %s", (approval_id,))
        if existing:
            return _execution_view(existing["execution_id"]), False
        if a["status"] != "approved":
            raise DecisionError(409, f"Only an approved request can be executed (this one is {a['status']})", "not_approved")
        st = _one(conn, "SELECT * FROM app.recovery_strategies WHERE strategy_id = %s", (a["strategy_id"],))
        ex = _one(conn, """INSERT INTO app.action_executions (approval_id, incident_id, strategy_id, action_type, idempotency_key,
                               state, requested_by, started_at) VALUES (%s,%s,%s,%s,%s,'running',%s, now()) RETURNING *""",
                  (approval_id, a["incident_id"], a["strategy_id"], st["action_type"], idempotency_key, actor))
        _move(conn, inc, "executing", actor, "execution started", {"execution_id": ex["execution_id"]})
        _event(conn, inc["incident_id"], "execution", actor, note="started",
               payload={"execution_id": ex["execution_id"], "state": "running", **({"via": via} if via else {})})
    # The action runs in its own transaction: artifacts and the success state commit together, or nothing does.
    exec_id, state, err = ex["execution_id"], None, None
    try:
        with db.app_conn() as conn:
            tx = conn.transaction()
            tx.__enter__()
            try:
                inc_now = _lock_incident(conn, a["incident_id"])
                result = ACTIONS[st["action_type"]](conn, inc_now, st, exec_id)
                _one(conn, """UPDATE app.action_executions SET state = 'succeeded', result = %s, finished_at = now()
                              WHERE execution_id = %s AND state = 'running' RETURNING execution_id""", (Jsonb(result), exec_id))
                _move(conn, inc_now, "monitoring", actor, "execution succeeded", {"execution_id": exec_id})
                _event(conn, a["incident_id"], "execution", actor, note="succeeded",
                       payload={"execution_id": exec_id, "state": "succeeded", "result": result})
            except BaseException as exc:      # a definite failure inside the transaction: roll everything back
                tx.__exit__(type(exc), exc, exc.__traceback__)
                raise
            try:
                tx.__exit__(None, None, None)  # commit: if THIS fails we cannot know whether it was applied
            except Exception as exc:  # noqa: BLE001
                raise ExecutionUnknown(f"commit outcome unknown: {type(exc).__name__}") from exc
        state = "succeeded"
    except ExecutionUnknown as exc:
        state, err = "unknown", redact_text(str(exc), 200)
    except DecisionError as exc:
        state, err = "failed", redact_text(exc.message, 300)
    except Exception as exc:  # noqa: BLE001
        log.exception("execution %s failed", exec_id)
        state, err = "failed", type(exc).__name__          # no raw message or stack trace is stored or returned
    if state in ("failed", "unknown"):
        with db.app_conn() as conn, conn.transaction():
            _one(conn, "UPDATE app.action_executions SET state = %s, error = %s, finished_at = now() WHERE execution_id = %s RETURNING execution_id",
                 (state, err, exec_id))
            inc2 = _lock_incident(conn, a["incident_id"])
            if state == "failed":
                _move(conn, inc2, "failed", actor, f"execution failed: {err}", {"execution_id": exec_id})
            _event(conn, a["incident_id"], "execution", actor, note=state, payload={"execution_id": exec_id, "state": state, "error": err})
    return _execution_view(exec_id), True


def resolve_execution(execution_id: int, state: str, actor: str, note: str | None) -> dict:
    """A manager reconciles an 'unknown' execution after checking what really happened."""
    with db.app_conn() as conn, conn.transaction():
        ex = _one(conn, "SELECT * FROM app.action_executions WHERE execution_id = %s FOR UPDATE", (execution_id,))
        if not ex:
            raise DecisionError(404, "Execution not found", "not_found")
        if ex["state"] != "unknown":
            raise DecisionError(409, f"Only unknown executions can be reconciled (this one is {ex['state']})", "not_unknown")
        inc = _lock_incident(conn, ex["incident_id"])
        _one(conn, "UPDATE app.action_executions SET state = %s, error = coalesce(error, '') || %s WHERE execution_id = %s RETURNING execution_id",
             (state, f" | reconciled by {actor}: {note or ''}", execution_id))
        _move(conn, inc, "monitoring" if state == "succeeded" else "failed", actor, f"reconciled unknown execution as {state}")
        _event(conn, ex["incident_id"], "execution", actor, note=f"reconciled as {state}",
               payload={"execution_id": execution_id, "state": state})
    return _execution_view(execution_id)


def list_executions(incident_id: int | None = None, limit: int = 50) -> dict:
    sweep_stale_executions()
    rows = db.fetch_all("""SELECT * FROM app.action_executions WHERE (%s::bigint IS NULL OR incident_id = %s)
                           ORDER BY execution_id DESC LIMIT %s""", (incident_id, incident_id, limit))
    return {"total": len(rows), "items": jr(rows)}


def get_execution(execution_id: int) -> dict:
    sweep_stale_executions()
    if not db.fetch_one("SELECT 1 FROM app.action_executions WHERE execution_id = %s", (execution_id,)):
        raise DecisionError(404, "Execution not found", "not_found")
    return _execution_view(execution_id)


# ------------------------------------------------------------------ outcomes
def record_outcome(incident_id: int, execution_id: int | None, as_of: dt.date, metric: str, *, baseline, expected, actual,
                   control_actual, unit: str, explanation: str, details: dict, simulated: bool = True) -> None:
    with db.app_conn() as conn, conn.transaction():
        _one(conn, """INSERT INTO app.business_outcomes (incident_id, execution_id, as_of, metric, baseline, expected, actual,
                          control_actual, unit, simulated, explanation, details)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                      ON CONFLICT (incident_id, metric) DO UPDATE SET baseline = EXCLUDED.baseline, expected = EXCLUDED.expected,
                          actual = EXCLUDED.actual, control_actual = EXCLUDED.control_actual, details = EXCLUDED.details
                      RETURNING outcome_id""",
             (incident_id, execution_id, as_of, metric, baseline, expected, actual, control_actual, unit, simulated, explanation,
              Jsonb(details)))
        _event(conn, incident_id, "outcome", "system", note=metric,
               payload={"simulated": simulated, "baseline": baseline, "expected": expected, "actual": actual,
                        "control_actual": control_actual})


def list_outcomes(limit: int = 50) -> dict:
    rows = db.fetch_all("""SELECT o.*, i.title AS incident_title, i.incident_type FROM app.business_outcomes o
                           JOIN app.business_incidents i USING (incident_id) ORDER BY o.outcome_id DESC LIMIT %s""", (limit,))
    return {"total": len(rows), "items": jr(rows),
            "note": "Outcomes are labelled simulated: the intervention was not really carried out; the outcome window is real historical data."}
