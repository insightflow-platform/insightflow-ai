"""Business KPIs for the dashboard, the weekly digest and customer intelligence."""
from __future__ import annotations

import datetime as dt
import html

from app.core import db
from app.services.cache import ttl_cache
from app.services.charts import quickchart_url
from app.services.query_runner import to_jsonable

PERIODS = {"last_7d": 7, "last_30d": 30, "last_90d": 90, "last_365d": 365}


def _j(rows: list[dict]) -> list[dict]:
    return [{k: to_jsonable(v) for k, v in r.items()} for r in rows]


@ttl_cache(3600)
def data_bounds() -> dict:
    r = db.fetch_one("SELECT min(kpi_date) AS first, max(kpi_date) AS last FROM analytics.daily_kpis")
    ts = db.fetch_one("SELECT max(invoice_ts) AS ts FROM core.invoice_lines")["ts"]
    last_complete = ts.date() if ts.hour >= 20 else ts.date() - dt.timedelta(days=1)
    return {"first": r["first"], "last": r["last"], "last_complete": last_complete, "last_ts": ts}


def resolve_period(period: str = "last_30d", month: str | None = None) -> tuple[dt.date, dt.date, dt.date, dt.date, str]:
    """(start, end, prev_start, prev_end, label) relative to the last complete data day."""
    b = data_bounds()
    end = b["last_complete"]
    if month:
        y, m = map(int, month.split("-"))
        start = dt.date(y, m, 1)
        nxt = (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        end = min(nxt - dt.timedelta(days=1), b["last"])
        prev_end = start - dt.timedelta(days=1)
        prev_start = prev_end.replace(day=1)
        return start, end, prev_start, prev_end, start.strftime("%B %Y")
    if period == "ytd":
        start = dt.date(end.year, 1, 1)
        prev_start, prev_end = dt.date(end.year - 1, 1, 1), end.replace(year=end.year - 1)
        return start, end, prev_start, prev_end, f"Year to date {end.year}"
    if period == "all":
        start = b["first"]
        span = (end - start).days + 1
        return start, end, start - dt.timedelta(days=span), start - dt.timedelta(days=1), "All data"
    days = PERIODS.get(period, 30)
    start = end - dt.timedelta(days=days - 1)
    return start, end, start - dt.timedelta(days=days), start - dt.timedelta(days=1), f"Last {days} days"


def _totals(start: dt.date, end: dt.date) -> dict:
    r = db.fetch_one(
        """SELECT coalesce(sum(revenue),0) AS revenue, coalesce(sum(net_revenue),0) AS net_revenue,
                  coalesce(sum(est_profit),0) AS est_profit, coalesce(sum(orders),0) AS orders,
                  coalesce(sum(units),0) AS units, coalesce(sum(cancelled_value),0) AS cancelled_value,
                  coalesce(sum(new_customers),0) AS new_customers
           FROM analytics.daily_kpis WHERE kpi_date BETWEEN %s AND %s""", (start, end))
    c = db.fetch_one("""SELECT count(DISTINCT customer_id) AS n FROM analytics.sales
                        WHERE invoice_date BETWEEN %s AND %s AND customer_id IS NOT NULL""", (start, end))
    out = {k: float(v) for k, v in r.items()}
    out["customers"] = float(c["n"])
    out["avg_order_value"] = out["revenue"] / out["orders"] if out["orders"] else 0.0
    out["est_margin_pct"] = out["est_profit"] / out["revenue"] * 100 if out["revenue"] else 0.0
    out["cancellation_rate_pct"] = out["cancelled_value"] / out["revenue"] * 100 if out["revenue"] else 0.0
    return out


def growth(cur: float, prev: float) -> float | None:
    """(current - previous) / previous * 100; None when previous is 0."""
    return None if not prev else round((cur - prev) / prev * 100, 2)


KPI_META = [
    ("revenue", "Revenue", "GBP", False), ("customers", "Active customers", "count", False),
    ("orders", "Orders", "count", False), ("est_profit", "Est. gross profit", "GBP", True),
    ("avg_order_value", "Avg order value", "GBP", False), ("net_revenue", "Net revenue", "GBP", False),
    ("cancellation_rate_pct", "Cancellation rate", "pct", False), ("new_customers", "New customers", "count", False),
]


@ttl_cache(600)
def dashboard(period: str = "last_30d", month: str | None = None) -> dict:
    start, end, ps, pe, label = resolve_period(period, month)
    cur, prev = _totals(start, end), _totals(ps, pe)
    kpis = [{"key": k, "label": lbl, "unit": unit, "estimated": est, "value": round(cur[k], 2),
             "previous": round(prev[k], 2), "change_pct": growth(cur[k], prev[k])} for k, lbl, unit, est in KPI_META]
    span = (end - start).days
    grain = "day" if span <= 92 else "week" if span <= 370 else "month"
    trend = db.fetch_all(
        f"""SELECT date_trunc('{grain}', kpi_date)::date AS period, sum(revenue) AS revenue, sum(est_profit) AS est_profit,
                   sum(orders) AS orders
            FROM analytics.daily_kpis WHERE kpi_date BETWEEN %s AND %s GROUP BY 1 ORDER BY 1""", (start, end))
    by_market = db.fetch_all("""SELECT market AS name, sum(revenue) AS value FROM analytics.sales
                                WHERE invoice_date BETWEEN %s AND %s GROUP BY 1 ORDER BY 2 DESC""", (start, end))
    by_family = db.fetch_all("""SELECT product_family AS name, sum(revenue) AS value FROM analytics.sales
                                WHERE invoice_date BETWEEN %s AND %s GROUP BY 1 ORDER BY 2 DESC""", (start, end))
    top_products = db.fetch_all(
        """SELECT stock_code, description, product_family, sum(revenue) AS revenue, sum(quantity) AS units,
                  count(DISTINCT invoice_no) AS orders
           FROM analytics.sales WHERE invoice_date BETWEEN %s AND %s
           GROUP BY 1, 2, 3 ORDER BY revenue DESC LIMIT 8""", (start, end))
    top_customers = db.fetch_all(
        """SELECT s.customer_id, max(s.country) AS country, sum(s.revenue) AS revenue, count(DISTINCT s.invoice_no) AS orders,
                  max(r.risk_level) AS risk_level
           FROM analytics.sales s LEFT JOIN analytics.customer_churn_risk r USING (customer_id)
           WHERE s.invoice_date BETWEEN %s AND %s AND s.customer_id IS NOT NULL
           GROUP BY 1 ORDER BY revenue DESC LIMIT 8""", (start, end))
    top_countries = db.fetch_all(
        """SELECT country, sum(revenue) AS revenue, count(DISTINCT invoice_no) AS orders,
                  count(DISTINCT customer_id) AS customers
           FROM analytics.sales WHERE invoice_date BETWEEN %s AND %s GROUP BY 1 ORDER BY 2 DESC LIMIT 8""", (start, end))
    # customer lifecycle funnel for customers active in the period (invoice counts are all-time up to the period end)
    f = db.fetch_one(
        """WITH active AS (SELECT DISTINCT customer_id FROM analytics.sales
                           WHERE invoice_date BETWEEN %(s)s AND %(e)s AND customer_id IS NOT NULL),
                n AS (SELECT a.customer_id, count(DISTINCT s.invoice_no) AS inv
                      FROM active a JOIN analytics.sales s USING (customer_id)
                      WHERE s.invoice_date <= %(e)s GROUP BY 1)
           SELECT count(*) AS active, count(*) FILTER (WHERE inv >= 2) AS repeat,
                  count(*) FILTER (WHERE inv >= 5) AS loyal, count(*) FILTER (WHERE inv >= 10) AS vip FROM n""",
        {"s": start, "e": end})
    funnel = [{"stage": "Active customers", "value": f["active"]}, {"stage": "Repeat (2+ orders)", "value": f["repeat"]},
              {"stage": "Loyal (5+ orders)", "value": f["loyal"]}, {"stage": "VIP (10+ orders)", "value": f["vip"]}]
    fc = db.fetch_one(
        """SELECT sum(predicted) AS total, sum(lower_bound) AS lower, sum(upper_bound) AS upper, max(model_version) AS version,
                  min(forecast_date) AS start, max(forecast_date) AS end
           FROM (SELECT * FROM app.forecasts WHERE target = 'revenue' ORDER BY forecast_date LIMIT 30) f""")
    b = data_bounds()
    return {
        "period": {"start": start.isoformat(), "end": end.isoformat(), "label": label, "grain": grain},
        "previous_period": {"start": ps.isoformat(), "end": pe.isoformat()},
        "kpis": kpis, "revenue_trend": _j(trend), "revenue_by_market": _j(by_market), "revenue_by_family": _j(by_family),
        "funnel": funnel, "top_products": _j(top_products), "top_customers": _j(top_customers),
        "top_countries": _j(top_countries),
        "forecast": {k: to_jsonable(v) for k, v in (fc or {}).items()},
        "data_note": f"Data covers {b['first']} to {b['last']} (last day partial, until {b['last_ts']:%H:%M}). "
                     f"Periods end on the last complete day, {b['last_complete']}. Profit uses simulated costs.",
    }


# ------------------------------------------------------------------ weekly digest
def last_complete_week(reference: dt.date | None = None) -> tuple[dt.date, dt.date]:
    ref = reference or data_bounds()["last_complete"]
    end = ref - dt.timedelta(days=(ref.weekday() + 1) % 7)   # most recent Sunday <= ref
    return end - dt.timedelta(days=6), end


def weekly_digest(reference: dt.date | None = None) -> dict:
    ws, we = last_complete_week(reference)
    ps, pe = ws - dt.timedelta(days=7), ws - dt.timedelta(days=1)
    cur, prev = _totals(ws, we), _totals(ps, pe)
    metrics = [{"key": k, "label": lbl, "unit": unit, "estimated": est, "current": round(cur[k], 2),
                "previous": round(prev[k], 2), "change_pct": growth(cur[k], prev[k])} for k, lbl, unit, est in KPI_META]
    daily = db.fetch_all("""SELECT kpi_date, revenue FROM analytics.daily_kpis WHERE kpi_date BETWEEN %s AND %s ORDER BY 1""", (ps, we))
    by_day = {r["kpi_date"]: float(r["revenue"]) for r in daily}
    labels = [(ws + dt.timedelta(days=i)).strftime("%a") for i in range(7)]
    cur_series = [round(by_day.get(ws + dt.timedelta(days=i), 0.0), 2) for i in range(7)]
    prev_series = [round(by_day.get(ps + dt.timedelta(days=i), 0.0), 2) for i in range(7)]
    top_products = _j(db.fetch_all(
        """SELECT description, sum(revenue) AS revenue, sum(quantity) AS units FROM analytics.sales
           WHERE invoice_date BETWEEN %s AND %s GROUP BY 1 ORDER BY 2 DESC LIMIT 5""", (ws, we)))
    by_market = _j(db.fetch_all("""SELECT market AS name, sum(revenue) AS value FROM analytics.sales
                                   WHERE invoice_date BETWEEN %s AND %s GROUP BY 1 ORDER BY 2 DESC""", (ws, we)))
    top_countries = _j(db.fetch_all(
        """SELECT country, sum(revenue) AS revenue FROM analytics.sales
           WHERE invoice_date BETWEEN %s AND %s GROUP BY 1 ORDER BY 2 DESC LIMIT 5""", (ws, we)))
    line_cfg = {"type": "bar", "data": {"labels": labels, "datasets": [
        {"label": f"This week ({ws:%d %b})", "data": cur_series, "backgroundColor": "#6366f1"},
        {"label": f"Previous week ({ps:%d %b})", "data": prev_series, "backgroundColor": "#c4b5fd"}]},
        "options": {"plugins": {"title": {"display": True, "text": "Daily revenue (GBP): this week vs previous"}}}}
    pie_cfg = {"type": "doughnut", "data": {"labels": [m["name"] for m in by_market],
                                            "datasets": [{"data": [m["value"] for m in by_market],
                                                          "backgroundColor": ["#6366f1", "#a855f7", "#22d3ee"]}]},
               "options": {"plugins": {"title": {"display": True, "text": "Revenue by market"}}}}
    charts = {"daily_revenue": quickchart_url(line_cfg), "revenue_by_market": quickchart_url(pie_cfg, 500, 360)}
    summary = deterministic_summary(metrics, ws, we)
    payload = {"report_type": "weekly_kpi", "period_start": ws.isoformat(), "period_end": we.isoformat(),
               "previous_start": ps.isoformat(), "previous_end": pe.isoformat(), "metrics": metrics,
               "top_products": top_products, "top_countries": top_countries, "revenue_by_market": by_market,
               "daily": {"labels": labels, "current": cur_series, "previous": prev_series},
               "chart_urls": charts, "deterministic_summary": summary,
               "data_note": "Week = Monday-Sunday, last complete week in the data. Profit is estimated (simulated costs)."}
    payload["slack_blocks"] = slack_blocks(payload, summary)
    payload["email_html"] = email_html(payload, summary)
    return payload


def _fmt(m: dict, key: str = "current") -> str:
    v = m[key]
    if m["unit"] == "GBP":
        return f"£{v:,.0f}"
    if m["unit"] == "pct":
        return f"{v:.1f}%"
    return f"{v:,.0f}"


def _chg(m: dict) -> str:
    c = m["change_pct"]
    return "n/a (previous = 0)" if c is None else f"{c:+.1f}%"


def deterministic_summary(metrics: list[dict], ws: dt.date, we: dt.date) -> str:
    by = {m["key"]: m for m in metrics}
    r, o, c = by["revenue"], by["orders"], by["customers"]
    return (f"Week {ws:%d %b} - {we:%d %b %Y}: revenue {_fmt(r)} ({_chg(r)} vs previous week) from {_fmt(o)} orders "
            f"({_chg(o)}) and {_fmt(c)} active customers ({_chg(c)}). Average order value {_fmt(by['avg_order_value'])}; "
            f"cancellations {_fmt(by['cancellation_rate_pct'])} of revenue. Estimated gross profit {_fmt(by['est_profit'])}.")


def slack_blocks(p: dict, summary: str) -> list[dict]:
    fields = [{"type": "mrkdwn", "text": f"*{m['label']}{' (est.)' if m['estimated'] else ''}*\n{_fmt(m)}  ({_chg(m)})"}
              for m in p["metrics"][:8]]
    return [
        {"type": "header", "text": {"type": "plain_text", "text": f"Weekly KPI digest · {p['period_start']} to {p['period_end']}"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": summary}},
        {"type": "section", "fields": fields[:4]}, {"type": "section", "fields": fields[4:8]},
        {"type": "image", "image_url": p["chart_urls"]["daily_revenue"], "alt_text": "Daily revenue this week vs previous"},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": p["data_note"]}]},
    ]


def email_html(p: dict, summary: str) -> str:
    rows = "".join(
        f"<tr><td style='padding:6px 10px'>{html.escape(m['label'])}{' (est.)' if m['estimated'] else ''}</td>"
        f"<td style='padding:6px 10px;text-align:right'><b>{_fmt(m)}</b></td>"
        f"<td style='padding:6px 10px;text-align:right'>{_fmt(m, 'previous')}</td>"
        f"<td style='padding:6px 10px;text-align:right;color:{'#16a34a' if (m['change_pct'] or 0) >= 0 else '#dc2626'}'>{_chg(m)}</td></tr>"
        for m in p["metrics"])
    prods = "".join(f"<li>{html.escape(x['description'])}: £{x['revenue']:,.0f}</li>" for x in p["top_products"])
    return (f"<div style='font-family:Segoe UI,Arial,sans-serif;max-width:680px'>"
            f"<h2 style='color:#4f46e5'>InsightFlow weekly KPI digest</h2>"
            f"<p><b>{p['period_start']} to {p['period_end']}</b> vs {p['previous_start']} to {p['previous_end']}</p>"
            f"<p>{html.escape(summary)}</p>"
            f"<table style='border-collapse:collapse;width:100%;border:1px solid #e5e7eb'>"
            f"<tr style='background:#eef2ff'><th align='left' style='padding:6px 10px'>Metric</th><th align='right'>This week</th>"
            f"<th align='right'>Previous</th><th align='right'>Change</th></tr>{rows}</table>"
            f"<p><img src='{p['chart_urls']['daily_revenue']}' width='640' alt='Daily revenue'></p>"
            f"<h3>Top products</h3><ol>{prods}</ol>"
            f"<p style='color:#6b7280;font-size:12px'>{html.escape(p['data_note'])}</p></div>")


# ------------------------------------------------------------------ customer intelligence
@ttl_cache(600)
def customer_overview() -> list[dict]:
    rows = db.fetch_all(
        """WITH s AS (SELECT customer_id, sum(revenue) AS revenue, count(DISTINCT invoice_no) AS orders,
                             max(invoice_date) AS last_order, min(invoice_date) AS first_order
                      FROM analytics.sales WHERE customer_id IS NOT NULL GROUP BY 1)
           SELECT r.customer_id, c.country, c.market, r.churn_probability, r.risk_level, r.snapshot_date,
                  s.revenue, s.orders, s.last_order, s.first_order, cs.top_drivers
           FROM analytics.customer_churn_risk r
           JOIN analytics.customers c USING (customer_id)
           JOIN s USING (customer_id)
           JOIN app.churn_scores cs ON cs.customer_id = r.customer_id AND cs.snapshot_date = r.snapshot_date""")
    return _j(rows)


def customers(risk_level: str | None = None, country: str | None = None, search: str | None = None,
              min_revenue: float = 0, sort: str = "risk", limit: int = 60, offset: int = 0) -> dict:
    allc = customer_overview()
    sel = [c for c in allc if (not risk_level or c["risk_level"] == risk_level) and (not country or c["country"] == country)
           and (not search or search.strip() in c["customer_id"]) and (c["revenue"] or 0) >= min_revenue]
    key = {"risk": lambda c: -c["churn_probability"], "revenue": lambda c: -(c["revenue"] or 0),
           "recent": lambda c: c["last_order"] or ""}.get(sort, lambda c: -c["churn_probability"])
    if sort == "recent":
        sel.sort(key=key, reverse=True)
    else:
        sel.sort(key=key)
    page = sel[offset: offset + limit]
    ids = [c["customer_id"] for c in page]
    trend = db.fetch_all("""SELECT customer_id, snapshot_date, churn_probability FROM app.churn_scores
                            WHERE customer_id = ANY(%s) ORDER BY snapshot_date""", (ids,)) if ids else []
    tmap: dict[str, list] = {}
    for t in trend:
        tmap.setdefault(t["customer_id"], []).append({"date": t["snapshot_date"].isoformat(), "p": round(t["churn_probability"], 4)})
    for c in page:
        c["risk_trend"] = tmap.get(c["customer_id"], [])
    levels = {lvl: sum(1 for c in allc if c["risk_level"] == lvl) for lvl in ("healthy", "amber", "risk")}
    at_risk_rev = sum((c["revenue"] or 0) for c in allc if c["risk_level"] == "risk")
    countries = sorted({c["country"] for c in allc})
    return {"total": len(sel), "items": page, "summary": {"levels": levels, "customers": len(allc),
            "lifetime_revenue_of_risk_customers": round(at_risk_rev, 2),
            "snapshot_date": allc[0]["snapshot_date"] if allc else None,
            "portfolio_trend": portfolio_trend(country)}, "countries": countries}


@ttl_cache(600)
def portfolio_trend(country: str | None = None) -> list[dict]:
    """Average churn probability and customers per risk level at every scoring snapshot (optionally one country)."""
    rows = db.fetch_all(
        """SELECT s.snapshot_date, avg(s.churn_probability) AS avg_p, count(*) AS customers,
                  count(*) FILTER (WHERE s.risk_level = 'healthy') AS healthy,
                  count(*) FILTER (WHERE s.risk_level = 'amber') AS amber,
                  count(*) FILTER (WHERE s.risk_level = 'risk') AS risk
           FROM app.churn_scores s JOIN core.customers c USING (customer_id)
           WHERE (%(c)s::text IS NULL OR c.country = %(c)s::text)
           GROUP BY 1 ORDER BY 1""", {"c": country})
    return [{"date": r["snapshot_date"].isoformat(), "avg_p": round(float(r["avg_p"]), 4), "customers": r["customers"],
             "healthy": r["healthy"], "amber": r["amber"], "risk": r["risk"]} for r in rows]
