"""Churn prevention: segment at-risk customers by value, name the top accounts, recommend a retention action per
segment, and open an incident with an approval request. Customers are identified by customer_id only (no personal data).

Cohort selection (as_of = the data date the decision is made on):
  model  customers the churn model scores 'risk' at the latest snapshot <= as_of. Used only when the model's training
         labels end on or before as_of; otherwise the scores for that date were produced by a model that had already
         seen what happened next, so using them would leak the future.
  rule   transparent rule from data up to as_of only: >= 2 order days, last order at least max(45, 1.5 x usual gap) days
         ago, and not older than 270 days. Has no probability, so its GBP impact is not estimated (impact null + reason).
"""
from __future__ import annotations

import datetime as dt

from app.core import db
from app.services.cache import ttl_cache
from app.ml import artifacts
from app.services.decisions import lifecycle
from app.services.decisions.common import DecisionError, data_end, f, jr

HIGH_GBP, MID_GBP = 2500.0, 500.0          # trailing-365-day revenue tiers
MIN_GAP_DAYS, GAP_MULT, MAX_RECENCY = 45, 1.5, 270
HORIZON = 90
TARGET_CAP = 500
ACTIONS = {
    "high": "Personal outreach by an account manager: ask what changed, offer a call or a sample range.",
    "mid": "Targeted win-back offer or new-arrivals mailing with a time-limited incentive.",
    "low": "Automated reminder email; no incentive (value too low to justify a discount).",
}


def model_leaks(as_of: dt.date) -> dict:
    """Does the stored churn model know the future relative to as_of?"""
    meta = artifacts.load_meta("churn") or {}
    snaps = meta.get("trained_snapshots") or []
    if not snaps:
        return {"leaks": None, "reason": "churn model metadata not available", "model_version": meta.get("version")}
    last_label_end = dt.date.fromisoformat(snaps[-1]) + dt.timedelta(days=HORIZON)
    return {"leaks": last_label_end > as_of, "model_version": meta.get("version"), "last_training_label_date": last_label_end.isoformat(),
            "reason": (f"model training labels run to {last_label_end}, after as_of {as_of}: scores for that date are not out-of-time"
                       if last_label_end > as_of else "model training labels end before as_of")}


def _tier(rev: float) -> str:
    return "high" if rev >= HIGH_GBP else "mid" if rev >= MID_GBP else "low"


@ttl_cache(600)
def _model_cohort(as_of: dt.date) -> tuple[list[dict], dict]:
    rows = db.fetch_all(
        """WITH snap AS (SELECT max(snapshot_date) AS d FROM app.churn_scores WHERE snapshot_date <= %(a)s),
                rev AS (SELECT customer_id, sum(revenue) AS rev365, max(invoice_date) AS last_order FROM analytics.sales
                        WHERE customer_id IS NOT NULL AND invoice_date <= %(a)s AND invoice_date > %(a)s - 365 GROUP BY 1)
           SELECT s.customer_id, s.churn_probability AS p, c.country, coalesce(r.rev365, 0) AS rev365, r.last_order, s.top_drivers,
                  snap.d AS snapshot_date
           FROM app.churn_scores s JOIN snap ON s.snapshot_date = snap.d JOIN core.customers c USING (customer_id)
           LEFT JOIN rev r USING (customer_id) WHERE s.risk_level = 'risk'""", {"a": as_of})
    if not rows:
        raise DecisionError(422, f"no churn scores on or before {as_of}", "no_scores")
    out = [{"customer_id": r["customer_id"], "country": r["country"], "p": float(r["p"]), "rev365": float(r["rev365"]),
            "last_order": r["last_order"].isoformat() if r["last_order"] else None, "drivers": r["top_drivers"]} for r in rows]
    return out, {"method": "model", "snapshot_date": rows[0]["snapshot_date"].isoformat()}


