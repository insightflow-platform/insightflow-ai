# API reference

Base URL: your Render service. Interactive docs at `/docs` when `APP_ENV` is not `production`.

**Authentication**
- Web users: `POST /auth/login` returns a JWT; send `Authorization: Bearer <token>`.
- n8n and other automations: `X-API-Key: <API_KEY>`. Optional context headers: `X-User-Id`, `X-Session-Id`, `X-Channel` (`slack`, `n8n`, `eval`…), `X-Request-Id`.
- "admin" = a web admin or the service key.

## Agent
| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/chat` | user / service | `{question, session_id?}` → response contract (below). Routed to n8n WF-01 or the built-in agent. |
| GET | `/agent/schema` | any | Views, columns, metrics and rules for the LLM. |
| POST | `/query` | any | `{sql, question?, request_id?}` → guarded read-only SQL. Errors come back as `ok: false` with a reason (HTTP 200) so an agent can retry. |
| POST | `/agent/docs/search` | any | `{query, k}` → business-doc chunks (hybrid vector + full-text). |
| POST | `/agent/precheck` | any | `{question, request_id, …}` → `{allowed}` or `{allowed: false, reason, reply}` (logged). |
| POST | `/agent/finalize` | any | `{question, request_id, answer, status, …}` → response contract built from the audit log; stored in history. |
| GET | `/history` | any | Own questions (admins: `all_users=true`). |
| GET | `/history/{request_id}` | owner / admin | One answer. |
| GET | `/audit` | admin | Every SQL attempt with status `ok / blocked / error / timeout / retry_limit` and reason. |

**Response contract** (`/chat`, `/agent/finalize`):
```json
{"request_id": "req_…", "status": "ok | blocked | no_sql | llm_unavailable | llm_error | step_limit | engine_error",
 "engine": "n8n | builtin", "question": "…", "answer": "… Data period: 2011-01-01 to 2011-12-31",
 "sql": "SELECT …", "executed_sql": "SELECT … LIMIT 101", "data_period": {"start": "2011-01-01", "end": "2011-12-31", "source": "sql_filter"},
 "dataset_coverage": {"start": "2009-12-01", "end": "2011-12-09"}, "columns": ["market", "revenue"], "rows": [["United Kingdom", 8019210.82]],
 "row_count": 3, "chart": {"type": "bar", "x": "market", "y": ["revenue"], "data": […]}, "chart_url": "https://quickchart.io/… (non-web channels)",
 "tools_used": ["get_schema", "run_sql"], "sql_attempts": {"total": 1, "failed": 0, "blocked": false}, "latency_ms": 2310}
```

## Insights and ML
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/dashboard/summary?period=last_7d\|last_30d\|last_90d\|last_365d\|ytd\|all&month=YYYY-MM` | any | KPIs with growth vs previous period, trend, market / family split, funnel, top lists, forecast card. |
| POST | `/predict/forecast` | any | `{target: revenue\|units, horizon_days: 1-56}` → daily forecast with 80% interval and totals. |
| POST | `/predict/churn` | any | `{top_n, risk_level?, country?}` → customers most likely to churn + SHAP drivers. |
| POST | `/explain` | any | `{model: churn, customer_id}` → one customer's drivers; without id, or `model: forecast`, global SHAP importance. |
| GET | `/ml/models` | any | Versions, parameters and out-of-time evaluation of every model. |
| POST | `/ml/retrain`, GET `/ml/retrain/status` | admin / any | Background retraining. |
| GET | `/customers?risk_level&country&search&min_revenue&sort&limit&offset` | any | Customer list with churn level and trend; `summary.portfolio_trend` per snapshot. |
| GET | `/customers/{id}` | any | Churn probability, level, drivers, trend. |
| GET | `/anomalies?days&metric&scope&severity&include_test` | any | Alerts. |
| GET | `/anomalies/summary` | any | Counts, timeline, detector benchmark. |
| POST | `/anomalies/run` | admin | `{date?, test_scenario?: drop\|spike, reset_test?}` → detect; returns alerts not yet notified. |
| PATCH | `/anomalies/{alert_key}` | admin | `{explanation?, notified?, status?}`. |
| POST | `/anomalies/{alert_id}/explain` | any | LLM (or template) explanation, cached. |
| GET | `/reports/weekly-kpis?reference_date` | any | Last complete week vs previous: metrics, growth (`null` if previous is 0), charts, Slack blocks, e-mail HTML. |
| POST / GET | `/reports` | admin / any | Store / list digests. |
| PATCH | `/reports/{id}/delivery` | admin | Record Slack / e-mail delivery. |
| GET | `/automation/overview` | any | Workflow catalogue, run stats, live n8n data when `N8N_API_*` is set. |
| POST | `/automation/runs` | admin | Workflows report their runs here. |
| GET | `/eval/cases`, POST `/eval/score`, GET `/eval/runs` | admin | Accuracy test suite. |
| POST | `/charts/quickchart` | any | Chart.js config → image URL. |
| GET | `/health` | none | DB, LLM, embeddings, engine status. |

