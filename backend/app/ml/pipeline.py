"""End-to-end ML pipeline: evaluate -> train -> register candidate -> promotion gate -> score -> persist.
Used by the CLI (scripts/train_models.py), the legacy /ml/retrain and the registry's background retrain jobs.

Every trained artifact becomes a registry CANDIDATE; it goes live only through the promotion gate
(registry.promote): the first version of a model is accepted, later ones must beat the active version's stored
validation metric."""
from __future__ import annotations

import datetime as dt
import io
import json
import logging
import time

import numpy as np
import pandas as pd
import xgboost as xgb
from psycopg.types.json import Jsonb

from app.core import db
from app.core.config import get_settings
from app.ml import anomaly as A
from app.ml import churn, drift, forecast, isoforest, registry
from app.ml.data import last_data_date

log = logging.getLogger("insightflow.pipeline")


def register(name: str, meta: dict, metrics: dict) -> None:
    """Legacy app.model_registry row (still read by /ml/models for the anomaly detector)."""
    db.execute("UPDATE app.model_registry SET is_active = false WHERE model_name = %s", (name,))
    db.execute("""INSERT INTO app.model_registry (model_name, version, metrics, params, is_active)
                  VALUES (%s, %s, %s, %s, true)
                  ON CONFLICT (model_name, version) DO UPDATE SET metrics = EXCLUDED.metrics, is_active = true""",
               (name, meta["version"], Jsonb(metrics), Jsonb(meta.get("params") or {})))


def shap_consistency(src: churn.Source, booster: xgb.Booster) -> dict:
    """Proof that XGBoost's built-in TreeSHAP equals the `shap` library on the churn model."""
    import shap  # heavy import, training only

    sample = src.snapshot(pd.Timestamp("2011-09-01"), with_label=False).sample(500, random_state=1)
    native = booster.predict(xgb.DMatrix(sample[churn.FEATURES], feature_names=churn.FEATURES), pred_contribs=True)[:, :-1]
    lib = shap.TreeExplainer(booster).shap_values(sample[churn.FEATURES])
    return {"rows": 500, "max_abs_difference": float(np.abs(native - lib).max())}


def score_churn(src: churn.Source) -> dict:
    s = get_settings()
    end = pd.Timestamp(last_data_date())
    snaps = list(pd.date_range(end - pd.DateOffset(months=6), end, freq="MS")) + [end]
    frames = []
    for cut in snaps:
        f = churn.score(src, cut, s.churn_amber_threshold, s.churn_risk_threshold)
        f["snapshot_date"] = cut.date()
        frames.append(f[["snapshot_date", "customer_id", "churn_probability", "risk_level", "top_drivers", "model_version"]])
    allf = pd.concat(frames)
    db.execute("DELETE FROM app.churn_scores")
    buf = io.StringIO()
    allf.assign(top_drivers=allf.top_drivers.map(json.dumps)).to_csv(buf, index=False, header=False)
    with db.app_conn() as conn, conn.cursor() as cur:
        with cur.copy("COPY app.churn_scores (snapshot_date, customer_id, churn_probability, risk_level, top_drivers, "
                      "model_version) FROM STDIN WITH (FORMAT csv)") as cp:
            cp.write(buf.getvalue())
    latest = allf[allf.snapshot_date == end.date()]
    return {"snapshots": [str(x.date()) for x in snaps], "rows": int(len(allf)),
            "latest_distribution": latest.risk_level.value_counts().to_dict()}


def store_forecasts(meta: dict, target: str) -> None:
    fc = forecast.forecast(target, forecast.MAX_H)
    db.execute("DELETE FROM app.forecasts WHERE target = %s", (target,))
    for r in fc["daily"]:
        db.execute("""INSERT INTO app.forecasts (model_version, target, forecast_date, predicted, lower_bound, upper_bound)
                      VALUES (%s,%s,%s,%s,%s,%s)""", (meta["version"], target, r["date"], r["predicted"], r["lower"], r["upper"]))


