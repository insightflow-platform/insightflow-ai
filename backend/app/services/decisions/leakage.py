"""Revenue leakage: cancellations/returns, discount lines, bad-debt/manual adjustments, products in decline.

GBP impact is reported only where the data states a value: cancelled value (C-invoices), discount-line value, and the
'Adjust bad debt' lines. Everything else gets impact_gbp = None plus a reason. Windows are `days` long, ending at `end`
(default: last complete data day), compared with the `days` before them.
"""
from __future__ import annotations

import datetime as dt

from app.core import db
from app.services.cache import ttl_cache
from app.services.decisions.common import f, jr, last_day, pct

MIN_SALES_GBP = 500.0       # a rate needs a real denominator
MIN_CANCEL_LINES = 5
MIN_CANCEL_GBP = 300.0
SPIKE_RATIO = 2.0           # current cancellation rate >= 2x the prior rate ...
SPIKE_MIN_RATE = 0.05       # ... and at least 5% of sales
DECLINE_PCT = -30.0
MIN_PRIOR_REVENUE = 1000.0
_DIMS = {"product": ("c.stock_code", "c.stock_code, max(c.description)", "stock_code"),
         "country": ("c.country", "c.country", "country"),
         "customer": ("c.customer_id", "c.customer_id", "customer_id")}


def _windows(end: dt.date, days: int) -> dict:
    cs = end - dt.timedelta(days=days - 1)
    pe = cs - dt.timedelta(days=1)
    ps = pe - dt.timedelta(days=days - 1)
    return {"cs": cs, "ce": end, "ps": ps, "pe": pe}


def _cancel_dim(dim: str, w: dict, limit: int = 10) -> dict:
    col, sel, key = _DIMS[dim]
    scol = col.replace("c.", "s.")
    rows = db.fetch_all(
        f"""WITH c AS (
              SELECT {col} AS k,
                     sum(cancelled_value) FILTER (WHERE invoice_date >= %(cs)s) AS cur_val,
                     count(*) FILTER (WHERE invoice_date >= %(cs)s) AS cur_lines,
                     sum(cancelled_value) FILTER (WHERE invoice_date <= %(pe)s) AS prior_val
              FROM analytics.cancellations c
              WHERE invoice_date BETWEEN %(ps)s AND %(ce)s {"AND c.customer_id IS NOT NULL" if dim == "customer" else ""}
              GROUP BY 1),
            s AS (
              SELECT {scol} AS k,
                     sum(revenue) FILTER (WHERE invoice_date >= %(cs)s) AS cur_sales,
                     sum(revenue) FILTER (WHERE invoice_date <= %(pe)s) AS prior_sales
              FROM analytics.sales s WHERE invoice_date BETWEEN %(ps)s AND %(ce)s GROUP BY 1)
            SELECT c.k AS {key}, c.cur_val, c.cur_lines, c.prior_val, s.cur_sales, s.prior_sales
            FROM c LEFT JOIN s USING (k) WHERE coalesce(c.cur_val, 0) > 0
            ORDER BY c.cur_val DESC LIMIT 400""", w)
    items = []
    for r in rows:
        cur_val, prior_val = f(r["cur_val"]) or 0.0, f(r["prior_val"]) or 0.0
        cur_s, prior_s = f(r["cur_sales"]) or 0.0, f(r["prior_sales"]) or 0.0
        cur_rate = cur_val / cur_s if cur_s >= MIN_SALES_GBP else None
        prior_rate = prior_val / prior_s if prior_s >= MIN_SALES_GBP else None
        spike, reason, excess = None, None, None
        if cur_rate is None or prior_rate is None:
            reason = f"not enough sales to form a rate (need >= GBP {MIN_SALES_GBP:.0f} in both windows)"
        elif r["cur_lines"] < MIN_CANCEL_LINES or cur_val < MIN_CANCEL_GBP:
            spike, reason = False, f"fewer than {MIN_CANCEL_LINES} cancelled lines or under GBP {MIN_CANCEL_GBP:.0f}"
        else:
            spike = cur_rate >= SPIKE_RATIO * prior_rate and cur_rate >= SPIKE_MIN_RATE
            if spike:
                excess = round(cur_val - prior_rate * cur_s, 2)
        items.append({key: r[key], **({"description": None} if dim == "product" else {}),
                      "cancelled_value": round(cur_val, 2), "cancelled_lines": r["cur_lines"],
                      "prior_cancelled_value": round(prior_val, 2), "sales": round(cur_s, 2), "prior_sales": round(prior_s, 2),
                      "cancel_rate_pct": None if cur_rate is None else round(cur_rate * 100, 2),
                      "prior_cancel_rate_pct": None if prior_rate is None else round(prior_rate * 100, 2),
                      "spike": spike, "excess_over_prior_rate_gbp": excess, "reason": reason})
    if dim == "product" and items:
        d = {x["stock_code"]: x["description"] for x in db.fetch_all(
            "SELECT stock_code, description FROM core.products WHERE stock_code = ANY(%s)", ([i["stock_code"] for i in items],))}
        for i in items:
            i["description"] = d.get(i["stock_code"])
    spikes = sorted([i for i in items if i["spike"]], key=lambda i: -(i["excess_over_prior_rate_gbp"] or 0))
    return {"dimension": dim, "spikes_found": len(spikes), "spikes": spikes[:limit], "top_by_value": items[:limit]}


