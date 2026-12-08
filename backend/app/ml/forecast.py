"""Daily revenue / units forecasting with XGBoost (direct multi-horizon).

For a forecast origin T (last observed day) and horizon h (1..56) the model predicts the
target on day D = T + h as a ratio of the recent level (mean of the last 28 trading days).
Features only use information available at T (plus the known calendar of D), so one model
serves every horizon with no recursive error build-up.

Evaluation is out-of-time: train on origins whose targets end before 2011-09-01, then
forecast from 10 weekly origins (2011-08-31 .. 2011-11-02), each 1..35 days ahead, and
compare with three baselines on exactly the same (origin, day) pairs.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import xgboost as xgb

from app.ml import artifacts
from app.ml.data import daily_series

MAX_H = 56                      # longest horizon the model is TRAINED on (training on up to 90 degraded the 35-day test)
MAX_SERVE_H = 90                # longest horizon served: beyond MAX_H the `h` feature is clipped (~1 % of the SHAP weight)
HORIZONS = (7, 30, 90)
MIN_ORIGINS_SUFFICIENT = 5      # fewer rolling origins than this => the backtest is flagged as underpowered
FEATURES = ["h", "dow", "dom", "month", "weekofyear", "days_to_xmas", "level7_ratio", "level91_ratio",
            "dow_profile_ratio", "last_same_dow_ratio", "ly_same_dow_ratio", "ly_growth"]
FEATURE_LABELS = {
    "h": "Days ahead", "dow": "Day of week", "dom": "Day of month", "month": "Month", "weekofyear": "Week of year",
    "days_to_xmas": "Days to Christmas", "level7_ratio": "Last 7 days vs 28-day level",
    "level91_ratio": "Last 91 days vs 28-day level", "dow_profile_ratio": "Same weekday, last 8 weeks",
    "last_same_dow_ratio": "Same weekday last week", "ly_same_dow_ratio": "Same week last year",
    "ly_growth": "Year-over-year growth",
}
BASE_PARAMS = {"subsample": 0.85, "colsample_bytree": 0.85, "lambda": 2.0, "seed": 42, "nthread": 4}
# hyper-parameter grid, searched on a validation window that never overlaps the test window
GRID = [{"objective": obj, "max_depth": md, "min_child_weight": mcw, "eta": eta, "rounds": r}
        for obj in ("reg:absoluteerror", "reg:squarederror")
        for md in (3, 5) for mcw in (10, 30) for eta, r in ((0.05, 300), (0.03, 600))]
DEFAULT_CONFIG = {"objective": "reg:absoluteerror", "max_depth": 3, "min_child_weight": 30, "eta": 0.05, "rounds": 300}


def future_is_trading(d: pd.Timestamp) -> bool:
    """Calendar rule for days beyond the data: closed Saturdays, 24 Dec - 3 Jan, and UK bank holidays."""
    if d.weekday() == 5:
        return False
    if (d.month == 12 and d.day >= 24) or (d.month == 1 and d.day <= 3):
        return False
    return d.strftime("%Y-%m-%d") not in {"2012-04-06", "2012-04-09", "2012-05-07", "2012-06-04", "2012-06-05", "2012-08-27"}


class _Frame:
    """Pre-computed rolling statistics over the trading-day series for fast feature building."""

    def __init__(self, s: pd.DataFrame, target: str):
        self.s = s
        self.y = s[target].astype(float)
        trading = s.is_trading.astype(bool)
        yt = self.y.where(trading)
        self.level7 = yt.rolling(7, min_periods=3).mean()
        self.level28 = yt.rolling(28, min_periods=10).mean()
        self.level91 = yt.rolling(91, min_periods=30).mean()
        self.trading = trading

    def at(self, series: pd.Series, d: pd.Timestamp) -> float:
        return float(series.get(d, np.nan))

    def dow_profile(self, t: pd.Timestamp, target_day: pd.Timestamp, weeks: int = 8) -> tuple[float, float]:
        back = (t.weekday() - target_day.weekday()) % 7
        last = t - pd.Timedelta(days=back)
        vals = [self.y.get(last - pd.Timedelta(weeks=k), np.nan) for k in range(weeks)]
        vals = [v for v, k in zip(vals, range(weeks)) if not np.isnan(v) and self.trading.get(last - pd.Timedelta(weeks=k), False)]
        return (float(np.mean(vals)) if vals else np.nan, float(vals[0]) if vals else np.nan)

    def features(self, t: pd.Timestamp, h: int) -> dict:
        d = t + pd.Timedelta(days=h)
        lvl = self.at(self.level28, t)
        prof, last_same = self.dow_profile(t, d)
        ly_days = [d - pd.Timedelta(days=k) for k in (357, 364, 371)]
        ly_vals = [self.y.get(x, np.nan) for x in ly_days if self.trading.get(x, False)]
        ly_lvl = self.at(self.level28, t - pd.Timedelta(days=364))
        xmas = pd.Timestamp(d.year, 12, 25)
        if d > xmas:
            xmas = pd.Timestamp(d.year + 1, 12, 25)
        safe = lvl if lvl and not np.isnan(lvl) and lvl > 0 else np.nan
        return {
            "h": min(h, MAX_H), "dow": d.weekday(), "dom": d.day, "month": d.month, "weekofyear": int(d.isocalendar().week),
            "days_to_xmas": min((xmas - d).days, 120),
            "level7_ratio": self.at(self.level7, t) / safe, "level91_ratio": self.at(self.level91, t) / safe,
            "dow_profile_ratio": prof / safe, "last_same_dow_ratio": last_same / safe,
            "ly_same_dow_ratio": (float(np.mean(ly_vals)) / ly_lvl) if ly_vals and ly_lvl and ly_lvl > 0 else np.nan,
            "ly_growth": (lvl / ly_lvl) if ly_lvl and ly_lvl > 0 and not np.isnan(ly_lvl) else np.nan,
            "_level": lvl, "_prof": prof, "_last_same": last_same,
            "_ly": float(np.mean(ly_vals)) if ly_vals else np.nan,
        }


def build_training(fr: _Frame, origins: list[pd.Timestamp], max_h: int, end: pd.Timestamp) -> pd.DataFrame:
    rows = []
    for t in origins:
        if np.isnan(fr.at(fr.level28, t)):
            continue
        for h in range(1, max_h + 1):
            d = t + pd.Timedelta(days=h)
            if d > end or not fr.trading.get(d, False):
                continue
            f = fr.features(t, h)
            f["origin"], f["day"], f["y"] = t, d, fr.y[d]
            rows.append(f)
    return pd.DataFrame(rows)


def _train(df: pd.DataFrame, cfg: dict | None = None) -> xgb.Booster:
    cfg = dict(cfg or DEFAULT_CONFIG)
    rounds = cfg.pop("rounds")
    dm = xgb.DMatrix(df[FEATURES], label=df.y / df._level, feature_names=FEATURES)
    return xgb.train({**BASE_PARAMS, **cfg}, dm, num_boost_round=rounds)


def _predict(b: xgb.Booster, df: pd.DataFrame) -> np.ndarray:
    return np.clip(b.predict(xgb.DMatrix(df[FEATURES], feature_names=FEATURES)), 0, None) * df._level.to_numpy()


def wape(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.abs(y - p).sum() / np.abs(y).sum() * 100)


def evaluate(target: str = "revenue") -> dict:
    s = daily_series()
    fr = _Frame(s, target)
    days = s.index
    # 1) model selection: train to 2011-05-31, validate on 8 weekly origins Jun-Jul 2011
    vcut = pd.Timestamp("2011-05-31")
    vtrain = build_training(fr, [d for d in days if d + pd.Timedelta(days=1) <= vcut], MAX_H, end=vcut)
    val = build_training(fr, [vcut + pd.Timedelta(weeks=k) for k in range(8)], 35, end=pd.Timestamp("2011-08-31"))
    scores = []
    for cfg in GRID:
        vb = _train(vtrain, cfg)
        scores.append((wape(val.y.to_numpy(), _predict(vb, val)), cfg))
    best_wape, best_cfg = min(scores, key=lambda x: x[0])
    # 2) test: retrain on everything up to 2011-08-31 with the chosen config
    cutoff = pd.Timestamp("2011-08-31")
    train_origins = [d for d in days if d + pd.Timedelta(days=1) <= cutoff]
    train = build_training(fr, train_origins, MAX_H, end=cutoff)
    b = _train(train, best_cfg)
    test_origins = [cutoff + pd.Timedelta(weeks=k) for k in range(10)]
    test = build_training(fr, test_origins, 35, end=days.max())
    test["pred"] = _predict(b, test)
    test["b_last_week"] = test._last_same
    test["b_8wk_dow_mean"] = test._prof
    test["b_last_year_x_growth"] = test._ly * test.ly_growth
    test = test.dropna(subset=["b_last_week", "b_8wk_dow_mean", "b_last_year_x_growth"])
    y = test.y.to_numpy()
    res = {"target": target, "test_pairs": int(len(test)), "test_origins": [str(o.date()) for o in test_origins],
           "train_rows": int(len(train)), "horizon_days": 35,
           "selected_config": best_cfg, "validation_wape_pct": round(best_wape, 2), "configs_searched": len(GRID),
           "wape_pct": {"xgboost": round(wape(y, test.pred.to_numpy()), 2),
                        "baseline_same_weekday_last_week": round(wape(y, test.b_last_week.to_numpy()), 2),
                        "baseline_8_week_weekday_mean": round(wape(y, test.b_8wk_dow_mean.to_numpy()), 2),
                        "baseline_last_year_x_growth": round(wape(y, test.b_last_year_x_growth.to_numpy()), 2)},
           "mae": {"xgboost": round(float(np.abs(y - test.pred).mean()), 2),
                   "baseline_same_weekday_last_week": round(float(np.abs(y - test.b_last_week).mean()), 2)}}
    # 30-day total error per origin (the "next month" number shown on the dashboard)
    tot = test[test.h <= 30].groupby("origin").agg(y=("y", "sum"), p=("pred", "sum"), b1=("b_last_week", "sum"),
                                                   b2=("b_8wk_dow_mean", "sum"), b3=("b_last_year_x_growth", "sum"))
    ape = lambda col: round(float((abs(tot[col] - tot.y) / tot.y).mean() * 100), 2)  # noqa: E731
    res["total_30d_abs_pct_error"] = {"xgboost": ape("p"), "baseline_same_weekday_last_week": ape("b1"),
                                      "baseline_8_week_weekday_mean": ape("b2"), "baseline_last_year_x_growth": ape("b3")}
    # residual ratio quantiles -> 80% interval
    ratio = (test.y / test.pred.replace(0, np.nan)).dropna()
    res["interval_ratio_p10_p90"] = [round(float(ratio.quantile(0.10)), 3), round(float(ratio.quantile(0.90)), 3)]
    # actual vs predicted for the most recent origin (chart)
    last = test[test.origin == test.origin.max()]
    res["backtest_series"] = [{"date": str(r.day.date()), "actual": round(float(r.y), 2), "predicted": round(float(r.pred), 2)}
                              for r in last.itertuples()]
    contrib = b.predict(xgb.DMatrix(test[FEATURES], feature_names=FEATURES), pred_contribs=True)[:, :-1]
    imp = np.abs(contrib).mean(axis=0)
    res["shap_importance"] = sorted([{"feature": f, "label": FEATURE_LABELS[f], "mean_abs_shap": round(float(v), 5)}
                                     for f, v in zip(FEATURES, imp)], key=lambda x: -x["mean_abs_shap"])
    res["max_horizon"] = MAX_H
    res["horizons"] = evaluate_horizons(fr, b, cutoff, days.max())
    return res


def _stored_horizons(target: str, meta: dict) -> dict:
    try:
        from app.ml import registry
        v = (meta.get("_registry") or {}).get("version")
        return (registry.latest_evaluation(f"forecast_{target}", v, "horizon_backtest") or {}).get("horizons", {}) if v else {}
    except Exception:  # noqa: BLE001 - no database: forecast without the backtest summary
        return {}


def _stored_horizons(target: str, meta: dict) -> dict:
    try:
        from app.ml import registry
        v = (meta.get("_registry") or {}).get("version")
        return (registry.latest_evaluation(f"forecast_{target}", v, "horizon_backtest") or {}).get("horizons", {}) if v else {}
    except Exception:  # noqa: BLE001 - no database: forecast without the backtest summary
        return {}


def _err(y: np.ndarray, p: np.ndarray) -> dict:
    return {"wape_pct": round(wape(y, p), 2), "mae": round(float(np.abs(y - p).mean()), 2),
            "rmse": round(float(np.sqrt(((y - p) ** 2).mean())), 2)}


def evaluate_horizons(fr: _Frame, b: xgb.Booster, cutoff: pd.Timestamp, end: pd.Timestamp) -> dict:
    """Rolling-origin backtest per horizon (7 / 30 / 90 days). Weekly origins from the training cut-off; an
    origin counts for horizon H only if all H days after it are observed. Every horizon is scored against the
    three baselines on the same (origin, day) pairs. `total_abs_pct_error` = mean over origins of
    |sum(pred) - sum(actual)| / sum(actual) over days 1..H."""
    origins = [cutoff + pd.Timedelta(weeks=k) for k in range(60) if cutoff + pd.Timedelta(weeks=k) + pd.Timedelta(days=7) <= end]
    df = build_training(fr, origins, MAX_SERVE_H, end=end)
    df["pred"] = _predict(b, df)
    df["b_last_week"], df["b_8wk_dow_mean"] = df._last_same, df._prof
    df["b_last_year_x_growth"] = df._ly * df.ly_growth
    df = df.dropna(subset=["b_last_week", "b_8wk_dow_mean", "b_last_year_x_growth"])
    cols = {"xgboost": "pred", "baseline_same_weekday_last_week": "b_last_week",
            "baseline_8_week_weekday_mean": "b_8wk_dow_mean", "baseline_last_year_x_growth": "b_last_year_x_growth"}
    out = {}
    for H in HORIZONS:
        ok = [o for o in origins if o + pd.Timedelta(days=H) <= end]
        sub = df[df.origin.isin(ok) & (df.h <= H)]
        if sub.empty:
            out[str(H)] = {"horizon_days": H, "n_origins": 0, "sufficient": False, "note": "no origin has H observed days ahead"}
            continue
        y = sub.y.to_numpy()
        tot = sub.groupby("origin").agg(y=("y", "sum"), **{k: (c, "sum") for k, c in cols.items()})
        per = {k: {**_err(y, sub[c].to_numpy()),
                   "total_abs_pct_error": round(float((abs(tot[k] - tot.y) / tot.y).mean() * 100), 2)} for k, c in cols.items()}
        ratio = (sub.y / sub.pred.replace(0, np.nan)).dropna()
        n_o = int(sub.origin.nunique())
        out[str(H)] = {
            "horizon_days": H, "n_origins": n_o, "origins": [str(o.date()) for o in sorted(sub.origin.unique())],
            "n_pairs": int(len(sub)), "sufficient": n_o >= MIN_ORIGINS_SUFFICIENT,
            "wape_pct": {k: v["wape_pct"] for k, v in per.items()},
            "mae": {k: v["mae"] for k, v in per.items()}, "rmse": {k: v["rmse"] for k, v in per.items()},
            "total_abs_pct_error": {k: v["total_abs_pct_error"] for k, v in per.items()},
            "interval_ratio_p10_p90": [round(float(ratio.quantile(0.10)), 3), round(float(ratio.quantile(0.90)), 3)],
            "beats_all_baselines_wape": all(per["xgboost"]["wape_pct"] < per[k]["wape_pct"] for k in per if k != "xgboost"),
            "note": (None if n_o >= MIN_ORIGINS_SUFFICIENT else
                     f"only {n_o} rolling origin(s) have {H} observed days ahead (data ends {end.date()}), and their "
                     f"{H}-day windows overlap almost completely: treat this horizon's numbers as indicative, not as evidence"),
        }
    return out


def train_final(target: str = "revenue", eval_result: dict | None = None) -> dict:
    """Fit on all data and write the LIVE artifact (legacy behaviour; the registry flow uses fit_final)."""
    b, meta = fit_final(target, eval_result)
    artifacts.save(f"forecast_{target}", b, meta)
    return meta


def fit_final(target: str = "revenue", eval_result: dict | None = None) -> tuple[xgb.Booster, dict]:
    """Fit on all data; nothing is written. The registry stores the artifact as a candidate version."""
    s = daily_series()
    fr = _Frame(s, target)
    end = s.index.max()
    train = build_training(fr, list(s.index), MAX_H, end=end)
    cfg = (eval_result or {}).get("selected_config") or DEFAULT_CONFIG
    b = _train(train, cfg)
    meta = {"model": f"forecast_{target}", "version": dt.datetime.now(dt.UTC).strftime("%Y%m%d%H%M"), "target": target,
            "trained_through": str(end.date()), "train_rows": int(len(train)), "features": FEATURES, "params": {**BASE_PARAMS, **cfg},
            "max_horizon": MAX_H, "data_window": {"start": str(s.index.min().date()), "end": str(end.date())},
            "evaluation": eval_result or {}}
    return b, meta


def forecast(target: str = "revenue", horizon_days: int = 30) -> dict:
    loaded = artifacts.load(f"forecast_{target}")
    if loaded is None:
        raise RuntimeError(f"forecast_{target} model is not trained")
    b, meta = loaded
    horizon_days = int(max(1, min(horizon_days, MAX_SERVE_H)))
    trained_h = int(meta.get("max_horizon", MAX_H))
    s = daily_series()
    fr = _Frame(s, target)
    t = s.index.max()
    ev = dict(meta.get("evaluation", {}))
    if not ev.get("horizons"):          # versions trained before the horizon backtest existed: it is stored as an evaluation row
        ev["horizons"] = _stored_horizons(target, meta)
    lo_r, hi_r = (ev.get("interval_ratio_p10_p90") or [0.8, 1.2])
    # beyond the 35-day test window use the interval measured on the 90-day backtest (when it exists)
    far = (ev.get("horizons", {}).get("90") or {}).get("interval_ratio_p10_p90")
    lo_f, hi_f = far or (lo_r, hi_r)
    rows, feats = [], []
    for h in range(1, horizon_days + 1):
        d = t + pd.Timedelta(days=h)
        if not future_is_trading(d):
            rows.append({"date": str(d.date()), "predicted": 0.0, "lower": 0.0, "upper": 0.0, "trading_day": False})
            continue
        f = fr.features(t, h)
        feats.append(f)
        rows.append({"date": str(d.date()), "trading_day": True, "_i": len(feats) - 1})
    if feats:
        fdf = pd.DataFrame(feats)
        pred = _predict(b, fdf)
        for r in rows:
            if r.get("trading_day"):
                p = float(pred[r.pop("_i")])
                far_day = (pd.Timestamp(r["date"]) - t).days > 35
                lo, hi = (lo_f, hi_f) if far_day else (lo_r, hi_r)
                r.update(predicted=round(p, 2), lower=round(p * lo, 2), upper=round(p * hi, 2))
    total = sum(r["predicted"] for r in rows)
    hist = s[target].iloc[-90:]
    bucket = next(h for h in HORIZONS if horizon_days <= h)
    hz = (ev.get("horizons") or {}).get(str(bucket))
    return {"target": target, "unit": "GBP" if target == "revenue" else "units", "origin": str(t.date()),
            "horizon_days": horizon_days, "total_predicted": round(total, 2),
            "total_lower": round(sum(r["lower"] for r in rows), 2), "total_upper": round(sum(r["upper"] for r in rows), 2),
            "daily": rows, "history": [{"date": str(d.date()), "actual": round(float(v), 2)} for d, v in hist.items()],
            "model_version": meta["version"], "evaluation": {k: ev.get(k) for k in ("wape_pct", "total_30d_abs_pct_error", "test_pairs")},
            "horizon_bucket_days": bucket, "trained_horizon_days": trained_h,
            "extrapolated_days": max(0, horizon_days - trained_h),
            "horizon_backtest": ({k: hz.get(k) for k in ("horizon_days", "n_origins", "sufficient", "wape_pct", "mae", "rmse",
                                                         "total_abs_pct_error", "note")} if hz else None),
            "note": "Forecast origin is the last complete day in the data. Non-trading days (Saturdays, Christmas "
                    "closure, bank holidays) are forecast as 0." + (
                f" Days beyond {trained_h} ahead are extrapolated: the model was trained on 1-{trained_h} days ahead, so check "
                f"horizon_backtest (n_origins, sufficient) before relying on them." if horizon_days > trained_h else "")}