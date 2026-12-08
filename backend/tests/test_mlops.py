"""Model registry (versions, sha256, promotion gate, rollback, verified fallback, prediction_unavailable), drift, retrain
jobs and the mlops endpoints. Registry mechanics run on a throw-away model name in a temp directory; the endpoint tests
use the real trained models."""
from __future__ import annotations

import json

import numpy as np
import pytest

from tests.conftest import SERVICE, needs_db

NAME = "pytest_model"


# ------------------------------------------------------------------ PSI (no database)
def test_psi_is_zero_for_same_distribution_and_large_for_a_shift():
    from app.ml import drift
    rng = np.random.default_rng(0)
    ref = rng.normal(0, 1, 5000)
    assert drift.psi(ref, rng.normal(0, 1, 2000)) < 0.05
    assert drift.status(drift.psi(ref, rng.normal(0.3, 1, 2000))) == "moderate"
    assert drift.psi(ref, rng.normal(2.0, 1, 2000)) > 0.25
    assert np.isnan(drift.psi(ref, [1.0, 2.0]))                    # too little data: no number rather than a made-up one


def test_psi_constant_feature():
    from app.ml import drift
    assert drift.psi(np.ones(100), np.ones(50)) == 0.0
    assert drift.psi(np.ones(100), np.full(50, 3.0)) == float("inf")


# ------------------------------------------------------------------ registry mechanics
@pytest.fixture()
def reg(client, tmp_path, monkeypatch):
    from app.core import db
    from app.ml import artifacts, registry
    monkeypatch.setitem(registry.MODELS, NAME, {"kind": "xgb", "validation": ("score", True), "retrain": False})
    monkeypatch.setitem(registry.DESCRIPTIONS, NAME, "pytest")
    monkeypatch.setattr(artifacts, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(registry, "_hash_cache", {})
    registry._served.pop(NAME, None)
    for t in ("model_versions", "model_evaluations", "model_drift", "retrain_jobs"):
        db.execute(f"DELETE FROM app.{t} WHERE model_name = %s", (NAME,))
    yield registry
    for t in ("model_versions", "model_evaluations", "model_drift", "retrain_jobs"):
        db.execute(f"DELETE FROM app.{t} WHERE model_name = %s", (NAME,))


def _booster(seed: int = 0):
    import xgboost as xgb
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(60, 2))
    return xgb.train({"objective": "reg:squarederror", "seed": seed}, xgb.DMatrix(x, label=x[:, 0], feature_names=["a", "b"]), 5)


def _add(reg, score: float, seed: int = 0, features=("a", "b")):
    meta = {"model": NAME, "version": f"t{seed}-{score}", "features": list(features), "evaluation": {"score": score}}
    return reg.register_xgb_candidate(NAME, _booster(seed), meta, {"score": score}, "pytest")


def _active(reg):
    return reg.get_active(NAME)


@needs_db
def test_first_version_passes_gate_and_files_are_checksummed(reg, tmp_path):
    v = _add(reg, 0.70)
    assert v["version"] == 1 and v["status"] == "candidate" and len(v["artifact_sha256"]) == 64
    assert v["validation_metric"] == "score" and v["validation_value"] == 0.70 and v["higher_is_better"] is True
    res = reg.promote(NAME, 1, "pytest")
    assert res["promoted"] and res["gate"]["checks"][1]["detail"].startswith("no active version")
    assert _active(reg)["version"] == 1
    assert (tmp_path / f"{NAME}.json").exists() and (tmp_path / f"{NAME}.meta.json").exists()      # live copy for legacy readers
    assert reg.sha256_file(tmp_path / v["artifact_path"]) == v["artifact_sha256"]


@needs_db
def test_gate_rejects_equal_or_worse_and_accepts_strictly_better(reg):
    _add(reg, 0.70); reg.promote(NAME, 1, "pytest")
    for score in (0.70, 0.60):                                    # tie and worse
        res = reg.promote(NAME, _add(reg, score)["version"], "pytest")
        assert res["promoted"] is False and res["status"] == "rejected"
        assert [c["passed"] for c in res["gate"]["checks"]] == [True, False]
        assert _active(reg)["version"] == 1                       # unchanged
    better = reg.promote(NAME, _add(reg, 0.75)["version"], "pytest")
    assert better["promoted"] and _active(reg)["version"] == 4
    statuses = {v["version"]: v["status"] for v in reg.list_versions(NAME)}
    assert statuses == {1: "retired", 2: "rejected", 3: "rejected", 4: "active"}
    assert sum(s == "active" for s in statuses.values()) == 1
    kinds = [e["kind"] for e in reg.evaluations(NAME)]
    assert kinds.count("promotion_gate") == 4 and "training_evaluation" in kinds


