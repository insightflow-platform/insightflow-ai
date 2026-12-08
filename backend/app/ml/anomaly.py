"""Daily KPI anomaly detection with driver analysis.

Method (per scope x metric, trading days only):
  expected(d)   = recent level x weekday effect, both estimated from the previous 60 trading
                  days (level = median of the last 10 weekday-adjusted values, in log space)
  residual(d)   = log(actual) - log(expected)          (rates: actual - expected)
  robust z      = (residual - median(residual, last 8 weeks)) / (1.4826 * MAD)
  flag          when |deviation| >= 25 % (rates: >= 5 points) AND |robust z| >= 3.0
                  and the expected volume is meaningful (>= GBP 2,000 / >= 5 orders)
The trailing residual median removes trend (Sep-Nov ramp-up), weekday baselines remove the
strong weekday pattern, and closures / bank holidays are skipped instead of alerting.

An IsolationForest over all company-level z-scores adds a 0-1 "anomaly score" per day.
Each alert gets drivers: which countries, product families, customers and products explain
the gap between actual and expected.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.core import db

METRICS = {  # metric -> kind
    "revenue": "log", "orders": "log", "avg_order_value": "log", "cancellation_rate": "rate", "new_customers": "log1p",
}
SCOPE_METRICS = {"company": list(METRICS), "market:United Kingdom": ["revenue", "orders"],
                 "market:International": ["revenue", "orders"]}
MIN_EXPECTED = {"revenue": 2000.0, "orders": 5.0, "avg_order_value": 50.0, "new_customers": 3.0}
METRIC_LABEL = {"revenue": "Revenue", "orders": "Orders", "avg_order_value": "Average order value",
                "cancellation_rate": "Cancellation rate", "new_customers": "New customers"}
BASE_WEEKS, RESID_WEEKS, HIST_DAYS, LEVEL_DAYS = 6, 8, 60, 10


@dataclass
class Thresholds:
    min_dev_pct: float = 25.0
    min_rate_points: float = 5.0
    min_z: float = 3.0


# ------------------------------------------------------------------ data
def load_series() -> tuple[dict[str, pd.DataFrame], set[pd.Timestamp], pd.Timestamp]:
    """Daily metric tables per scope over TRADING days, plus non-trading days and last complete day."""
    company = pd.DataFrame(db.fetch_all(
        """SELECT kpi_date AS d, revenue::float, orders::float, avg_order_value::float,
                  CASE WHEN revenue > 0 THEN cancelled_value / revenue * 100 END::float AS cancellation_rate,
                  new_customers::float
           FROM analytics.daily_kpis ORDER BY 1"""))
    company["d"] = pd.to_datetime(company.d)
    mk = pd.DataFrame(db.fetch_all(
        """SELECT invoice_date AS d,
                  CASE WHEN market = 'United Kingdom' THEN 'United Kingdom' ELSE 'International' END AS market,
                  sum(line_amount)::float AS revenue, count(DISTINCT invoice_no)::float AS orders
           FROM core.invoice_lines WHERE invoice_type = 'sale' AND line_type = 'product'
           GROUP BY 1, 2 ORDER BY 1"""))
    mk["d"] = pd.to_datetime(mk.d)
    last_ts = db.fetch_one("SELECT max(invoice_ts) AS ts FROM core.invoice_lines")["ts"]
    last_complete = pd.Timestamp(last_ts.date() if last_ts.hour >= 20 else last_ts.date() - dt.timedelta(days=1))
    ev = db.fetch_all("SELECT start_date, end_date FROM core.calendar_events WHERE event_type IN ('closure','uk_bank_holiday')")
    closed = {pd.Timestamp(x) for r in ev for x in pd.date_range(r["start_date"], r["end_date"])}
    series = {"company": company.set_index("d")}
    for m in ("United Kingdom", "International"):
        series[f"market:{m}"] = mk[mk.market == m].drop(columns="market").set_index("d")
    # trading-day index = COMPLETE days with company sales; scope tables re-indexed to it (missing = 0)
    comp = series["company"]
    trading = comp.index[(comp.revenue > 0) & (comp.index <= last_complete)]
    for k, v in series.items():
        series[k] = v.reindex(trading).fillna(0.0)
    return series, closed, last_complete


# ------------------------------------------------------------------ scoring
def _transform(x: pd.Series, kind: str) -> pd.Series:
    if kind == "log":
        return np.log(x.clip(lower=1e-6))
    if kind == "log1p":
        return np.log1p(x.clip(lower=0))
    return x


def score_metric(s: pd.Series, kind: str, closed: set[pd.Timestamp]) -> pd.DataFrame:
    """Expected value, deviation and robust z for every trading day of one series."""
    s = s.astype(float)
    idx = s.index
    t = _transform(s, kind).to_numpy()
    dows = idx.weekday.to_numpy()
    usable = np.array([d not in closed for d in idx])
    exp_t = np.full(len(s), np.nan)
    for i in range(HIST_DAYS, len(s)):
        lo = i - HIST_DAYS
        hy, hd = t[lo:i][usable[lo:i]], dows[lo:i][usable[lo:i]]
        if len(hy) < 30:
            continue
        center = np.median(hy)
        fx = {d: np.median(hy[hd == d]) - center for d in np.unique(hd)}
        adj = hy - np.array([fx[d] for d in hd])
        exp_t[i] = np.median(adj[-LEVEL_DAYS:]) + fx.get(dows[i], 0.0)
    exp_t = pd.Series(exp_t, index=idx)
    resid = _transform(s, kind) - exp_t
    # trailing robust stats (previous ~8 weeks of trading days, excluding the day itself)
    win = RESID_WEEKS * 6
    med = resid.shift(1).rolling(win, min_periods=20).median()
    mad = (resid.shift(1) - med).abs().rolling(win, min_periods=20).median()
    z = (resid - med) / (1.4826 * mad.replace(0, np.nan))
    if kind == "rate":
        adj_expected = exp_t + med
        dev = s - adj_expected                     # percentage points
    elif kind == "log1p":
        adj_expected = np.expm1(exp_t + med)
        dev = (s - adj_expected) / adj_expected.replace(0, np.nan) * 100
    else:
        adj_expected = np.exp(exp_t + med)
        dev = (s / adj_expected - 1) * 100
    return pd.DataFrame({"actual": s, "expected": adj_expected, "deviation": dev, "z": z})


def naive_rule(s: pd.Series, min_dev_pct: float = 20.0) -> pd.Series:
    """The project-plan rule: deviation vs the average of the previous 7 trading days >= 20 %."""
    base = s.shift(1).rolling(7, min_periods=7).mean()
    return ((s - base).abs() / base * 100) >= min_dev_pct


def _flags(sc: pd.DataFrame, metric: str, kind: str, th: Thresholds) -> pd.Series:
    big = sc.deviation.abs() >= (th.min_rate_points if kind == "rate" else th.min_dev_pct)
    vol = sc.expected >= MIN_EXPECTED.get(metric, 0.0)
    return (big & (sc.z.abs() >= th.min_z) & vol).fillna(False)


def severity(z: float) -> str:
    a = abs(z)
    return "critical" if a >= 7 else "high" if a >= 5 else "medium" if a >= 4 else "low"


def detect_all(series: dict, closed: set, th: Thresholds = Thresholds()) -> pd.DataFrame:
    """Every flagged (date, scope, metric) over the full history."""
    out = []
    for scope, metrics in SCOPE_METRICS.items():
        df = series[scope]
        for m in metrics:
            kind = METRICS[m]
            sc = score_metric(df[m], kind, closed)
            hit = _flags(sc, m, kind, th)
            for d, r in sc[hit].iterrows():
                out.append({"alert_date": d.date(), "scope": scope, "metric": m, "observed": float(r.actual),
                            "expected": float(r.expected), "deviation_pct": float(r.deviation), "robust_z": float(r.z),
                            "direction": "spike" if r.z > 0 else "drop", "severity": severity(r.z)})
    return pd.DataFrame(out)


def isolation_scores(series: dict, closed: set) -> pd.Series:
    """0-1 multivariate anomaly score per day (company metrics' robust z-scores)."""
    comp = series["company"]
    zs = pd.DataFrame({m: score_metric(comp[m], k, closed).z for m, k in METRICS.items()}).fillna(0).clip(-15, 15)
    iso = IsolationForest(n_estimators=300, contamination="auto", random_state=42).fit(zs)
    raw = -iso.score_samples(zs)
    return pd.Series((raw - raw.min()) / (raw.max() - raw.min()), index=zs.index)


# ------------------------------------------------------------------ drivers
DIMENSIONS = {"country": "country", "product_family": "p.product_family", "customer": "coalesce(l.customer_id, 'guest')",
              "product": "l.stock_code || ' ' || p.description"}


def drivers(day: dt.date, scope: str, metric: str, expected_total: float | None = None,
            direction: str | None = None, top: int = 3) -> dict:
    """Which segments explain actual-vs-expected for one day.

    Segment baselines (same weekday, previous 6 weeks, median) are rescaled so they add up to
    the detector's expected total, so contributions are consistent with the alert itself.
    AOV and cancellation-rate alerts are decomposed on revenue / cancelled value.
    """
    if metric not in ("revenue", "orders", "avg_order_value", "cancellation_rate"):
        return {}
    if metric in ("avg_order_value", "cancellation_rate"):
        expected_total = None
    where_scope, params = "", []
    if scope == "market:United Kingdom":
        where_scope = " AND l.market = 'United Kingdom'"
    elif scope == "market:International":
        where_scope = " AND l.market <> 'United Kingdom'"
    cancel = metric == "cancellation_rate"
    inv_type = "cancellation" if cancel else "sale"
    value = "count(DISTINCT l.invoice_no)" if metric == "orders" else "abs(sum(l.line_amount))"
    # same weekday, previous 6 weeks (expected per segment = median over those days, missing = 0)
    days = [day - dt.timedelta(weeks=k) for k in range(0, BASE_WEEKS + 1)]
    out = {}
    for dim, expr in DIMENSIONS.items():
        rows = db.fetch_all(
            f"""SELECT l.invoice_date AS d, {expr} AS seg, {value}::float AS v
                FROM core.invoice_lines l JOIN core.products p USING (stock_code)
                WHERE l.invoice_type = %s AND l.line_type = 'product' AND l.invoice_date = ANY(%s){where_scope}
                GROUP BY 1, 2""", [inv_type, days, *params])
        if not rows:
            continue
        df = pd.DataFrame(rows)
        piv = df.pivot_table(index="seg", columns="d", values="v", aggfunc="sum").reindex(columns=days).fillna(0)
        actual = piv[day] if day in piv.columns else 0
        base = piv[[c for c in days if c != day]]
        base = base.loc[:, base.sum(axis=0) > 0]
        expected = base.median(axis=1) if base.shape[1] else actual * 0
        # rescale only dense, additive dimensions (sparse customer/product medians are mostly 0)
        if expected_total and expected.sum() > 0 and (dim == "country" or (dim == "product_family" and metric != "orders")):
            expected = expected * (expected_total / expected.sum())
        delta = (actual - expected).sort_values()
        total_delta = float(delta.sum()) or 1.0
        down = direction == "drop" if direction else total_delta < 0
        pick = delta.head(top) if down else delta.tail(top)[::-1]
        pick = pick[(pick < 0) if down else (pick > 0)]
        out[dim] = [{"segment": str(k), "actual": round(float(actual[k]), 2), "expected": round(float(expected[k]), 2),
                     "change": round(float(delta[k]), 2), "share_of_change_pct": round(float(delta[k] / total_delta * 100), 1)}
                    for k in pick.index if abs(delta[k]) > 0]
    return out


def facts_text(a: dict, drv: dict, event: str | None) -> str:
    unit = "pts" if a["metric"] == "cancellation_rate" else "%"
    money = a["metric"] in ("revenue", "avg_order_value")
    fmt = (lambda v: f"£{v:,.0f}") if money else (lambda v: f"{v:,.1f}")
    s = (f"{METRIC_LABEL[a['metric']]} ({a['scope']}) on {a['alert_date']:%a %d %b %Y} was {fmt(a['observed'])} vs an expected "
         f"{fmt(a['expected'])} ({a['deviation_pct']:+.1f}{unit}, robust z {a['robust_z']:+.1f}).")
    parts = []
    for dim in ("country", "product_family", "customer", "product"):
        items = drv.get(dim) or []
        if items:
            i = items[0]
            change = f"£{i['change']:+,.0f}" if money or a["metric"] == "cancellation_rate" else f"{i['change']:+,.0f}"
            parts.append(f"{dim.replace('_', ' ')} '{i['segment']}' {change} ({i['share_of_change_pct']:.0f}% of the gap)")
    if parts:
        s += " Largest contributors: " + "; ".join(parts) + "."
    if event:
        s += f" Calendar: {event}."
    return s


def known_event(day: dt.date) -> str | None:
    r = db.fetch_one("""SELECT string_agg(event_name, ', ') AS e FROM core.calendar_events
                        WHERE %s BETWEEN start_date - 1 AND end_date + 1 AND event_type <> 'season'""", (day,))
    return r["e"] if r and r["e"] else None


# ------------------------------------------------------------------ injection benchmark
INJECT_FACTORS = [0.35, 0.5, 0.6, 1.6, 2.0, 2.6]


def injection_trials(series: dict, closed: set, runs: int = 30, per_run: int = 12, seed: int = 7) -> list:
    """The injected-anomaly protocol shared by every detector: (series with injections, existing-detector
    scores, {date: factor}, valid-day mask) per run. Same seed => identical injections."""
    rng = np.random.default_rng(seed)
    base = series["company"].revenue.copy()
    eligible = [d for d in base.index if d >= pd.Timestamp("2010-04-01") and not any(abs((d - c).days) <= 2 for c in closed)]
    trials = []
    for _ in range(runs):
        inj = {eligible[i]: float(rng.choice(INJECT_FACTORS)) for i in rng.choice(len(eligible), per_run, replace=False)}
        s = base.copy()
        for d, f in inj.items():
            s[d] = s[d] * f
        sc = score_metric(s, "log", closed)
        valid = sc.z.notna() & s.shift(7).notna()
        trials.append((s, sc, inj, valid))
    return trials
def benchmark(series: dict, closed: set, runs: int = 30, per_run: int = 12, seed: int = 7,
              th: Thresholds = Thresholds()) -> dict:
    """Inject known spikes/drops into the real company revenue series and measure detection.

    Compares our detector with the project plan's rule (|deviation vs previous 7-day average|
    >= 20 %) at its default threshold AND at a threshold tuned to raise the same number of
    false alerts as ours (equal alert budget), which is the fair comparison.
    """
    factors = INJECT_FACTORS
    trials = injection_trials(series, closed, runs, per_run, seed)

    def evaluate(flag_fn) -> dict:
        tp = fp = n = nc = 0
        by_factor: dict[float, list[int]] = {}
        for s, sc, inj, valid in trials:
            f = flag_fn(s, sc) & valid
            for d, fac in inj.items():
                by_factor.setdefault(fac, [0, 0])[1] += 1
                if bool(f.get(d, False)):
                    tp += 1; by_factor[fac][0] += 1
            fp += int(f[~f.index.isin(list(inj))].sum())
            n += len(inj); nc += int(valid.sum()) - len(inj)
        return {"recall": round(tp / n, 4), "precision": round(tp / max(tp + fp, 1), 4),
                "false_alerts_per_100_trading_days": round(fp / nc * 100, 2),
                "recall_by_factor": {f"x{k}": round(v[0] / v[1], 3) for k, v in sorted(by_factor.items())}}

    def matched_plan(budget: float) -> dict | None:
        for thr in range(20, 401, 5):
            r = evaluate(lambda s, sc, thr=thr: naive_rule(s, float(thr)))
            if r["false_alerts_per_100_trading_days"] <= budget:
                return {"threshold_pct": thr, **r}
        return None

    ours = evaluate(lambda s, sc: _flags(sc, "revenue", "log", th))
    plan = evaluate(lambda s, sc: naive_rule(s, 20.0))
    curve = []
    for z in (2.0, 2.5, 3.0, 3.5):
        t = Thresholds(min_dev_pct=th.min_dev_pct, min_rate_points=th.min_rate_points, min_z=z)
        o = evaluate(lambda s, sc, t=t: _flags(sc, "revenue", "log", t))
        m = matched_plan(o["false_alerts_per_100_trading_days"])
        curve.append({"ours_min_z": z, "false_alerts_per_100_trading_days": o["false_alerts_per_100_trading_days"],
                      "ours_recall": o["recall"], "ours_drop_recall_x0.35": o["recall_by_factor"]["x0.35"],
                      "plan_threshold_pct": m and m["threshold_pct"], "plan_recall": m and m["recall"],
                      "plan_drop_recall_x0.35": m and m["recall_by_factor"]["x0.35"]})
    return {"injected_anomalies": runs * per_run, "runs": runs, "factors": factors, "ours": ours,
            "plan_rule_7day_avg_20pct": plan,
            "plan_rule_at_equal_false_alert_budget": matched_plan(ours["false_alerts_per_100_trading_days"]),
            "tradeoff_curve": curve}
