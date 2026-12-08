"""Root-cause analysis of a metric change between two windows.

`confirmed` holds arithmetic decompositions: each one sums exactly to the total change (sum_check proves it).
`hypotheses` are correlated explanations that the data cannot prove; each lists its evidence and how to test it.
"""
from __future__ import annotations

import datetime as dt

from app.core import db
from app.services import kpis
from app.services.cache import ttl_cache
from app.services.decisions.common import DecisionError, f, jr, last_day, pct

METRICS = {"revenue": "sum(revenue)", "units": "sum(quantity)", "est_profit": "sum(est_profit)",
           "orders": "count(DISTINCT invoice_no)"}
ADDITIVE_ACROSS_PRODUCTS = {"revenue", "units", "est_profit"}      # an order spans several products/families
TOP_N = 10


def resolve_windows(start, end, compare_start, compare_end) -> dict:
    end = end or last_day()
    start = start or end - dt.timedelta(days=29)
    if start > end:
        raise DecisionError(422, "start must be on or before end")
    span = (end - start).days + 1
    if span > 400:
        raise DecisionError(422, "window longer than 400 days")
    if (compare_start is None) != (compare_end is None):
        raise DecisionError(422, "give both compare_start and compare_end, or neither")
    if compare_start is None:
        compare_end = start - dt.timedelta(days=1)
        compare_start = compare_end - dt.timedelta(days=span - 1)
    if compare_start > compare_end:
        raise DecisionError(422, "compare_start must be on or before compare_end")
    b = kpis.data_bounds()
    for s, e in ((start, end), (compare_start, compare_end)):
        if e < b["first"] or s > b["last"]:
            raise DecisionError(422, f"window {s}..{e} is outside the data ({b['first']}..{b['last']})")
    return {"cs": start, "ce": end, "ps": compare_start, "pe": compare_end}


def _scalar(metric: str, s: dt.date, e: dt.date) -> float:
    r = db.fetch_one(f"SELECT coalesce({METRICS[metric]}, 0) AS v FROM analytics.sales WHERE invoice_date BETWEEN %s AND %s", (s, e))
    return float(r["v"])


def _decompose(metric: str, dim_sql: str, w: dict, total_change: float, label: str, join: str = "", top_n: int = TOP_N) -> dict:
    expr = METRICS[metric]
    rows = db.fetch_all(
        f"""SELECT {dim_sql} AS k,
                   coalesce({expr} FILTER (WHERE invoice_date BETWEEN %(cs)s AND %(ce)s), 0) AS cur,
                   coalesce({expr} FILTER (WHERE invoice_date BETWEEN %(ps)s AND %(pe)s), 0) AS prev
            FROM analytics.sales s {join}
            WHERE invoice_date BETWEEN %(cs)s AND %(ce)s OR invoice_date BETWEEN %(ps)s AND %(pe)s GROUP BY 1""", w)
    items = [{"name": str(r["k"]), "current": round(float(r["cur"]), 2), "previous": round(float(r["prev"]), 2),
              "change": round(float(r["cur"]) - float(r["prev"]), 2)} for r in rows]
    items.sort(key=lambda x: -abs(x["change"]))
    top, rest = items[:top_n], items[top_n:]
    if rest:
        top.append({"name": "(all others)", "current": round(sum(i["current"] for i in rest), 2),
                    "previous": round(sum(i["previous"] for i in rest), 2), "change": round(sum(i["change"] for i in rest), 2),
                    "members": len(rest)})
    for i in top:
        i["share_of_change_pct"] = pct(i["change"], total_change) if total_change else None
    s = round(sum(i["change"] for i in top), 2)
    return {"dimension": label, "items": top, "sum_check": {"sum_of_parts": s, "total_change": round(total_change, 2),
                                                            "reconciles": abs(s - total_change) < 0.05}}


