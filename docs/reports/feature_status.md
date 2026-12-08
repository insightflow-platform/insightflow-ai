# Feature status (v2 audit)

Status labels: **Implemented + tested** (an automated test or a recorded run exercises it) · **Implemented (not live-tested)** (code
exists and was dry-run, but the real external service was not called) · **Partial** · **Simulated (labelled)** (outputs are
simulated and say so in the API and UI) · **Planned**.

Test totals on 2026-12-05: 302 pytest tests passed (`cd backend && python -m pytest -q`), n8n dry run of 20 workflows passed
(`node testing/n8n_dry_run.mjs`), fault injection 25/25 (`docs/evaluation/fault_injection.md`).

## Global blockers
| Blocker | Effect | To clear |
|---|---|---|
| FastAPI is not deployed (needs a hosting account; `render.yaml` is ready) | The 20 n8n workflows cannot run live. They were imported (inactive) and dry-run against a local API | Deploy on Render, set the env vars in `.env.example`, then set the n8n credentials |
| n8n credentials still to create: `InsightFlow API Key`, `InsightFlow Webhook Secret`, `InsightFlow Memory DB`, Slack bot (Slack Trigger), `n8n API account` | Workflows show red credential nodes | [credentials.md](../guides/credentials.md) |
| Groq, Gemini, Gmail and Slack credentials exist on the team n8n instance but were **not exercised live** | LLM, e-mail and Slack nodes are dry-run with stubs | Run each workflow once after deployment |
| Not pushed to GitHub: the token lacks the `workflow` scope | CI has not run on GitHub; real `docker build` not yet done | `gh auth refresh -s workflow`, then `git push -u origin main` |

## 1. Core analyst (v1, kept)
| Feature | Status | Evidence |
|---|---|---|
| Chat agent with SQL, table, chart, data period (EN/AR) | Implemented + tested | `tests/test_api.py`, `test_agent_loop.py`; 20/20 in `docs/evaluation/agent_accuracy.md` |
| Live Groq answers | Implemented (not live-tested) | no Groq key during the build |
| Safe SQL (AST guard, read-only role, audit, 3 attempts) | Implemented + tested | `tests/test_sql_guard.py` (28 attacks blocked), `test_api.py` |
| Write / personal-data blocking | Implemented + tested | `test_precheck.py` (31), 11/11 through `/chat` |
| Weekly digest, anomaly alerts, Slack bot (WF-02/03/04) | Implemented (not live-tested) | dry run; Slack and Gmail stubbed |
| RAG document search | Implemented (not live-tested) | full-text path tested; Gemini embeddings not called |

## 2. Data pipeline (WF-07)
| Feature | Status | Evidence / blocker |
|---|---|---|
| CSV / XLSX upload to staging, schema validation, coercion, dedup, quarantine, quality score, reconciliation, authorised reprocess | Implemented + tested | `tests/test_ingestion.py` (29) |
| Never writes core tables without an approved batch | Implemented + tested | `test_ingestion.py`, fault scenario S10 |
| Loading approved rows into `core.*` | **Partial** | Approval marks rows `imported`; the load needs a database-owner step (the app role has no INSERT on core) by design |
| Google Sheets URL import | **Planned** | API reports `google_sheets_url_fetch: not implemented`; WF-07 accepts a download `file_url` |
| Checkpoints / resume | Implemented + tested | `test_ingestion.py` |

## 3. ML and MLOps (WF-05, 11)
| Feature | Status | Evidence |
|---|---|---|
| Forecast 7 / 30 / 90 days with per-horizon backtest vs baselines | Implemented + tested | `ml_metrics.json` → `horizons`; `tests/test_ml_metrics.py`. 90-day **loses** to last-year-x-growth (2 origins): reported as such |
| Churn with precision / recall / F1 / confusion matrix / horizon statement | Implemented + tested | `ml_metrics.json` → `churn`; `test_ml_metrics.py` |
| Isolation Forest + comparison with robust-z | Implemented + tested | `ml_metrics.json` → `anomaly_isoforest`; IF mean recall 0.122 vs 0.213, robust-z stays primary |
| Model registry, gated promotion, rollback, fallback to last verified version | Implemented + tested | `tests/test_mlops.py` (24), fault scenario S21 |
| Drift (PSI) | Implemented + tested | `test_mlops.py`; all five models flagged "significant" in the stored run, not investigated |
| Retraining from API (admin, background) | Implemented + tested | `test_mlops.py`, S09; WF-05 weekly retrain not run live |

