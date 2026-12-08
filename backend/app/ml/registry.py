"""Model registry: versions with artifact checksums, evaluations, a promotion gate, rollback and
verified-fallback serving.

Layout
  models/<name>.json + <name>.meta.json        live copy of the ACTIVE version (what legacy readers use)
  models/registry/<name>/v<N>/...              immutable per-version copy of every artifact (sha256 in the DB)
  app.model_versions / model_evaluations       state; app.model_drift / retrain_jobs  see drift.py / jobs below

Rules
  * a candidate is promoted only if it passes the gate: artifacts verified, features compatible with the code,
    and its stored validation metric strictly beats the active version's (same metric name, same direction);
  * rollback restores the most recent previously-active version whose artifact still verifies;
  * serving always re-verifies the sha256 of the artifact it loads. If the active artifact is missing or
    corrupt it falls back to the last verified compatible version (and says so); if none is valid it raises
    PredictionUnavailable, which the API reports as `prediction_unavailable` (HTTP 503).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import Callable

import numpy as np
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core import db
from app.services.reliability.redact import redact_text

log = logging.getLogger("insightflow.registry")


class RegistryError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


class PredictionUnavailable(RuntimeError):
    """No verified, compatible model version is available for this model."""

    def __init__(self, model: str, reasons: list[str]):
        super().__init__(f"prediction_unavailable: {model}: " + "; ".join(reasons))
        self.model, self.reasons = model, reasons


# name -> spec. `validation` = (metric key inside the stored evaluation, higher_is_better)
MODELS: dict[str, dict] = {
    "forecast_revenue": {"kind": "xgb", "validation": ("validation_wape_pct", False), "retrain": True},
    "forecast_units": {"kind": "xgb", "validation": ("validation_wape_pct", False), "retrain": True},
    "churn": {"kind": "xgb", "validation": ("validation_auc", True), "retrain": True},
    "anomaly_isoforest": {"kind": "joblib", "validation": ("validation_recall_at_budget", True), "retrain": True},
    "anomaly_detector": {"kind": "config", "validation": ("benchmark_recall", True), "retrain": False},
}
DESCRIPTIONS = {
    "forecast_revenue": "Daily revenue forecast (XGBoost, direct multi-horizon 1-90 days)",
    "forecast_units": "Daily units forecast (XGBoost, direct multi-horizon 1-90 days)",
    "churn": "Customer churn probability, no order in the next 90 days (XGBoost + TreeSHAP)",
    "anomaly_isoforest": "Isolation Forest anomaly detector on daily revenue features",
    "anomaly_detector": "Robust-z anomaly detector (weekday-adjusted expected value, trailing MAD z-score)",
}
_lock = threading.RLock()
_hash_cache: dict[str, tuple[int, int, str]] = {}
_boot_done = False
_served: dict[str, dict] = {}


# ------------------------------------------------------------------ helpers
def model_dir() -> Path:
    from app.ml import artifacts
    return artifacts.model_dir()


def version_dir(name: str, version: int) -> Path:
    return model_dir() / "registry" / name / f"v{version}"


def sha256_file(path: Path) -> str:
    st = path.stat()
    key = str(path)
    hit = _hash_cache.get(key)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    h = hashlib.sha256()
    if path.suffix == ".json":
        # git normalises text files to LF (.gitattributes); hash JSON with LF so a checkout does not break verification
        h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    else:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    _hash_cache[key] = (st.st_mtime_ns, st.st_size, h.hexdigest())
    return h.hexdigest()


def _plain(x):
    return json.loads(json.dumps(x, default=lambda o: o.item() if isinstance(o, np.generic) else str(o)))


def expected_features(name: str) -> list[str] | None:
    """The feature list the CURRENT code expects (None = no check)."""
    if name.startswith("forecast_"):
        from app.ml import forecast
        return list(forecast.FEATURES)
    if name == "churn":
        from app.ml import churn
        return list(churn.FEATURES)
    if name == "anomaly_isoforest":
        from app.ml import isoforest
        return list(isoforest.FEATURES)
    if name == "anomaly_detector":
        from app.ml import anomaly
        return list(anomaly.METRICS)
    return None


def validation_of(name: str, evaluation: dict) -> tuple[str, float | None, bool]:
    key, hib = MODELS[name]["validation"]
    v = evaluation.get(key)
    return key, (float(v) if isinstance(v, (int, float)) else None), hib


def _row(r: dict | None) -> dict | None:
    if r is None:
        return None
    r = dict(r)
    for k in ("trained_at", "created_at", "promoted_at", "retired_at"):
        if r.get(k) is not None:
            r[k] = r[k].isoformat()
    return r


def _check_name(name: str) -> dict:
    if name not in MODELS:
        raise RegistryError(404, f"unknown model '{name}'", known=sorted(MODELS))
    return MODELS[name]


# ------------------------------------------------------------------ reads
def list_versions(name: str) -> list[dict]:
    _check_name(name)
    ensure_bootstrapped(name)
    return [_row(r) for r in db.fetch_all("SELECT * FROM app.model_versions WHERE model_name = %s ORDER BY version DESC", (name,))]


def get_version(name: str, version: int) -> dict | None:
    return _row(db.fetch_one("SELECT * FROM app.model_versions WHERE model_name = %s AND version = %s", (name, version)))


def get_active(name: str) -> dict | None:
    return _row(db.fetch_one("SELECT * FROM app.model_versions WHERE model_name = %s AND status = 'active'", (name,)))


def evaluations(name: str, limit: int = 20) -> list[dict]:
    rows = db.fetch_all("SELECT * FROM app.model_evaluations WHERE model_name = %s ORDER BY id DESC LIMIT %s", (name, limit))
    return [{**r, "created_at": r["created_at"].isoformat()} for r in rows]


def record_evaluation(name: str, version: int, kind: str, metrics: dict, passed: bool | None = None, actor: str | None = None) -> None:
    db.execute("""INSERT INTO app.model_evaluations (model_name, version, kind, passed, metrics, created_by)
                  VALUES (%s, %s, %s, %s, %s, %s)""", (name, version, kind, passed, Jsonb(_plain(metrics)), actor))


# ------------------------------------------------------------------ verification
def _files_of(row: dict) -> list[tuple[Path, str | None]]:
    """(path, expected sha256) for every artifact file of a version."""
    base = model_dir()
    out: list[tuple[Path, str | None]] = []
    if row.get("artifact_path"):
        out.append((base / row["artifact_path"], row.get("artifact_sha256")))
    meta_rel, meta_sha = (row.get("extra") or {}).get("meta_path"), (row.get("extra") or {}).get("meta_sha256")
    if meta_rel:
        out.append((base / meta_rel, meta_sha))
    return out


def verify_row(row: dict) -> tuple[bool, list[str]]:
    reasons = []
    files = _files_of(row)
    if not files:
        reasons.append("version has no artifact")
    for path, sha in files:
        if not path.exists():
            reasons.append(f"artifact missing: {path.name}")
        elif sha and sha256_file(path) != sha:
            reasons.append(f"checksum mismatch: {path.name}")
    exp = expected_features(row["model_name"])
    if exp is not None and list(row.get("features") or []) != exp:
        reasons.append("features differ from what the current code expects")
    return (not reasons), reasons


# ------------------------------------------------------------------ registration
def register_version(name: str, writer: Callable[[Path], tuple[str, str | None]], *, features: list[str], metrics: dict,
                     artifact_version: str | None, data_window: dict | None = None, status: str = "candidate",
                     created_by: str | None = None, trained_at: dt.datetime | None = None, notes: str | None = None) -> dict:
    """Create the next version. `writer(dir)` writes the artifact files into `dir` and returns
    (main_filename, meta_filename or None). Files are copied under models/registry/<name>/v<N>/."""
    spec = _check_name(name)
    vkey, vval, hib = validation_of(name, metrics)
    with _lock, db.app_conn() as conn:
        with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"model_versions:{name}",))
            cur.execute("SELECT coalesce(max(version), 0) + 1 AS v FROM app.model_versions WHERE model_name = %s", (name,))
            version = cur.fetchone()["v"]
            d = version_dir(name, version)
            if d.exists():
                shutil.rmtree(d)
            d.mkdir(parents=True)
            try:
                main, meta = writer(d)
                extra = {"meta_path": f"registry/{name}/v{version}/{meta}" if meta else None,
                         "meta_sha256": sha256_file(d / meta) if meta else None, "kind": spec["kind"], "notes": notes}
                cur.execute(
                    """INSERT INTO app.model_versions (model_name, version, artifact_version, artifact_path, artifact_sha256, features,
                           trained_at, data_window, metrics, validation_metric, validation_value, higher_is_better, status, extra, created_by, promoted_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, CASE WHEN %s = 'active' THEN now() END) RETURNING *""",
                    (name, version, artifact_version, f"registry/{name}/v{version}/{main}", sha256_file(d / main),
                     Jsonb(list(features)), trained_at or dt.datetime.now(dt.UTC), Jsonb(_plain(data_window or {})),
                     Jsonb(_plain(metrics)), vkey, vval, hib, status, Jsonb(_plain(extra)), created_by, status))
                row = cur.fetchone()
            except Exception:
                shutil.rmtree(d, ignore_errors=True)
                raise
    row = _row(row)
    record_evaluation(name, row["version"], "training_evaluation", {"validation_metric": vkey, "validation_value": vval,
                                                                    "metrics_keys": sorted(metrics)}, None, created_by)
    return row


def xgb_writer(name: str, booster, meta: dict) -> Callable[[Path], tuple[str, str]]:
    def write(d: Path) -> tuple[str, str]:
        booster.save_model(d / f"{name}.json")
        (d / f"{name}.meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
        return f"{name}.json", f"{name}.meta.json"
    return write


def latest_evaluation(name: str, version: int, kind: str) -> dict | None:
    r = db.fetch_one("SELECT metrics FROM app.model_evaluations WHERE model_name = %s AND version = %s AND kind = %s ORDER BY id DESC LIMIT 1",
                     (name, version, kind))
    return r["metrics"] if r else None


def identical_to_active(name: str, booster) -> dict | None:
    """The active row if `booster` serialises to exactly the active artifact (a retrain on unchanged data)."""
    import tempfile
    active = get_active(name)
    if not active:
        return None
    with tempfile.TemporaryDirectory() as d:
        booster.save_model(Path(d) / "m.json")
        return active if sha256_file(Path(d) / "m.json") == active["artifact_sha256"] else None


def register_xgb_candidate(name: str, booster, meta: dict, evaluation: dict, created_by: str | None = None) -> dict:
    return register_version(name, xgb_writer(name, booster, meta), features=meta["features"], metrics=evaluation,
                            artifact_version=meta.get("version"), data_window=meta.get("data_window"), created_by=created_by)


def ensure_bootstrapped(name: str | None = None) -> None:
    """First run: register the artifacts already trained on disk as version 1 (active)."""
    global _boot_done
    if _boot_done and name is None:
        return
    names = [name] if name else list(MODELS)
    for n in names:
        try:
            _bootstrap_one(n)
        except UniqueViolation:
            pass                                    # another worker registered it first
        except Exception as exc:                    # noqa: BLE001 - never break serving because bootstrap failed
            log.warning("registry bootstrap for %s failed: %s", n, exc)
            return
    if name is None:
        _boot_done = True


def _bootstrap_one(name: str) -> None:
    if db.fetch_one("SELECT 1 AS x FROM app.model_versions WHERE model_name = %s LIMIT 1", (name,)):
        return
    base = model_dir()
    spec = MODELS[name]
    if spec["kind"] == "xgb":
        live, live_meta = base / f"{name}.json", base / f"{name}.meta.json"
        if not (live.exists() and live_meta.exists()):
            return
        meta = json.loads(live_meta.read_text(encoding="utf-8"))

        def write(d: Path) -> tuple[str, str]:
            shutil.copy2(live, d / live.name)
            shutil.copy2(live_meta, d / live_meta.name)
            return live.name, live_meta.name
        register_version(name, write, features=meta.get("features", []), metrics=meta.get("evaluation", {}),
                         artifact_version=meta.get("version"), data_window=meta.get("data_window") or
                         {"end": meta.get("trained_through") or (meta.get("trained_snapshots") or [None, None])[1]},
                         status="active", created_by="bootstrap", notes="first run: artifacts already trained on disk")
    elif spec["kind"] == "config":
        reg = db.fetch_one("SELECT version, metrics, params FROM app.model_registry WHERE model_name = %s AND is_active", (name,))
        if not reg:
            return
        _register_anomaly_config(name, reg["metrics"], reg["version"], "bootstrap", status="active")


def anomaly_config() -> dict:
    from app.core.config import get_settings
    from app.ml import anomaly
    s = get_settings()
    return {"method": "weekday-adjusted expected value + trailing robust z", "metrics": list(anomaly.METRICS),
            "scope_metrics": anomaly.SCOPE_METRICS, "min_dev_pct": s.anomaly_min_deviation_pct, "min_robust_z": s.anomaly_min_robust_z,
            "min_expected": anomaly.MIN_EXPECTED, "constants": {"BASE_WEEKS": anomaly.BASE_WEEKS, "RESID_WEEKS": anomaly.RESID_WEEKS,
                                                                 "HIST_DAYS": anomaly.HIST_DAYS, "LEVEL_DAYS": anomaly.LEVEL_DAYS}}


def _register_anomaly_config(name: str, bench: dict, label: str, actor: str, status: str = "candidate") -> dict:
    cfg = anomaly_config()

    def write(d: Path) -> tuple[str, None]:
        (d / "config.json").write_bytes(json.dumps(cfg, indent=2, sort_keys=True).encode())
        return "config.json", None
    ours = (bench or {}).get("ours", {})
    ev = {**(bench or {}), "benchmark_recall": ours.get("recall"),
          "benchmark_false_alerts_per_100_trading_days": ours.get("false_alerts_per_100_trading_days")}
    return register_version(name, write, features=list(cfg["metrics"]), metrics=ev, artifact_version=label, status=status,
                            created_by=actor, data_window={"note": "rule-based: no fitted parameters"})


def config_sha() -> str:
    return hashlib.sha256(json.dumps(anomaly_config(), indent=2, sort_keys=True).encode()).hexdigest()


# ------------------------------------------------------------------ gate / promote / rollback
def evaluate_gate(name: str, cand: dict) -> dict:
    checks = []
    ok, reasons = verify_row(cand)
    checks.append({"check": "artifact_verified_and_features_compatible", "passed": ok, "detail": "; ".join(reasons) or "ok"})
    active = get_active(name)
    cv = cand.get("validation_value")
    if active is None:
        checks.append({"check": "beats_active_validation_metric", "passed": True, "detail": "no active version: first version is accepted"})
    else:
        av = active.get("validation_value")
        same = cand.get("validation_metric") == active.get("validation_metric")
        hib = bool(cand.get("higher_is_better"))
        comparable = same and cv is not None and av is not None
        better = comparable and ((cv > av + 1e-9) if hib else (cv < av - 1e-9))
        checks.append({"check": "beats_active_validation_metric", "passed": bool(better),
                       "detail": (f"{cand.get('validation_metric')}: candidate {cv} vs active v{active['version']} {av} "
                                  f"({'higher' if hib else 'lower'} is better; must be strictly better)") if comparable
                       else "validation metric missing or not comparable with the active version"})
    return {"passed": all(c["passed"] for c in checks), "checks": checks, "model": name, "candidate_version": cand["version"],
            "active_version": active["version"] if active else None,
            "rule": "promote only if artifacts verify, features match the code, and the stored validation metric strictly beats the active version"}


def _sync_live(name: str, row: dict) -> None:
    """Copy a verified version's files over the live files legacy readers use (atomic replace)."""
    if MODELS[name]["kind"] != "xgb":
        return
    base = model_dir()
    for rel, live in ((row["artifact_path"], f"{name}.json"), ((row.get("extra") or {}).get("meta_path"), f"{name}.meta.json")):
        if rel:
            tmp = base / f".{live}.{uuid.uuid4().hex[:6]}.tmp"
            shutil.copy2(base / rel, tmp)
            os.replace(tmp, base / live)