def _cancel_totals(w: dict) -> dict:
    r = db.fetch_one(
        """SELECT (SELECT coalesce(sum(cancelled_value),0) FROM analytics.cancellations WHERE invoice_date BETWEEN %(cs)s AND %(ce)s) AS cur_c,
                  (SELECT coalesce(sum(cancelled_value),0) FROM analytics.cancellations WHERE invoice_date BETWEEN %(ps)s AND %(pe)s) AS prior_c,
                  (SELECT coalesce(sum(revenue),0) FROM analytics.sales WHERE invoice_date BETWEEN %(cs)s AND %(ce)s) AS cur_s,
                  (SELECT coalesce(sum(revenue),0) FROM analytics.sales WHERE invoice_date BETWEEN %(ps)s AND %(pe)s) AS prior_s""", w)
    cur_c, prior_c, cur_s, prior_s = (float(r[k]) for k in ("cur_c", "prior_c", "cur_s", "prior_s"))
    return {"cancelled_value": round(cur_c, 2), "prior_cancelled_value": round(prior_c, 2), "sales": round(cur_s, 2),
            "prior_sales": round(prior_s, 2), "cancel_rate_pct": round(cur_c / cur_s * 100, 2) if cur_s else None,
            "prior_cancel_rate_pct": round(prior_c / prior_s * 100, 2) if prior_s else None,
            "excess_over_prior_rate_gbp": round(cur_c - prior_c / prior_s * cur_s, 2) if prior_s and cur_s else None}


def _discounts(w: dict) -> dict:
    rows = db.fetch_all(
        """SELECT CASE WHEN invoice_date >= %(cs)s THEN 'current' ELSE 'prior' END AS win, count(*) AS lines,
                  -sum(line_amount) AS net_discount_gbp, count(DISTINCT invoice_no) AS invoices
           FROM core.invoice_lines WHERE line_type = 'discount' AND invoice_date BETWEEN %(ps)s AND %(ce)s GROUP BY 1""", w)
    by = {r["win"]: r for r in rows}
    allt = db.fetch_one("SELECT count(*) AS lines, -sum(line_amount) AS net FROM core.invoice_lines WHERE line_type = 'discount'")
    cur = by.get("current")
    return {"current": {"lines": cur["lines"] if cur else 0, "invoices": cur["invoices"] if cur else 0,
                        "discount_value_gbp": round(float(cur["net_discount_gbp"]), 2) if cur else 0.0},
            "prior": {"lines": by["prior"]["lines"] if "prior" in by else 0,
                      "discount_value_gbp": round(float(by["prior"]["net_discount_gbp"]), 2) if "prior" in by else 0.0},
            "all_time": {"lines": allt["lines"], "discount_value_gbp": round(float(allt["net"] or 0), 2)},
            "note": "Value of lines coded 'D' (Discount), net of reversals. Percentage price cuts on product lines are not "
                    "visible in this dataset, so total discounting is understated."}


def _manual(w: dict) -> dict:
    rows = db.fetch_all(
        """SELECT l.stock_code, max(p.description) AS description, count(*) AS lines, sum(line_amount) AS net_amount,
                  -sum(line_amount) FILTER (WHERE line_amount < 0) AS credits_gbp
           FROM core.invoice_lines l JOIN core.products p USING (stock_code)
           WHERE l.line_type = 'manual' AND invoice_date BETWEEN %(cs)s AND %(ce)s GROUP BY 1 ORDER BY 4""", w)
    bad = db.fetch_one("""SELECT count(*) AS lines, coalesce(-sum(line_amount), 0) AS bad_debt FROM core.invoice_lines
                          WHERE stock_code = 'B' AND invoice_date BETWEEN %(cs)s AND %(ce)s""", w)
    bad_all = db.fetch_one("SELECT count(*) AS lines, coalesce(-sum(line_amount), 0) AS bad_debt, min(invoice_date) AS first, "
                           "max(invoice_date) AS last FROM core.invoice_lines WHERE stock_code = 'B'")
    return {"bad_debt": {"current_window_gbp": round(float(bad["bad_debt"]), 2), "current_window_lines": bad["lines"],
                         "all_time_gbp": round(float(bad_all["bad_debt"]), 2), "all_time_lines": bad_all["lines"],
                         "first": bad_all["first"].isoformat() if bad_all["first"] else None,
                         "last": bad_all["last"].isoformat() if bad_all["last"] else None},
            "manual_lines": jr(rows),
            "impact_gbp": round(float(bad["bad_debt"]), 2),
            "impact_note": "Only stock code B ('Adjust bad debt') is counted as a loss. Other manual lines carry no stated reason, "
                           "so they are listed with impact_gbp null."}