def _segments(metric: str, w: dict, total_change: float) -> dict:
    """guest / new / returning split; 'new' = first invoice inside that window."""
    expr = METRICS[metric]

    def one(s: dt.date, e: dt.date) -> dict:
        rows = db.fetch_all(
            f"""SELECT CASE WHEN s.customer_id IS NULL THEN 'guest checkout' WHEN c.first_invoice_date >= %(s)s THEN 'new customers'
                            ELSE 'returning customers' END AS seg, {expr} AS v, count(DISTINCT s.customer_id) AS customers
                FROM analytics.sales s LEFT JOIN core.customers c USING (customer_id)
                WHERE invoice_date BETWEEN %(s)s AND %(e)s GROUP BY 1""", {"s": s, "e": e})
        return {r["seg"]: (float(r["v"]), r["customers"]) for r in rows}
    cur, prev = one(w["cs"], w["ce"]), one(w["ps"], w["pe"])
    items = []
    for seg in ("returning customers", "new customers", "guest checkout"):
        c, p = cur.get(seg, (0.0, 0))[0], prev.get(seg, (0.0, 0))[0]
        items.append({"name": seg, "current": round(c, 2), "previous": round(p, 2), "change": round(c - p, 2),
                      "share_of_change_pct": pct(c - p, total_change) if total_change else None,
                      "customers_current": cur.get(seg, (0, 0))[1], "customers_previous": prev.get(seg, (0, 0))[1]})
    s = round(sum(i["change"] for i in items), 2)
    return {"dimension": "new vs returning customers", "items": items,
            "definition": "new = the customer's first-ever invoice falls inside that window; guest = no customer id",
            "sum_check": {"sum_of_parts": s, "total_change": round(total_change, 2), "reconciles": abs(s - total_change) < 0.05}}


def _orders_vs_aov(w: dict) -> dict:
    def one(s, e):
        r = db.fetch_one("SELECT coalesce(sum(revenue),0) AS rev, count(DISTINCT invoice_no) AS o FROM analytics.sales "
                         "WHERE invoice_date BETWEEN %s AND %s", (s, e))
        return float(r["rev"]), int(r["o"])
    r1, o1 = one(w["cs"], w["ce"])
    r0, o0 = one(w["ps"], w["pe"])
    if not o0 or not o1:
        return {"dimension": "orders vs average order value", "available": False,
                "reason": "one window has no orders, so average order value is undefined"}
    a1, a0 = r1 / o1, r0 / o0
    vol, aov = (o1 - o0) * a0, o1 * (a1 - a0)
    return {"dimension": "orders vs average order value", "available": True,
            "orders": {"current": o1, "previous": o0}, "avg_order_value": {"current": round(a1, 2), "previous": round(a0, 2)},
            "items": [{"name": "order volume effect", "change": round(vol, 2), "formula": "(orders_cur - orders_prev) x aov_prev"},
                      {"name": "average order value effect", "change": round(aov, 2), "formula": "orders_cur x (aov_cur - aov_prev)"}],
            "sum_check": {"sum_of_parts": round(vol + aov, 2), "total_change": round(r1 - r0, 2),
                          "reconciles": abs(vol + aov - (r1 - r0)) < 0.05}}