def _switch(name: str, new: dict, actor: str, retire_status: str = "retired", note: str | None = None) -> None:
    ok, reasons = verify_row(new)
    if not ok:
        raise RegistryError(409, "version cannot be activated: " + "; ".join(reasons), reasons=reasons)
    with _lock:
        _sync_live(name, new)
        with db.app_conn() as conn:
            with conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"model_versions:{name}",))
                conn.execute("""UPDATE app.model_versions SET status = %s, retired_at = now(),
                                  extra = extra || %s WHERE model_name = %s AND status = 'active'""",
                             (retire_status, Jsonb({"retired_by": actor, "retire_note": note}), name))
                conn.execute("""UPDATE app.model_versions SET status = 'active', promoted_at = now(), retired_at = NULL
                                WHERE model_name = %s AND version = %s""", (name, new["version"]))
    _served.pop(name, None)


def promote(name: str, version: int, actor: str) -> dict:
    _check_name(name)
    ensure_bootstrapped(name)
    cand = get_version(name, version)
    if not cand:
        raise RegistryError(404, f"{name} v{version} not found")
    if cand["status"] == "active":
        raise RegistryError(409, f"{name} v{version} is already active")
    if cand["status"] == "retired":
        raise RegistryError(409, f"{name} v{version} was active before: use rollback to restore a previous version")
    gate = evaluate_gate(name, cand)
    record_evaluation(name, version, "promotion_gate", gate, gate["passed"], actor)
    if not gate["passed"]:
        db.execute("UPDATE app.model_versions SET status = 'rejected', extra = extra || %s WHERE model_name = %s AND version = %s",
                   (Jsonb({"gate": gate["checks"]}), name, version))
        return {"promoted": False, "gate": gate, "model": name, "version": version, "status": "rejected"}
    _switch(name, cand, actor, note=f"replaced by v{version}")
    return {"promoted": True, "gate": gate, "model": name, "version": version, "status": "active"}