def _decision(name: str, cand: dict, res: dict) -> dict:
    return {"candidate_version": cand["version"], "promoted": res["promoted"], "gate": res["gate"]["checks"],
            "validation_metric": cand["validation_metric"], "candidate_validation_value": cand["validation_value"],
            "active_version": (registry.get_active(name) or {}).get("version"),
            "outcome": "promoted" if res["promoted"] else "rejected_by_gate"}


def _unchanged(name: str, active: dict, ev: dict, actor: str, extra: dict, src=None) -> dict:
    """Retraining on unchanged data reproduces the active artifact byte for byte: no new version is created; the fresh
    evaluation is attached to the active version instead."""
    registry.record_evaluation(name, active["version"], "retrain_no_change", {"validation_metric": active["validation_metric"],
                               "validation_value": active["validation_value"]}, None, actor)
    if extra.get("horizons"):
        registry.record_evaluation(name, active["version"], "horizon_backtest", extra, None, actor)
    drift.refresh(name, active["version"], src)
    return {"candidate_version": None, "promoted": False, "gate": [], "validation_metric": active["validation_metric"],
            "candidate_validation_value": active["validation_value"], "active_version": active["version"],
            "outcome": "unchanged_artifact"}


# ------------------------------------------------------------------ per-model trainers (shared by CLI and jobs)
def train_forecast(target: str, actor: str) -> tuple[dict, dict]:
    name = f"forecast_{target}"
    ev = forecast.evaluate(target)
    booster, meta = forecast.fit_final(target, ev)
    same = registry.identical_to_active(name, booster)
    if same:
        out = _unchanged(name, same, ev, actor, {"horizons": ev.get("horizons")})
        has_rows = (db.fetch_one("SELECT count(*) AS n FROM app.forecasts WHERE target = %s", (target,)) or {}).get("n", 0) > 0
        if not has_rows:
            store_forecasts(meta, target)
        return ev, out
    cand = registry.register_xgb_candidate(name, booster, meta, ev, actor)
    res = registry.promote(name, cand["version"], actor)
    out = _decision(name, cand, res)
    if res["promoted"]:
        register(name, meta, ev)
        store_forecasts(meta, target)
    drift.refresh(name, out["active_version"])
    return ev, out


def train_churn(actor: str, src: churn.Source | None = None) -> tuple[dict, dict, churn.Source]:
    src = src or churn.Source()
    ev, sel = churn.evaluate(src)
    booster, meta = churn.fit_final(src, sel, ev)
    ev["shap_consistency"] = shap_consistency(src, booster)
    meta["evaluation"] = ev
    same = registry.identical_to_active("churn", booster)
    if same:
        out = _unchanged("churn", same, ev, actor, {}, src)
        has_scores = (db.fetch_one("SELECT count(*) AS n FROM app.churn_scores") or {}).get("n", 0) > 0
        if not has_scores:
            out["scoring"] = score_churn(src)
        return ev, out, src
    cand = registry.register_xgb_candidate("churn", booster, meta, ev, actor)
    res = registry.promote("churn", cand["version"], actor)
    out = _decision("churn", cand, res)
    if res["promoted"]:
        register("churn", meta, ev)
        out["scoring"] = score_churn(src)
    drift.refresh("churn", out["active_version"], src)
    return ev, out, src


def train_isoforest(actor: str, bench: dict | None = None) -> dict:
    series, closed, _ = A.load_series()
    bundle, metrics = isoforest.fit_production(series, closed)
    ev = {**metrics, **({"benchmark": bench} if bench else {})}

    def write(d):
        isoforest.save_bundle(bundle, d / "anomaly_isoforest.joblib")
        (d / "anomaly_isoforest.meta.json").write_text(json.dumps({k: v for k, v in bundle.items() if k != "model"}, indent=2, default=str),
                                                       encoding="utf-8")
        return "anomaly_isoforest.joblib", "anomaly_isoforest.meta.json"
    cand = registry.register_version("anomaly_isoforest", write, features=isoforest.FEATURES, metrics=ev,
                                     artifact_version=dt.datetime.now(dt.UTC).strftime("%Y%m%d%H%M"),
                                     data_window={"end": bundle["trained_through"]}, created_by=actor)
    res = registry.promote("anomaly_isoforest", cand["version"], actor)
    out = _decision("anomaly_isoforest", cand, res)
    drift.refresh("anomaly_isoforest", out["active_version"])
    return out


