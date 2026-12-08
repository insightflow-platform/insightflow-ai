"""Population Stability Index (PSI) per key feature: training window vs latest window.

PSI = sum_i (a_i - e_i) * ln(a_i / e_i) over 10 quantile bins of the training window
(e = share of the training window, a = share of the latest window). Usual reading: < 0.10 stable,
0.10-0.25 moderate shift, > 0.25 significant shift. Seasonal features (days to Christmas, year-over-year
ratios) shift every autumn by construction, so a high PSI there is a prompt to look, not proof of a broken model.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from psycopg.types.json import Jsonb

from app.core import db

LATEST_DAYS = 90
FORECAST_KEYS = ["level7_ratio", "level91_ratio", "dow_profile_ratio", "last_same_dow_ratio", "ly_growth", "ly_same_dow_ratio"]
CHURN_KEYS = ["recency_days", "freq_90d", "monetary_90d", "avg_gap_days", "overdue_ratio", "trend_90d", "active_months_12m"]


def psi(ref, cur, bins: int = 10) -> float:
    ref = np.asarray(ref, dtype=float)
    cur = np.asarray(cur, dtype=float)
    ref, cur = ref[~np.isnan(ref)], cur[~np.isnan(cur)]
    if len(ref) < 30 or len(cur) < 10:
        return float("nan")
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:                                   # (almost) constant feature
        return 0.0 if np.allclose(ref.mean(), cur.mean()) else float("inf")
    edges[0], edges[-1] = -np.inf, np.inf
    e = np.histogram(ref, edges)[0] / len(ref)
    a = np.histogram(cur, edges)[0] / len(cur)
    e, a = np.clip(e, 1e-4, None), np.clip(a, 1e-4, None)
    return float(np.sum((a - e) * np.log(a / e)))


def status(v: float) -> str:
    return "stable" if v < 0.10 else "moderate" if v < 0.25 else "significant"


def _result(feats: dict[str, tuple], ref_win: dict, cur_win: dict) -> dict:
    out = {}
    for f, (ref, cur) in feats.items():
        v = psi(ref, cur)
        if np.isnan(v):
            continue
        v = min(v, 99.0)
        out[f] = {"psi": round(v, 4), "status": status(v), "reference_window": ref_win, "latest_window": cur_win}
    return out


def compute(name: str, src=None) -> dict:
    """PSI per key feature for one registered model."""
    if name.startswith("forecast_"):
        from app.ml import forecast
        from app.ml.data import daily_series
        s = daily_series()
        fr = forecast._Frame(s, name.split("_", 1)[1])
        trading = [d for d in s.index if s.is_trading[d]]
        latest = trading[-LATEST_DAYS:]
        ref = [d for d in trading[:-LATEST_DAYS] if d >= trading[0] + pd.Timedelta(days=100)][::3]
        fa = pd.DataFrame([fr.features(t, 7) for t in ref])
        fb = pd.DataFrame([fr.features(t, 7) for t in latest])
        return _result({k: (fa[k], fb[k]) for k in FORECAST_KEYS},
                       {"origins": f"{ref[0].date()}..{ref[-1].date()}", "n": len(ref)},
                       {"origins": f"{latest[0].date()}..{latest[-1].date()}", "n": len(latest)})
    if name == "churn":
        from app.ml import churn
        from app.ml.data import last_data_date
        src = src or churn.Source()
        end = pd.Timestamp(last_data_date())
        cuts = [c for c in pd.date_range("2010-03-01", end - pd.Timedelta(days=LATEST_DAYS), freq="MS")]
        ref = pd.concat([src.snapshot(c, with_label=False) for c in cuts], ignore_index=True)
        cur = src.snapshot(end, with_label=False)
        return _result({k: (ref[k], cur[k]) for k in CHURN_KEYS},
                       {"snapshots": f"{cuts[0].date()}..{cuts[-1].date()}", "n": int(len(ref))},
                       {"snapshots": str(end.date()), "n": int(len(cur))})
    if name in ("anomaly_isoforest", "anomaly_detector"):
        from app.ml import anomaly, isoforest
        series, _, _ = anomaly.load_series()
        f = isoforest.features(series["company"].revenue).dropna()
        ref, cur = f.iloc[:-LATEST_DAYS], f.iloc[-LATEST_DAYS:]
        return _result({k: (ref[k], cur[k]) for k in isoforest.FEATURES},
                       {"days": f"{ref.index[0].date()}..{ref.index[-1].date()}", "n": len(ref)},
                       {"days": f"{cur.index[0].date()}..{cur.index[-1].date()}", "n": len(cur)})
    raise ValueError(f"no drift definition for {name}")


def store(name: str, version: int | None, result: dict) -> int:
    with db.app_conn() as conn, conn.transaction():          # one transaction => one computed_at for the whole run
        for f, r in result.items():
            conn.execute("""INSERT INTO app.model_drift (model_name, version, feature, psi, status, reference_window, latest_window)
                            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                         (name, version, f, r["psi"], r["status"], Jsonb(r["reference_window"]), Jsonb(r["latest_window"])))
    return len(result)

def latest(name: str) -> dict:
    rows = db.fetch_all("""SELECT feature, psi, status, reference_window, latest_window, computed_at, version FROM app.model_drift
                           WHERE model_name = %s AND computed_at = (SELECT max(computed_at) FROM app.model_drift WHERE model_name = %s)
                           ORDER BY psi DESC""", (name, name))
    if not rows:
        return {"model": name, "computed": False, "features": [],
                "note": "drift has not been computed yet: call with refresh=true or retrain the model"}
    worst = max(rows, key=lambda r: r["psi"])
    return {"model": name, "computed": True, "computed_at": rows[0]["computed_at"].isoformat(), "version": rows[0]["version"],
            "overall_status": worst["status"], "max_psi": round(worst["psi"], 4),
            "thresholds": {"moderate": 0.10, "significant": 0.25}, "method": "PSI, 10 training-quantile bins",
            "features": [{"feature": r["feature"], "psi": round(r["psi"], 4), "status": r["status"],
                          "reference_window": r["reference_window"], "latest_window": r["latest_window"]} for r in rows]}


def refresh(name: str, version: int | None, src=None) -> dict:
    res = compute(name, src)
    store(name, version, res)
    return latest(name)
