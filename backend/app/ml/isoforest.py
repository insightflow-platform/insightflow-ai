"""Isolation Forest anomaly detector on daily revenue features, benchmarked against the existing
robust-z detector (anomaly.py) with the SAME injected-anomaly protocol (same seed => same injections).

Features (causal: only days before t are used for the baselines, trading days only):
  r_7d        log(revenue_t / mean of the previous 7 trading days)
  r_dow6w     log(revenue_t / median of the same weekday over the previous 6 weeks)
  r_28d       log(revenue_t / median of the previous 28 trading days)
  trend_7_28  log(mean of previous 7 days / median of previous 28 days)   (context: is the level moving?)

Protocol (per injection run): the forest is fitted unsupervised on the days BEFORE TRAIN_END (the injected
series, so any injected anomaly there is just contamination, as it would be in production) and every day from
TRAIN_END on is scored. Both detectors are compared on exactly those evaluation days, at equal false-alert
budgets (false alerts per 100 trading days). For each budget the best threshold with false alerts <= budget is
taken on the evaluation trials for EVERY detector (the same oracle-threshold practice the plan-rule comparison
in anomaly.benchmark already uses), which is the most favourable reading for the new detector. A separate
"calibrated operating point" takes the production threshold from different injections (seed 11) and measures it
on the reporting injections (seed 7), which is what a deployed detector would experience.
"""
from __future__ import annotations

import datetime as dt

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.ml import anomaly as A

FEATURES = ["r_7d", "r_dow6w", "r_28d", "trend_7_28"]
TRAIN_END = pd.Timestamp("2010-12-01")
BUDGETS = (1.0, 2.0, 4.0, 8.0)          # false alerts per 100 trading days
CALIBRATION_SEED, CALIBRATION_BUDGET = 11, 1.7
IF_PARAMS = {"n_estimators": 200, "max_samples": 256, "contamination": "auto", "random_state": 42}
MODEL_NAME = "anomaly_isoforest"


def features(s: pd.Series) -> pd.DataFrame:
    """Daily features from a revenue series over trading days (see module docstring)."""
    s = s.astype(float).clip(lower=1.0)
    prev = s.shift(1)
    m7 = prev.rolling(7, min_periods=7).mean()
    m28 = prev.rolling(28, min_periods=14).median()
    dow = pd.Series(index=s.index, dtype=float)
    for wd in range(7):
        sub = s[s.index.weekday == wd]
        if len(sub):
            dow.loc[sub.index] = sub.shift(1).rolling(6, min_periods=3).median()
    return pd.DataFrame({"r_7d": np.log(s / m7), "r_dow6w": np.log(s / dow), "r_28d": np.log(s / m28),
                         "trend_7_28": np.log(m7 / m28)}).replace([np.inf, -np.inf], np.nan)


def fit(feat: pd.DataFrame, train_mask: pd.Series | None = None) -> IsolationForest:
    x = feat.dropna() if train_mask is None else feat[train_mask].dropna()
    return IsolationForest(**{**IF_PARAMS, "max_samples": min(IF_PARAMS["max_samples"], len(x))}).fit(x[FEATURES])


def score(model: IsolationForest, feat: pd.DataFrame) -> pd.Series:
    """Higher = more anomalous (negated sklearn score_samples). NaN where features are missing."""
    out = pd.Series(np.nan, index=feat.index)
    ok = feat[FEATURES].notna().all(axis=1)
    if ok.any():
        out[ok] = -model.score_samples(feat.loc[ok, FEATURES])
    return out


def _ecdf(train_vals: np.ndarray, v: pd.Series) -> pd.Series:
    t = np.sort(train_vals[~np.isnan(train_vals)])
    return pd.Series(np.searchsorted(t, v.to_numpy(), side="right") / max(len(t), 1), index=v.index)


def _prepare(series: dict, closed: set, seed: int, runs: int, per_run: int) -> list[dict]:
    out = []
    for s, sc, inj, valid in A.injection_trials(series, closed, runs, per_run, seed):
        feat = features(s)
        train = feat.index < TRAIN_END
        m = fit(feat, pd.Series(train, index=feat.index))
        sif = score(m, feat)
        z = sc.z.abs()
        ens = 0.5 * _ecdf(z[train].to_numpy(), z.fillna(0)) + 0.5 * _ecdf(sif[train].to_numpy(), sif.fillna(0))
        ev = valid & ~pd.Series(train, index=feat.index) & sif.notna()
        out.append({"s": s, "sc": sc, "inj": inj, "eval": ev, "if": sif, "z": z, "ens": ens})
    return out


