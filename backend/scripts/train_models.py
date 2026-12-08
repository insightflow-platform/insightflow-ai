"""Train, evaluate and score every model; write metrics to docs/evaluation/ml_metrics.json.

Every trained artifact is registered as a candidate version in app.model_versions (run database/migrations/030_mlops_data.sql
first). The first version of a model, or artifacts already on disk from an earlier run (registered as version 1), are
accepted; later candidates go live only if they beat the active version on the stored validation metric.

Usage (repo root, DATABASE_URL + READONLY_DATABASE_URL set):
    python backend/scripts/train_models.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.core import db  # noqa: E402
from app.ml.pipeline import train_all  # noqa: E402


def main() -> None:
    db.init_pools()
    try:
        report = train_all()
    finally:
        db.close_pools()
    out = BACKEND.parent / "docs" / "evaluation" / "ml_metrics.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("churn_scoring", "anomaly_backfill", "anomaly_primary", "duration_s") if k in report}, indent=2, default=str))
    for name, r in report["registry"].items():
        print(f"registry: {name:18s} candidate v{r.get('candidate_version')} -> {r.get('outcome')} (active v{r.get('active_version')})")
    print(f"metrics written to {out}")


if __name__ == "__main__":
    main()
