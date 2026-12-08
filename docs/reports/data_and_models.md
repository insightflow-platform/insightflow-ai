# Data and models report

## 1. Data
Source: UCI Online Retail II, 1,067,371 lines, 8 columns, 2009-12-01 to 2011-12-09, 43 countries. Every cleaning rule and its row count is in `data/cleaned/data_quality_report.json` (produced by `data/prepare_data.py`).

| Rule | Rows |
|---|---|
| Exact duplicates removed | 34,335 |
| Zero-price lines removed | 6,014 |
| Non-product lines (postage, fees, manual, discounts) moved to `service_lines` | 5,768 |
| Product names unified per stock code | 60,401 |
| Guest lines kept without a customer | 229,207 (22%) |
| Cancellations (C-invoices) kept separately as positive values | 17,914 |
| **Result** | 1,027,022 lines · 1,003,340 product sale lines · 5,939 customers · 4,760 products · £19,643,861.62 revenue · £716,425.97 cancelled |

Added fields:
- **Product family**: 10 keyword-based families. Kitchen & Dining makes up 27% of revenue.
- **Market**: United Kingdom, Europe or Rest of World. The dataset has no branches, so this stands in for them.
- **Calendar**: UK bank holidays, detected trading closures (Christmas, Easter) and seasons.
- **Simulated cost per product**: a cost ratio drawn from U(0.45, 0.75) with seed 42. This follows the team's Colab notebook. The UI and the agent always call profit *estimated*.
- **Synthetic contact table**: names, e-mails and phones that are fake and protected. It exists only to prove that personal data is blocked.

## 2. Revenue and units forecast (XGBoost)
- **Design:** a direct multi-horizon model (1–56 days ahead). The target is the day's value divided by the trailing 28-day level, so one model serves every scale and season. Features: horizon, day of week, week of year, days to Christmas, closure flags, trailing levels and ratios, and year-over-year growth.
- **Selection:** a 16-configuration grid, chosen on a validation window (training data up to 2011-05-31, 8 weekly origins). Absolute-error objectives won, because daily revenue has heavy tails.
- **Test:** 10 weekly origins from 2011-08-31, each forecasting 35 days ahead (300 origin-day pairs). Nothing after an origin is visible to its forecast.

| Model | Daily WAPE (revenue) | 30-day total error (revenue) | Daily WAPE (units) | 30-day total error (units) |
|---|---|---|---|---|
| **XGBoost** | **21.6%** | **7.8%** | **22.5%** | **8.0%** |
| Same weekday last week | 36.6% | 21.8% | 33.2% | 15.2% |
| 8-week weekday mean | 32.1% | 25.2% | 29.3% | 22.2% |
| Last year × growth | 26.3% | 13.7% | 31.7% | 14.8% |

The most important features by mean |SHAP| are week of year, days to Christmas and day of week, which reflects the Christmas wholesale season.
Intervals: the 80% band comes from the 10th and 90th percentile of backtest error ratios (0.67× to 1.51×).

## 3. Churn (XGBoost + SHAP)
- **Definition:** a customer has churned at a snapshot date if they place no sales invoice in the next 90 days. This is the same definition as the team notebook.
- **Snapshots:** monthly. Training uses 2010-03 to 2011-02 (38,823 rows), validation 2011-04 and 05 (9,496), and the out-of-time test 2011-07, 08 and 09 (15,368 rows, churn rate 61.6%).
- **Features (22):** RFM features at several windows, ordering rhythm, tenure, active months, cancellations, product breadth, and seasonality (orders in the same window last year).

| Model | ROC-AUC | PR-AUC | Brier | Precision in top 10% |
|---|---|---|---|---|
| **XGBoost (ours)** | **0.809** | **0.850** | **0.173** | **93.5%** |
| Team notebook: logistic regression on 5 RFM features | 0.798 | 0.845 | 0.177 | 92.8% |
| Logistic regression, all 22 features | 0.775 | 0.822 | 0.185 | 90.8% |
| Recency rule | 0.766 | 0.828 | – | 92.4% |

- **Main drivers (mean |SHAP|):** orders in the last 180 days, days since last order, revenue in the last 90 days, usual gap between orders, customer age, active months.
- **SHAP check:** XGBoost's built-in TreeSHAP and `shap.TreeExplainer` agree to the last digit (max difference 0.0 on 500 rows).
- **Calibration:** good from 0.6 upwards. The model is too pessimistic in the lowest bin (predicts 0.19, observed 0.09). Isotonic and Platt recalibration were tried and gave negligible gains, so the levels are thresholds on the raw score: healthy below 0.55, amber 0.55–0.78, risk 0.78 and above.
- **Scoring:** 38,100 scores over 7 snapshots. Latest split: 1,946 healthy, 1,937 amber, 1,969 at risk.