def _eval(trials: list[dict], flag_fn) -> dict:
    tp = fp = n = nc = 0
    by_factor: dict[float, list[int]] = {}
    for t in trials:
        f = flag_fn(t) & t["eval"]
        inj = {d: fac for d, fac in t["inj"].items() if bool(t["eval"].get(d, False))}
        for d, fac in inj.items():
            by_factor.setdefault(fac, [0, 0])[1] += 1
            if bool(f.get(d, False)):
                tp += 1
                by_factor[fac][0] += 1
        fp += int(f[~f.index.isin(list(t["inj"]))].sum())
        n += len(inj)
        nc += int(t["eval"].sum()) - len(inj)
    return {"recall": round(tp / max(n, 1), 4), "precision": round(tp / max(tp + fp, 1), 4),
            "false_alerts_per_100_trading_days": round(fp / max(nc, 1) * 100, 2),
            "recall_by_factor": {f"x{k}": round(v[0] / v[1], 3) for k, v in sorted(by_factor.items())},
            "injected_in_eval_window": n}


def _best_at_budget(trials: list[dict], key: str, budget: float, grid: np.ndarray) -> dict | None:
    """Highest-recall threshold on `grid` whose false-alert rate is <= budget."""
    best = None
    for thr in grid:
        r = _eval(trials, lambda t, thr=thr: t[key] >= thr)
        if r["false_alerts_per_100_trading_days"] <= budget and (best is None or r["recall"] > best["recall"]):
            best = {"threshold": round(float(thr), 4), **r}
    return best


def benchmark(series: dict, closed: set, runs: int = 30, per_run: int = 12, seed: int = 7) -> dict:
    trials = _prepare(series, closed, seed, runs, per_run)
    th = A.Thresholds()
    # the existing detector keeps its own filters (>= 25 % deviation, volume floor) and sweeps only the z cut-off
    z_grid = np.round(np.arange(1.5, 8.01, 0.1), 2)

    def existing_at(z: float, t: dict) -> pd.Series:
        return A._flags(t["sc"], "revenue", "log", A.Thresholds(th.min_dev_pct, th.min_rate_points, z))

    def best_existing(budget: float) -> dict | None:
        best = None
        for z in z_grid:
            r = _eval(trials, lambda t, z=z: existing_at(float(z), t))
            if r["false_alerts_per_100_trading_days"] <= budget and (best is None or r["recall"] > best["recall"]):
                best = {"min_z": float(z), **r}
        return best

    pool_if = np.concatenate([t["if"][t["eval"]].to_numpy() for t in trials])
    pool_ens = np.concatenate([t["ens"][t["eval"]].to_numpy() for t in trials])
    grid_if = np.unique(np.quantile(pool_if, np.linspace(0.5, 0.9995, 150)))
    grid_ens = np.unique(np.quantile(pool_ens, np.linspace(0.5, 0.9995, 150)))
    rows = []
    for b in BUDGETS:
        rows.append({"budget_false_alerts_per_100_days": b, "existing_robust_z": best_existing(b),
                     "isolation_forest": _best_at_budget(trials, "if", b, grid_if),
                     "ensemble_rank_average": _best_at_budget(trials, "ens", b, grid_ens)})

    def mean_recall(k: str) -> float:
        return float(np.mean([(r[k] or {"recall": 0.0})["recall"] for r in rows]))

    means = {"existing_robust_z": mean_recall("existing_robust_z"), "isolation_forest": mean_recall("isolation_forest"),
             "ensemble_rank_average": mean_recall("ensemble_rank_average")}
    # primary: the existing detector stays primary unless another detector beats its mean recall by MORE than one
    # standard error of a recall estimate at this sample size (differences inside the noise are not a win)
    n_inj = (rows[0]["existing_robust_z"] or {"injected_in_eval_window": 1})["injected_in_eval_window"]
    se = float(np.sqrt(means["existing_robust_z"] * (1 - means["existing_robust_z"]) / max(n_inj, 1)))
    best_alt = max(("isolation_forest", "ensemble_rank_average"), key=means.get)
    gain = means[best_alt] - means["existing_robust_z"]
    primary = best_alt if gain > se else "existing_robust_z"
    reason = (f"mean recall at equal false-alert budgets {BUDGETS}: " + ", ".join(f"{k} {v:.3f}" for k, v in means.items()) +
              f". Best alternative ({best_alt}) differs from the existing detector by {gain:+.3f}; one standard error of a recall "
              f"estimate over {n_inj} injected anomalies is {se:.3f}, so " +
              (f"{best_alt} is a real improvement and becomes primary." if primary == best_alt else
               "the existing detector stays primary (the difference is within noise)."))
    # production operating point: threshold calibrated on different injections, measured on the reporting ones
    calib = _prepare(series, closed, CALIBRATION_SEED, runs, per_run)
    cpool = np.concatenate([t["if"][t["eval"]].to_numpy() for t in calib])
    cgrid = np.unique(np.quantile(cpool, np.linspace(0.5, 0.9995, 150)))
    cal = _best_at_budget(calib, "if", CALIBRATION_BUDGET, cgrid)
    cal_thr = cal["threshold"] if cal else float(np.quantile(cpool, 0.99))
    op = _eval(trials, lambda t: t["if"] >= cal_thr)
    return {
        "protocol": {"injected_anomalies": runs * per_run, "runs": runs, "per_run": per_run, "seed": seed,
                     "factors": A.INJECT_FACTORS, "same_injections_as": "anomaly_benchmark",
                     "train_end": str(TRAIN_END.date()), "evaluation": "days on/after train_end with valid features",
                     "threshold_selection": "oracle best threshold per budget on the evaluation trials, for every detector"},
        "features": FEATURES, "params": IF_PARAMS,
        "budgets": rows, "mean_recall_over_budgets": {k: round(v, 4) for k, v in means.items()},
        "primary": primary, "primary_reason": reason,
        "calibrated_operating_point": {"calibration_seed": CALIBRATION_SEED, "calibration_budget": CALIBRATION_BUDGET,
                                       "threshold": round(cal_thr, 4), "on_reporting_injections": op},
    }