@needs_db
def test_lower_is_better_metrics_and_incomparable_metrics(reg, monkeypatch):
    monkeypatch.setitem(reg.MODELS, NAME, {"kind": "xgb", "validation": ("score", False), "retrain": False})
    _add(reg, 30.0); reg.promote(NAME, 1, "pytest")
    assert reg.promote(NAME, _add(reg, 31.0)["version"], "pytest")["promoted"] is False
    assert reg.promote(NAME, _add(reg, 29.0)["version"], "pytest")["promoted"] is True
    monkeypatch.setitem(reg.MODELS, NAME, {"kind": "xgb", "validation": ("other_metric", False), "retrain": False})
    other = reg.register_xgb_candidate(NAME, _booster(), {"version": "x", "features": ["a", "b"]}, {"other_metric": 1.0}, "pytest")
    g = reg.promote(NAME, other["version"], "pytest")
    assert g["promoted"] is False and "not comparable" in g["gate"]["checks"][1]["detail"]


@needs_db
def test_incompatible_features_fail_the_gate(reg, monkeypatch):
    monkeypatch.setattr(reg, "expected_features", lambda name: ["a", "b"] if name == NAME else None)
    res = reg.promote(NAME, _add(reg, 0.9, features=("a", "zzz"))["version"], "pytest")
    assert res["promoted"] is False and "features differ" in res["gate"]["checks"][0]["detail"]


@needs_db
def test_rollback_restores_previous_and_marks_the_bad_version(reg, tmp_path):
    _add(reg, 0.70); reg.promote(NAME, 1, "pytest")
    _add(reg, 0.80, seed=1); reg.promote(NAME, 2, "pytest")
    live_v2 = (tmp_path / f"{NAME}.json").read_bytes()
    out = reg.rollback(NAME, "pytest")
    assert out["rolled_back"] and (out["from_version"], out["to_version"]) == (2, 1)
    assert _active(reg)["version"] == 1
    assert {v["version"]: v["status"] for v in reg.list_versions(NAME)} == {1: "active", 2: "rejected"}
    assert (tmp_path / f"{NAME}.json").read_bytes() != live_v2          # live files restored too
    with pytest.raises(reg.RegistryError) as e:                          # nothing older to go back to
        reg.rollback(NAME, "pytest")
    assert e.value.status == 409


@needs_db
def test_rollback_skips_a_tampered_previous_version(reg, tmp_path):
    for i, s in enumerate((0.5, 0.6, 0.7)):
        _add(reg, s, seed=i); reg.promote(NAME, i + 1, "pytest")
    (tmp_path / reg.get_version(NAME, 2)["artifact_path"]).write_bytes(b"corrupted")
    out = reg.rollback(NAME, "pytest")
    assert out["to_version"] == 1 and out["skipped_unverified"][0]["version"] == 2


@needs_db
def test_serving_falls_back_to_last_verified_version_then_prediction_unavailable(reg, tmp_path):
    from app.ml import artifacts
    _add(reg, 0.5, seed=1); reg.promote(NAME, 1, "pytest")
    _add(reg, 0.6, seed=2); reg.promote(NAME, 2, "pytest")
    b, meta = artifacts.load(NAME)
    assert meta["_registry"] == {"version": 2, "fallback": False}
    active_file = tmp_path / reg.get_version(NAME, 2)["artifact_path"]
    active_file.write_bytes(active_file.read_bytes()[:-5] + b"XXXXX")          # checksum no longer matches
    b, meta = artifacts.load(NAME)
    assert meta["_registry"] == {"version": 1, "fallback": True}                # v1 is still verified and compatible
    assert any(h["model"] == NAME and h["status"] == "fallback" for h in reg.health())
    (tmp_path / reg.get_version(NAME, 1)["artifact_path"]).unlink()           # nothing valid is left
    with pytest.raises(reg.PredictionUnavailable) as e:
        artifacts.load(NAME)
    assert "checksum mismatch" in " ".join(e.value.reasons) and "artifact missing" in " ".join(e.value.reasons)
    assert any(h["model"] == NAME and h["status"] == "prediction_unavailable" and not h["prediction_available"] for h in reg.health())