def register_anomaly_detector(bench: dict, actor: str) -> dict:
    """The robust-z detector has no fitted parameters: a new registry version is made only if its configuration
    changed; otherwise the new benchmark is stored as an evaluation of the active version."""
    registry.ensure_bootstrapped("anomaly_detector")
    active = registry.get_active("anomaly_detector")
    label = dt.datetime.now(dt.UTC).strftime("%Y%m%d%H%M")
    if active and active["artifact_sha256"] == registry.config_sha():
        registry.record_evaluation("anomaly_detector", active["version"], "benchmark", bench, None, actor)
        return {"candidate_version": None, "outcome": "unchanged_config", "active_version": active["version"]}
    cand = registry._register_anomaly_config("anomaly_detector", bench, label, actor)
    res = registry.promote("anomaly_detector", cand["version"], actor)
    return _decision("anomaly_detector", cand, res)


def retrainers() -> dict:
    """name -> fn(actor) -> job result (used by registry.run_job)."""
    def fc(target):
        def run(actor):
            ev, out = train_forecast(target, actor)
            return {**out, "summary": {"wape_pct": ev["wape_pct"], "horizons": {k: {"n_origins": v.get("n_origins"), "wape_pct": (v.get("wape_pct") or {}).get("xgboost")}
                                                                                    for k, v in ev["horizons"].items()}}}
        return run

    def ch(actor):
        ev, out, _ = train_churn(actor)
        return {**out, "summary": {"test_roc_auc": ev["test"]["xgboost"]["roc_auc"], "validation_auc": ev["validation_auc"]}}
    return {"forecast_revenue": fc("revenue"), "forecast_units": fc("units"), "churn": ch,
            "anomaly_isoforest": lambda actor: train_isoforest(actor)}


def train_all(backfill_alerts: bool = True, actor: str = "train_models") -> dict:
    t0 = time.time()
    registry.ensure_bootstrapped()
    report: dict = {"started_at": dt.datetime.now(dt.UTC).isoformat(), "registry": {}}
    for target in ("revenue", "units"):
        ev, out = train_forecast(target, actor)
        report[f"forecast_{target}"] = {k: v for k, v in ev.items() if k != "backtest_series"}
        report["registry"][f"forecast_{target}"] = out
    ev, out, src = train_churn(actor)
    report["churn"] = ev
    report["registry"]["churn"] = out
    if "scoring" in out:
        report["churn_scoring"] = out["scoring"]
    else:                                   # candidate not promoted: scores in the table still come from the active model
        report["churn_scoring"] = {"note": "candidate not promoted; app.churn_scores unchanged"}
    series, closed, _ = A.load_series()
    bench = A.benchmark(series, closed)
    report["anomaly_benchmark"] = bench
    anomaly_meta = {"version": dt.datetime.now(dt.UTC).strftime("%Y%m%d%H%M"),
                    "params": {"min_dev_pct": get_settings().anomaly_min_deviation_pct,
                               "min_robust_z": get_settings().anomaly_min_robust_z}}
    register("anomaly_detector", anomaly_meta, bench)
    report["registry"]["anomaly_detector"] = register_anomaly_detector(bench, actor)
    drift.refresh("anomaly_detector", (registry.get_active("anomaly_detector") or {}).get("version"))
    ibench = isoforest.benchmark(series, closed)
    report["anomaly_isoforest"] = ibench
    report["anomaly_primary"] = {"detector": ibench["primary"], "reason": ibench["primary_reason"],
                                 "isolation_forest_available": True}
    report["registry"]["anomaly_isoforest"] = train_isoforest(actor, ibench)
    if backfill_alerts:
        from app.services.anomaly_service import backfill
        report["anomaly_backfill"] = backfill()
    report["drift"] = {n: drift.latest(n) for n in registry.MODELS}
    report["duration_s"] = round(time.time() - t0, 1)
    return report