"""Risk radar: one deduplicated risk register fed by leakage, churn, forecast, anomalies, data quality and operations.

Fields: severity (low..critical), likelihood (0..1, with its basis stated in evidence), confidence (0..1 or null),
impact_gbp (null + impact_note where the data cannot support a figure). Refresh upserts by dedup_key; an automatic
risk that no longer shows up is marked resolved; a resolved one that comes back is reopened.
"""
from __future__ import annotations

import datetime as dt

from psycopg.types.json import Jsonb

from app.core import db
from app.ml import artifacts
from app.services import kpis
from app.services.decisions import churn_prevention, leakage, whatif
from app.services.decisions.common import DecisionError, f, jr, last_day

SEVERITIES = ["critical", "high", "medium", "low"]
LIKELIHOOD_BUCKETS = ["low", "medium", "high"]
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}


def severity_from_gbp(v: float | None, default: str = "medium") -> str:
    if v is None:
        return default
    return "critical" if v >= 20000 else "high" if v >= 5000 else "medium" if v >= 1000 else "low"


def bucket(likelihood: float) -> str:
    return "low" if likelihood < 0.34 else "medium" if likelihood < 0.67 else "high"


def _leakage_risks() -> list[dict]:
    rep = leakage.leakage_report()
    out = []
    for p in rep["cancellations"]["product"]["spikes"][:5]:
        imp = p["excess_over_prior_rate_gbp"]
        out.append({"dedup_key": f"leakage:cancellations:{p['stock_code']}", "category": "leakage",
                    "title": f"Cancellation spike: {p['description'] or p['stock_code']}",
                    "description": f"Cancel rate {p['cancel_rate_pct']}% vs {p['prior_cancel_rate_pct']}% in the prior {rep['window']['days']} days.",
                    "severity": severity_from_gbp(imp), "likelihood": 0.8, "confidence": round(min(1.0, p["cancelled_lines"] / 20), 2),
                    "impact_gbp": imp, "impact_note": "cancelled value above the prior-period rate (gross)",
                    "evidence": {"likelihood_basis": "spike observed in the current window; assumed to persist", "item": p}})
    d = rep["discounts"]["current"]
    if d["discount_value_gbp"] > 0:
        out.append({"dedup_key": "leakage:discount_lines", "category": "leakage", "title": "Discount lines in the last 90 days",
                    "description": f"{d['lines']} discount lines on {d['invoices']} invoices.", "severity": severity_from_gbp(d["discount_value_gbp"], "low"),
                    "likelihood": 0.9, "confidence": 0.9, "impact_gbp": d["discount_value_gbp"],
                    "impact_note": "value of discount-coded lines; other price cuts are not visible in the data",
                    "evidence": {"likelihood_basis": "discount lines occur in every recent window", "discounts": rep["discounts"]}})
    dec = rep["declining_products"]
    if dec["products_in_decline"]:
        top = dec["top"]
        nonseasonal = [t for t in top if t.get("seasonal_pattern_likely") is False]
        out.append({"dedup_key": "leakage:declining_products", "category": "leakage",
                    "title": f"{dec['products_in_decline']} products with revenue down {abs(dec['threshold_pct']):.0f}%+ vs the prior window",
                    "description": f"Revenue lost vs the prior window: GBP {dec['revenue_lost_vs_prior_gbp']:,.0f} (not a confirmed loss).",
                    "severity": "medium", "likelihood": 0.6, "confidence": round(len(nonseasonal) / len(top), 2) if top else None,
                    "impact_gbp": None, "impact_note": dec["impact_note"],
                    "evidence": {"likelihood_basis": "decline already observed; share that is not explained by last year's pattern sets the confidence",
                                 "top": top[:5]}})
    return out


def _churn_risk() -> list[dict]:
    c = churn_prevention.cohort(None, "model")
    rows = c["rows"]
    if not rows:
        return []
    loss = sum(r["expected_loss_90d"] for r in rows)
    meta = artifacts.load_meta("churn") or {}
    auc = ((meta.get("evaluation") or {}).get("test") or {}).get("xgboost", {}).get("roc_auc")
    mean_p = sum(r["p"] for r in rows) / len(rows)
    return [{"dedup_key": "churn:portfolio", "category": "churn", "title": f"{len(rows):,} customers flagged high churn risk",
             "description": f"Expected revenue loss over 90 days GBP {loss:,.0f} (probability x trailing-year run-rate).",
             "severity": severity_from_gbp(loss, "high"), "likelihood": round(mean_p, 3), "confidence": None if auc is None else round(float(auc), 3),
             "impact_gbp": round(loss, 2), "impact_note": "sum of churn probability x trailing-365-day revenue x 90/365 over flagged customers",
             "evidence": {"likelihood_basis": "mean churn probability of the flagged customers", "confidence_basis": "out-of-time ROC-AUC of the churn model",
                          "snapshot": c["selection"]["snapshot_date"], "segments": c["segments"]}}]