@needs_db
def test_first_run_registers_existing_artifacts_as_version_one(reg, tmp_path):
    _booster().save_model(tmp_path / f"{NAME}.json")
    (tmp_path / f"{NAME}.meta.json").write_text(json.dumps({"version": "legacy", "features": ["a", "b"], "evaluation": {"score": 0.55},
                                                           "trained_through": "2011-12-08"}))
    vs = reg.list_versions(NAME)
    assert len(vs) == 1 and vs[0]["version"] == 1 and vs[0]["status"] == "active" and vs[0]["created_by"] == "bootstrap" and vs[0]["promoted_at"]
    assert vs[0]["validation_value"] == 0.55 and vs[0]["artifact_version"] == "legacy" and vs[0]["data_window"] == {"end": "2011-12-08"}
    assert len(reg.list_versions(NAME)) == 1                                   # idempotent: a second call adds nothing


@needs_db
def test_drift_is_stored_and_read_back(reg):
    from app.ml import drift
    drift.store(NAME, 1, {"f1": {"psi": 0.31, "status": "significant", "reference_window": {"n": 10}, "latest_window": {"n": 5}},
                          "f2": {"psi": 0.02, "status": "stable", "reference_window": {}, "latest_window": {}}})
    d = drift.latest(NAME)
    assert d["computed"] and d["overall_status"] == "significant" and d["max_psi"] == 0.31
    assert [f["feature"] for f in d["features"]] == ["f1", "f2"]
    assert drift.latest("never_computed_model")["computed"] is False


@needs_db
def test_retrain_job_runs_in_background_and_goes_through_the_gate(client, reg, user_headers, monkeypatch):
    monkeypatch.setitem(reg.MODELS, NAME, {"kind": "xgb", "validation": ("score", True), "retrain": True})
    _add(reg, 0.70); reg.promote(NAME, 1, "pytest")

    def fake(actor):
        cand = _add(reg, 0.65, seed=3)                          # worse than active -> must be rejected by the gate
        res = reg.promote(NAME, cand["version"], actor)
        return {"candidate_version": cand["version"], "outcome": "promoted" if res["promoted"] else "rejected_by_gate"}
    monkeypatch.setattr(reg, "RETRAINERS", {NAME: fake})
    assert client.post(f"/models/{NAME}/retrain").status_code == 401
    r = client.post(f"/models/{NAME}/retrain", headers=user_headers)
    assert r.status_code == 202, r.text
    job_id = r.json()["job"]["id"]
    st = client.get(f"/models/{NAME}/retrain/status", params={"job_id": job_id}, headers=user_headers).json()["job"]
    assert st["status"] == "succeeded" and st["outcome"] == "rejected_by_gate" and st["candidate_version"] == 2
    assert _active(reg)["version"] == 1


@needs_db
def test_retrain_failure_is_recorded_and_rule_based_models_refuse(client, reg, user_headers, monkeypatch):
    monkeypatch.setitem(reg.MODELS, NAME, {"kind": "xgb", "validation": ("score", True), "retrain": True})

    def boom(actor):
        raise RuntimeError("training exploded")
    monkeypatch.setattr(reg, "RETRAINERS", {NAME: boom})
    job_id = client.post(f"/models/{NAME}/retrain", headers=user_headers).json()["job"]["id"]
    st = client.get(f"/models/{NAME}/retrain/status", params={"job_id": job_id}, headers=user_headers).json()["job"]
    assert st["status"] == "failed" and "training exploded" in st["error"] and "Traceback" not in st["error"]
    assert client.post("/models/anomaly_detector/retrain", headers=user_headers).status_code == 400
    assert client.post("/models/no_such_model/retrain", headers=user_headers).status_code == 404


# ------------------------------------------------------------------ endpoints on the real models
@needs_db
def test_models_list_and_health(client, user_headers):
    assert client.get("/models").status_code == 401
    m = client.get("/models", headers=user_headers).json()["models"]
    by = {x["model"]: x for x in m}
    assert {"forecast_revenue", "forecast_units", "churn", "anomaly_detector", "anomaly_isoforest"} <= set(by)
    assert by["churn"]["active"]["version"] >= 1 and len(by["churn"]["active"]["artifact_sha256"]) == 64
    h = client.get("/models/health", headers=SERVICE).json()
    assert {x["model"] for x in h["models"]} >= set(by) and all("prediction_available" in x for x in h["models"])
    churn = next(x for x in h["models"] if x["model"] == "churn")
    assert churn["status"] == "ok" and churn["prediction_available"] is True


