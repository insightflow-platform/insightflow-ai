"""Data access for the ML models (app role; aggregated in SQL so Python stays light)."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from app.core import db


def last_data_date() -> dt.date:
    return db.fetch_one("SELECT max(kpi_date) AS d FROM analytics.daily_kpis")["d"]


def last_complete_date() -> dt.date:
    """The final day (2011-12-09) stops at 12:50, so the last COMPLETE day is the one before."""
    row = db.fetch_one("""SELECT max(invoice_ts) AS ts FROM core.invoice_lines""")
    ts = row["ts"]
    return ts.date() if ts.hour >= 20 else ts.date() - dt.timedelta(days=1)


def closed_days() -> set[dt.date]:
    rows = db.fetch_all("""SELECT start_date, end_date FROM core.calendar_events WHERE event_type IN ('closure', 'uk_bank_holiday')""")
    out: set[dt.date] = set()
    for r in rows:
        d = r["start_date"]
        while d <= r["end_date"]:
            out.add(d)
            d += dt.timedelta(days=1)
    return out


def daily_series(end: dt.date | None = None) -> pd.DataFrame:
    """Calendar-complete daily KPIs (missing days = 0) with an is_trading flag."""
    df = pd.DataFrame(db.fetch_all("SELECT * FROM analytics.daily_kpis ORDER BY kpi_date"))
    df["kpi_date"] = pd.to_datetime(df.kpi_date)
    for c in df.columns:
        if c != "kpi_date":
            df[c] = df[c].astype(float)
    end_ts = pd.Timestamp(end or last_complete_date())
    full = pd.DataFrame({"kpi_date": pd.date_range(df.kpi_date.min(), end_ts, freq="D")})
    out = full.merge(df, on="kpi_date", how="left").fillna(0.0)
    closed = {pd.Timestamp(d) for d in closed_days()}
    out["is_trading"] = (out.revenue > 0) | ~(out.kpi_date.dt.weekday.eq(5) | out.kpi_date.isin(closed))
    out.loc[out.revenue > 0, "is_trading"] = True
    return out.set_index("kpi_date")


def customer_invoices() -> pd.DataFrame:
    """One row per registered customer's sales invoice."""
    rows = db.fetch_all(
        """SELECT customer_id, invoice_no, invoice_date,
                  sum(line_amount)::float AS revenue, sum(quantity)::float AS units,
                  count(DISTINCT stock_code) AS n_products,
                  max(country) AS country
           FROM core.invoice_lines
           WHERE invoice_type = 'sale' AND line_type = 'product' AND customer_id IS NOT NULL
           GROUP BY customer_id, invoice_no, invoice_date""")
    df = pd.DataFrame(rows)
    df["invoice_date"] = pd.to_datetime(df.invoice_date)
    return df


def customer_cancellations() -> pd.DataFrame:
    rows = db.fetch_all(
        """SELECT customer_id, invoice_date, count(DISTINCT invoice_no) AS n_cancel, (-sum(line_amount))::float AS cancel_value
           FROM core.invoice_lines
           WHERE invoice_type = 'cancellation' AND line_type = 'product' AND customer_id IS NOT NULL
           GROUP BY customer_id, invoice_date""")
    df = pd.DataFrame(rows)
    df["invoice_date"] = pd.to_datetime(df.invoice_date)
    return df


def customer_families() -> pd.DataFrame:
    rows = db.fetch_all(
        """SELECT l.customer_id, l.invoice_date, p.product_family, sum(l.line_amount)::float AS revenue
           FROM core.invoice_lines l JOIN core.products p USING (stock_code)
           WHERE l.invoice_type = 'sale' AND l.line_type = 'product' AND l.customer_id IS NOT NULL
           GROUP BY 1, 2, 3""")
    df = pd.DataFrame(rows)
    df["invoice_date"] = pd.to_datetime(df.invoice_date)
    return df
