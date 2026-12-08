"""Customer churn prediction (XGBoost) with TreeSHAP drivers.

Definition: at a snapshot date C, a registered customer who bought at least once on or
before C "churns" if they place NO sales invoice in the next 90 days (C, C+90].

Out-of-time evaluation (no row-level random split):
  train       monthly snapshots 2010-03-01 .. 2011-02-01   (labels end by 2011-05-02)
  validation  snapshots 2011-04-01, 2011-05-01              (model + threshold selection)
  test        snapshots 2011-07-01, 2011-08-01, 2011-09-01  (reported numbers)
Baselines on the same test rows: the team notebook's logistic regression (5 RFM features),
a recency-only rule, and logistic regression on all features.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss, confusion_matrix, f1_score, precision_score,
                             recall_score, roc_auc_score)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ml import artifacts
from app.ml.data import customer_cancellations, customer_families, customer_invoices, last_data_date

HORIZON = 90
FEATURES = ["recency_days", "tenure_days", "frequency", "freq_90d", "freq_180d", "monetary", "monetary_90d",
            "avg_order_value", "avg_units_per_order", "avg_products_per_order", "avg_gap_days", "overdue_ratio",
            "trend_90d", "active_months_12m", "cancel_count", "cancel_ratio", "distinct_families",
            "seasonal_share", "is_uk", "orders_same_window_ly", "ly_window_observed"]
LABELS = {
    "recency_days": ("Days since last order", "{:.0f} days"), "tenure_days": ("Customer age", "{:.0f} days"),
    "frequency": ("Orders to date", "{:.0f}"), "freq_90d": ("Orders in last 90 days", "{:.0f}"),
    "freq_180d": ("Orders in last 180 days", "{:.0f}"), "monetary": ("Lifetime revenue", "£{:,.0f}"),
    "monetary_90d": ("Revenue in last 90 days", "£{:,.0f}"), "avg_order_value": ("Average order value", "£{:,.0f}"),
    "avg_units_per_order": ("Units per order", "{:.0f}"), "avg_products_per_order": ("Products per order", "{:.1f}"),
    "avg_gap_days": ("Usual days between orders", "{:.0f} days"), "overdue_ratio": ("Days since last order vs usual gap", "{:.1f}x"),
    "trend_90d": ("Spend trend (last 90d vs prior 90d)", "{:.2f}x"), "active_months_12m": ("Active months (last 12)", "{:.0f}"),
    "cancel_count": ("Cancellations", "{:.0f}"), "cancel_ratio": ("Cancelled value / revenue", "{:.1%}"),
    "distinct_families": ("Product families bought", "{:.0f}"), "seasonal_share": ("Share of seasonal products", "{:.0%}"),
    "is_uk": ("UK customer", "{:.0f}"),
    "orders_same_window_ly": ("Orders in the same 90 days last year", "{:.0f}"),
    "ly_window_observed": ("Customer existed a year ago", "{:.0f}"),
    "snapshot_month": ("Month of the year", "{:.0f}"),
}
TEAM_BASELINE = ["recency_days", "frequency", "monetary", "total_units", "avg_order_value"]
TRAIN_CUTS = pd.date_range("2010-03-01", "2011-02-01", freq="MS")
VAL_CUTS = pd.to_datetime(["2011-04-01", "2011-05-01"])
TEST_CUTS = pd.to_datetime(["2011-07-01", "2011-08-01", "2011-09-01"])
GRID = [{"max_depth": d, "min_child_weight": m, "eta": 0.05, "subsample": 0.85, "colsample_bytree": 0.8,
         "lambda": 2.0} for d in (3, 4, 6) for m in (5, 20)]


class Source:
    """Invoice-level data loaded once, reused for every snapshot."""

    def __init__(self):
        self.inv = customer_invoices()
        self.canc = customer_cancellations()
        fam = customer_families()
        self.fam = fam
        self.country = self.inv.groupby("customer_id").country.agg(lambda s: s.mode().iat[0])

    def snapshot(self, cut: pd.Timestamp, with_label: bool = True) -> pd.DataFrame:
        h = self.inv[self.inv.invoice_date <= cut]
        if h.empty:
            return pd.DataFrame()
        g = h.groupby("customer_id")
        f = pd.DataFrame({
            "last": g.invoice_date.max(), "first": g.invoice_date.min(), "frequency": g.invoice_no.nunique(),
            "monetary": g.revenue.sum(), "total_units": g.units.sum(), "products_sum": g.n_products.sum(),
        })
        f["recency_days"] = (cut - f["last"]).dt.days
        f["tenure_days"] = (cut - f["first"]).dt.days
        for days in (90, 180):
            w = h[h.invoice_date > cut - pd.Timedelta(days=days)].groupby("customer_id")
            f[f"freq_{days}d"] = w.invoice_no.nunique().reindex(f.index).fillna(0)
            if days == 90:
                f["monetary_90d"] = w.revenue.sum().reindex(f.index).fillna(0)
        prev = h[(h.invoice_date > cut - pd.Timedelta(days=180)) & (h.invoice_date <= cut - pd.Timedelta(days=90))]
        prev_rev = prev.groupby("customer_id").revenue.sum().reindex(f.index).fillna(0)
        f["trend_90d"] = (f.monetary_90d + 1) / (prev_rev + 1)
        f["avg_order_value"] = f.monetary / f.frequency
        f["avg_units_per_order"] = f.total_units / f.frequency
        f["avg_products_per_order"] = f.products_sum / f.frequency
        f["avg_gap_days"] = np.where(f.frequency > 1, (f["last"] - f["first"]).dt.days / (f.frequency - 1).clip(lower=1), np.nan)
        f["avg_gap_days"] = f.avg_gap_days.clip(lower=1.0)  # several invoices on one day -> gap of 1 day
        f["overdue_ratio"] = f.recency_days / f.avg_gap_days
        m12 = h[h.invoice_date > cut - pd.Timedelta(days=365)]
        f["active_months_12m"] = m12.assign(m=m12.invoice_date.dt.to_period("M")).groupby("customer_id").m.nunique() \
            .reindex(f.index).fillna(0)
        c = self.canc[self.canc.invoice_date <= cut].groupby("customer_id")
        f["cancel_count"] = c.n_cancel.sum().reindex(f.index).fillna(0)
        f["cancel_ratio"] = (c.cancel_value.sum().reindex(f.index).fillna(0) / f.monetary).clip(0, 5)
        fam = self.fam[self.fam.invoice_date <= cut]
        f["distinct_families"] = fam.groupby("customer_id").product_family.nunique().reindex(f.index).fillna(0)
        seas = fam[fam.product_family == "Christmas & Seasonal"].groupby("customer_id").revenue.sum()
        f["seasonal_share"] = (seas.reindex(f.index).fillna(0) / fam.groupby("customer_id").revenue.sum().reindex(f.index)).fillna(0)
        f["is_uk"] = (self.country.reindex(f.index) == "United Kingdom").astype(int)
        # seasonal buyers: did they order in the same 90-day window one year earlier?
        ly0, ly1 = cut - pd.Timedelta(days=365), cut - pd.Timedelta(days=365 - HORIZON)
        lyw = h[(h.invoice_date > ly0) & (h.invoice_date <= ly1)].groupby("customer_id").invoice_no.nunique()
        f["orders_same_window_ly"] = lyw.reindex(f.index).fillna(0)
        f["ly_window_observed"] = ((f["first"] <= ly0) & (ly0 >= self.inv.invoice_date.min())).astype(int)
        f["snapshot_month"] = cut.month
        f["snapshot_date"] = cut
        if with_label:
            fut = self.inv[(self.inv.invoice_date > cut) & (self.inv.invoice_date <= cut + pd.Timedelta(days=HORIZON))]
            f["churned"] = (~f.index.isin(fut.customer_id.unique())).astype(int)
        return f.reset_index()

    def frame(self, cuts) -> pd.DataFrame:
        return pd.concat([self.snapshot(c) for c in cuts], ignore_index=True)


def _metrics(y: np.ndarray, p: np.ndarray, thr: float) -> dict:
    top = np.argsort(-p)[: max(1, len(p) // 10)]
    return {"roc_auc": round(float(roc_auc_score(y, p)), 4), "pr_auc": round(float(average_precision_score(y, p)), 4),
            "brier": round(float(brier_score_loss(y, np.clip(p, 0, 1))), 4) if p.max() <= 1 else None,
            "f1_at_threshold": round(float(f1_score(y, p >= thr)), 4),
            "precision_at_threshold": round(float(precision_score(y, p >= thr, zero_division=0)), 4),
            "recall_at_threshold": round(float(recall_score(y, p >= thr, zero_division=0)), 4),
            "precision_top_decile": round(float(y[top].mean()), 4), "lift_top_decile": round(float(y[top].mean() / y.mean()), 3)}


def operating_point(y: np.ndarray, p: np.ndarray, thr: float, name: str) -> dict:
    """Precision / recall / F1 and the confusion matrix for the positive class "churned" at one threshold."""
    tn, fp, fn, tp = confusion_matrix(y, p >= thr, labels=[0, 1]).ravel()
    return {"name": name, "threshold": round(float(thr), 3), "precision": round(float(precision_score(y, p >= thr, zero_division=0)), 4),
            "recall": round(float(recall_score(y, p >= thr, zero_division=0)), 4), "f1": round(float(f1_score(y, p >= thr)), 4),
            "confusion_matrix": {"true_negative": int(tn), "false_positive": int(fp), "false_negative": int(fn), "true_positive": int(tp)},
            "predicted_churn_share": round(float((p >= thr).mean()), 4)}


def _fit_xgb(train: pd.DataFrame, val: pd.DataFrame, params: dict) -> xgb.Booster:
    dtr = xgb.DMatrix(train[FEATURES], label=train.churned, feature_names=FEATURES)
    dva = xgb.DMatrix(val[FEATURES], label=val.churned, feature_names=FEATURES)
    return xgb.train({**params, "objective": "binary:logistic", "eval_metric": "auc", "seed": 42, "nthread": 4},
                     dtr, num_boost_round=2000, evals=[(dva, "val")], early_stopping_rounds=100, verbose_eval=False)


def evaluate(src: Source | None = None) -> tuple[dict, dict]:
    src = src or Source()
    tr, va, te = src.frame(TRAIN_CUTS), src.frame(VAL_CUTS), src.frame(TEST_CUTS)
    best = None
    for params in GRID:
        b = _fit_xgb(tr, va, params)
        auc = float(b.best_score)
        if best is None or auc > best[0]:
            best = (auc, params, b)
    val_auc, params, b = best
    best_iter = int(b.best_iteration) + 1
    pv = b.predict(xgb.DMatrix(va[FEATURES], feature_names=FEATURES), iteration_range=(0, best_iter))
    thr_grid = np.arange(0.2, 0.81, 0.01)
    thr = float(thr_grid[np.argmax([f1_score(va.churned, pv >= t) for t in thr_grid])])
    pt = b.predict(xgb.DMatrix(te[FEATURES], feature_names=FEATURES), iteration_range=(0, best_iter))
    y = te.churned.to_numpy()

    def lr(cols):
        m = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced", random_state=42))
        m.fit(tr[cols].fillna(tr[cols].median()), tr.churned)
        return m.predict_proba(te[cols].fillna(tr[cols].median()))[:, 1]

    team = lr(TEAM_BASELINE)
    allf = lr(FEATURES)
    rec = te.recency_days.to_numpy() / te.recency_days.max()
    res = {
        "definition": f"no sales invoice in the {HORIZON} days after the snapshot date",
        "train_snapshots": [str(c.date()) for c in TRAIN_CUTS], "validation_snapshots": [str(c.date()) for c in VAL_CUTS],
        "test_snapshots": [str(c.date()) for c in TEST_CUTS],
        "rows": {"train": len(tr), "validation": len(va), "test": len(te)},
        "test_churn_rate": round(float(y.mean()), 4),
        "selected_params": params, "best_iteration": best_iter, "validation_auc": round(val_auc, 4),
        "threshold_f1_on_validation": round(thr, 2),
        "test": {"xgboost": _metrics(y, pt, thr),
                 "baseline_team_notebook_logreg_5_rfm": _metrics(y, team, 0.5),
                 "baseline_logreg_all_features": _metrics(y, allf, 0.5),
                 "baseline_recency_rule": {k: v for k, v in _metrics(y, rec, float(np.quantile(rec, 1 - y.mean()))).items() if k != "brier"}},
    }
    from app.core.config import get_settings
    s = get_settings()
    base_rate = float(y.mean())
    res["prediction_horizon"] = (f"For each customer who has bought at least once on or before the snapshot date, the model predicts "
                                 f"the probability of placing NO sales invoice in the next {HORIZON} days (snapshot, snapshot+{HORIZON}]. "
                                 f"Positive class = churned.")
    res["operating_point"] = {
        "positive_class": "churned (no sales invoice in the next 90 days)", "set": "out-of-time test snapshots",
        "at_f1_threshold": operating_point(y, pt, thr, "f1 threshold chosen on validation"),
        "at_app_amber_threshold": operating_point(y, pt, s.churn_amber_threshold, "app amber level"),
        "at_app_risk_threshold": operating_point(y, pt, s.churn_risk_threshold, "app risk level"),
        "baseline_predict_everyone_churns": {"precision": round(base_rate, 4), "recall": 1.0,
                                             "f1": round(2 * base_rate / (1 + base_rate), 4)},
        "note": f"{base_rate:.1%} of test customers churn, so predicting churn for everyone already gives F1 "
                f"{2 * base_rate / (1 + base_rate):.3f}; judge the model by ROC-AUC / PR-AUC / lift, and F1 only against that floor."}
    contrib = b.predict(xgb.DMatrix(te[FEATURES], feature_names=FEATURES), pred_contribs=True, iteration_range=(0, best_iter))[:, :-1]
    imp = np.abs(contrib).mean(axis=0)
    res["shap_importance"] = sorted([{"feature": f, "label": LABELS[f][0], "mean_abs_shap": round(float(v), 5)}
                                     for f, v in zip(FEATURES, imp)], key=lambda x: -x["mean_abs_shap"])
    # calibration table (deciles of predicted probability on test)
    q = pd.qcut(pt, 10, labels=False, duplicates="drop")
    res["calibration"] = [{"bin": int(k), "mean_predicted": round(float(pt[q == k].mean()), 3),
                           "observed_rate": round(float(y[q == k].mean()), 3)} for k in sorted(set(q))]
    return res, {"params": params, "best_iteration": best_iter, "threshold": thr}


def train_final(src: Source, sel: dict, eval_result: dict) -> dict:
    """Fit on all snapshots and write the LIVE artifact (legacy; the registry flow uses fit_final)."""
    b, meta = fit_final(src, sel, eval_result)
    artifacts.save("churn", b, meta)
    return meta


def fit_final(src: Source, sel: dict, eval_result: dict) -> tuple[xgb.Booster, dict]:
    cuts = pd.date_range("2010-03-01", pd.Timestamp(last_data_date()) - pd.Timedelta(days=HORIZON), freq="MS")
    full = src.frame(cuts)
    dm = xgb.DMatrix(full[FEATURES], label=full.churned, feature_names=FEATURES)
    b = xgb.train({**sel["params"], "objective": "binary:logistic", "seed": 42, "nthread": 4}, dm,
                  num_boost_round=sel["best_iteration"])
    meta = {"model": "churn", "version": dt.datetime.now(dt.UTC).strftime("%Y%m%d%H%M"), "features": FEATURES,
            "trained_snapshots": [str(cuts.min().date()), str(cuts.max().date())], "train_rows": int(len(full)),
            "threshold": sel["threshold"], "params": sel["params"], "rounds": sel["best_iteration"],
            "data_window": {"start": str(cuts.min().date()), "end": str(last_data_date())},
            "evaluation": eval_result}
    return b, meta


def risk_level(p: float, amber: float, risk: float) -> str:
    return "risk" if p >= risk else ("amber" if p >= amber else "healthy")


def drivers(row: pd.Series, contrib: np.ndarray, k: int = 3) -> list[dict]:
    order = np.argsort(-np.abs(contrib))[:k]
    out = []
    for i in order:
        f = FEATURES[i]
        label, fmt = LABELS[f]
        v = row[f]
        value = "n/a" if pd.isna(v) else fmt.format(v)
        out.append({"feature": f, "label": label, "value": value, "shap": round(float(contrib[i]), 4),
                    "effect": "raises churn risk" if contrib[i] > 0 else "lowers churn risk"})
    return out


def score(src: Source, cut: pd.Timestamp, amber: float, risk: float) -> pd.DataFrame:
    loaded = artifacts.load("churn")
    if loaded is None:
        raise RuntimeError("churn model is not trained")
    b, meta = loaded
    f = src.snapshot(cut, with_label=False)
    dm = xgb.DMatrix(f[FEATURES], feature_names=FEATURES)
    f["churn_probability"] = b.predict(dm)
    contrib = b.predict(dm, pred_contribs=True)[:, :-1]
    f["top_drivers"] = [drivers(f.iloc[i], contrib[i]) for i in range(len(f))]
    f["risk_level"] = [risk_level(p, amber, risk) for p in f.churn_probability]
    f["model_version"] = meta["version"]
    return f
