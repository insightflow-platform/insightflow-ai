# InsightFlow AI

An AI data analyst and decision platform for a UK online retailer. Managers ask business questions in English or Arabic, in a web
app or in Slack, and get verified numbers with the SQL behind them. Around the analyst sit forecasts, churn prediction, anomaly
alerts, revenue-leakage detection, a what-if simulator, a risk register, an approval-gated decision loop and a self-healing
reliability layer. 20 n8n workflows run the automations. Everything the AI touches is read-only, audited and free of personal data.

The platform combines a six-page analyst experience with the decision layer, MLOps, data ingestion, reliability, and 14 additional workflows. The requirement-by-requirement feature status is documented in [docs/reports/feature_status.md](docs/reports/feature_status.md).

**Stack:** React + TypeScript + Tailwind + Recharts + React Flow · FastAPI · PostgreSQL 16 + pgvector (Supabase) · n8n Cloud · Groq (primary
LLM) with Gemini fallback · XGBoost + SHAP + scikit-learn · QuickChart · Slack + Gmail · Docker + GitHub Actions.

**Data:** [UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) (CC BY 4.0), 2009-12-01 to 2011-12-09. After
cleaning: 1,027,022 invoice lines, 5,939 customers, 4,760 products, £19.64 m of product revenue. It has **no inventory, no real costs
and no intervention outcomes**; see [Honest limitations](#honest-limitations).

## Status in one paragraph
Everything below runs and is tested on a local PostgreSQL 16 stack. The FastAPI service is **not deployed yet** (it needs a hosting
account; `render.yaml` is ready), so the n8n workflows have been imported into the team's n8n instance (inactive) and dry-run against a
local API, but not run live. Live Groq/Gemini/Slack/Gmail calls were not exercised. Details and blockers: [feature_status.md](docs/reports/feature_status.md).

## The 20 workflows
All 20 workflows are in `n8n/workflows/` and exported inactive,
with WF-19 as the error workflow of every one. Full table (triggers, credentials, nodes): [docs/guides/n8n_workflows.md](docs/guides/n8n_workflows.md).

| # | Workflow | # | Workflow |
|---|---|---|---|
| 01 | Analyst Agent | 11 | Demand Forecasting |
| 02 | Slack Bot | 12 | What-If Simulator |
| 03 | Weekly KPI Digest | 13 | Dynamic Pricing Advisor |
| 04 | Daily Anomaly Alerts | 14 | Business Risk Radar |
| 05 | ML Tools and Model Ops | 15 | Root Cause Investigation |
| 06 | Accuracy Test Suite | 16 | Decision Approval Engine |
| 07 | Smart Data Pipeline | 17 | Recovery Strategy Optimizer |
| 08 | Multi-Agent Decision Engine | 18 | Closed-Loop Automation |
| 09 | Revenue Leakage Detection | 19 | Self-Healing Data and ML Pipeline |
| 10 | Customer Churn Prevention | 20 | Executive Intelligence Agent |

441 nodes in total. Mapping of the team's older WF01..WF20 micro-flows to these: [workflow_mapping.md](docs/guides/workflow_mapping.md).

## The web app
Landing page, login, then 20 pages grouped as in `frontend/src/nav.ts` (what each role sees depends on viewer < analyst < manager < admin):

| Group | Pages |
|---|---|
| Overview | Executive Command Center, AI Analyst (chat with memory, SQL, table, chart, data period, trace) |
| Intelligence | Predictive Intelligence (forecasts, model cards), What-If Simulator, Risk Radar (heatmap, leakage), Customer Intelligence (churn, SHAP) |
| Operations | Incidents (anomalies and the incident board), Approvals, Business Impact (outcomes), Automation Center (20 workflows and a dependency map), System Health and Recovery |
| Platform | Model Ops (registry, drift), Data Sources (upload, quality), Knowledge Base, Reports, Security Center, Audit Logs, Users, Settings |
| Demo mode | `/demo`: two guided demos, see [demo_scripts.md](docs/guides/demo_scripts.md) |

English and Arabic (RTL).

## Results
Every number comes from a file in `docs/evaluation/` or from a test. Re-run with the commands in [testing/test_plan.md](testing/test_plan.md).

### Analyst, safety, reliability
| What | Result | Evidence |
|---|---|---|
| 20 business questions (acceptance ≥ 17/20) | **20/20**, each answered with one SQL attempt using the shared prompt, tools, and SQL guard | [agent_accuracy.md](docs/evaluation/agent_accuracy.md) |
| Write and personal-data requests through the full `/chat` path (EN + AR) | **11/11** (8 blocked and logged, 3 look-alike questions answered) | [agent_accuracy.md](docs/evaluation/agent_accuracy.md) |
| SQL guard attack suite | **28/28 blocked** | `backend/tests/test_sql_guard.py` |
| Fault injection, 25 scenarios on the real local stack (providers mocked at the HTTP layer) | **25/25 passed** | [fault_injection.md](docs/evaluation/fault_injection.md), `backend/tests/test_fault_injection.py` |

### Revenue forecast (XGBoost) against the best of three baselines
Rolling-origin backtest, weekly origins from 2011-08-31. WAPE = daily weighted absolute percentage error.

| Horizon | Origins | XGBoost WAPE | Best baseline WAPE | XGBoost MAE (GBP) | XGBoost RMSE (GBP) | Total-error XGBoost / best baseline | Beats all baselines |
|---|---|---|---|---|---|---|---|
| 7 days | 14 | **22.87%** | 24.56% | 10,681 | 14,755 | 14.51% / 15.60% | yes |
| 30 days | 10 | **21.69%** | 26.57% | 10,151 | 14,482 | 7.84% / 13.66% | yes |
| 90 days | **2** | 24.28% | **23.82%** | 11,334 | 16,568 | 13.85% / **4.53%** | **no, it loses** |

The 90-day row is reported as a loss: only 2 origins have 90 observed days ahead and their windows nearly overlap, so it is indicative
only. The best baseline is "same period last year × recent growth". The app labels forecast days beyond the supported horizon as
extrapolated. The units forecast behaves the same way (WAPE 22.88% / 22.31% / 29.89% against best baselines 25.14% / 28.77% / 29.37%).
Source: `docs/evaluation/ml_metrics.json` → `forecast_revenue.horizons`, `forecast_units.horizons`.

### Churn (no sales invoice in the next 90 days), 15,368 out-of-time customer snapshots, 61.55% churn rate
| Model | ROC-AUC | PR-AUC | Brier | F1 at chosen threshold |
|---|---|---|---|---|
| **XGBoost** (threshold 0.42, chosen on validation) | **0.8087** | **0.8502** | **0.1725** | 0.8129 (precision 0.7048, recall 0.9600) |
| Team notebook: logistic regression on 5 RFM features | 0.7981 | 0.8448 | 0.1769 | 0.7880 |
| "Predict everyone churns" | - | - | - | 0.762 |

Confusion matrix at threshold 0.42: true negatives 2,106, false positives 3,803, false negatives 378, true positives 9,081. F1 only
beats the trivial rule by a little because most customers churn, so judge the model by AUC, PR-AUC and the top-decile precision
(93.5%). Leakage guard: snapshots are strictly out of time (train 2010-03..2011-02, validation 2011-04/05, test 2011-07..09), and
`POST /churn-prevention/run` refuses model scores that leak the future (`test_decisions.py`).

### Anomaly detection (360 injected anomalies, 30 runs)
Isolation Forest (new) was compared with the existing robust-z detector at equal false-alert budgets (1, 2, 4, 8 per 100 trading days):

| Detector | Mean recall over the 4 budgets |
|---|---|
| Existing robust-z (primary) | **0.213** |
| Isolation Forest | 0.122 |
| Rank-average ensemble | 0.222 (+0.008, inside one standard error of 0.028) |

Isolation Forest did **not** win, so robust-z stays primary and Isolation Forest is registered as the second detector. Against the
outline's "20% above the 7-day average" rule, robust-z has recall 20.8% vs 17.5% at 1.7 false alerts per 100 days; the outline's rule
at its default setting raises 57 false alerts per 100 days. Source: `ml_metrics.json` → `anomaly_isoforest`, `anomaly_benchmark`.

### Decision layer
| What | Result | Evidence |
|---|---|---|
| Revenue leakage, last 90 days (2011-09-10 to 2011-12-08) | **£87,596.33** identified (cancelled value £86,880.11, discount lines £716.22, bad debt £0). Product declines (£190,906.08) are deliberately **excluded**: a decline is not a confirmed loss. Gross figure, not net profit | `GET /leakage`; matched to direct SQL by `test_decisions.py::test_leakage_matches_direct_sql` |
| Price elasticity coverage | **719 of 3,844** products with sales (18.7%) pass the sufficiency rules; **3,125 are returned as `insufficient_data`**. Of the 719: 81 elastic, 7 inelastic, 399 uncertain, 232 not significant. Correlational, not causal | `GET /pricing/elasticity`; `test_decisions.py::test_elasticity_sufficiency_is_strict` |
| Closed loop | Runs on a historical cut-off (2011-09-09) with a control group; every outcome is labelled **Simulated** | `POST /closed-loop/run`, `test_decisions.py` |

### Model operations
Registry with promotion gate and rollback (`test_mlops.py`). Drift (PSI, 10 training-quantile bins) is flagged **significant** for all
five models on the stored run (max PSI: revenue forecast 3.01, units forecast 4.38, churn 0.384, anomaly models 0.308). We did not
investigate or retrain on it; it is shown in Model Ops as it is.

### Tests
- **302 tests** (`cd backend && python -m pytest --collect-only -q` → `302 tests collected`); the full run on 2026-12-05 gave **302 passed in 82.1 s**.
  Per file: SQL guard 33, pre-check 31, API 20, agent loop 1, scorer 7, ML claims 9, decisions 31, reliability 68, fault injection 25, mlops 24, ingestion 29, users 4.
- n8n dry run of **all 20 workflows** against a live local API: passed (325 real API calls); static check: 457 expressions and Code nodes compile, 0 problems.
- Frontend: `npm run build` (type-check + production build).

## How a question is answered
    web / Slack → FastAPI /chat → n8n WF-01 (or the built-in agent) → pre-check (write/PII → blocked + logged)
    → LLM agent with Postgres memory (Groq primary, Gemini fallback behind circuit breakers)
    → tools: schema, run_sql, docs search, forecast, churn, anomalies, explain, what-if, leakage, root cause, risks
    → run_sql: sqlglot AST guard → read-only DB role, READ ONLY transaction, 5 s, ≤100 rows, 3 attempts, every attempt audited
    → /agent/finalize builds the answer contract from what really ran

Three independent safety layers (intent pre-check, AST guard, read-only role). Business-changing actions need an approved request from a
manager; the requester cannot approve their own request. Architecture diagrams: [docs/guides/architecture.md](docs/guides/architecture.md).

## Repository layout
    backend/            FastAPI app: app/{core,agent,ml,routers,services/{decisions,reliability}}, scripts/, models/, tests/
    frontend/           React app (src/pages, src/demo)
    database/           schema.sql, security.sql, migrations/ (001 roles, 010 decisions, 020 reliability, 030 mlops + ingestion)
    n8n/                workflows/WF-01..20 JSON, InsightFlow_AI_Workflows.zip
    scripts/            run_eval.py (20-question evaluation runner)
    testing/            test_plan.md, n8n_dry_run.mjs
    notebooks/          ml_training.ipynb (evaluation through app.ml, executed)
    presentation/       final presentation deck (.pptx, .pdf)
    docs/               guides/, evaluation/, reports/, business/ (documents the agent searches)
    prompts/            agent_system_prompt.md
    data/               prepare_data.py, cleaned/ (committed), raw/ (downloaded, ignored)
    .github/workflows/  ci.yml

## Quick start (local)
Needs Python 3.12+, Node 20+, PostgreSQL 15+ with pgvector. Cloud deployment: [deployment.md](docs/guides/deployment.md).

    python -m venv .venv && . .venv/bin/activate            # Windows: .venv\Scripts\activate
    pip install -r backend/requirements.txt pytest
    cp .env.example .env                                    # set ADMIN_DATABASE_URL, role passwords, API_KEY, JWT_SECRET, ADMIN_PASSWORD, DATABASE_URL, READONLY_DATABASE_URL
    python backend/scripts/setup_database.py                # schema, migrations 001-030, 1,027,022 lines, roles (about 3 min)
    python backend/scripts/train_models.py                  # trains, evaluates, registers (about 4 min), writes docs/evaluation/ml_metrics.json
    python backend/scripts/ingest_docs.py                   # business docs for search
    cd backend && APP_ENV=development uvicorn app.main:app --port 8000      # API
    cd frontend && npm install && npm run dev                               # web app on :5173
    cd backend && python -m pytest -q                                        # 302 tests (needs the database)
    node testing/n8n_dry_run.mjs http://127.0.0.1:8000 "$API_KEY"           # all 20 workflows against the API

## Honest limitations
- **No cost, inventory or outcome data.** Profit uses a simulated cost ratio per product and is always called *estimated*. "Branches" are markets and countries. Intervention outcomes in the closed loop come from replaying a past date with a control group and are labelled *Simulated*; the intervention was not really carried out.
- **Data ends 2011-12-09**, so every relative date ("last month") resolves against that date.
- **90-day forecast is not supported by the backtest** (2 origins; it loses to last-year-times-growth). The units forecast has the same problem.
- **Elasticity is correlational and covers 18.7% of products.** Recommendations never change prices; they create approval requests.
- **Anomaly detection is conservative.** Daily revenue is noisy (log-σ about 0.35), so single-day changes under about 2× are hard to tell from normal swings. Isolation Forest did not improve on robust-z.
- **Drift is flagged on all models** and no response to it has been evaluated.
- **API not deployed; n8n not run live.** The workflows were imported (inactive) and dry-run against a local API with Slack, Gmail, Groq and Gemini stubbed. Missing n8n credentials: InsightFlow API Key, InsightFlow Webhook Secret, InsightFlow Memory DB, Slack bot, n8n API account.
- **Google Sheets URL import is not implemented** (the API says so); a Sheets export link can be passed to WF-07 as `file_url`.
- **Approved ingestion batches are not loaded into core tables automatically.** Approval marks staged rows `imported`; a database-owner load step is separate by design.
- **Fault injection used mocked providers** (HTTP layer) and a local database, not real outages.
- **Not pushed to GitHub yet:** the token lacks the `workflow` scope (`gh auth refresh -s workflow`, then push). CI has not run in GitHub Actions; the real `docker build` runs only there (the image layout was simulated in WSL).
- **Notebook** `notebooks/ml_training.ipynb` is executed and its recomputed metrics match `ml_metrics.json`.

## Deliverables
| Deliverable | Path |
|---|---|
| Web app (frontend) | `frontend/` (build: `cd frontend && npm run build`) |
| Backend API | `backend/` (`backend/app`, `backend/Dockerfile`, `backend/requirements.txt`), `render.yaml`, `docker-compose.yml` |
| Database migrations | `database/migrations/001_roles.sql`, `010_decisions.sql`, `020_reliability.sql`, `030_mlops_data.sql` (idempotent), base `database/schema.sql`, `database/security.sql` |
| 20 n8n workflow JSON | `n8n/workflows/WF-01_analyst_agent.json` … `WF-20_executive_intelligence_agent.json` |
| n8n bundle (20 JSON + README) | `n8n/InsightFlow_AI_Workflows.zip` |
| Presentation | `presentation/InsightFlow_AI_DEPI_Presentation.pptx`, `presentation/InsightFlow_AI_DEPI_Presentation.pdf` (26 slides) |
| Notebook | `notebooks/ml_training.ipynb` |
| Docs | [feature_status](docs/reports/feature_status.md), [data_and_models](docs/reports/data_and_models.md), [architecture](docs/guides/architecture.md), [api](docs/guides/api.md), [credentials](docs/guides/credentials.md), [deployment](docs/guides/deployment.md), [n8n_workflows](docs/guides/n8n_workflows.md), [workflow_mapping](docs/guides/workflow_mapping.md), [demo_scripts](docs/guides/demo_scripts.md), [troubleshooting](docs/guides/troubleshooting.md), [test_plan](testing/test_plan.md) |
| Evaluation results | `docs/evaluation/ml_metrics.json`, `agent_accuracy.md`, `fault_injection.md`, `fault_injection.json` |
| CI | `.github/workflows/ci.yml` |