@needs_db
def test_versions_endpoint_shows_sha_features_window_metrics(client, user_headers):
    r = client.get("/models/churn/versions", headers=user_headers).json()
    v = r["versions"][-1]
    assert v["version"] == 1 and v["created_by"] == "bootstrap" and len(v["artifact_sha256"]) == 64
    assert "recency_days" in v["features"] and v["metrics"]["validation_auc"] > 0.7 and v["data_window"]
    assert client.get("/models/nope/versions", headers=user_headers).status_code == 404


@needs_db
def test_promote_and_rollback_permissions_and_gate_http(client, user_headers):
    cur = next(v for v in client.get("/models/churn/versions", headers=user_headers).json()["versions"] if v["status"] == "active")
    assert client.post("/models/churn/promote", json={"version": cur["version"]}).status_code == 401
    r = client.post("/models/churn/promote", json={"version": cur["version"]}, headers=user_headers)
    assert r.status_code == 409                                                     # already active
    assert client.post("/models/churn/promote", json={"version": 99999}, headers=user_headers).status_code == 404
    assert client.post("/models/churn/rollback").status_code == 401


@needs_db
def test_drift_endpoint(client, user_headers):
    d = client.get("/models/forecast_revenue/drift", headers=user_headers).json()
    assert d["computed"] is True and d["thresholds"] == {"moderate": 0.1, "significant": 0.25}
    assert {f["feature"] for f in d["features"]} >= {"level7_ratio", "level91_ratio", "ly_growth"}
    assert all(f["status"] in ("stable", "moderate", "significant") and f["psi"] >= 0 for f in d["features"])
    assert client.get("/models/nope/drift", headers=user_headers).status_code == 404


@needs_db
@pytest.mark.parametrize("body,days", [({"horizon_days": 7}, 7), ({"horizon": 30}, 30), ({"horizon": 90}, 90), ({}, 30), ({"horizon_days": 56}, 56)])
def test_forecast_endpoint_accepts_7_30_90_and_old_callers(client, user_headers, body, days):
    r = client.post("/predict/forecast", json={"target": "revenue", **body}, headers=user_headers)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["horizon_days"] == days and len(j["daily"]) == days and j["total_predicted"] > 0
    if days in (7, 30, 90):
        assert j["horizon_backtest"]["horizon_days"] == days and j["horizon_backtest"]["n_origins"] >= 1
    assert client.post("/predict/forecast", json={"horizon": 14}, headers=user_headers).status_code == 422
    assert client.post("/predict/forecast", json={"horizon_days": 91}, headers=user_headers).status_code == 422


@needs_db
def test_forecast_reports_prediction_unavailable(client, user_headers, monkeypatch):
    from app.ml import forecast, registry

    def none_valid(*a, **k):
        raise registry.PredictionUnavailable("forecast_revenue", ["v1 (active): checksum mismatch: forecast_revenue.json"])
    monkeypatch.setattr(forecast, "forecast", none_valid)
    r = client.post("/predict/forecast", json={}, headers=user_headers)
    assert r.status_code == 503 and r.json()["detail"]["status"] == "prediction_unavailable"
    assert "Traceback" not in r.text


@needs_db
def test_anomaly_score_endpoint_reports_both_detectors(client, user_headers):
    normal = client.post("/predict/anomaly-score", json={"date": "2011-06-15"}, headers=user_headers)
    assert normal.status_code == 200, normal.text
    n = normal.json()
    assert n["primary_detector"] in ("existing_robust_z", "isolation_forest", "ensemble_rank_average")
    assert n["robust_z_detector"]["is_anomaly"] is False and n["isolation_forest"]["available"] is True
    assert 0 < n["isolation_forest"]["score"] < 1 and set(n["isolation_forest"]["features"]) == {"r_7d", "r_dow6w", "r_28d", "trend_7_28"}
    spike = client.post("/predict/anomaly-score", json={"date": "2011-06-15", "revenue": n["observed"] * 6}, headers=user_headers).json()
    assert spike["what_if_value"] is True and spike["robust_z_detector"]["is_anomaly"] is True and spike["isolation_forest"]["is_anomaly"] is True
    assert spike["is_anomaly"] is True
    assert client.post("/predict/anomaly-score", json={"date": "2011-06-18"}, headers=user_headers).status_code == 422     # a Saturday
    last = client.post("/predict/anomaly-score", json={}, headers=user_headers)
    assert last.status_code == 200 and last.json()["date"] <= "2011-12-09"