def rollback(name: str, actor: str) -> dict:
    _check_name(name)
    ensure_bootstrapped(name)
    current = get_active(name)
    if not current:
        raise RegistryError(409, f"{name} has no active version to roll back from")
    prev = db.fetch_all("""SELECT * FROM app.model_versions WHERE model_name = %s AND status = 'retired' AND promoted_at IS NOT NULL
                           AND version <> %s ORDER BY promoted_at DESC""", (name, current["version"]))
    skipped = []
    for r in prev:
        r = _row(r)
        ok, reasons = verify_row(r)
        if ok:
            _switch(name, r, actor, retire_status="rejected", note=f"rolled back to v{r['version']}")
            result = {"rolled_back": True, "model": name, "from_version": current["version"], "to_version": r["version"],
                      "skipped_unverified": skipped}
            record_evaluation(name, r["version"], "rollback", result, True, actor)
            return result
        skipped.append({"version": r["version"], "reasons": reasons})
    raise RegistryError(409, "no previous verified version to roll back to", skipped_unverified=skipped)


# ------------------------------------------------------------------ serving
def resolve_serving(name: str) -> dict:
    """The version to serve: the active one, else the last verified compatible previously-active one."""
    ensure_bootstrapped(name)
    rows = db.fetch_all("""SELECT * FROM app.model_versions WHERE model_name = %s AND (status = 'active'
                           OR (status = 'retired' AND promoted_at IS NOT NULL))
                           ORDER BY (status = 'active') DESC, promoted_at DESC NULLS LAST""", (name,))
    reasons = []
    for i, r in enumerate(rows):
        r = _row(r)
        ok, why = verify_row(r)
        if ok:
            info = {"row": r, "fallback": r["status"] != "active", "reasons": reasons}
            _served[name] = {"version": r["version"], "fallback": info["fallback"], "reasons": reasons, "at": dt.datetime.now(dt.UTC).isoformat()}
            if info["fallback"]:
                log.error("model %s: serving fallback v%s (%s)", name, r["version"], "; ".join(reasons))
            return info
        reasons.append(f"v{r['version']} ({r['status']}): " + "; ".join(why))
    _served[name] = {"version": None, "fallback": False, "reasons": reasons or ["no registered version"], "at": dt.datetime.now(dt.UTC).isoformat()}
    raise PredictionUnavailable(name, reasons or ["no registered version"])