def _forecast_risk() -> list[dict]:
    fc = whatif._baseline("revenue", 30)
    start = dt.date.fromisoformat(fc["daily"][0]["date"])
    end = dt.date.fromisoformat(fc["daily"][-1]["date"])
    yr = dt.timedelta(days=364)
    ly = db.fetch_one("SELECT coalesce(sum(revenue), 0) AS v FROM analytics.daily_kpis WHERE kpi_date BETWEEN %s AND %s", (start - yr, end - yr))
    ly_v = float(ly["v"])
    pred, lo, hi = fc["total_predicted"], fc["total_lower"], fc["total_upper"]
    if ly_v <= 0 or pred >= ly_v * 0.9:
        return []
    err = ((fc.get("evaluation") or {}).get("total_30d_abs_pct_error") or {}).get("xgboost")
    return [{"dedup_key": "forecast:next_30d_below_last_year", "category": "forecast",
             "title": "Next 30 days forecast below the same period last year",
             "description": f"Forecast GBP {pred:,.0f} (80% interval {lo:,.0f}-{hi:,.0f}) vs GBP {ly_v:,.0f} in {start - yr} to {end - yr}.",
             "severity": severity_from_gbp(ly_v - pred, "medium"), "likelihood": 0.85 if hi < ly_v else 0.6,
             "confidence": None if err is None else round(1 - err / 100, 3), "impact_gbp": round(ly_v - pred, 2),
             "impact_note": "gap between the forecast and last year's actual for the same dates (a forecast, not a realised loss)",
             "evidence": {"likelihood_basis": "0.85 when the whole 80% interval is below last year, else 0.6",
                          "confidence_basis": "1 - backtested 30-day total error of the forecast model", "forecast_total": pred,
                          "interval": [lo, hi], "last_year_actual": ly_v, "model_version": fc.get("model_version")}}]


def _anomaly_risks() -> list[dict]:
    end = kpis.data_bounds()["last"]
    rows = db.fetch_all(
        """SELECT * FROM app.anomaly_alerts WHERE status = 'open' AND alert_key NOT LIKE 'TEST|%%' AND alert_date > %s - 30
           ORDER BY abs(robust_z) DESC NULLS LAST LIMIT 10""", (end,))
    out = []
    for a in rows:
        gap = None
        if a["metric"] == "revenue" and a["direction"] == "drop" and a["expected"] is not None and a["observed"] is not None:
            gap = round(float(a["expected"]) - float(a["observed"]), 2)
        z = abs(a["robust_z"] or 0)
        out.append({"dedup_key": f"anomaly:{a['alert_key']}", "category": "anomaly",
                    "title": f"{a['metric']} {a['direction']} on {a['alert_date']} ({a['scope']})",
                    "description": a["facts"], "severity": a["severity"], "likelihood": round(min(1.0, z / 6), 2), "confidence": None,
                    "impact_gbp": gap, "impact_note": "expected minus observed revenue on the day" if gap is not None
                    else "impact in GBP is only stated for revenue drops",
                    "evidence": {"likelihood_basis": "|robust z| / 6, capped at 1: strength of the evidence that this was not normal volatility",
                                 "alert_id": a["alert_id"], "robust_z": a["robust_z"], "known_event": a["known_event"]}})
    return out


def _quality_risks() -> list[dict]:
    end = kpis.data_bounds()["last"]
    r = db.fetch_one("""SELECT sum(revenue) FILTER (WHERE customer_id IS NULL) AS guest, sum(revenue) AS total FROM analytics.sales
                        WHERE invoice_date > %s - 90""", (end,))
    total = float(r["total"] or 0)
    share = float(r["guest"] or 0) / total if total else 0.0
    if share < 0.10:
        return []
    return [{"dedup_key": "data_quality:guest_checkout", "category": "data_quality",
             "title": f"{share:.0%} of revenue has no customer id", "description": "Guest checkouts cannot be linked to a customer, so churn "
             "and lifetime-value analysis cannot cover them.", "severity": "medium" if share >= 0.25 else "low", "likelihood": 1.0,
             "confidence": 1.0, "impact_gbp": None, "impact_note": "a data limitation, not a loss",
             "evidence": {"likelihood_basis": "measured fact in the last 90 days", "guest_share": round(share, 4)}}]


def _ops_risks() -> list[dict]:
    r = db.fetch_one("""SELECT count(*) AS runs, count(*) FILTER (WHERE status = 'error') AS errors FROM app.automation_runs
                        WHERE created_at > now() - interval '30 days'""")
    if not r["runs"] or not r["errors"]:
        return []
    rate = r["errors"] / r["runs"]
    return [{"dedup_key": "operations:automation_failures", "category": "operations",
             "title": f"{r['errors']} of {r['runs']} automation runs failed in the last 30 days", "description": "From app.automation_runs.",
             "severity": "high" if rate >= 0.2 else "medium" if rate >= 0.05 else "low", "likelihood": round(rate, 3), "confidence": 1.0,
             "impact_gbp": None, "impact_note": "no GBP value is recorded for a failed run",
             "evidence": {"likelihood_basis": "failure rate over the last 30 days", "runs": r["runs"], "errors": r["errors"]}}]


