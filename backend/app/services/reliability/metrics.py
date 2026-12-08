"""Reliability metrics computed from stored events only."""
from __future__ import annotations

from app.core import db
from app.services.reliability import dlq, store


def compute(days: int = 7, include_injected: bool = False) -> dict:
    inj = "" if include_injected else "AND NOT injected"
    ev = db.fetch_one(f"""
        SELECT count(*) AS events, coalesce(sum(occurrences), 0) AS occurrences,
               count(*) FILTER (WHERE status IN ('recovered', 'resolved')) AS recovered,
               count(*) FILTER (WHERE status IN ('open', 'dead_lettered')) AS unresolved,
               avg(extract(epoch FROM (detected_at - occurred_at))) AS mttd_s,
               count(*) FILTER (WHERE detected_at IS NOT NULL) AS mttd_n,
               avg(extract(epoch FROM (coalesce(recovered_at, resolved_at) - detected_at)))
                   FILTER (WHERE status IN ('recovered', 'resolved')) AS mttr_s
        FROM app.error_events WHERE created_at >= now() - make_interval(days => %s) {inj}""", (days,))
    rt = db.fetch_one(f"""
        WITH seq AS (SELECT correlation_id, bool_or(outcome = 'success') AS ok FROM app.retry_attempts
                     WHERE created_at >= now() - make_interval(days => %s) {inj}
                     GROUP BY correlation_id HAVING count(*) FILTER (WHERE outcome IN ('failed', 'success')) > 0)
        SELECT count(*) AS sequences, count(*) FILTER (WHERE ok) AS succeeded FROM seq""", (days,))
    av = db.fetch_all("""SELECT service, count(*) AS checks, count(*) FILTER (WHERE status = 'healthy') AS healthy,
                                count(*) FILTER (WHERE status = 'degraded') AS degraded,
                                count(*) FILTER (WHERE status = 'down') AS down
                         FROM app.service_health WHERE checked_at >= now() - make_interval(days => %s) GROUP BY service ORDER BY service""", (days,))
    trend = db.fetch_all(f"""SELECT date_trunc('day', created_at)::date AS day, count(*) AS events,
                                    count(*) FILTER (WHERE status IN ('recovered', 'resolved')) AS recovered
                             FROM app.error_events WHERE created_at >= now() - make_interval(days => %s) {inj}
                             GROUP BY 1 ORDER BY 1""", (days,))
    by_cat = db.fetch_all(f"""SELECT category, count(*) AS events FROM app.error_events
                              WHERE created_at >= now() - make_interval(days => %s) {inj} GROUP BY 1 ORDER BY 2 DESC""", (days,))
    closed = int(ev["recovered"]) + int(ev["unresolved"])
    return {
        "window_days": days, "includes_injected": include_injected,
        "total_events": int(ev["events"]), "total_occurrences": int(ev["occurrences"]),
        "recovered": int(ev["recovered"]), "unresolved": int(ev["unresolved"]),
        "recovery_success_rate": round(int(ev["recovered"]) / closed, 4) if closed else None,
        "mttd_s": round(float(ev["mttd_s"]), 3) if ev["mttd_s"] is not None else None,
        "mttd_note": "detected_at - occurred_at; in-process errors are detected when they happen (about 0 s), reported ones carry the reporter's lag",
        "mttr_s": round(float(ev["mttr_s"]), 3) if ev["mttr_s"] is not None else None,
        "retry_success_rate": round(int(rt["succeeded"]) / int(rt["sequences"]), 4) if rt["sequences"] else None,
        "retry_sequences": int(rt["sequences"]),
        "dlq_size": dlq.size(),
        "availability": {r["service"]: {"checks": int(r["checks"]), "availability": round(int(r["healthy"]) / int(r["checks"]), 4),
                                         "degraded": int(r["degraded"]), "down": int(r["down"])} for r in av},
        "trend_by_day": store.to_json(trend), "by_category": store.to_json(by_cat),
    }
