"""Guards the claims in the README: the ML models beat their baselines on out-of-time test data."""
import json
from pathlib import Path

import pytest

M = Path(__file__).resolve().parents[2] / "docs" / "evaluation" / "ml_metrics.json"
pytestmark = pytest.mark.skipif(not M.exists(), reason="run scripts/train_models.py first")


@pytest.fixture(scope="module")
def m():
    return json.loads(M.read_text())


@pytest.mark.parametrize("target", ["forecast_revenue", "forecast_units"])
def test_forecast_beats_every_baseline(m, target):
    w = m[target]["wape_pct"]
    t = m[target]["total_30d_abs_pct_error"]
    for name in w:
        if name != "xgboost":
            assert w["xgboost"] < w[name], name
            assert t["xgboost"] < t[name], name


def test_churn_beats_team_baseline(m):
    t = m["churn"]["test"]
    ours, team = t["xgboost"], t["baseline_team_notebook_logreg_5_rfm"]
    assert ours["roc_auc"] > team["roc_auc"] and ours["pr_auc"] > team["pr_auc"] and ours["brier"] < team["brier"]
    assert m["churn"]["shap_consistency"]["max_abs_difference"] < 1e-4


def test_anomaly_beats_plan_rule_at_every_budget(m):
    for row in m["anomaly_benchmark"]["tradeoff_curve"]:
        assert row["ours_recall"] > row["plan_recall"], row


# ------------------------------------------------------------------ v2 additions (new assertions only)
@pytest.mark.parametrize("target", ["forecast_revenue", "forecast_units"])
def test_forecast_horizon_backtests_are_complete_and_honest_about_origins(m, target):
    h = m[target]["horizons"]
    assert set(h) == {"7", "30", "90"}
    for k, v in h.items():
        assert v["horizon_days"] == int(k) and v["n_origins"] >= 1 and v["n_pairs"] >= v["n_origins"]
        for metric in ("wape_pct", "mae", "rmse", "total_abs_pct_error"):
            assert set(v[metric]) == {"xgboost", "baseline_same_weekday_last_week", "baseline_8_week_weekday_mean", "baseline_last_year_x_growth"}
        assert v["sufficient"] == (v["n_origins"] >= 5)
        if not v["sufficient"]:
            assert v["note"] and str(v["n_origins"]) in v["note"]          # too few origins must be said, with the number
    assert h["7"]["n_origins"] > h["30"]["n_origins"] > h["90"]["n_origins"]
    assert m[target]["max_horizon"] == 56            # trained on 1-56 days ahead; 57-90 are extrapolated and labelled so


def test_churn_operating_point_is_internally_consistent(m):
    c = m["churn"]
    assert "90 days" in c["prediction_horizon"] and "churned" in c["prediction_horizon"]
    n_test = c["rows"]["test"]
    op = c["operating_point"]
    for key in ("at_f1_threshold", "at_app_amber_threshold", "at_app_risk_threshold"):
        o = op[key]
        cm = o["confusion_matrix"]
        tp, fp, fn, tn = cm["true_positive"], cm["false_positive"], cm["false_negative"], cm["true_negative"]
        assert tp + fp + fn + tn == n_test
        assert abs((tp + fn) / n_test - c["test_churn_rate"]) < 1e-3
        assert abs(o["precision"] - tp / (tp + fp)) < 2e-4 and abs(o["recall"] - tp / (tp + fn)) < 2e-4
        assert abs(o["f1"] - 2 * o["precision"] * o["recall"] / (o["precision"] + o["recall"])) < 5e-4
    assert op["at_f1_threshold"]["f1"] == c["test"]["xgboost"]["f1_at_threshold"]
    assert op["at_f1_threshold"]["precision"] == c["test"]["xgboost"]["precision_at_threshold"]
    assert op["baseline_predict_everyone_churns"]["recall"] == 1.0


def test_isolation_forest_is_benchmarked_on_the_same_injections_and_the_choice_is_explained(m):
    a, base = m["anomaly_isoforest"], m["anomaly_benchmark"]
    assert a["protocol"]["injected_anomalies"] == base["injected_anomalies"] and a["protocol"]["seed"] == 7
    assert a["protocol"]["factors"] == base["factors"]
    assert len(a["budgets"]) == 4
    for row in a["budgets"]:
        for det in ("existing_robust_z", "isolation_forest", "ensemble_rank_average"):
            r = row[det]
            assert r is None or r["false_alerts_per_100_trading_days"] <= row["budget_false_alerts_per_100_days"]
    prim = m["anomaly_primary"]
    assert prim["detector"] == a["primary"] and prim["reason"] == a["primary_reason"] and prim["reason"]
    means = a["mean_recall_over_budgets"]
    if prim["detector"] != "existing_robust_z":                      # a challenger must really beat the incumbent
        assert means[prim["detector"]] > means["existing_robust_z"]


def test_every_model_went_through_the_registry_gate(m):
    reg = m["registry"]
    assert set(reg) == {"forecast_revenue", "forecast_units", "churn", "anomaly_detector", "anomaly_isoforest"}
    for name, r in reg.items():
        assert r["outcome"] in ("promoted", "rejected_by_gate", "unchanged_config", "unchanged_artifact"), name
        if r["outcome"] in ("promoted", "rejected_by_gate"):
            assert r["gate"] and r["candidate_version"] >= 1
        assert r["active_version"] >= 1
