# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `/health` → `"database": false` | Wrong `DATABASE_URL` / `READONLY_DATABASE_URL`, or the direct (IPv6) host | Use the Supabase **session pooler** string (port 5432) and the `<role>.<project-ref>` user name. |
| API does not start: `Missing required settings` | `API_KEY`, `JWT_SECRET` or a DB URL is empty | Set them on Render. |
| API does not start in production: secret too short | Safety check | `JWT_SECRET` ≥ 32 chars, `API_KEY` ≥ 24. |
| Web app: "Network error" / CORS error in the browser console | Vercel URL missing in `CORS_ORIGINS` | Add it (comma separated) and redeploy the API. |
| Chat answers "The AI model is not configured" | `GROQ_API_KEY` missing | Set it on Render. |
| Chat answers "The n8n analyst workflow did not respond" | `AGENT_ENGINE=n8n` and WF-01 inactive, wrong URL or secret | Activate WF-01, use the **production** webhook URL, same secret in both places. With `AGENT_ENGINE=auto` the API falls back to the built-in agent instead. |
| n8n: 401 from the API | Credential **InsightFlow API Key** header name or value wrong | Header name must be exactly `X-API-Key`. |
| n8n: 403 from the webhook | Webhook secret mismatch | Same value in Render `N8N_WEBHOOK_SECRET` and the n8n credential. |
| n8n Postgres Chat Memory: permission denied | Credential uses the wrong user | User `insightflow_n8n.<project-ref>`, password `N8N_DB_PASSWORD`. The role may only use `public.n8n_chat_histories`. |
| Groq: model not found / decommissioned | Groq retired the model | Change the model in the Groq node(s) and `GROQ_MODEL` (e.g. `llama-3.3-70b-versatile`). |
| Groq 429 rate limit | Free tier limits | The API retries the fallback model; in WF-06 the loop runs one question at a time. Wait a minute. |
| Agent says it could not answer after retries | 3 failed SQL attempts for one question (guard limit) | See the reasons in **Audit log** (web, admin). Usually a column name; rephrase the question. |
| Slack bot silent | Event URL not verified, bot not in channel, missing `app_mentions:read` | Re-verify in Slack app settings, `/invite @bot`. |
| Slack charts not shown | QuickChart unreachable | Charts are optional; the answer still arrives. |
| Weekly digest has no AI summary | LLM failed | By design the deterministic summary is used; check the Groq credential. |
| Anomaly test sends nothing the second time | Dedup: that alert_key was already notified | Expected. The test trigger sends `reset_test: true`, so re-running the **test** trigger sends it again. |
| Render free plan: first call slow / n8n timeout | Service asleep | Use the starter plan or ping `/health` before schedules. |
| `setup_database.py` fails on `CREATE ROLE` | Not connected as `postgres` | Use the `postgres.<ref>` pooler user in `ADMIN_DATABASE_URL`. |
| Dashboard numbers look old | Dataset ends 2011-12-09 by design | All relative periods are relative to the data end. |
| Customer page empty | `train_models.py` not run | Run it once; it writes `app.churn_scores`. |

## v2
| Symptom | Cause | Fix |
|---|---|---|
| 403 on Approvals, Errors, DLQ | Role too low (approve/execute/read errors need manager; DLQ actions, circuits, models, users need admin) | Check `GET /auth/me`; change the role in Users |
| Approval refused: "cannot approve your own request" | Requester and approver are the same user | Use another manager |
| Incident transition returns 409 | Illegal state change | Follow detected, investigating, awaiting_approval, approved, executing, monitoring, resolved |
| Execution state `unknown` | Process died or timed out after sending | Never auto-retried by design; an admin resolves it manually (`POST /executions/{id}/resolve`) |
| Forecast or churn returns 503 `prediction_unavailable` | Model artifact missing or unverifiable | Run `train_models.py` or roll back in Model Ops; the API falls back to the last verified version |
| 90-day forecast looks weak | Backtest has 2 origins and loses to last-year-x-growth | Expected; days beyond the supported horizon are labelled extrapolated |
| Service shows gray "unconfigured" in System Health | No credential for that service | Gray is not healthy and not down; set the key |
| Circuit OPEN for groq/slack | 5 consecutive failures | It half-opens after `BREAKER_COOLDOWN_S`; admin can reset in System Health |
| Fault injection returns 403/404 | `APP_ENV=production` without `FAULT_INJECTION_ENABLED=true` | Set it only for a demo |
| Upload returns 422 | Missing required columns, empty or corrupt file | Required: invoice_no, stock_code, quantity, invoice_ts, unit_price, country |
| Batch approved but data not in dashboards | Approval does not load core tables | Run the database-owner load step; see [deployment.md](deployment.md) |
| Google Sheets URL import fails | Not implemented | Export CSV and upload, or give WF-07 a download `file_url` |
| Reliability env vars ignored locally | They are read from the process environment, not `.env` | `set -a; . ./.env; set +a` before `uvicorn` |
| n8n: Execute Workflow node empty | Sub-workflow IDs changed on import | Re-select WF-15/16/17 in those nodes ([n8n_workflows.md](n8n_workflows.md) section 2) |
| Missing table after pulling v2 | Migrations not applied | `python backend/scripts/setup_database.py --skip-data` (idempotent) |