## 4. Anomaly detection
- **Metrics:** revenue, orders, average order value and cancellation rate.
- **Scopes:** company, United Kingdom, and International (thin markets merged so they don't produce absurd z-scores).
- **Baseline:** the 60-day level × a weekday effect.
- **Score:** a robust z over 48 days (median / MAD).
- **Alert rule:** |z| ≥ 3 and deviation ≥ 25% (≥ 5 points for rates), plus a minimum volume. Closures and holidays are labelled. Drivers are country and product-family contributions, rescaled to the detector's expected total.

**Benchmark.** 30 runs, each with 12 anomalies injected into real history (×0.35 to ×2.6), 360 in total:

| Alert budget (false alerts / 100 trading days) | Our recall | Outline rule (deviation vs 7-day average) at the same budget |
|---|---|---|
| 7.6 | **51.4%** | 32.5% |
| 3.4 | **33.6%** | 23.3% |
| 1.7 (shipped setting) | **20.8%** | 17.5% |
| 0.75 | **13.6%** | 11.9% |

The outline's rule at its default 20% threshold catches 92.5% of injections, but raises **57 false alerts per 100 trading days**. That is about one every two days, which no manager would read. At any equal budget it catches **0%** of deep drops, while ours catches 35–67%.

**Limit:** daily revenue has log-σ ≈ 0.35, so moderate single-day shocks (×0.6, ×1.6) are mostly indistinguishable from normal noise for any detector.

A backfill over the history produced 133 alerts. One example: 2011-01-18, when customer 12346 ordered 74,215 storage jars and cancelled them the same day.

## 5. v2 model results
All numbers are in `docs/evaluation/ml_metrics.json`; the notebook `notebooks/ml_training.ipynb` recomputes them.

**Forecast per horizon (revenue, rolling-origin backtest, weekly origins from 2011-08-31)**

| Horizon | Origins | XGBoost WAPE / MAE / RMSE / total error | Best baseline WAPE (total error) |
|---|---|---|---|
| 7 days | 14 | 22.87% / 10,681 / 14,755 / 14.51% | 24.56% (15.60%) |
| 30 days | 10 | 21.69% / 10,151 / 14,482 / 7.84% | 26.57% (13.66%) |
| 90 days | 2 | 24.28% / 11,334 / 16,568 / 13.85% | **23.82% (4.53%)**, the model loses |

The 90-day windows of the 2 origins nearly overlap, so the row is indicative, not evidence. Units: WAPE 22.88% / 22.31% / 29.89% vs best baselines 25.14% / 28.77% / 29.37%. Baselines: same weekday last week, 8-week weekday mean, last year x growth.

**Churn at the operating point.** Definition: no sales invoice in the 90 days after the snapshot. Threshold 0.42 (best F1 on validation): precision 0.7048, recall 0.9600, F1 0.8129; confusion matrix TN 2,106, FP 3,803, FN 378, TP 9,081 over 15,368 test snapshots (churn rate 61.55%). Predicting "everyone churns" gives F1 0.762. At the app's amber threshold 0.55: precision 0.7605, recall 0.8878; at the risk threshold 0.78: precision 0.8904, recall 0.3025. The model is unchanged from v1 (no retrain promoted).

**Anomaly: Isolation Forest vs robust-z.** Same 360 injected anomalies (30 runs x 12, seed 7), features r_7d, r_dow6w, r_28d, trend_7_28, 200 trees. Threshold chosen per budget on the evaluation trials for every detector. Recall at budgets 1 / 2 / 4 / 8 false alerts per 100 trading days: robust-z 3.8% at 1, 9.5% at 2; Isolation Forest 2.4% at 1, 9.0% at 2. Mean recall over all four budgets: robust-z 0.213, Isolation Forest 0.122, rank-average ensemble 0.222. The ensemble's +0.008 is inside one standard error (0.028), so robust-z stays primary; Isolation Forest is registered as version 1 and available at `POST /predict/anomaly-score`.

**Drift.** PSI with 10 training-quantile bins, thresholds 0.1 (moderate) and 0.25 (significant). Stored run: all five models "significant" (max PSI revenue forecast 3.01, units forecast 4.38, churn 0.384, Isolation Forest and robust-z features 0.308). The latest window differs from the training window; the cause (for example Christmas seasonality) was not investigated and no model was retrained because of it.

**Leakage and elasticity (decision layer).** Gross leakage over 2011-09-10 to 2011-12-08: £87,596.33 (cancelled value £86,880.11, discount lines £716.22, bad debt £0). Product declines (£190,906.08) are excluded because a decline is not a confirmed loss. Elasticity: OLS of ln(weekly units) on ln(weekly price) per product; thresholds 500 units, 20 weeks with sales, 4 distinct weekly prices, price range ratio at least 1.1. 719 of 3,844 products with sales pass; 3,125 are `insufficient_data` (reasons overlap: too few weeks 2,044, too few distinct prices 2,844, too few units 1,700, price range too small 1,298). Of the 719: 81 elastic, 7 inelastic, 399 uncertain, 232 not significant. Pooled elasticity 95% CI [-1.116, -0.978] (two-way fixed effects). Correlational, not causal.

## 6. Reproducibility
`python backend/scripts/train_models.py` rebuilds every number above from the database (261 s on the last recorded run) and writes `docs/evaluation/ml_metrics.json`. Retraining from the API reproduced the churn ROC-AUC exactly (0.8087). `tests/test_ml_metrics.py` fails the build if a model stops beating its baselines.