@ttl_cache(600)
def _rule_cohort(as_of: dt.date) -> tuple[list[dict], dict]:
    rows = db.fetch_all(
        """WITH d AS (SELECT customer_id, invoice_date, sum(revenue) AS rev FROM analytics.sales
                      WHERE customer_id IS NOT NULL AND invoice_date <= %(a)s GROUP BY 1, 2),
                g AS (SELECT customer_id, count(*) AS days, min(invoice_date) AS first, max(invoice_date) AS last,
                             sum(rev) FILTER (WHERE invoice_date > %(a)s - 365) AS rev365 FROM d GROUP BY 1)
           SELECT g.customer_id, c.country, g.days, g.last, coalesce(g.rev365, 0) AS rev365,
                  (%(a)s - g.last) AS recency, (g.last - g.first)::float / nullif(g.days - 1, 0) AS gap
           FROM g JOIN core.customers c USING (customer_id)
           WHERE g.days >= 2 AND (%(a)s - g.last) BETWEEN %(minr)s AND %(maxr)s
             AND (%(a)s - g.last) >= %(mult)s * (g.last - g.first)::float / nullif(g.days - 1, 0)""",
        {"a": as_of, "minr": MIN_GAP_DAYS, "maxr": MAX_RECENCY, "mult": GAP_MULT})
    out = [{"customer_id": r["customer_id"], "country": r["country"], "p": None, "rev365": float(r["rev365"]),
            "last_order": r["last"].isoformat(), "drivers": [{"label": "Days since last order vs usual gap",
                                                              "value": f"{r['recency']} days vs {r['gap']:.0f}"}]} for r in rows]
    return out, {"method": "rule",
                 "rule": f">= 2 order days, recency >= max({MIN_GAP_DAYS}, {GAP_MULT} x usual gap) and <= {MAX_RECENCY} days, using data up to {as_of}"}


def cohort(as_of: dt.date | None = None, selection: str = "auto") -> dict:
    """At-risk cohort with segments. selection: auto | model | rule."""
    as_of = as_of or data_end()          # the latest churn snapshot is dated on the last day in the data
    leak = model_leaks(as_of)
    if selection == "auto":
        selection = "rule" if leak["leaks"] else "model"
    if selection == "model" and leak["leaks"]:
        raise DecisionError(422, "model selection is not out-of-time for this as_of date: " + leak["reason"], "model_leaks_future")
    rows, info = (_model_cohort if selection == "model" else _rule_cohort)(as_of)
    rows = [dict(r) for r in rows]          # the loaders are cached: never mutate their rows
    for r in rows:
        r["tier"] = _tier(r["rev365"])
        r["expected_loss_90d"] = None if r["p"] is None else r["p"] * r["rev365"] * HORIZON / 365
        r["exposure_90d"] = r["rev365"] * HORIZON / 365
    segs = {}
    for t in ("high", "mid", "low"):
        m = [r for r in rows if r["tier"] == t]
        segs[t] = {"customers": len(m), "rev365_gbp": round(sum(r["rev365"] for r in m), 2),
                   "run_rate_exposure_90d_gbp": round(sum(r["exposure_90d"] for r in m), 2),
                   "expected_loss_90d_gbp": None if selection == "rule" else round(sum(r["expected_loss_90d"] for r in m), 2),
                   "avg_churn_probability": None if selection == "rule" or not m else round(sum(r["p"] for r in m) / len(m), 3),
                   "recommended_action": ACTIONS[t]}
    return {"as_of": as_of.isoformat(), "selection": {**info, "model_check": leak}, "rows": rows, "segments": segs,
            "tier_definition": f"trailing-365-day revenue: high >= GBP {HIGH_GBP:.0f}, mid >= GBP {MID_GBP:.0f}, low below"}


