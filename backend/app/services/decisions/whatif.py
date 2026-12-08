"""What-if simulator on top of the forecast model.

baseline   = the XGBoost forecast (daily predicted values and its backtested 80% interval)
scenario   = baseline x demand effect x market-mix effect x price/discount effect
optimistic / pessimistic = the interval bounds of the forecast combined with the elasticity confidence-interval bounds
Everything returned is SIMULATED. Effects are assumptions applied to a forecast, not measured outcomes.
"""
from __future__ import annotations

from app.core import db
from app.services.cache import ttl_cache
from app.services.decisions import pricing
from app.services.decisions.common import DecisionError, f

MARKETS = ("United Kingdom", "Europe", "Rest of World")
CORRELATIONAL = ("Correlational, not causal: elasticities come from historical price/volume co-movement, and demand and "
                 "market changes are user assumptions. The result shows what the numbers imply IF the assumptions hold.")


@ttl_cache(600)
def _baseline(target: str, horizon: int) -> dict:
    from app.ml import forecast
    try:
        return forecast.forecast(target, horizon)
    except RuntimeError as exc:
        raise DecisionError(503, "The forecast model is not available; train it first (prediction_unavailable)",
                            "prediction_unavailable") from exc


@ttl_cache(600)
def market_shares(target: str) -> dict:
    col = "sum(revenue)" if target == "revenue" else "sum(quantity)"
    end = db.fetch_one("SELECT max(invoice_date) AS m FROM analytics.sales")["m"]
    rows = db.fetch_all(f"SELECT market, {col} AS v FROM analytics.sales WHERE invoice_date > %s - 90 GROUP BY 1", (end,))
    tot = sum(float(r["v"]) for r in rows) or 1.0
    return {r["market"]: float(r["v"]) / tot for r in rows}


def _elasticity_choice(user: float | None, discount: float) -> dict:
    if user is not None:
        return {"value": user, "ci95": None, "source": "user_supplied", "n": None,
                "note": "no confidence interval: the optimistic and pessimistic cases use the forecast interval only"}
    p = pricing.pooled_elasticity()
    if p.get("status") != "ok":
        return {"value": None, "ci95": None, "source": "insufficient_data", "n": None,
                "note": p.get("reason", "pooled elasticity unavailable")}
    return {"value": p["elasticity"], "ci95": p["ci95"], "source": "pooled_estimate_pricing_py",
            "n": {"observations": p["n_observations"], "products": p["n_products"]},
            "note": "pooled across all products with enough price variation; individual products differ a lot"}


def _price_factors(discount: float, e: float, target: str) -> tuple[float, float]:
    """(revenue factor, units factor) for a price cut of `discount` (0..1) under elasticity e."""
    pf = 1 - discount
    uf = pf ** e
    return pf * uf, uf