## 4. Decision layer (WF-08..18, 20)
| Feature | Status | Evidence |
|---|---|---|
| Revenue leakage (gross GBP only where data supports it) | Implemented + tested | `test_decisions.py::test_leakage_matches_direct_sql`; £87,596.33 in 90 days; declines excluded |
| Root cause: confirmed decomposition vs hypotheses | Implemented + tested | `test_decisions.py` |
| What-if simulator with uncertainty band and assumptions | Simulated (labelled) | `test_decisions.py`; output flagged simulated and "correlational, not causal" |
| Price elasticity and pricing recommendations | Implemented + tested; partial coverage | 719 of 3,844 products evaluated; 3,125 `insufficient_data`; never applies a price |
| Risk radar (register, dedup, heatmap) | Implemented + tested | `test_decisions.py` |
| Incident state machine, illegal transitions 409 | Implemented + tested | `test_decisions.py` |
| Strategy scoring with transparent weights | Implemented + tested | `test_decisions.py` |
| Approvals (manager+, no self-approval, idempotent, deadline/escalation) | Implemented + tested | `test_decisions.py`, S16 |
| Execution (idempotent, `unknown` never auto-retried; internal action only) | Implemented + tested | `test_decisions.py`, S17, S23 |
| Closed loop and business outcomes | Simulated (labelled) | Historical cut-off 2011-09-09 with control group; the intervention was not carried out |
| Churn prevention run | Implemented + tested | `test_decisions.py` (incl. refusal of leaking scores) |
| Executive summary | Implemented + tested | `test_decisions.py` |
| Multi-agent decision engine WF-08 (LLM agents) | Implemented (not live-tested) | dry run with stubbed agents; the SQL validator is the real `/query` guard |
| Slack / Gmail approval messages, Wait-resume webhook | Implemented (not live-tested) | dry run resumes with a webhook body; no real Slack/Gmail |

## 5. Reliability (WF-19, section 10)
| Feature | Status | Evidence |
|---|---|---|
| Error classifier, retry policy (5/15/30/60/120 s, jitter, Retry-After) | Implemented + tested | `test_reliability.py` (68) |
| Circuit breakers persisted, half-open probe | Implemented + tested | S19 |
| LLM failover Groq to Gemini, JSON validation | Implemented + tested (mocked HTTP) | S02, S03, S06; real providers not called |
| Dead-letter queue, admin retry/resolve/archive, audit | Implemented + tested | S20, S22 |
| Secret / PII redaction | Implemented + tested | S24 |
| 25 fault-injection scenarios | Implemented + tested | `docs/evaluation/fault_injection.md`: 25/25. Providers mocked, local DB. S07 passes but its classification check only runs if an error event was recorded; in that run none was, so "classified missing_data" was not verified |
| Service health ("unconfigured" when no credential) | Implemented + tested | `test_reliability.py` |
| WF-19 orchestrator, errorWorkflow on all 20 | Implemented (not live-tested) | dry run forces a 503 on one node per workflow and checks `/errors/report` is reached; n8n API retry stubbed |

## 6. Security and users
| Feature | Status | Evidence |
|---|---|---|
| Roles viewer < analyst < manager < admin, service key | Implemented + tested | `test_users.py`, `test_decisions.py`, S22 |
| User management API | Implemented + tested | `test_users.py` |
| Rate limits, JWT, PBKDF2 | Implemented + tested | `test_api.py` |
| Fault-injection endpoint only when `APP_ENV != production` or `FAULT_INJECTION_ENABLED=true` | Implemented + tested | `test_reliability.py` |

## 7. Frontend
| Feature | Status | Evidence |
|---|---|---|
| 20 app pages, EN/AR, role-based nav | Implemented (build checked) | `npm run build` |
| Automated browser tests | **Planned** | none; pages were checked by hand in a headless browser |
| Demo mode (2 demos) | Implemented; Demo 2 injection is simulated | [demo_scripts.md](../guides/demo_scripts.md) |

## 8. Automation (20 workflows)
| Feature | Status | Evidence |
|---|---|---|
| 20 workflow JSONs, validated | Implemented + tested (dry run) | `node testing/n8n_dry_run.mjs`: 20/20, 329 real API calls |
| Imported into the team n8n instance (inactive) | Done 2026-12-05 | 441 nodes, no unknown node types |
| Running live in n8n | **Planned** | blocked by API deployment and credentials (above) |

## 9. Deliverables
| Feature | Status | Evidence |
|---|---|---|
| Presentation (26 slides pptx + pdf, pitch script) | Implemented | `presentation/` |
| Notebook with metrics and plots | Implemented + executed | `notebooks/ml_training.ipynb`; recomputed metrics equal `ml_metrics.json` |
| CI (migrations, pytest, fault injection, dry run, frontend build, Docker) | Implemented (not yet run on GitHub) | `.github/workflows/ci.yml` |

## 10. Deployment
| Feature | Status | Evidence |
|---|---|---|
| Docker image, compose, Render blueprint | Implemented (not live-tested) | image layout simulated in WSL; real `docker build` only in CI |
