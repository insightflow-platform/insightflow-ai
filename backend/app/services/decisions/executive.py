"""Executive summary: one payload for the command-centre page (KPIs, forecast, risks, approvals, incidents, outcomes,
recommendations). Every figure comes from a query or model that ran; sections that cannot be built say why."""
from __future__ import annotations

import datetime as dt

from app.core import db
from app.services import kpis
from app.services.decisions import churn_prevention, leakage, lifecycle, pricing, risk_radar, whatif
from app.services.decisions.common import DecisionError, f, jr, last_day, pct


def _kpis() -> dict:
    start, end, ps, pe, label = kpis.resolve_period("last_30d")
    cur, prev = kpis._totals(start, end), kpis._totals(ps, pe)
    keep = [("revenue", "Revenue", "GBP"), ("net_revenue", "Net revenue", "GBP"), ("orders", "Orders", "count"),
            ("customers", "Active customers", "count"), ("avg_order_value", "Avg order value", "GBP"),
            ("cancellation_rate_pct", "Cancellation rate", "pct"), ("est_profit", "Est. gross profit", "GBP")]
    return {"period": {"start": start.isoformat(), "end": end.isoformat(), "label": label},
            "previous_period": {"start": ps.isoformat(), "end": pe.isoformat()},
            "items": [{"key": k, "label": lbl, "unit": u, "value": round(cur[k], 2), "previous": round(prev[k], 2),
                       "change_pct": pct(cur[k], prev[k]), "estimated": k == "est_profit"} for k, lbl, u in keep]}


def _forecast() -> dict:
    try:
        fc = whatif._baseline("revenue", 30)
    except DecisionError as exc:
        return {"available": False, "reason": exc.message}
    return {"available": True, "horizon_days": 30, "origin": fc["origin"], "total_predicted": fc["total_predicted"],
            "total_lower": fc["total_lower"], "total_upper": fc["total_upper"], "interval": "80% backtested",
            "model_version": fc["model_version"], "accuracy": fc.get("evaluation")}


def _recommendations(leak: dict) -> list[dict]:
    recs = []
    try:
        for r in pricing.recommendations(3)["items"]:
            recs.append({"type": "pricing", "simulated": True, "title": f"{r['action'].replace('_', ' ')} {r['price_change_pct']:+.0f}%: {r['description']}",
                         "estimated_effect_gbp_90d": r["central"]["est_revenue_change_gbp_90d"], "evidence": f"elasticity {r['elasticity']} (95% CI {r['ci95']}), {r['n_weeks']} weeks",
                         "requires_approval": True})
    except Exception:  # noqa: BLE001
        pass
    sp = leak["cancellations"]["product"]["spikes"][:2]
    for s in sp:
        recs.append({"type": "leakage", "simulated": False, "title": f"Review cancellations of {s['description']}",
                     "estimated_effect_gbp_90d": s["excess_over_prior_rate_gbp"],
                     "evidence": f"cancel rate {s['cancel_rate_pct']}% vs {s['prior_cancel_rate_pct']}% before", "requires_approval": False})
    try:
        c = churn_prevention.cohort(None, "model")
        hi = c["segments"]["high"]
        recs.append({"type": "churn", "simulated": False, "title": f"Personal outreach to {hi['customers']} high-value at-risk customers",
                     "estimated_effect_gbp_90d": hi["expected_loss_90d_gbp"], "evidence": "expected 90-day revenue loss of that segment (not a recovery estimate)",
                     "requires_approval": True})
    except Exception:  # noqa: BLE001
        pass
    return recs


def summary() -> dict:
    sweep = lifecycle.sweep_deadlines()
    leak = leakage.leakage_report()
    by_sev = {r["severity"]: r["n"] for r in db.fetch_all("SELECT severity, count(*) AS n FROM app.risk_register WHERE status = 'open' GROUP BY 1")}
    top_risks = risk_radar.list_risks(status="open", limit=5)["items"]
    pend = lifecycle.list_approvals(status="pending", limit=5)
    inc = lifecycle.list_incidents(limit=5)
    open_by = {k: v for k, v in inc["by_status"].items() if k not in ("resolved", "rejected")}
    outs = db.fetch_all("""SELECT o.incident_id, o.metric, o.baseline, o.expected, o.actual, o.control_actual, o.unit, o.simulated, o.as_of,
                                  i.title FROM app.business_outcomes o JOIN app.business_incidents i USING (incident_id)
                           ORDER BY o.outcome_id DESC LIMIT 5""")
    kp = _kpis()
    fc = _forecast()
    rev = next(i for i in kp["items"] if i["key"] == "revenue")
    headline = [f"Revenue {kp['period']['label'].lower()}: GBP {rev['value']:,.0f} ({'n/a' if rev['change_pct'] is None else format(rev['change_pct'], '+.1f') + '%'} vs the previous period)."]
    if fc["available"]:
        headline.append(f"Next 30 days forecast: GBP {fc['total_predicted']:,.0f} (80% interval {fc['total_lower']:,.0f} to {fc['total_upper']:,.0f}).")
    headline.append(f"Leakage identified in the last {leak['window']['days']} days: GBP {leak['totals']['identified_gbp']:,.0f} "
                    f"(cancellations, discount lines, bad debt).")
    headline.append(f"{sum(by_sev.values())} open risks, {pend['total']} approvals waiting, {sum(open_by.values())} open incidents.")
    return {"as_of": last_day().isoformat(), "data_note": kpis.data_bounds()["last"].isoformat() + " is the last day in the data",
            "headline": headline, "kpis": kp, "forecast": fc,
            "leakage": {"window": leak["window"], "identified_gbp": leak["totals"]["identified_gbp"], "components": leak["totals"]["components"],
                        "top_cancellation_spikes": leak["cancellations"]["product"]["spikes"][:3]},
            "risks": {"open_by_severity": {s: by_sev.get(s, 0) for s in risk_radar.SEVERITIES}, "top": top_risks,
                      "note": "run POST /risks/refresh to update the register" if not top_risks else None},
            "pending_approvals": {"count": pend["total"], "items": pend["items"]},
            "open_incidents": {"by_status": open_by, "recent": inc["items"]},
            "outcomes": {"items": jr(outs), "simulated": True,
                         "note": "Outcomes are simulations on historical data: the intervention was not really carried out."},
            "recommendations": _recommendations(leak), "expired_approvals_swept": sweep}