def _hypotheses(metric: str, w: dict, total: dict, confirmed: dict) -> list[dict]:
    h = []
    # (a) trading days
    td = db.fetch_one("""SELECT count(DISTINCT invoice_date) FILTER (WHERE invoice_date BETWEEN %(cs)s AND %(ce)s) AS cur,
                                count(DISTINCT invoice_date) FILTER (WHERE invoice_date BETWEEN %(ps)s AND %(pe)s) AS prev
                         FROM analytics.sales WHERE invoice_date BETWEEN %(cs)s AND %(ce)s OR invoice_date BETWEEN %(ps)s AND %(pe)s""", w)
    if td["cur"] != td["prev"]:
        h.append({"hypothesis": "Different number of trading days explains part of the change",
                  "evidence": {"trading_days_current": td["cur"], "trading_days_previous": td["prev"],
                               "per_day_current": round(total["current"] / td["cur"], 2) if td["cur"] else None,
                               "per_day_previous": round(total["previous"] / td["prev"], 2) if td["prev"] else None},
                  "test": "compare the per-trading-day values", "status": "unverified_correlation"})
    # (b) calendar events
    ev = db.fetch_all("""SELECT event_name, event_type, start_date, end_date FROM core.calendar_events
                         WHERE (start_date <= %(ce)s AND end_date >= %(cs)s) OR (start_date <= %(pe)s AND end_date >= %(ps)s)
                         ORDER BY start_date""", w)
    if ev:
        def _in(e, s, t): return e["start_date"] <= t and e["end_date"] >= s
        h.append({"hypothesis": "A calendar event overlaps one window and not the other",
                  "evidence": {"events": [{"name": e["event_name"], "type": e["event_type"], "start": e["start_date"].isoformat(),
                                           "end": e["end_date"].isoformat(), "in_current": _in(e, w["cs"], w["ce"]),
                                           "in_previous": _in(e, w["ps"], w["pe"])} for e in ev]},
                  "test": "compare with the same event in the other year", "status": "unverified_correlation"})
    # (c) cancellations
    c = db.fetch_one("""SELECT coalesce(sum(cancelled_value) FILTER (WHERE invoice_date BETWEEN %(cs)s AND %(ce)s),0) AS cur,
                               coalesce(sum(cancelled_value) FILTER (WHERE invoice_date BETWEEN %(ps)s AND %(pe)s),0) AS prev
                        FROM analytics.cancellations WHERE invoice_date BETWEEN %(cs)s AND %(ce)s OR invoice_date BETWEEN %(ps)s AND %(pe)s""", w)
    if metric == "revenue" and float(c["cur"]) + float(c["prev"]) > 0:
        h.append({"hypothesis": "Cancellations moved against revenue", "evidence": {
            "cancelled_value_current": round(float(c["cur"]), 2), "cancelled_value_previous": round(float(c["prev"]), 2)},
            "test": "check whether cancelled invoices belong to the largest orders of the earlier window", "status": "unverified_correlation"})
    # (d) concentration in a few products / countries
    for d in confirmed["decompositions"]:
        if d.get("items") and d["dimension"] in ("country", "top products") and total["change"]:
            lead = d["items"][0]
            if lead["name"] != "(all others)" and lead.get("share_of_change_pct") and abs(lead["share_of_change_pct"]) >= 40:
                h.append({"hypothesis": f"The change is concentrated in one {d['dimension'].rstrip('s')}: {lead['name']}",
                          "evidence": {"share_of_change_pct": lead["share_of_change_pct"], "change": lead["change"]},
                          "test": "look for an event specific to it (stock, price, a large account, a promotion)",
                          "status": "unverified_correlation"})
    # (e) seasonality: same windows one year earlier
    yr = dt.timedelta(days=364)
    try:
        ly_c, ly_p = _scalar(metric, w["cs"] - yr, w["ce"] - yr), _scalar(metric, w["ps"] - yr, w["pe"] - yr)
        ch = pct(ly_c, ly_p)
        if ch is not None and w["cs"] - yr >= kpis.data_bounds()["first"] and w["ps"] - yr >= kpis.data_bounds()["first"]:
            h.append({"hypothesis": "Seasonality: the same two windows one year earlier moved the same way" if (ch > 0) == (total["change"] > 0)
                      else "Not seasonal: the same two windows one year earlier moved the other way",
                      "evidence": {"change_pct_same_windows_last_year": ch, "change_pct_this_year": total["change_pct"]},
                      "test": "needs more than two years of history to confirm", "status": "unverified_correlation"})
    except Exception:  # noqa: BLE001  (a missing prior-year window just means no hypothesis)
        pass
    return h


@ttl_cache(600)
def _analyze(metric: str, cs, ce, ps, pe) -> dict:
    w = {"cs": cs, "ce": ce, "ps": ps, "pe": pe}
    cur, prev = _scalar(metric, cs, ce), _scalar(metric, ps, pe)
    total = {"current": round(cur, 2), "previous": round(prev, 2), "change": round(cur - prev, 2), "change_pct": pct(cur, prev)}
    ch = cur - prev
    decs = [_decompose(metric, "s.country", w, ch, "country")]
    unavailable = []
    if metric in ADDITIVE_ACROSS_PRODUCTS:
        decs.append(_decompose(metric, "s.product_family", w, ch, "product family"))
        decs.append(_decompose(metric, "s.stock_code || ' ' || s.description", w, ch, "top products"))
    else:
        unavailable += [{"dimension": "product family", "reason": "an order spans several families, so order counts do not add up by family"},
                        {"dimension": "top products", "reason": "an order spans several products, so order counts do not add up by product"}]
    decs.append(_segments(metric, w, ch))
    if metric == "revenue":
        decs.append(_orders_vs_aov(w))
    confirmed = {"total": total, "decompositions": decs, "unavailable": unavailable,
                 "all_reconcile": all(d.get("sum_check", {}).get("reconciles", True) for d in decs)}
    return {"metric": metric, "windows": {"current": {"start": cs.isoformat(), "end": ce.isoformat()},
                                          "comparison": {"start": ps.isoformat(), "end": pe.isoformat()}},
            "confirmed": confirmed, "hypotheses": _hypotheses(metric, w, total, confirmed),
            "notes": ["'confirmed' items are arithmetic: the parts add up to the total change (see sum_check).",
                      "'hypotheses' are correlations; the data cannot prove cause."]}


def analyze(metric: str = "revenue", start=None, end=None, compare_start=None, compare_end=None) -> dict:
    if metric not in METRICS:
        raise DecisionError(422, f"metric must be one of {sorted(METRICS)}")
    w = resolve_windows(start, end, compare_start, compare_end)
    return _analyze(metric, w["cs"], w["ce"], w["ps"], w["pe"])