def load_xgb(name: str):
    """(Booster, meta) of the verified serving version; None only when the registry has no rows for the model
    AND no live artifact exists (the pre-registry 'not trained' case)."""
    import xgboost as xgb
    info = resolve_serving(name)
    r = info["row"]
    base = model_dir()
    b = xgb.Booster()
    b.load_model(base / r["artifact_path"])
    meta = json.loads((base / r["extra"]["meta_path"]).read_text(encoding="utf-8"))
    meta["_registry"] = {"version": r["version"], "fallback": info["fallback"]}
    return b, meta


def has_rows(name: str) -> bool:
    return db.fetch_one("SELECT 1 AS x FROM app.model_versions WHERE model_name = %s LIMIT 1", (name,)) is not None


def load_isoforest_bundle() -> dict:
    from app.ml import isoforest
    info = resolve_serving("anomaly_isoforest")
    return isoforest.load_bundle(model_dir() / info["row"]["artifact_path"]) | {"_registry": {"version": info["row"]["version"], "fallback": info["fallback"]}}


def health() -> list[dict]:
    ensure_bootstrapped()
    out = []
    for name in MODELS:
        active = get_active(name)
        entry = {"model": name, "description": DESCRIPTIONS[name], "active_version": active["version"] if active else None,
                 "trained_at": active["trained_at"] if active else None, "retrainable": MODELS[name]["retrain"]}
        try:
            info = resolve_serving(name)
            entry.update(status="fallback" if info["fallback"] else "ok", serving_version=info["row"]["version"],
                         prediction_available=True, issues=info["reasons"])
        except PredictionUnavailable as exc:
            entry.update(status="prediction_unavailable", serving_version=None, prediction_available=False, issues=exc.reasons)
        drift = db.fetch_one("SELECT max(computed_at) AS at, count(*) FILTER (WHERE status = 'significant') AS sig, "
                             "count(*) FILTER (WHERE status = 'moderate') AS mod FROM app.model_drift WHERE model_name = %s "
                             "AND computed_at = (SELECT max(computed_at) FROM app.model_drift WHERE model_name = %s)", (name, name))
        entry["drift"] = ({"computed_at": drift["at"].isoformat(), "significant_features": drift["sig"], "moderate_features": drift["mod"]}
                          if drift and drift["at"] else {"computed_at": None})
        job = db.fetch_one("SELECT id, status, outcome, created_at FROM app.retrain_jobs WHERE model_name = %s ORDER BY id DESC LIMIT 1", (name,))
        entry["last_retrain"] = ({**job, "created_at": job["created_at"].isoformat()} if job else None)
        out.append(entry)
    return out


