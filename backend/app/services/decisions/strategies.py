"""Candidate recovery strategies per incident type with a transparent weighted score.

score = 100 x ( w_impact * impact_norm + w_cost * (1 - cost) + w_risk * (1 - risk) + w_time * (1 - time) + w_feas * feasibility )
All inputs are 0..1. Every input is returned with its source. The recovery rate (share of the incident's GBP impact the
strategy is expected to win back), cost, risk, time and feasibility are ASSUMPTIONS (expert priors, not measured in this
dataset); only the incident impact in GBP comes from data. Expected GBP = recovery rate x incident impact, null when the
incident has no GBP impact.
"""
from __future__ import annotations

WEIGHTS = {"expected_impact": 0.35, "cost": 0.15, "risk": 0.20, "time": 0.10, "feasibility": 0.20}

# key: (title, description, action_type, recovery_rate, cost, risk, time, feasibility)
CATALOG: dict[str, list[tuple]] = {
    "churn_risk": [
        ("personal_outreach", "Personal outreach to the highest-value at-risk accounts",
         "Account manager contacts the top accounts, asks what changed and offers help. Creates a target list.", "retention_target_list", 0.15, 0.55, 0.15, 0.40, 0.70),
        ("targeted_offer", "Targeted win-back offer",
         "Time-limited offer to at-risk mid-value customers. Creates a target list.", "retention_target_list", 0.12, 0.60, 0.45, 0.30, 0.80),
        ("reminder_campaign", "Automated reminder and new-arrivals mailing",
         "Low-cost reminder to every at-risk customer. Queues an internal notification.", "notification", 0.05, 0.10, 0.10, 0.10, 0.95),
        ("investigate_first", "Investigate drivers before acting",
         "Review the churn drivers (recency, spend trend) per segment first. Creates an investigation task.", "investigation_task", 0.0, 0.10, 0.05, 0.50, 0.95)],
    "cancellation_spike": [
        ("quality_review", "Quality and listing review of the spiking products",
         "Check descriptions, photos, packaging and supplier quality for the top spiking products.", "investigation_task", 0.30, 0.30, 0.10, 0.45, 0.85),
        ("returns_policy", "Tighten returns policy for the affected products",
         "Shorter return window or restocking fee on the affected products. Queues a notification for the policy owner.", "notification", 0.20, 0.35, 0.60, 0.30, 0.60),
        ("supplier_claim", "Claim back from the supplier",
         "Raise a supplier claim for defective batches. Creates an investigation task.", "investigation_task", 0.15, 0.20, 0.20, 0.60, 0.50)],
    "revenue_drop": [
        ("diagnose_segments", "Diagnose the drop by segment first",
         "Use the root-cause decomposition to find the segment that fell. Creates an investigation task.", "investigation_task", 0.10, 0.10, 0.05, 0.30, 0.95),
        ("targeted_promotion", "Targeted promotion to the declining segment",
         "Promotion for the segment that explains most of the drop. Queues a notification.", "notification", 0.25, 0.45, 0.50, 0.30, 0.75)],
    "discount_leakage": [
        ("approval_rule", "Require approval for discount lines above a threshold",
         "Queues a notification to the policy owner.", "notification", 0.40, 0.10, 0.15, 0.20, 0.85),
        ("audit_codes", "Audit discount usage by account",
         "Creates an investigation task.", "investigation_task", 0.20, 0.20, 0.05, 0.40, 0.90)],
    "product_decline": [
        ("refresh_or_clearance", "Refresh or clear the declining products",
         "Price/clearance recommendation record for the declining products.", "pricing_recommendation", 0.20, 0.30, 0.40, 0.30, 0.70),
        ("bundle_promotion", "Bundle with best sellers",
         "Queues a notification to merchandising.", "notification", 0.15, 0.20, 0.25, 0.30, 0.80)],
    "pricing_opportunity": [
        ("price_change_pilot", "Pilot the recommended price change on this product",
         "Creates a pricing recommendation record (nothing is changed automatically).", "pricing_recommendation", 0.50, 0.15, 0.35, 0.20, 0.85),
        ("hold_and_observe", "Hold the price and gather more price variation",
         "Creates an investigation task.", "investigation_task", 0.0, 0.05, 0.05, 0.60, 0.95)],
    "anomaly": [
        ("investigate_anomaly", "Investigate the anomaly", "Creates an investigation task.", "investigation_task", 0.10, 0.10, 0.05, 0.20, 0.95),
        ("notify_owner", "Notify the metric owner", "Queues a notification.", "notification", 0.05, 0.05, 0.05, 0.10, 0.95)],
    "other": [
        ("investigate", "Investigate", "Creates an investigation task.", "investigation_task", 0.10, 0.10, 0.05, 0.30, 0.95)],
}


def build(incident: dict) -> list[dict]:
    """Ranked candidate strategies for an incident (dicts ready to store)."""
    entries = CATALOG.get(incident["incident_type"], CATALOG["other"])
    impact = incident.get("impact_gbp")
    max_rate = max((e[4] for e in entries), default=0.0) or 1.0
    out = []
    for key, title, desc, action, rate, cost, risk, time, feas in entries:
        norm = rate / max_rate
        parts = {"expected_impact": WEIGHTS["expected_impact"] * norm, "cost": WEIGHTS["cost"] * (1 - cost),
                 "risk": WEIGHTS["risk"] * (1 - risk), "time": WEIGHTS["time"] * (1 - time),
                 "feasibility": WEIGHTS["feasibility"] * feas}
        score = round(100 * sum(parts.values()), 2)
        out.append({
            "strategy_key": key, "title": title, "description": desc, "action_type": action, "score": score,
            "expected_gbp": None if impact is None else round(float(impact) * rate, 2),
            "score_inputs": {
                "expected_impact": {"recovery_rate": rate, "normalised": round(norm, 3), "source": "assumption",
                                    "incident_impact_gbp": None if impact is None else float(impact),
                                    "impact_source": "data" if impact is not None else "unavailable: " + (incident.get("impact_note") or "no GBP figure")},
                "cost": {"value": cost, "source": "assumption", "direction": "lower is better"},
                "risk": {"value": risk, "source": "assumption", "direction": "lower is better"},
                "time": {"value": time, "source": "assumption", "direction": "lower is better"},
                "feasibility": {"value": feas, "source": "assumption", "direction": "higher is better"},
                "weighted_parts": {k: round(100 * v, 2) for k, v in parts.items()}},
            "weights": WEIGHTS})
    out.sort(key=lambda s: -s["score"])
    for i, s in enumerate(out, 1):
        s["rank"] = i
    return out
