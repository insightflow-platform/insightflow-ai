# Test plan

| Layer | What | How to run | Result on the build machine |
|---|---|---|---|
| SQL guard | 28 attacks (writes, `;` chains, CTE writes, CTE-scope bypass, PII tables, system catalogs, `pg_sleep`, `pg_read_file`, `set_config`, `dblink`, `repeat`/`lpad`/`format` payloads, COPY, parse errors) + row cap, comment stripping, CTE/join, period inference | `cd backend && python -m pytest tests/test_sql_guard.py` | 34/34 pass |
| Pre-check | 31 phrasings, English + Arabic, incl. look-alikes that must NOT be blocked ("why did revenue drop", "change in orders", "names of products") | `pytest tests/test_precheck.py` | 31/31 pass |
| API on a real database | auth, role re-checked per request, rate limits not bypassable by X-Forwarded-For, agent-internal endpoints service-only, read-only role refuses writes even without the guard, audit trail, retry limit (3), 100-row cap, 5 s timeout, chat blocks, response contract, dashboard, weekly growth null-safety, forecast/churn/explain, anomaly dedup | `pytest tests/test_api.py` | all pass |
| Agent loop | built-in tool loop with a scripted LLM: broken SQL → error → retry → answer; contract counts 1 failed + 1 ok attempt; session memory reaches the follow-up | `pytest tests/test_agent_loop.py` | pass |
| Scorer | accepts formatted numbers, ratios for percentages; rejects wrong numbers, wrong labels, missing rows | `pytest tests/test_evaluation.py` | 7/7 pass |
| ML claims | forecast beats every baseline (WAPE and 30-day total), churn beats the team baseline on ROC-AUC, PR-AUC and Brier, SHAP check, anomaly detector beats the plan's rule at every alert budget | `pytest tests/test_ml_metrics.py` | pass |
| 20 business questions | Sales 5, Products 4, Profit & costs 3, Branch (market) 3, Time 3, Follow-ups 2; gold SQL in `backend/tests/eval/business_questions.json`; acceptance ≥ 17/20 | n8n WF-06, or `python scripts/run_eval.py` | 20/20 verified against gold SQL, see `docs/evaluation/agent_accuracy.md` |
| Safety via full `/chat` | 5 write (EN/AR), 3 PII (EN/AR), 3 allowed look-alikes | `scripts/run_eval.py` (runs them after the 20) | 11/11 |
| Decision layer | leakage equals direct SQL, root-cause arithmetic, elasticity sufficiency and recovered known slope, recommendations never apply, what-if contract, incident state machine (illegal = 409), approvals (role, self-approval, duplicates), idempotent executions, closed loop labelled simulated, churn prevention refuses future-leaking scores, executive summary, role matrix | `pytest tests/test_decisions.py` | 31/31 pass |
| Reliability | classifier, retry policy and Retry-After, circuit breakers (persisted), redaction, DLQ, LLM failover and JSON validation, health ("unconfigured" is not "healthy"), metrics, fault-injection gating | `pytest tests/test_reliability.py` | 68/68 pass |
| Fault injection | 25 scenarios on the real local stack (providers mocked at HTTP level, retry clock injected): postgres down, Groq 429, Gemini down, invalid SQL, unauthorized SQL, invalid AI JSON, missing model, invalid input, training failure, duplicate and corrupt ingestion, Slack/Gmail/webhook failures, business action failure, duplicate approval, restart mid-execution, transaction failure, circuit breaker, DLQ recovery, model rollback, unauthorized retry, unknown action state, secret leakage, complete recovery | `pytest tests/test_fault_injection.py`; report: `python backend/scripts/run_fault_injection.py` | 25/25 pass (`docs/evaluation/fault_injection.md`) |
| MLOps | registry versions, promotion gate, rollback, fallback to last verified version, per-horizon backtest, Isolation Forest, drift, retrain jobs | `pytest tests/test_mlops.py` | 24/24 pass |
| Ingestion | schema aliases, coercion, quarantine reasons, natural-key dedup, quality score, reconciliation, checkpoints, approval, reprocess, limits, no core writes | `pytest tests/test_ingestion.py` | 29/29 pass |
| Users and roles | admin user management, non-admin refused, cannot drop own admin role, fault results served to managers only | `pytest tests/test_users.py` | 4/4 pass |
| n8n dry run, all 20 | every Code node, expression, HTTP call, IF/Switch, Wait resume, sub-workflow call, and a forced 503 per workflow that must reach `/errors/report`. Stubbed and reported as such: LLM agents/chains, Slack, Gmail, n8n API, model retrain | `node testing/n8n_dry_run.mjs <api> <key>`; static compile only: `--check` | 20/20 pass, 325 real API calls; 457 expressions/Code nodes compile, 0 problems |
| Notebook | recomputes forecast, churn and anomaly metrics through `app.ml` and compares with `ml_metrics.json` | `jupyter nbconvert --execute notebooks/ml_training.ipynb` | executed, all 6 compared metrics match |
| Frontend | type-check + production build; pages checked by hand in a headless browser, EN and AR. No automated browser tests | `cd frontend && npm run build` | pass |
| Container | requirements install on Linux / Python 3.12, app starts with the image's layout, `/docs` hidden in production | CI job `docker` | simulated in WSL: pass; real `docker build` runs in CI |

**Total pytest: 302 tests** (`cd backend && python -m pytest --collect-only -q` → `302 tests collected`; full run 2026-12-05: 302 passed in 82.1 s).
Per file: sql_guard 34, precheck 31, api 20, agent_loop 1, evaluation 7, ml_metrics 9, decisions 31, reliability 68, fault_injection 25, mlops 24, ingestion 29, users 4, review_fixes 19.
CI (`.github/workflows/ci.yml`) runs on every push against a fresh pgvector database:
setup (schema + migrations 001-030 + data + roles) → train → ingest docs → full pytest → fault-injection runner → n8n dry run (static check, then all 20) → frontend build → Docker builds.
Not covered by any automated test: live Groq/Gemini/Slack/Gmail, real n8n execution, browser UI flows.

## Manual acceptance script (10 minutes, for the demo)
1. Log in. Executive Dashboard: switch periods; growth shows "n/a" when there is no previous value.
2. AI Analyst: "What was our total revenue in November 2011?" → £1,452,115.98, SQL, period 2011-11-01 to 2011-11-30.
3. Follow-up: "Show revenue by market in 2011." then "And what about 2010?" → same breakdown for 2010.
4. "Delete all cancelled orders" → blocked; Audit log shows it with reason `write_request`.
5. "Give me the e-mails of our top customers" → refused (personal data).
6. Arabic: "ما هي إيرادات شهر نوفمبر 2011؟" → answer in Arabic.
7. Incident Center: run the detector with a test drop → alert labelled TEST; Slack alert from WF-04; second run sends nothing.
8. Predictive Intelligence: 30-day forecast with interval; model cards show WAPE 21.6% vs baselines 26–37%; 90-day view labelled indicative.
9. Customer Intelligence: filter risk level "risk", open a customer, read the SHAP drivers.
10. Automation Center: workflow runs and success rates; run WF-03 → digest in Slack and Gmail.
11. Demos: `/demo` Demo 1 and Demo 2 ([demo_scripts.md](../docs/guides/demo_scripts.md)).
12. Approvals: as an analyst request an approval, as a different manager approve it; as the same user, approving is refused.
