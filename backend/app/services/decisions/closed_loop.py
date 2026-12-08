"""Closed-loop runner: detect -> strategies -> approval -> execution -> outcome, on a historical cut-off.

The incident is detected using ONLY data up to `as_of`. The outcome is then measured on the real data of the 90 days
after `as_of`, for a treated group and a non-treated comparison group (a deterministic, hash-based split of the cohort).
The intervention was never really carried out, so both groups are untreated in reality: any difference between them is
noise and tells how much the measurement can be trusted. The effect of the intervention is an explicit ASSUMPTION
(`assumed_effect`) and everything about it is labelled simulated.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import math

from app.core import db
from app.services import kpis
from app.services.decisions import churn_prevention, leakage, lifecycle
from app.services.decisions.common import SIMULATION_NOTE, DecisionError, f, jr

DEFAULT_AS_OF = dt.date(2011, 9, 9)
WINDOW = 90
SCENARIOS = ("churn_retention", "cancellation_leakage")
SYSTEM_REQUESTER = "closed-loop-runner"


def _group(customer_id: str) -> str:
    return "treated" if int(hashlib.md5(customer_id.encode()).hexdigest(), 16) % 2 == 0 else "control"


def _check_as_of(as_of: dt.date) -> None:
    b = kpis.data_bounds()
    if as_of > b["last"] - dt.timedelta(days=WINDOW):
        raise DecisionError(422, f"as_of must be on or before {b['last'] - dt.timedelta(days=WINDOW)} so the {WINDOW}-day outcome window "
                                 "is fully observed in the data", "outcome_window_unobserved")
    if as_of < b["first"] + dt.timedelta(days=365 + WINDOW):
        raise DecisionError(422, f"as_of must be on or after {b['first'] + dt.timedelta(days=365 + WINDOW)} (needs a year of history)",
                            "not_enough_history")


def _prop_diff(k1: int, n1: int, k0: int, n0: int) -> dict:
    p1, p0 = k1 / n1, k0 / n0
    se = math.sqrt(p1 * (1 - p1) / n1 + p0 * (1 - p0) / n0)
    d = p1 - p0
    return {"difference_pp": round(d * 100, 2), "ci95_pp": [round((d - 1.96 * se) * 100, 2), round((d + 1.96 * se) * 100, 2)]}


def _measure_churn(ids: list[str], as_of: dt.date) -> dict:
    """Real data: retention (>= 1 order) and revenue in the 90 days after as_of / before as_of, per customer."""
    end = as_of + dt.timedelta(days=WINDOW)
    rows = db.fetch_all(
        """SELECT customer_id,
                  coalesce(sum(revenue) FILTER (WHERE invoice_date > %(a)s AND invoice_date <= %(e)s), 0) AS post_rev,
                  coalesce(sum(revenue) FILTER (WHERE invoice_date > %(a)s - 90 AND invoice_date <= %(a)s), 0) AS pre_rev,
                  count(*) FILTER (WHERE invoice_date > %(a)s AND invoice_date <= %(e)s) > 0 AS retained
           FROM analytics.sales WHERE customer_id = ANY(%(ids)s) AND invoice_date > %(a)s - 90 AND invoice_date <= %(e)s GROUP BY 1""",
        {"a": as_of, "e": end, "ids": ids})
    by = {r["customer_id"]: r for r in rows}
    out = {"treated": [], "control": []}
    for cid in ids:
        r = by.get(cid)
        out[_group(cid)].append({"retained": bool(r and r["retained"]), "post_rev": float(r["post_rev"]) if r else 0.0,
                                 "pre_rev": float(r["pre_rev"]) if r else 0.0})
    return out


def _historical_retention(as_of: dt.date) -> dict | None:
    """Base rate known at as_of: apply the same rule 90 days earlier and look at what that cohort did in (as_of-90, as_of]."""
    prev = as_of - dt.timedelta(days=WINDOW)
    try:
        rows, _ = churn_prevention._rule_cohort(prev)
    except Exception:  # noqa: BLE001
        return None
    if len(rows) < 30:
        return None
    ids = [r["customer_id"] for r in rows]
    k = db.fetch_one("""SELECT count(DISTINCT customer_id) AS n FROM analytics.sales WHERE customer_id = ANY(%s)
                        AND invoice_date > %s AND invoice_date <= %s""", (ids, prev, as_of))["n"]
    return {"cohort_date": prev.isoformat(), "customers": len(ids), "retained": int(k), "retention_rate": k / len(ids)}


def _step(steps: list[dict], name: str, detail: dict, status: str = "ok") -> None:
    steps.append({"step": name, "status": status, **detail})


def _drive(incident_id: int, run_key: str, actor: str, role: str, steps: list[dict]) -> tuple[dict, dict]:
    """strategies -> approval (system requester) -> decision by the caller -> execution. Returns (execution, approval)."""
    strategies = lifecycle.generate_strategies(incident_id, actor)["items"]
    best = strategies[0]
    _step(steps, "strategies_generated", {"count": len(strategies), "chosen": best["strategy_key"], "score": float(best["score"]),
                                          "weights": best["weights"], "ranking": [{"key": s["strategy_key"], "score": float(s["score"])} for s in strategies]})
    ap, _ = lifecycle.request_approval(incident_id=incident_id, strategy_id=best["strategy_id"], actor=SYSTEM_REQUESTER,
                                       idempotency_key=f"{run_key}:approval", rationale="closed-loop simulation request")
    _step(steps, "approval_requested", {"approval_id": ap["approval_id"], "requested_by": SYSTEM_REQUESTER, "deadline": ap["deadline"]})
    ap, applied = lifecycle.decide(ap["approval_id"], "approve", actor=actor, role=role,
                                   comment="Approved within a closed-loop simulation (no real intervention follows).")
    _step(steps, "approved", {"approval_id": ap["approval_id"], "decided_by": actor, "applied": applied})
    ex, created = lifecycle.execute(ap["approval_id"], f"{run_key}:execution", actor)
    _step(steps, "executed", {"execution_id": ex["execution_id"], "state": ex["state"], "action_type": ex["action_type"],
                              "result": ex["result"], "note": "internal records only; nothing was sent or changed"},
          "ok" if ex["state"] == "succeeded" else "failed")
    if ex["state"] != "succeeded":
        raise DecisionError(500, "internal execution did not succeed; the run stopped (see incident events)", "execution_not_succeeded",
                            {"incident_id": incident_id, "execution": ex})
    return ex, ap


def _run_churn(as_of: dt.date, run_key: str, actor: str, role: str, uplift_pp: float, steps: list[dict]) -> dict:
    res = churn_prevention.run(as_of=as_of, selection="auto", top_n=5, actor=SYSTEM_REQUESTER, request_approval=False)
    iid = res["incident"]
    _step(steps, "detected", {"incident_id": iid, "as_of": res["as_of"], "customers_at_risk": res["customers_at_risk"],
                              "selection": res["selection"]["method"], "selection_check": res["selection"]["model_check"]["reason"],
                              "expected_revenue_loss_90d_gbp": res["expected_revenue_loss_90d_gbp"],
                              "run_rate_exposure_90d_gbp": res["run_rate_exposure_90d_gbp"], "data_used": f"data up to {res['as_of']} only"})
    inc = db.fetch_one("SELECT evidence FROM app.business_incidents WHERE incident_id = %s", (iid,))
    # the measured cohort is the full at-risk cohort, not only the capped target list
    full = churn_prevention.cohort(as_of, "auto")["rows"]
    ids = [r["customer_id"] for r in full]
    m = _measure_churn(ids, as_of)
    n1, n0 = len(m["treated"]), len(m["control"])
    if n1 < 20 or n0 < 20:
        raise DecisionError(422, "cohort too small for a treated/control comparison", "cohort_too_small")
    t_ret, c_ret = sum(x["retained"] for x in m["treated"]), sum(x["retained"] for x in m["control"])
    t_rate, c_rate = t_ret / n1, c_ret / n0
    pre_t = sum(x["pre_rev"] for x in m["treated"]) / n1
    post_t, post_c = sum(x["post_rev"] for x in m["treated"]) / n1, sum(x["post_rev"] for x in m["control"]) / n0
    pre_c = sum(x["pre_rev"] for x in m["control"]) / n0
    method = res["selection"]["method"]
    hist = _historical_retention(as_of) if method == "rule" else None
    if method == "model":
        base_rate = 1 - sum(r["p"] for r in full) / len(full)
        base_src = "model: 1 - mean predicted churn probability of the cohort at as_of"
    elif hist:
        base_rate, base_src = hist["retention_rate"], f"history: the same rule applied on {hist['cohort_date']} and observed until {as_of}"
    else:
        base_rate, base_src = None, "not available (cohort history too small)"
    _step(steps, "baseline_recorded", {"cohort": len(ids), "treated": n1, "comparison": n0, "baseline_retention_rate": base_rate,
                                       "baseline_source": base_src, "pre_window_revenue_per_customer_treated": round(pre_t, 2),
                                       "split": "md5(customer_id) parity: deterministic, independent of risk or value"})
    expected_rate = None if base_rate is None else min(1.0, base_rate + uplift_pp / 100)
    ex, ap = _drive(iid, run_key, actor, role, steps)
    explanation = (SIMULATION_NOTE + f" Detection used data up to {as_of}; 'actual' is the real behaviour of the cohort in the {WINDOW} days after.")
    diff = _prop_diff(t_ret, n1, c_ret, n0)
    avg_ret_rev = (sum(x["post_rev"] for x in m["treated"] if x["retained"]) / t_ret) if t_ret else None
    sim_gain = None if avg_ret_rev is None else round(n1 * uplift_pp / 100 * avg_ret_rev, 2)
    details = {"cohort": len(ids), "treated": n1, "comparison": n0, "retained_treated": t_ret, "retained_comparison": c_ret,
               "treated_minus_comparison": diff, "baseline_source": base_src, "selection": method,
               "assumed_effect": {"retention_uplift_pp": uplift_pp, "source": "assumption, not measured", "simulated": True},
               "simulated_incremental_revenue_gbp": sim_gain,
               "reading": "Nobody was really treated, so treated and comparison groups behave alike: the difference above is "
                          "measurement noise (its CI should contain 0). 'expected' = baseline + the assumed uplift. The baseline "
                          "comes from an earlier 90-day window, so seasonality (e.g. the Q4 peak) can make 'actual' differ from "
                          "'baseline' with no intervention at all: compare treated with the comparison group, not with the baseline."}
    lifecycle.record_outcome(iid, ex["execution_id"], as_of, "retention_rate_90d", baseline=base_rate, expected=expected_rate,
                             actual=t_rate, control_actual=c_rate, unit="share", explanation=explanation, details=details)
    exp_rev = None if base_rate in (None, 0) or expected_rate is None else pre_t * expected_rate / base_rate
    lifecycle.record_outcome(iid, ex["execution_id"], as_of, "revenue_per_customer_90d", baseline=pre_t, expected=exp_rev,
                             actual=post_t, control_actual=post_c, unit="GBP", explanation=explanation,
                             details={"pre_window_control": round(pre_c, 2), "expected_rule": "baseline revenue x expected/baseline retention"})
    _step(steps, "outcome_measured", {"window": f"{as_of + dt.timedelta(days=1)} .. {as_of + dt.timedelta(days=WINDOW)}",
                                      "retention_treated": round(t_rate, 4), "retention_comparison": round(c_rate, 4),
                                      "baseline_retention": None if base_rate is None else round(base_rate, 4),
                                      "expected_retention_with_assumed_uplift": None if expected_rate is None else round(expected_rate, 4),
                                      "difference": diff, "simulated": True})
    return {"incident_id": iid, "summary": {"retention_treated": t_rate, "retention_comparison": c_rate, "baseline": base_rate,
                                            "expected": expected_rate, "difference": diff}}


def _cancel_rate(codes: list[str] | None, exclude: list[str] | None, s: dt.date, e: dt.date) -> tuple[float, float, float]:
    cond, params = "", {"s": s, "e": e}
    if codes is not None:
        cond, params["c"] = "AND stock_code = ANY(%(c)s)", codes
    if exclude is not None:
        cond, params["c"] = "AND NOT (stock_code = ANY(%(c)s))", exclude
    r = db.fetch_one(f"""SELECT (SELECT coalesce(sum(cancelled_value), 0) FROM analytics.cancellations WHERE invoice_date BETWEEN %(s)s AND %(e)s {cond}) AS c,
                                (SELECT coalesce(sum(revenue), 0) FROM analytics.sales WHERE invoice_date BETWEEN %(s)s AND %(e)s {cond}) AS s""", params)
    c, s_ = float(r["c"]), float(r["s"])
    return (c / s_ if s_ else 0.0), c, s_


def _run_cancellations(as_of: dt.date, run_key: str, actor: str, role: str, reduction_pct: float, steps: list[dict]) -> dict:
    w = leakage._windows(as_of, WINDOW)
    spikes = leakage._cancel_dim("product", w, limit=5)["spikes"]
    if not spikes:
        raise DecisionError(422, f"no product cancellation spike found at {as_of}; nothing to run", "nothing_detected")
    codes = [s["stock_code"] for s in spikes]
    excess = round(sum(s["excess_over_prior_rate_gbp"] or 0 for s in spikes), 2)
    inc, created = lifecycle.create_incident(
        incident_type="cancellation_spike", title=f"Cancellation spike on {len(codes)} products (as of {as_of})",
        description="Products whose cancellation rate is at least double their prior rate.", severity="high", source="closed_loop",
        dedup_key=f"closed_loop:cancellation_leakage:{as_of}", as_of=as_of,
        evidence={"stock_codes": codes, "spikes": spikes}, impact_gbp=excess,
        impact_note="cancelled value above the prior-period rate for the flagged products (gross, not net of resale)", actor=SYSTEM_REQUESTER)
    iid = inc["incident_id"]
    _step(steps, "detected", {"incident_id": iid, "as_of": str(as_of), "products": codes, "excess_cancelled_value_gbp": excess,
                              "data_used": f"data up to {as_of} only"})
    base_rate, base_c, base_s = _cancel_rate(codes, None, w["cs"], as_of)
    ctrl_base, _, _ = _cancel_rate(None, codes, w["cs"], as_of)
    _step(steps, "baseline_recorded", {"cancel_rate_flagged_pct": round(base_rate * 100, 2), "cancel_rate_other_products_pct": round(ctrl_base * 100, 2),
                                       "window": f"{w['cs']} .. {as_of}"})
    ex, ap = _drive(iid, run_key, actor, role, steps)
    end = as_of + dt.timedelta(days=WINDOW)
    act_rate, act_c, act_s = _cancel_rate(codes, None, as_of + dt.timedelta(days=1), end)
    ctrl_act, _, _ = _cancel_rate(None, codes, as_of + dt.timedelta(days=1), end)
    expected = base_rate * (1 - reduction_pct / 100)
    explanation = SIMULATION_NOTE + f" Detection used data up to {as_of}; 'actual' is the real cancellation rate of the same products in the next {WINDOW} days."
    lifecycle.record_outcome(iid, ex["execution_id"], as_of, "cancel_rate_90d", baseline=base_rate, expected=expected, actual=act_rate,
                             control_actual=ctrl_act, unit="share", explanation=explanation,
                             details={"products": codes, "assumed_effect": {"cancel_rate_reduction_pct": reduction_pct, "source": "assumption, not measured", "simulated": True},
                                      "control_baseline": ctrl_base, "reading": "Products are flagged BECAUSE their rate was unusually high, so some fall back on their own "
                                      "(regression to the mean). Compare 'actual' with the control group, not with the baseline alone."})
    _step(steps, "outcome_measured", {"window": f"{as_of + dt.timedelta(days=1)} .. {end}", "cancel_rate_flagged_pct": round(act_rate * 100, 2),
                                      "cancel_rate_other_products_pct": round(ctrl_act * 100, 2), "simulated": True,
                                      "expected_with_assumed_reduction_pct": round(expected * 100, 2)})
    return {"incident_id": iid, "summary": {"baseline": base_rate, "expected": expected, "actual": act_rate, "control": ctrl_act}}


def run(*, scenario: str = "churn_retention", as_of: dt.date | None = None, assumed_effect_pct: float | None = None,
        run_key: str | None = None, actor: str, role: str) -> dict:
    if scenario not in SCENARIOS:
        raise DecisionError(422, f"scenario must be one of {list(SCENARIOS)}")
    as_of = as_of or DEFAULT_AS_OF
    _check_as_of(as_of)
    run_key = run_key or f"closed-loop:{scenario}:{as_of}"
    dedup = {"churn_retention": lambda: f"churn_prevention:{as_of}:", "cancellation_leakage": lambda: f"closed_loop:cancellation_leakage:{as_of}"}[scenario]()
    prior = db.fetch_one("SELECT incident_id FROM app.business_incidents WHERE dedup_key LIKE %s AND status = 'resolved' LIMIT 1", (dedup + "%",))
    if prior:     # idempotent replay: the loop for this scenario and cut-off already ran to the end
        d = lifecycle.get_incident(prior["incident_id"])
        return {"replayed": True, "scenario": scenario, "as_of": str(as_of), "simulated": True, "incident_id": d["incident_id"],
                "status": d["status"], "steps": [{"step": e["event_type"], "status": "ok", "from": e["from_status"], "to": e["to_status"],
                                                  "actor": e["actor"], "at": e["created_at"], "note": e["note"]} for e in d["events"]],
                "outcomes": d["outcomes"], "explanation": SIMULATION_NOTE, "note": "this run was already completed; nothing was repeated"}
    steps: list[dict] = []
    if scenario == "churn_retention":
        out = _run_churn(as_of, run_key, actor, role, 5.0 if assumed_effect_pct is None else assumed_effect_pct, steps)
    else:
        out = _run_cancellations(as_of, run_key, actor, role, 25.0 if assumed_effect_pct is None else assumed_effect_pct, steps)
    lifecycle.transition(out["incident_id"], "resolved", actor=actor, role=role, note="closed-loop run finished; outcome recorded (simulated)")
    _step(steps, "resolved", {"incident_id": out["incident_id"]})
    d = lifecycle.get_incident(out["incident_id"])
    return {"replayed": False, "scenario": scenario, "as_of": str(as_of), "simulated": True, "explanation": SIMULATION_NOTE,
            "incident_id": out["incident_id"], "status": d["status"], "steps": steps, "outcomes": d["outcomes"], "summary": out["summary"],
            "event_count": len(d["events"])}
