"""Price elasticity (log-log) per product and pooled, plus price recommendations.

Model per product: ln(weekly units) = a + b * ln(weekly list price). b is the price elasticity of demand.
This is OBSERVATIONAL: prices in the data were not randomised, so b is a correlation (seasonality, stock-outs, promotions
and customer mix can bias it). A product is only evaluated when it passes strict sufficiency thresholds; otherwise the
status is 'insufficient_data' with the failed checks listed. Recommendations never apply anything.
"""
from __future__ import annotations

import threading

import numpy as np
import pandas as pd
from psycopg.types.json import Jsonb
from scipy import stats

from app.core import db
from app.services.cache import ttl_cache
from app.services.decisions.common import DecisionError, f
from app.services.query_runner import to_jsonable

MIN_WEEKS = 20            # weeks with sales (a week counts only with >= 3 order lines, so the list price is not a one-off)
MIN_DISTINCT_PRICES = 4   # distinct weekly average prices (rounded to pennies)
MIN_UNITS = 500           # total units sold
MIN_PRICE_RANGE = 1.10    # max weekly price / min weekly price
MIN_LOG_PRICE_SD = 0.03   # standard deviation of ln(price) across weeks
CONF = 0.95
THRESHOLDS = {"min_weeks_with_sales": MIN_WEEKS, "min_distinct_weekly_prices": MIN_DISTINCT_PRICES, "min_total_units": MIN_UNITS,
              "min_max_to_min_price_ratio": MIN_PRICE_RANGE, "min_log_price_sd": MIN_LOG_PRICE_SD}
CAVEAT = ("Correlational, not causal: prices were not randomised. Elasticities are estimated from week-to-week price "
          "differences in historical sales and can be biased by seasonality, promotions and stock-outs.")

# weekly "list price" = the most frequent line price in the week (the revenue-weighted average is distorted by wholesale
# volume tiers: big orders carry lower unit prices, which would inflate the apparent elasticity)
_WEEKLY = """WITH w AS (SELECT stock_code, date_trunc('week', invoice_date)::date AS wk, sum(quantity) AS units,
                              mode() WITHIN GROUP (ORDER BY unit_price) AS price
                       FROM analytics.sales WHERE quantity > 0 AND unit_price > 0 GROUP BY 1, 2
                       HAVING count(*) >= 3)"""


