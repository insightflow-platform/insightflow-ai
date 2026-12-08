"""Model operations: registry, retrain jobs, promotion, rollback, drift, anomaly scoring. Tag: mlops."""
from __future__ import annotations

import datetime as dt

import pandas as pd
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.security import Principal, get_principal, require_admin
from app.ml import drift, registry

router = APIRouter()


class PromoteIn(BaseModel):
    version: int = Field(ge=1)


class AnomalyScoreIn(BaseModel):
    date: dt.date | None = Field(default=None, description="trading day to score (default: last complete day)")
    revenue: float | None = Field(default=None, ge=0, description="optional what-if revenue for that day (replaces the observed value)")


def _reg(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except registry.RegistryError as exc:
        raise HTTPException(exc.status, detail={"error": exc.message, **exc.extra}) from exc


def _name(name: str) -> str:
    if name not in registry.MODELS:
        raise HTTPException(404, detail={"error": f"unknown model '{name}'", "known": sorted(registry.MODELS)})
    return name


@router.get("/models", tags=["mlops"])
def models(_: Principal = Depends(get_principal)):
    registry.ensure_bootstrapped()
    out = []
    for name in registry.MODELS:
        active = registry.get_active(name)
        out.append({"model": name, "description": registry.DESCRIPTIONS[name], "retrainable": registry.MODELS[name]["retrain"],
                    "validation_metric": active["validation_metric"] if active else None,
                    "active": ({k: active[k] for k in ("version", "artifact_version", "artifact_sha256", "trained_at", "data_window", "features",
                                                       "validation_metric", "validation_value", "promoted_at")} if active else None),
                    "versions": registry.db.fetch_one("SELECT count(*) AS n FROM app.model_versions WHERE model_name = %s", (name,))["n"]})
    return {"models": out}


@router.get("/models/health", tags=["mlops"])
def models_health(_: Principal = Depends(get_principal)):
    items = registry.health()
    return {"status": "ok" if all(i["status"] == "ok" for i in items) else "degraded", "models": items}


@router.get("/models/{name}/versions", tags=["mlops"])
def versions(name: str, _: Principal = Depends(get_principal)):
    return {"model": _name(name), "versions": _reg(registry.list_versions, name), "evaluations": registry.evaluations(name)}


@router.post("/models/{name}/retrain", tags=["mlops"], status_code=202)
def retrain(name: str, bg: BackgroundTasks, p: Principal = Depends(require_admin)):
    """Starts a background job: train -> candidate version -> evaluation -> promotion gate. Poll /retrain/status."""
    job = _reg(registry.create_job, _name(name), p.user_id)
    bg.add_task(registry.run_job, job["id"])
    return {"job": job, "status_url": f"/models/{name}/retrain/status"}


@router.get("/models/{name}/retrain/status", tags=["mlops"])
def retrain_status(name: str, job_id: int | None = Query(None), _: Principal = Depends(get_principal)):
    job = registry.get_job(job_id) if job_id else registry.latest_job(_name(name))
    if job_id and job and job["model_name"] != name:
        job = None
    return {"model": name, "job": job}


@router.post("/models/{name}/promote", tags=["mlops"])
def promote(name: str, body: PromoteIn, p: Principal = Depends(require_admin)):
    res = _reg(registry.promote, _name(name), body.version, p.user_id)
    if not res["promoted"]:
        raise HTTPException(409, detail={"error": "promotion gate failed: the candidate does not beat the active version", **res})
    return res


@router.post("/models/{name}/rollback", tags=["mlops"])
def rollback(name: str, p: Principal = Depends(require_admin)):
    return _reg(registry.rollback, _name(name), p.user_id)


@router.get("/models/{name}/drift", tags=["mlops"])
def model_drift(name: str, refresh: bool = Query(False), p: Principal = Depends(get_principal)):
    _name(name)
    if refresh:
        if not p.is_admin:
            raise HTTPException(403, "Admin role required to recompute drift")
        active = registry.get_active(name)
        drift.refresh(name, active["version"] if active else None)
    return drift.latest(name)


@router.post("/predict/anomaly-score", tags=["mlops"])
def anomaly_score(body: AnomalyScoreIn, _: Principal = Depends(get_principal)):
    """Score one trading day with both detectors. The robust-z detector is the primary one; the Isolation Forest is
    reported alongside (see docs/evaluation/ml_metrics.json for the head-to-head)."""
    from app.ml import anomaly, isoforest
    series, closed, last_complete = anomaly.load_series()
    day = pd.Timestamp(body.date) if body.date else last_complete
    rev = series["company"].revenue
    if day not in rev.index:
        raise HTTPException(422, detail="not a trading day with data (Saturdays, closures and bank holidays are skipped)")
    s = rev.copy()
    if body.revenue is not None:
        s.loc[day] = body.revenue
    sc = anomaly.score_metric(s, "log", closed).loc[day]
    th = anomaly.Thresholds()
    z = None if pd.isna(sc.z) else float(sc.z)
    existing = {"expected": None if pd.isna(sc.expected) else round(float(sc.expected), 2),
                "deviation_pct": None if pd.isna(sc.deviation) else round(float(sc.deviation), 1), "robust_z": None if z is None else round(z, 2),
                "is_anomaly": bool(z is not None and abs(z) >= th.min_z and abs(sc.deviation) >= th.min_dev_pct and sc.expected >= anomaly.MIN_EXPECTED["revenue"]),
                "rule": f"|deviation| >= {th.min_dev_pct:.0f}% and |robust z| >= {th.min_z}"}
    try:
        bundle = registry.load_isoforest_bundle()
        iso = isoforest.score_day(bundle, rev, day, body.revenue)
        iso["model_version"] = bundle["_registry"]["version"]
    except registry.PredictionUnavailable as exc:
        iso = {"available": False, "status": "prediction_unavailable", "reasons": exc.reasons}
    primary = _primary_detector()
    return {"date": str(day.date()), "metric": "revenue", "scope": "company", "observed": round(float(s[day]), 2),
            "what_if_value": body.revenue is not None, "primary_detector": primary,
            "robust_z_detector": existing, "isolation_forest": iso,
            "is_anomaly": existing["is_anomaly"] if primary == "existing_robust_z" else bool(iso.get("is_anomaly"))}


def _primary_detector() -> str:
    active = registry.get_active("anomaly_isoforest")
    bench = ((active or {}).get("metrics") or {}).get("benchmark") or {}
    return bench.get("primary") or "existing_robust_z"