def refresh() -> dict:
    cands: list[dict] = []
    errors = []
    for name, fn in (("leakage", _leakage_risks), ("churn", _churn_risk), ("forecast", _forecast_risk), ("anomaly", _anomaly_risks),
                     ("data_quality", _quality_risks), ("operations", _ops_risks)):
        try:
            cands += fn()
        except DecisionError as exc:
            errors.append({"source": name, "error": exc.message})
        except Exception as exc:  # noqa: BLE001  (one failing source must not hide the others)
            errors.append({"source": name, "error": type(exc).__name__})
    created = updated = 0
    for c in cands:
        row = db.fetch_one(
            """INSERT INTO app.risk_register (dedup_key, category, title, description, severity, likelihood, confidence, impact_gbp,
                   impact_note, evidence) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (dedup_key) DO UPDATE SET title = EXCLUDED.title, description = EXCLUDED.description,
                   severity = EXCLUDED.severity, likelihood = EXCLUDED.likelihood, confidence = EXCLUDED.confidence,
                   impact_gbp = EXCLUDED.impact_gbp, impact_note = EXCLUDED.impact_note, evidence = EXCLUDED.evidence,
                   last_seen = now(), status = CASE WHEN app.risk_register.status = 'resolved' THEN 'open' ELSE app.risk_register.status END
               RETURNING (xmax = 0) AS inserted""",
            (c["dedup_key"], c["category"], c["title"], c["description"], c["severity"], c["likelihood"], c["confidence"], c["impact_gbp"],
             c["impact_note"], Jsonb(c["evidence"])))
        created += bool(row["inserted"])
        updated += not row["inserted"]
    failed_sources = {e["source"] for e in errors}
    resolved = 0
    if not failed_sources:      # only auto-resolve when every source answered, otherwise a failure would close real risks
        resolved = db.execute("UPDATE app.risk_register SET status = 'resolved' WHERE source = 'auto' AND status = 'open' AND dedup_key <> ALL(%s)",
                              ([c["dedup_key"] for c in cands],))
    return {"candidates": len(cands), "created": created, "updated": updated, "auto_resolved": resolved, "source_errors": errors,
            "open_risks": db.fetch_one("SELECT count(*) AS n FROM app.risk_register WHERE status = 'open'")["n"]}


def list_risks(status: str | None = None, category: str | None = None, severity: str | None = None, limit: int = 50) -> dict:
    where, params = [], []
    for col, v in (("status", status), ("category", category), ("severity", severity)):
        if v:
            where.append(f"{col} = %s")
            params.append(v)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    rows = db.fetch_all(
        f"""SELECT * FROM app.risk_register {w}
            ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                     impact_gbp DESC NULLS LAST, risk_id LIMIT %s""", (*params, limit))
    total_imp = db.fetch_one(f"SELECT sum(impact_gbp) AS s, count(*) AS n FROM app.risk_register {w}", params)
    return {"total": total_imp["n"], "known_impact_gbp": f(total_imp["s"]), "items": jr(rows),
            "note": "impact_gbp is null where the data cannot support a figure; the total sums only known impacts and risks can overlap."}


def set_status(risk_id: int, status: str) -> dict:
    row = db.fetch_one("UPDATE app.risk_register SET status = %s WHERE risk_id = %s RETURNING *", (status, risk_id))
    if not row:
        raise DecisionError(404, "Risk not found", "not_found")
    return jr([row])[0]


def heatmap() -> dict:
    rows = db.fetch_all("SELECT risk_id, title, severity, likelihood, impact_gbp FROM app.risk_register WHERE status IN ('open', 'mitigating')")
    cells = {s: {b: {"count": 0, "known_impact_gbp": 0.0, "risk_ids": []} for b in LIKELIHOOD_BUCKETS} for s in SEVERITIES}
    for r in rows:
        c = cells[r["severity"]][bucket(r["likelihood"])]
        c["count"] += 1
        c["known_impact_gbp"] = round(c["known_impact_gbp"] + (float(r["impact_gbp"]) if r["impact_gbp"] is not None else 0.0), 2)
        c["risk_ids"].append(r["risk_id"])
    return {"severities": SEVERITIES, "likelihood_buckets": LIKELIHOOD_BUCKETS,
            "bucket_definition": "low < 0.34 <= medium < 0.67 <= high", "total_risks": len(rows), "cells": cells,
            "matrix": [[cells[s][b]["count"] for b in LIKELIHOOD_BUCKETS] for s in SEVERITIES]}