# ------------------------------------------------------------------ retrain jobs
_job_lock = threading.Lock()
RETRAINERS: dict[str, Callable[[str], dict]] = {}


def _retrainer(name: str) -> Callable[[str], dict]:
    if not RETRAINERS:
        from app.ml import pipeline
        RETRAINERS.update(pipeline.retrainers())
    return RETRAINERS[name]


def create_job(name: str, actor: str) -> dict:
    spec = _check_name(name)
    if not spec["retrain"]:
        raise RegistryError(400, f"{name} has no fitted parameters to retrain (rule-based detector)")
    db.execute("""UPDATE app.retrain_jobs SET status = 'failed', error = 'abandoned (process restarted)', finished_at = now()
                  WHERE status IN ('queued', 'running') AND created_at < now() - interval '3 hours'""")
    busy = db.fetch_one("SELECT id FROM app.retrain_jobs WHERE status IN ('queued', 'running') LIMIT 1")
    if busy:
        raise RegistryError(409, f"retrain job {busy['id']} is already queued or running (one job at a time)", job_id=busy["id"])
    job = db.fetch_one("INSERT INTO app.retrain_jobs (model_name, requested_by) VALUES (%s, %s) RETURNING *", (name, actor))
    return _job_out(job)


def _job_out(j: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in j.items()}