# v2 endpoints
Roles: viewer < analyst < manager < admin; the service key passes all. "any" = any signed-in user. Write endpoints that n8n may retry accept an idempotency key.

## Decisions (tag `decisions`)
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/leakage?days=90` | any | Cancelled value, discount lines, bad debt in GBP; declines listed with `impact_gbp: null` and a reason |
| GET | `/root-cause?metric&start&end&compare_start&compare_end` | any | Decomposition (confirmed) vs hypotheses |
| POST | `/whatif/simulate` | analyst | Baseline from the forecast model, scenarios, uncertainty band, assumptions; `simulated: true` |
| GET | `/pricing/elasticity`, `/pricing/recommendations` | any | Per-product elasticity with CI, or `insufficient_data`; recommendations never apply |
| POST | `/pricing/recommendations/{stock_code}/request-approval` | analyst | Creates an approval request |
| GET / POST | `/risks`, `/risks/refresh`, `/risks/heatmap`, `/risks/{id}/status` | any / analyst / any / manager | Risk register |
| GET / POST | `/incidents`, `/incidents/{id}`, `/incidents/{id}/transition`, `/incidents/{id}/strategies/generate` | any / analyst | State machine; illegal transition = 409 |
| GET / POST | `/approvals`, `/approvals/{id}/decide` | any / analyst create, manager decide | No self-approval; duplicates ignored |
| POST / GET | `/executions`, `/executions/{id}/resolve` | manager | Idempotent; `unknown` is never auto-retried |
| GET | `/outcomes` | any | Baseline, expected, actual; `simulated: true` |
| POST | `/closed-loop/run` | manager | Historical closed loop (default `as_of` 2011-09-09) |
| GET | `/executive/summary` | any | One payload for the Command Center |
| POST | `/churn-prevention/run` | analyst | At-risk segments, incident and approval; idempotent per week |

## MLOps and data (tags `mlops`, `data`)
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/models`, `/models/health`, `/models/{name}/versions` | any | Registry, evaluations |
| POST | `/models/{name}/retrain` (202), GET `/models/{name}/retrain/status` | admin / any | Background retrain to a candidate version |
| POST | `/models/{name}/promote`, `/models/{name}/rollback` | admin | Gated promotion; rollback to the previous verified version |
| GET | `/models/{name}/drift?refresh=` | any | PSI per feature |
| POST | `/predict/forecast` | any | `horizon_days` 1-90 (7/30/90 backtested; 90 is indicative) |
| POST | `/predict/anomaly-score` | any | Isolation Forest score for a day |
| POST | `/data/upload` | analyst | multipart CSV/XLSX, `source_name` |
| GET | `/data/batches`, `/data/batches/{id}`, `/data/sources`, `/data/quality` | any | Staging, reconciliation, quality |
| POST | `/data/batches/{id}/approve`, `/reject`, `/reprocess` | admin | Approval does not load core tables |

## Reliability (tag `reliability`)
| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/errors/report` | any (rate limited) | n8n error workflow and the frontend error boundary |
| GET | `/errors`, `/errors/{id}`, `/reliability/metrics`, `/circuits`, `/dlq`, `/dlq/{id}` | manager | Errors, MTTD/MTTR, breakers, dead letters |
| GET | `/health/services?refresh=` | any | Real checks; gray "unconfigured" without credentials |
| POST | `/circuits`, `/circuits/{service}/reset`, `/dlq/{id}/retry\|resolve\|archive` | admin (audited) | Operations |
| POST | `/dlq`, `/recovery/actions` | service key | WF-19 writes here |
| GET / POST | `/reliability/fault-injection`, `/reliability/fault-injection/{scenario}` | admin | Only if `APP_ENV != production` or `FAULT_INJECTION_ENABLED=true`; events flagged `injected: true` |
| GET | `/reliability/fault-injection/results` | manager | The recorded 25-scenario run |

## Users (tag `users`)
`GET/POST /users`, `PATCH /users/{username}` (admin): role viewer, analyst, manager or admin.