def _declines(w: dict, limit: int = 15) -> dict:
    rows = db.fetch_all(
        """SELECT stock_code, max(description) AS description, max(product_family) AS product_family,
                  sum(revenue) FILTER (WHERE invoice_date >= %(cs)s) AS cur_rev,
                  sum(revenue) FILTER (WHERE invoice_date <= %(pe)s) AS prior_rev
           FROM analytics.sales WHERE invoice_date BETWEEN %(ps)s AND %(ce)s GROUP BY 1
           HAVING coalesce(sum(revenue) FILTER (WHERE invoice_date <= %(pe)s), 0) >= %(minrev)s""", {**w, "minrev": MIN_PRIOR_REVENUE})
    cand = []
    for r in rows:
        cur, prior = f(r["cur_rev"]) or 0.0, f(r["prior_rev"]) or 0.0
        ch = pct(cur, prior)
        if ch is not None and ch <= DECLINE_PCT:
            cand.append({"stock_code": r["stock_code"], "description": r["description"], "product_family": r["product_family"],
                         "revenue": round(cur, 2), "prior_revenue": round(prior, 2), "change_pct": ch,
                         "revenue_lost_vs_prior_gbp": round(prior - cur, 2), "sold_in_current_window": cur > 0})
    cand.sort(key=lambda x: -x["revenue_lost_vs_prior_gbp"])
    top = cand[:limit]
    if top:
        yr = dt.timedelta(days=364)
        ly = {x["stock_code"]: x for x in db.fetch_all(
            """SELECT stock_code, sum(line_amount) FILTER (WHERE invoice_date >= %(cs)s) AS cur,
                      sum(line_amount) FILTER (WHERE invoice_date <= %(pe)s) AS prior
               FROM core.invoice_lines WHERE invoice_type = 'sale' AND line_type = 'product' AND stock_code = ANY(%(c)s)
                 AND invoice_date BETWEEN %(ps)s AND %(ce)s GROUP BY 1""",
            {"cs": w["cs"] - yr, "ce": w["ce"] - yr, "ps": w["ps"] - yr, "pe": w["pe"] - yr, "c": [t["stock_code"] for t in top]})}
        for t in top:
            x = ly.get(t["stock_code"])
            ch = pct(f(x["cur"]) or 0.0, f(x["prior"]) or 0.0) if x else None
            t["same_windows_last_year_change_pct"] = ch
            t["seasonal_pattern_likely"] = None if ch is None else ch <= DECLINE_PCT
    return {"threshold_pct": DECLINE_PCT, "min_prior_revenue_gbp": MIN_PRIOR_REVENUE, "products_in_decline": len(cand),
            "revenue_lost_vs_prior_gbp": round(sum(c["revenue_lost_vs_prior_gbp"] for c in cand), 2), "top": top,
            "impact_gbp": None,
            "impact_note": "A revenue decline is not a confirmed loss (seasonality, end of life, stock-outs are all possible), "
                           "so it is excluded from the leakage total. 'revenue_lost_vs_prior_gbp' is shown for context."}


@ttl_cache(600)
def _report(end: dt.date, days: int) -> dict:
    w = _windows(end, days)
    canc = {"totals": _cancel_totals(w), **{d: _cancel_dim(d, w) for d in _DIMS}}
    disc, man, dec = _discounts(w), _manual(w), _declines(w)
    c_val = canc["totals"]["cancelled_value"]
    d_val, b_val = disc["current"]["discount_value_gbp"], man["impact_gbp"]
    return {
        "window": {"start": w["cs"].isoformat(), "end": w["ce"].isoformat(), "days": days,
                   "prior_start": w["ps"].isoformat(), "prior_end": w["pe"].isoformat()},
        "totals": {"identified_gbp": round(c_val + d_val + b_val, 2),
                   "components": {"cancelled_value_gbp": c_val, "discount_lines_gbp": d_val, "bad_debt_gbp": b_val},
                   "excluded": {"products_in_decline_revenue_lost_gbp": dec["revenue_lost_vs_prior_gbp"],
                                "reason": "decline is not a confirmed loss"},
                   "note": "Cancelled value is the gross value of C-invoice product lines in the window; some relate to sales "
                           "made before the window. Goods may be re-sold, so this is gross leakage, not net profit loss."},
        "cancellations": canc, "discounts": disc, "manual_adjustments": man, "declining_products": dec,
        "method": {"spike_rule": f"cancel rate >= {SPIKE_RATIO}x prior rate, >= {SPIKE_MIN_RATE:.0%}, >= {MIN_CANCEL_LINES} lines, "
                                 f">= GBP {MIN_CANCEL_GBP:.0f}; both windows need >= GBP {MIN_SALES_GBP:.0f} sales",
                   "windows": "current window vs the equal-length window before it"},
    }


def leakage_report(end: dt.date | None = None, days: int = 90) -> dict:
    return _report(end or last_day(), days)
