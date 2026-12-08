"""Save / load trained models and their metadata (JSON next to the XGBoost model file)."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import xgboost as xgb

from app.core.config import get_settings

log = logging.getLogger("insightflow.artifacts")


def model_dir() -> Path:
    d = Path(get_settings().model_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(name: str, booster: xgb.Booster, meta: dict) -> None:
    d = model_dir()
    booster.save_model(d / f"{name}.json")
    (d / f"{name}.meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")


def load(name: str) -> tuple[xgb.Booster, dict] | None:
    """The serving version from the model registry (sha256-verified, with fallback to the last verified compatible
    version; raises registry.PredictionUnavailable if none is valid). Without registry rows (or if the database is
    unreachable) it reads the live file as before."""
    from app.ml import registry
    if name in registry.MODELS and registry.MODELS[name]["kind"] == "xgb":
        try:
            registry.ensure_bootstrapped(name)
            if registry.has_rows(name):
                return registry.load_xgb(name)
        except registry.PredictionUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - registry unreachable: legacy path
            log.warning("model registry unavailable for %s (%s); reading the live artifact", name, exc)
    return load_live(name)


def load_live(name: str) -> tuple[xgb.Booster, dict] | None:
    d = model_dir()
    if not (d / f"{name}.json").exists():
        return None
    b = xgb.Booster()
    b.load_model(d / f"{name}.json")
    return b, json.loads((d / f"{name}.meta.json").read_text(encoding="utf-8"))


def load_meta(name: str) -> dict | None:
    p = model_dir() / f"{name}.meta.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