def simulate(target: str = "revenue", horizon_days: int = 30, demand_change_pct: float = 0.0, discount_pct: float = 0.0,
             elasticity: float | None = None, market_change_pct: dict | None = None) -> dict:
    if target not in ("revenue", "units"):
        raise DecisionError(422, "target must be revenue or units")
    market_change_pct = market_change_pct or {}
    bad = [m for m in market_change_pct if m not in MARKETS]
    if bad:
        raise DecisionError(422, f"unknown market {bad}; use {list(MARKETS)}")
    base = _baseline(target, horizon_days)
    shares = market_shares(target)
    market_effect = sum(shares.get(m, 0.0) * pct / 100 for m, pct in market_change_pct.items())
    demand_mult = (1 + demand_change_pct / 100) * (1 + market_effect)
    d = discount_pct / 100
    el = _elasticity_choice(elasticity, d)
    assumptions = [f"demand changes by {demand_change_pct:+.1f}% on every trading day (user assumption)"]
    if market_change_pct:
        assumptions.append("market-level changes weighted by each market's share of the last 90 days: "
                           + ", ".join(f"{m} {pct:+.1f}% x share {shares.get(m, 0):.1%}" for m, pct in market_change_pct.items())
                           + f" = {market_effect * 100:+.2f}% overall")
    rev_c = units_c = rev_o = units_o = rev_p = units_p = 1.0
    discount_effect_available = True
    if d > 0:
        if el["value"] is None:
            discount_effect_available = False
            assumptions.append("discount NOT applied: no elasticity available (insufficient data) and none supplied")
        else:
            e_c = el["value"]
            e_lo, e_hi = (el["ci95"] if el["ci95"] else (e_c, e_c))
            rev_c, units_c = _price_factors(d, e_c, target)
            rev_o, units_o = _price_factors(d, e_lo, target)      # more elastic = bigger volume response = optimistic
            rev_p, units_p = _price_factors(d, e_hi, target)
            assumptions.append(f"all prices cut by {discount_pct:.1f}% and demand responds with elasticity {e_c:+.2f} "
                               f"(source: {el['source']}); revenue factor {(rev_c):.3f}, units factor {units_c:.3f}")
            assumptions.append("elasticity is constant, no competitor reaction, no stock limits, "
                               "every product receives the same discount")
    fc, uc = (rev_c, units_c) if target == "revenue" else (units_c, units_c)
    fo, fp = (rev_o, rev_p) if target == "revenue" else (units_o, units_p)
    series = []
    tot = {k: 0.0 for k in ("baseline", "scenario", "optimistic", "pessimistic", "lower", "upper")}
    for r in base["daily"]:
        p, lo, hi = r["predicted"], r["lower"], r["upper"]
        row = {"date": r["date"], "baseline": p, "scenario": round(p * demand_mult * fc, 2),
               "optimistic": round(hi * demand_mult * fo, 2), "pessimistic": round(lo * demand_mult * fp, 2),
               "forecast_lower": lo, "forecast_upper": hi}
        series.append(row)
        for k, v in (("baseline", p), ("scenario", row["scenario"]), ("optimistic", row["optimistic"]),
                     ("pessimistic", row["pessimistic"]), ("lower", lo), ("upper", hi)):
            tot[k] += v
    tot = {k: round(v, 2) for k, v in tot.items()}
    delta = tot["scenario"] - tot["baseline"]
    # estimated profit effect (simulated cost ratio), only meaningful for the price component
    est_margin = None
    r = db.fetch_one("""SELECT sum(est_profit) / nullif(sum(revenue), 0) AS m FROM analytics.sales
                        WHERE invoice_date > (SELECT max(invoice_date) FROM analytics.sales) - 90""")
    if r and r["m"] is not None:
        est_margin = float(r["m"])
    profit = None
    if target == "revenue" and est_margin is not None and discount_effect_available:
        c = 1 - est_margin                                   # cost as share of revenue
        profit = {"estimated": True, "baseline_margin_pct": round(est_margin * 100, 2),
                  "scenario_profit_change_pct": round((((1 - d) - c) * units_c * demand_mult / (1 - c) - 1) * 100, 2) if c < 1 else None,
                  "note": "uses the simulated cost ratio (the dataset has no real costs)"}
    return {
        "simulated": True,
        "simulation_note": "Simulated what-if on the forecast model; no real decision, price or customer was changed.",
        "target": target, "unit": base.get("unit"), "horizon_days": horizon_days, "forecast_origin": base.get("origin"),
        "forecast_model_version": base.get("model_version"),
        "inputs": {"demand_change_pct": demand_change_pct, "discount_pct": discount_pct, "elasticity": elasticity,
                   "market_change_pct": market_change_pct},
        "baseline": {"total": tot["baseline"], "series": [{"date": s["date"], "value": s["baseline"]} for s in series]},
        "scenario": {"total": tot["scenario"], "series": [{"date": s["date"], "value": s["scenario"]} for s in series]},
        "optimistic": {"total": tot["optimistic"], "series": [{"date": s["date"], "value": s["optimistic"]} for s in series],
                       "definition": "forecast upper bound x the most favourable elasticity in its 95% CI"},
        "pessimistic": {"total": tot["pessimistic"], "series": [{"date": s["date"], "value": s["pessimistic"]} for s in series],
                        "definition": "forecast lower bound x the least favourable elasticity in its 95% CI"},
        "uncertainty_band": {"level": 0.8, "lower_total": tot["lower"], "upper_total": tot["upper"],
                             "source": "backtested 80% interval of the forecast model, applied per day (summed bounds are conservative)",
                             "daily": [{"date": s["date"], "lower": s["forecast_lower"], "upper": s["forecast_upper"]} for s in series]},
        "delta_vs_baseline": {"absolute": round(delta, 2), "pct": round(delta / tot["baseline"] * 100, 2) if tot["baseline"] else None},
        "elasticity": el, "estimated_profit": profit, "assumptions": assumptions,
        "correlational_note": CORRELATIONAL, "forecast_accuracy": base.get("evaluation"),
    }
