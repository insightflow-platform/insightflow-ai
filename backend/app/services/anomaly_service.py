"""Anomaly alerts: detection runs, persistence (deduplicated by alert_key) and explanations."""
from __future__ import annotations

import datetime as dt
import json

import pandas as pd
from psycopg.types.json import Jsonb

from app.core import db
from app.core.config import get_settings
from app.ml import anomaly as A
from app.services import llm

EXPLAIN_SYSTEM = (
    "You are a retail data analyst writing an incident note for managers. Use ONLY the facts given. "
    "Structure: 1) What was observed (numbers, date, scope). 2) What the data shows drove it (the listed contributors). "
    "3) Possible causes - clearly labelled as hypotheses to verify, never as facts. 4) One or two concrete checks. "
    "Under 120 words. Plain language. If a calendar event is listed, mention it."
)


def alert_key(metric: str, scope: str, day: dt.date, test: str | bool | None = None) -> str:
    """Dedup key 'metric|scope|date'. Simulated alerts get 'TEST|<scenario>|' so they never collide with real ones."""
    prefix = f"TEST|{test}|" if isinstance(test, str) and test else ("TEST|" if test else "")
    return f"{prefix}{metric}|{scope}|{day.isoformat()}"


def template_explanation(a: dict) -> str:
    drv = a.get("drivers") or {}
    lines = [a.get("facts") or ""]
    tops = []
    for dim in ("customer", "product", "country"):
        if drv.get(dim):
            tops.append(f"{dim} {drv[dim][0]['segment']}")
    if tops:
        lines.append("The data points to " + ", ".join(tops) + " as the main contributors.")
    if a["direction"] == "drop":
        lines.append("Possible causes (to verify): fewer large wholesale orders, a stock or website problem, or normal "
                     "volatility. Check: order intake logs and whether top customers ordered as usual.")
    else:
        lines.append("Possible causes (to verify): one or more unusually large orders, a promotion, or seasonal "
                     "stock-up. Check: whether the large orders were later cancelled.")
    return " ".join(x for x in lines if x)


def explain(a: dict) -> str:
    if not llm.available():
        return template_explanation(a)
    payload = {k: a.get(k) for k in ("alert_date", "metric", "scope", "direction", "observed", "expected",
                                      "deviation_pct", "robust_z", "known_event", "facts")}
    payload["drivers"] = a.get("drivers")
    try:
        return llm.complete_text(EXPLAIN_SYSTEM, json.dumps(payload, default=str))
    except llm.LLMUnavailable:
        return template_explanation(a)


def _enrich(row: dict, iso: pd.Series | None, test: bool = False) -> dict:
    day = row["alert_date"]
    a = dict(row)
    a["anomaly_type"] = f"{row['metric']}_{row['direction']}"
    a["known_event"] = None if test else A.known_event(day)
    a["drivers"] = {"note": "synthetic test injection, no real drivers"} if test else A.drivers(day, row["scope"], row["metric"], row["expected"], row["direction"])
    a["anomaly_score"] = float(iso.get(pd.Timestamp(day), 0.0)) if iso is not None else None
    a["facts"] = ("[TEST DATA] " if test else "") + A.facts_text(a, a["drivers"] if not test else {}, a["known_event"])
    return a


def persist(alerts: list[dict], source: str, test: str | bool | None = None) -> int:
    n = 0
    for a in alerts:
        n += db.execute(
            """INSERT INTO app.anomaly_alerts (alert_key, alert_date, metric, scope, direction, observed, expected,
                   deviation_pct, robust_z, anomaly_score, severity, known_event, drivers, facts, explanation, source)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (alert_key) DO NOTHING""",
            (alert_key(a["metric"], a["scope"], a["alert_date"], test), a["alert_date"], a["metric"], a["scope"],
             a["direction"], a["observed"], a["expected"], a["deviation_pct"], a["robust_z"], a.get("anomaly_score"),
             a["severity"], a.get("known_event"), Jsonb(a.get("drivers") or {}), a.get("facts"), a.get("explanation"), source))
    return n


def thresholds() -> A.Thresholds:
    s = get_settings()
    return A.Thresholds(min_dev_pct=s.anomaly_min_deviation_pct, min_z=s.anomaly_min_robust_z)


def backfill(explain_alerts: bool = False) -> dict:
    series, closed, last = A.load_series()
    found = A.detect_all(series, closed, thresholds())
    iso = A.isolation_scores(series, closed)
    rows = [_enrich(r, iso) for r in found.to_dict("records")]
    for a in rows:
        a["explanation"] = explain(a) if explain_alerts else template_explanation(a)
    inserted = persist(rows, "backfill")
    return {"detected": len(rows), "inserted": inserted, "last_complete_day": str(last.date())}


def run_daily(day: dt.date | None = None, test_scenario: str | None = None, reset_test: bool = False) -> dict:
    """Detect anomalies for one day (default: last complete day). Returns alerts not yet notified.

    test_scenario 'drop' or 'spike' scales that day's company revenue and orders IN MEMORY
    (x0.25 / x3.0) to demo the alert path; such alerts are keyed 'TEST|<scenario>|...' and labelled.
    reset_test deletes earlier alerts of that scenario first, so the demo can be repeated.
    """
    series, closed, last = A.load_series()
    target = pd.Timestamp(day) if day else last
    if target not in series["company"].index:
        return {"date": str(target.date()), "status": "no_trading", "alerts": [],
                "message": "No trading on this day (weekend, holiday or outside the data range)."}
    test = test_scenario in ("drop", "spike")
    if test:
        f = 0.25 if test_scenario == "drop" else 3.0
        comp = series["company"].copy()
        comp.loc[target, ["revenue", "orders"]] = comp.loc[target, ["revenue", "orders"]] * f
        comp.loc[target, "avg_order_value"] = comp.loc[target, "revenue"] / max(comp.loc[target, "orders"], 1)
        series = {**series, "company": comp}
    found = A.detect_all({k: v[v.index <= target] for k, v in series.items()}, closed, thresholds())
    found = found[found.alert_date == target.date()] if len(found) else found
    iso = A.isolation_scores(series, closed)
    rows = [_enrich(r, iso, test) for r in found.to_dict("records")]
    for a in rows:
        a["explanation"] = None      # n8n's LLM step writes it back; /anomalies/{id}/explain is the fallback
    tag = test_scenario if test else None
    if test and reset_test:
        db.execute("DELETE FROM app.anomaly_alerts WHERE alert_key LIKE %s", (f"TEST|{tag}|%",))
    inserted = persist(rows, "test" if test else "daily_job", tag)
    keys = [alert_key(a["metric"], a["scope"], a["alert_date"], tag) for a in rows]
    pending = db.fetch_all("""SELECT * FROM app.anomaly_alerts WHERE alert_key = ANY(%s) AND notified_at IS NULL
                              ORDER BY abs(robust_z) DESC""", (keys,)) if keys else []
    # dedup: an alert_key is stored once; it is returned until n8n PATCHes it as notified, then never again
    return {"date": str(target.date()), "status": "ok", "test_data": test, "detected": len(rows), "inserted": inserted,
            "pending_notification": len(pending), "alerts": pending}