def get_job(job_id: int) -> dict | None:
    j = db.fetch_one("SELECT * FROM app.retrain_jobs WHERE id = %s", (job_id,))
    return _job_out(j) if j else None


def latest_job(name: str) -> dict | None:
    j = db.fetch_one("SELECT * FROM app.retrain_jobs WHERE model_name = %s ORDER BY id DESC LIMIT 1", (name,))
    return _job_out(j) if j else None


def run_job(job_id: int) -> None:
    """Background worker: train -> register candidate -> evaluate -> gate -> promote or reject."""
    job = db.fetch_one("SELECT * FROM app.retrain_jobs WHERE id = %s", (job_id,))
    if not job:
        return
    with _job_lock:
        db.execute("UPDATE app.retrain_jobs SET status = 'running', started_at = now() WHERE id = %s", (job_id,))
        try:
            res = _retrainer(job["model_name"])(job["requested_by"] or "system")
            db.execute("""UPDATE app.retrain_jobs SET status = 'succeeded', finished_at = now(), candidate_version = %s, outcome = %s,
                          result = %s WHERE id = %s""", (res.get("candidate_version"), res.get("outcome"), Jsonb(_plain(res)), job_id))
        except Exception as exc:  # noqa: BLE001
            log.exception("retrain job %s failed", job_id)
            db.execute("UPDATE app.retrain_jobs SET status = 'failed', finished_at = now(), error = %s WHERE id = %s",
                       (f"{type(exc).__name__}: {redact_text(str(exc), 120)}", job_id))