def run(*, as_of: dt.date | None = None, selection: str = "auto", top_n: int = 10, actor: str,
        idempotency_key: str | None = None, request_approval: bool = True) -> dict:
    c = cohort(as_of, selection)
    rows = c["rows"]
    if not rows:
        raise DecisionError(422, "no at-risk customers found", "empty_cohort")
    method = c["selection"]["method"]
    ranked = sorted(rows, key=lambda r: -(r["expected_loss_90d"] if r["expected_loss_90d"] is not None else r["exposure_90d"]))
    targets = [r["customer_id"] for r in ranked if r["tier"] in ("high", "mid")][:TARGET_CAP] or [r["customer_id"] for r in ranked][:TARGET_CAP]
    loss = None if method == "rule" else round(sum(r["expected_loss_90d"] for r in rows), 2)
    exposure = round(sum(r["exposure_90d"] for r in rows), 2)
    share = len(rows) / max(1, db.fetch_one("SELECT count(DISTINCT customer_id) AS n FROM app.churn_scores WHERE snapshot_date = "
                                            "(SELECT max(snapshot_date) FROM app.churn_scores WHERE snapshot_date <= %s)", (c["as_of"],))["n"])
    sev = "critical" if share > 0.4 else "high" if share > 0.25 else "medium"
    inc, created = lifecycle.create_incident(
        incident_type="churn_risk", title=f"{len(rows):,} customers at risk of churning (as of {c['as_of']})",
        description="At-risk customers segmented by trailing-year value. " + ("Probabilities come from the churn model."
                    if method == "model" else "Selected by a transparent overdue rule (no probability)."),
        severity=sev, source="churn_prevention", dedup_key=f"churn_prevention:{c['as_of']}:{method}", as_of=dt.date.fromisoformat(c["as_of"]),
        scope={"segments": {k: v["customers"] for k, v in c["segments"].items()}},
        evidence={"selection": c["selection"], "segments": c["segments"], "target_customer_ids": targets,
                  "top_accounts": [{k: r[k] for k in ("customer_id", "country", "p", "rev365", "tier")} for r in ranked[:top_n]],
                  "run_rate_exposure_90d_gbp": exposure},
        impact_gbp=loss,
        impact_note=None if loss is not None else "rule-based cohort has no churn probability, so expected loss is not estimated; "
                    f"run-rate exposure of the cohort over 90 days is GBP {exposure:,.0f} (not a loss estimate)", actor=actor)
    strategies = lifecycle.generate_strategies(inc["incident_id"], actor)["items"] if created or inc["status"] in ("detected", "investigating") else []
    approval = None
    if request_approval and inc["status"] in ("detected", "investigating", "escalated"):
        best = strategies[0] if strategies else None
        if best:
            approval, _ = lifecycle.request_approval(incident_id=inc["incident_id"], strategy_id=best["strategy_id"], actor=actor,
                                                     idempotency_key=idempotency_key or f"churn-prevention:{inc['incident_id']}:{best['strategy_key']}",
                                                     rationale=f"Top-ranked strategy (score {best['score']}) for {len(rows):,} at-risk customers")
    elif request_approval:
        approval = (db.fetch_one("SELECT * FROM app.approval_requests WHERE incident_id = %s ORDER BY approval_id DESC LIMIT 1",
                                 (inc["incident_id"],)))
    now = db.fetch_one("SELECT status FROM app.business_incidents WHERE incident_id = %s", (inc["incident_id"],))
    return {"created": created, "incident": inc["incident_id"], "incident_status": now["status"], "as_of": c["as_of"], "selection": c["selection"],
            "customers_at_risk": len(rows), "expected_revenue_loss_90d_gbp": loss, "run_rate_exposure_90d_gbp": exposure,
            "impact_note": inc["impact_note"], "segments": c["segments"], "tier_definition": c["tier_definition"],
            "top_accounts": [{"customer_id": r["customer_id"], "country": r["country"], "tier": r["tier"],
                              "churn_probability": None if r["p"] is None else round(r["p"], 3), "revenue_365d": round(r["rev365"], 2),
                              "last_order": r["last_order"], "drivers": r["drivers"],
                              "recommended_action": ACTIONS[r["tier"]]} for r in ranked[:top_n]],
            "target_list_size": len(targets), "strategies": jr(strategies[:3]), "approval": jr([approval])[0] if approval else None}