# ------------------------------------------------------------------ production model
def fit_production(series: dict, closed: set, runs: int = 30, per_run: int = 12) -> tuple[dict, dict]:
    """Fit on all history, calibrate the alert threshold on injection seed 11. Returns (bundle, metrics)."""
    rev = series["company"].revenue
    feat = features(rev)
    model = fit(feat)
    calib = _prepare(series, closed, CALIBRATION_SEED, runs, per_run)
    cpool = np.concatenate([t["if"][t["eval"]].to_numpy() for t in calib])
    cgrid = np.unique(np.quantile(cpool, np.linspace(0.5, 0.9995, 150)))
    best = _best_at_budget(calib, "if", CALIBRATION_BUDGET, cgrid)
    thr = best["threshold"] if best else float(np.quantile(cpool, 0.99))
    metrics = {"validation_recall_at_budget": best["recall"] if best else 0.0,
               "validation_false_alerts_per_100_trading_days": best["false_alerts_per_100_trading_days"] if best else None,
               "calibration_seed": CALIBRATION_SEED, "calibration_budget": CALIBRATION_BUDGET, "threshold": thr}
    bundle = {"model": model, "features": FEATURES, "threshold": thr, "params": IF_PARAMS,
              "trained_through": str(rev.index.max().date()), "trained_rows": int(feat.dropna().shape[0]),
              "created": dt.datetime.now(dt.UTC).isoformat()}
    return bundle, metrics


def save_bundle(bundle: dict, path) -> None:
    joblib.dump(bundle, path)


def load_bundle(path) -> dict:
    """Only call on a file whose sha256 the registry has verified (joblib is pickle)."""
    return joblib.load(path)


def score_day(bundle: dict, rev: pd.Series, day: pd.Timestamp, value: float | None = None) -> dict:
    s = rev.astype(float).copy()
    if value is not None:
        s.loc[day] = float(value)
    f = features(s)
    if day not in f.index or f.loc[day, FEATURES].isna().any():
        return {"available": False, "reason": "not enough trading-day history before this date"}
    sc = float(-bundle["model"].score_samples(f.loc[[day], FEATURES])[0])
    return {"available": True, "score": round(sc, 4), "threshold": round(bundle["threshold"], 4),
            "is_anomaly": sc >= bundle["threshold"],
            "features": {k: round(float(f.loc[day, k]), 4) for k in FEATURES}}