def _fit(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    xm, ym = x.mean(), y.mean()
    sxx = float(((x - xm) ** 2).sum())
    b = float(((x - xm) * (y - ym)).sum() / sxx)
    a = ym - b * xm
    resid = y - (a + b * x)
    df = n - 2
    s2 = float((resid ** 2).sum() / df)
    se = (s2 / sxx) ** 0.5
    tcrit = float(stats.t.ppf(1 - (1 - CONF) / 2, df))
    sst = float(((y - ym) ** 2).sum())
    return {"elasticity": b, "se": se, "ci_low": b - tcrit * se, "ci_high": b + tcrit * se,
            "p_value": float(2 * stats.t.sf(abs(b / se), df)) if se > 0 else None, "r2": 1 - float((resid ** 2).sum()) / sst if sst else None, "n_weeks": n}


def _classify(e: float, lo: float, hi: float) -> str:
    if lo > 0:
        return "implausible_positive"          # price up, demand up: almost certainly confounded
    if hi < -1:
        return "elastic"
    if lo > -1 and hi < 0:
        return "inelastic"
    if lo <= 0 <= hi:
        return "not_significant"
    return "uncertain"                         # CI straddles -1


def _compute() -> dict:
    stats_rows = db.fetch_all(
        _WEEKLY + """SELECT w.stock_code, count(*) AS weeks, sum(units) AS units, count(DISTINCT price) AS n_prices,
                            min(price) AS pmin, max(price) AS pmax
                     FROM w GROUP BY 1""")
    meta = {r["stock_code"]: r for r in db.fetch_all(
        "SELECT stock_code, description, product_family, est_cost_ratio FROM core.products WHERE is_product")}
    out, eligible = {}, []
    for r in stats_rows:
        sc = r["stock_code"]
        pmin, pmax = float(r["pmin"]), float(r["pmax"])
        ratio = pmax / pmin if pmin > 0 else 0.0
        failed, codes = [], []
        if r["weeks"] < MIN_WEEKS:
            failed.append(f"only {r['weeks']} weeks with sales (need {MIN_WEEKS})")
            codes.append("too_few_weeks")
        if r["units"] < MIN_UNITS:
            failed.append(f"only {r['units']} units sold (need {MIN_UNITS})")
            codes.append("too_few_units")
        if r["n_prices"] < MIN_DISTINCT_PRICES:
            failed.append(f"only {r['n_prices']} distinct weekly prices (need {MIN_DISTINCT_PRICES})")
            codes.append("too_few_distinct_prices")
        if ratio < MIN_PRICE_RANGE:
            failed.append(f"price range {ratio:.2f}x (need {MIN_PRICE_RANGE}x)")
            codes.append("price_range_too_small")
        m = meta.get(sc, {})
        out[sc] = {"stock_code": sc, "description": m.get("description"), "product_family": m.get("product_family"),
                   "n_weeks": r["weeks"], "total_units": int(r["units"]), "distinct_weekly_prices": r["n_prices"],
                   "price_min": round(pmin, 2), "price_max": round(pmax, 2), "failed_checks": failed, "_codes": codes}
        if not failed:
            eligible.append(sc)
    weekly = pd.DataFrame(db.fetch_all(
        _WEEKLY + """SELECT stock_code, wk, units, price FROM w WHERE stock_code = ANY(%s)""", (eligible,))) if eligible else pd.DataFrame()
    reasons: dict[str, int] = {}
    if len(weekly):
        weekly["lq"], weekly["lp"] = np.log(weekly.units.astype(float)), np.log(weekly.price.astype(float))
    for d in out.values():
        for c in d.pop("_codes"):
            reasons[c] = reasons.get(c, 0) + 1
    evaluated = []
    if len(weekly):
        for sc, g in weekly.groupby("stock_code"):
            d = out[sc]
            if g.lp.std(ddof=1) < MIN_LOG_PRICE_SD:
                d["status"] = "insufficient_data"
                d["failed_checks"].append(f"ln(price) sd {g.lp.std(ddof=1):.3f} (need {MIN_LOG_PRICE_SD})")
                reasons["price_variation_too_small"] = reasons.get("price_variation_too_small", 0) + 1
                continue
            fit = _fit(g.lp.to_numpy(), g.lq.to_numpy())
            d.update(status="ok", elasticity=round(fit["elasticity"], 3), std_error=round(fit["se"], 3),
                     ci95=[round(fit["ci_low"], 3), round(fit["ci_high"], 3)],
                     p_value=None if fit["p_value"] is None else round(fit["p_value"], 4),
                     r2=None if fit["r2"] is None else round(fit["r2"], 3), n=fit["n_weeks"],
                     classification=_classify(fit["elasticity"], fit["ci_low"], fit["ci_high"]))
            evaluated.append(sc)
    for d in out.values():
        d.setdefault("status", "insufficient_data")
    pooled = _pooled(weekly, evaluated)
    cls: dict[str, int] = {}
    for sc in evaluated:
        cls[out[sc]["classification"]] = cls.get(out[sc]["classification"], 0) + 1
    summary = {"products_with_sales": len(out), "evaluated": len(evaluated), "insufficient_data": len(out) - len(evaluated),
               "insufficient_reasons": reasons, "classification_counts": cls, "thresholds": THRESHOLDS,
               "confidence_level": CONF, "method": "OLS of ln(weekly units) on ln(weekly list price = most frequent line price), per product", "caveat": CAVEAT}
    return {"summary": summary, "items": out, "pooled": pooled}


def _pooled(weekly: pd.DataFrame, codes: list[str]) -> dict:
    """Pooled elasticity with product AND calendar-week fixed effects (two-way within estimator), cluster-robust by product."""
    base = {"scope": "all products that passed the sufficiency checks", "method": "two-way fixed effects (product, week), "
            "cluster-robust SE by product", "caveat": CAVEAT}
    if not codes or weekly.empty:
        return {**base, "status": "insufficient_data", "reason": "no product passed the sufficiency checks"}
    d = weekly[weekly.stock_code.isin(codes)].copy()
    d = d[d.groupby("stock_code").lp.transform("std") >= MIN_LOG_PRICE_SD]
    x, y = d.lp.to_numpy().copy(), d.lq.to_numpy().copy()
    code, wk = d.stock_code.to_numpy(), d.wk.to_numpy()
    for _ in range(30):                           # alternating projections converge on the two-way demeaned data
        for g in (code, wk):
            gs = pd.Series(g)
            x = x - pd.Series(x).groupby(gs).transform("mean").to_numpy()
            y = y - pd.Series(y).groupby(gs).transform("mean").to_numpy()
    sxx = float((x ** 2).sum())
    n, G = len(x), len(set(code))
    if sxx <= 0 or G < 30 or n < 300:
        return {**base, "status": "insufficient_data", "reason": f"{G} products / {n} observations after demeaning (need 30 / 300)"}
    b = float((x * y).sum() / sxx)
    e = y - b * x
    meat = sum(float((x[idx] * e[idx]).sum()) ** 2 for idx in pd.Series(range(n)).groupby(code).indices.values())
    se = (meat * G / (G - 1)) ** 0.5 / sxx
    t = float(stats.t.ppf(1 - (1 - CONF) / 2, G - 1))
    return {**base, "status": "ok", "elasticity": round(b, 3), "std_error": round(se, 3), "ci95": [round(b - t * se, 3), round(b + t * se, 3)],
            "n_observations": n, "n_products": G}


_lock = threading.Lock()


def _signature() -> str:
    end = db.fetch_one("SELECT max(invoice_date) AS m FROM analytics.sales")["m"]
    return f"{end}|{sorted(THRESHOLDS.items())}|v2"


@ttl_cache(3600)
def _data() -> dict:
    """Elasticities are expensive (~10 s over 1 M lines) and deterministic for a given dataset, so the result is
    persisted in app.decision_cache and recomputed only when the data end date or the thresholds change."""
    sig = _signature()
    row = db.fetch_one("SELECT version, payload FROM app.decision_cache WHERE cache_key = 'pricing_elasticity'")
    if row and row["version"] == sig:
        return row["payload"]
    with _lock:
        row = db.fetch_one("SELECT version, payload FROM app.decision_cache WHERE cache_key = 'pricing_elasticity'")
        if row and row["version"] == sig:
            return row["payload"]
        data = _compute()
        db.execute("""INSERT INTO app.decision_cache (cache_key, version, payload) VALUES ('pricing_elasticity', %s, %s)
                      ON CONFLICT (cache_key) DO UPDATE SET version = EXCLUDED.version, payload = EXCLUDED.payload, computed_at = now()""",
                   (sig, Jsonb(data)))
        return data


def pooled_elasticity() -> dict:
    return _data()["pooled"]


def elasticity(stock_code: str | None = None, status: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    d = _data()
    items = list(d["items"].values())
    if stock_code:
        items = [i for i in items if i["stock_code"] == stock_code]
        if not items:
            raise DecisionError(404, "No sales found for this product")
    if status:
        items = [i for i in items if i["status"] == status]
    # most reliable first: narrow CI, then more weeks
    items.sort(key=lambda i: (i["status"] != "ok", (i["ci95"][1] - i["ci95"][0]) if i["status"] == "ok" else 0, -i["n_weeks"]))
    return {"summary": d["summary"], "pooled": d["pooled"], "total": len(items), "items": items[offset: offset + limit]}


def _effects(e: float, dp: float, r: float, rev90: float) -> dict:
    qf = (1 + dp) ** e
    rev_f = (1 + dp) * qf
    prof_f = ((1 + dp) - r) * qf / (1 - r) if r < 1 else None
    return {"units_change_pct": round((qf - 1) * 100, 2), "revenue_change_pct": round((rev_f - 1) * 100, 2),
            "est_profit_change_pct": None if prof_f is None else round((prof_f - 1) * 100, 2),
            "est_revenue_change_gbp_90d": round(rev90 * (rev_f - 1), 2)}


def recommendation_for(item: dict, rev90: float, cost_ratio: float, price_change_pct: float = 5.0) -> dict | None:
    if item.get("status") != "ok" or item["classification"] not in ("elastic", "inelastic"):
        return None
    dp = price_change_pct / 100 * (-1 if item["classification"] == "elastic" else 1)
    lo, hi = item["ci95"]
    central = _effects(item["elasticity"], dp, cost_ratio, rev90)
    bounds = [_effects(lo, dp, cost_ratio, rev90), _effects(hi, dp, cost_ratio, rev90)]
    worst_rev = min(b["revenue_change_pct"] for b in bounds)
    return {"stock_code": item["stock_code"], "description": item["description"], "product_family": item["product_family"],
            "action": "decrease_price" if dp < 0 else "increase_price", "price_change_pct": round(dp * 100, 2),
            "rationale": ("demand is elastic across the whole 95% interval (elasticity < -1): a small price cut should raise revenue"
                          if dp < 0 else "demand is inelastic across the whole 95% interval (-1 < elasticity < 0): a small price rise should raise revenue"),
            "elasticity": item["elasticity"], "ci95": item["ci95"], "n_weeks": item["n"], "baseline_revenue_90d": round(rev90, 2),
            "est_cost_ratio": round(cost_ratio, 4), "central": central, "ci_bounds": {"at_ci_low": bounds[0], "at_ci_high": bounds[1]},
            "worst_case_revenue_change_pct": worst_rev,
            "simulated": True, "applied": False, "requires_approval": True, "correlational": True,
            "assumptions": ["elasticity is constant over the tested price change", "no competitor or stock reaction",
                            "est. profit uses the simulated cost ratio (the dataset has no real costs)", CAVEAT]}


@ttl_cache(1800)
def recommendations(limit: int = 10, price_change_pct: float = 5.0) -> dict:
    d = _data()
    ok = [i for i in d["items"].values() if i["status"] == "ok" and i["classification"] in ("elastic", "inelastic")]
    codes = [i["stock_code"] for i in ok]
    if codes:
        end = db.fetch_one("SELECT max(invoice_date) AS m FROM analytics.sales")["m"]
        rev = {r["stock_code"]: float(r["rev"]) for r in db.fetch_all(
            """SELECT stock_code, sum(revenue) AS rev FROM analytics.sales WHERE stock_code = ANY(%s) AND invoice_date > %s - 90
               GROUP BY 1""", (codes, end))}
        ratio = {r["stock_code"]: float(r["est_cost_ratio"]) for r in db.fetch_all(
            "SELECT stock_code, est_cost_ratio FROM core.products WHERE stock_code = ANY(%s)", (codes,))}
    recs = []
    for i in ok:
        if rev.get(i["stock_code"], 0) <= 0:
            continue
        r = recommendation_for(i, rev[i["stock_code"]], ratio[i["stock_code"]], price_change_pct)
        if r and r["worst_case_revenue_change_pct"] > 0:
            recs.append(r)
    recs.sort(key=lambda r: -(r["central"]["est_revenue_change_gbp_90d"]))
    return {"summary": {**d["summary"], "recommendable_products": len(recs)}, "total": len(recs), "items": recs[:limit],
            "note": "Recommendations are suggestions only. Nothing is applied: request an approval to act on one.",
            "simulated": True}


def recommendation_by_code(stock_code: str, price_change_pct: float = 5.0) -> dict:
    full = recommendations(100000, price_change_pct)
    for r in full["items"]:
        if r["stock_code"] == stock_code:
            return r
    raise DecisionError(404, "No recommendation for this product (insufficient data or elasticity not decisive)",
                        "no_recommendation")


def request_change(stock_code: str, *, price_change_pct: float, actor: str, idempotency_key: str | None, deadline_hours: int = 72) -> dict:
    """Turn a recommendation into an incident + strategies + approval request. Nothing is applied."""
    from app.services.decisions import lifecycle
    rec = recommendation_by_code(stock_code, price_change_pct)
    end = db.fetch_one("SELECT max(invoice_date) AS m FROM analytics.sales")["m"]
    inc, _ = lifecycle.create_incident(
        incident_type="pricing_opportunity", title=f"Price {rec['action'].replace('_', ' ')} {rec['price_change_pct']:+.0f}% on {rec['description']}",
        description=rec["rationale"], severity="low", source="pricing", dedup_key=f"pricing:{stock_code}:{end}:{rec['price_change_pct']}",
        as_of=end, scope={"stock_code": stock_code}, evidence={"recommendation": rec},
        impact_gbp=rec["central"]["est_revenue_change_gbp_90d"],
        impact_note="SIMULATED estimate from a correlational elasticity; not a measured outcome", actor=actor)
    if inc["status"] in ("detected", "investigating", "escalated", "failed"):
        items = lifecycle.generate_strategies(inc["incident_id"], actor)["items"]
        pilot = next(s for s in items if s["strategy_key"] == "price_change_pilot")
        ap, _ = lifecycle.request_approval(incident_id=inc["incident_id"], strategy_id=pilot["strategy_id"], actor=actor,
                                           idempotency_key=idempotency_key or f"pricing:{inc['incident_id']}:{pilot['strategy_id']}",
                                           deadline_hours=deadline_hours, rationale="pricing recommendation (simulated, correlational)")
    else:
        ap = db.fetch_one("SELECT * FROM app.approval_requests WHERE incident_id = %s ORDER BY approval_id DESC LIMIT 1", (inc["incident_id"],))
        ap = None if ap is None else {k: to_jsonable(v) for k, v in ap.items()}
    return {"incident_id": inc["incident_id"], "approval": ap, "recommendation": rec, "applied": False,
            "note": "A request was created. The price is NOT changed by this call or by approving it: approval authorises an internal recommendation record."}
