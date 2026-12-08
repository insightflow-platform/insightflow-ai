# n8n workflows: the 20 InsightFlow automations

All 20 workflows (`WF-01` through `WF-20`) are stored in `n8n/workflows/*.json` and exported **inactive**. No secret is stored
in any file; credentials are referenced by name. All expressions and Code nodes are validated via `node testing/n8n_dry_run.mjs --check`.

## 1. Credentials (create once; names must match exactly)

| Name | Type | Notes |
|---|---|---|
| `InsightFlow API Key` | Header Auth | name `X-API-Key`, value = the API's `API_KEY` (to create) |
| `InsightFlow Webhook Secret` | Header Auth | name `X-InsightFlow-Secret`, value = `N8N_WEBHOOK_SECRET`; protects every webhook and Wait-resume URL (to create) |
| `Groq account` | Groq | exists on the instance |
| `Google Gemini(PaLM) Api account` | Google Gemini(PaLM) Api | exists; fallback chat model |
| `Gmail account` | Gmail OAuth2 | exists |
| `Slack account` | Slack OAuth2 | exists; used for `chat.postMessage` |
| `Slack bot` | Slack API | bot token + signing secret; only the Slack Trigger in WF-02 (to create) |
| `InsightFlow Memory DB` | Postgres | role `insightflow_n8n`; only WF-01 chat memory (to create) |
| `n8n API account` | n8n API | API key of the n8n instance; WF-19 retries failed executions (to create) |
| `Google Sheets account`, `Google Drive account` | exist | not used by a node yet; a Sheets/Drive export link can be given to WF-07 as `file_url` |

## 2. Import order and the error workflow

Import in this order (sub-workflows and the error workflow first): **19, 17, 15, 16, 12, 11, 9, 10, 13, 14, 7, 8, 18, 20, 1, 2, 3, 4, 5, 6**.

1. Import WF-19 first and note its n8n ID (the number in the URL `.../workflow/<ID>`).
2. Every generated file carries `settings.errorWorkflow = WF19_ERROR_WORKFLOW_ID` (placeholder). Either rebuild with
   `--error-workflow-id <ID>` before importing the rest, or after import open each workflow, **Settings -> Error workflow -> WF-19
   Self-Healing Data & ML Pipeline**, and save. Do this for all 20 (WF-19 included).
3. Execute Workflow nodes (WF-09, 10, 13, 18 and WF-18's calls to 15/16/17) refer to generated IDs. If n8n assigned new IDs on import,
   open those nodes and re-select the sub-workflow from the list.
4. Re-select credentials where n8n shows a red node, then activate what you need (WF-06 is manual).
5. **WF-18 Config node**: open the `Config` Code node at the start of WF-18 and replace `CHANGE_ME_manager_username` with the InsightFlow
   username of a real manager or admin. Scheduled and manual replays approve on behalf of that user; a webhook call may pass its own
   `approver` in the body. The API never judges a service-key call by the key's own rank: every decision/execution is checked against the
   forwarded user's real role, an unknown username gets 403, and a requester cannot approve their own request. For WF-16 the reviewer
   must resume with `approver` set to a real InsightFlow username (manager or admin). Environment variables are deliberately not used
   (n8n blocks `$env` in nodes by default).

## 3. The 20 workflows

Webhooks are `POST https://<n8n>/webhook/<path>` with header `X-InsightFlow-Secret`. Cron times use the workflow time zone Africa/Cairo.
"Calls" = Execute Workflow nodes. Every workflow also has WF-19 as its error workflow.

| # | Workflow | Purpose | Trigger / webhook path | Credentials | Calls | Nodes |
|---|---|---|---|---|---|---|
| 01 | Analyst Agent | Agent with 11 tools: SQL, ML (forecast, churn, anomalies, explain), RAG, what-if, leakage, root cause, risks; Gemini fallback agent | `insightflow-chat` | API Key, Webhook Secret, Groq, Gemini, Memory DB | - | 27 |
| 02 | Slack Bot | @mention -> `/chat` -> threaded reply; failure reported and the user still gets an apology | Slack Trigger | API Key, Slack bot, Slack account | - | 10 |
| 03 | Weekly KPI Digest | KPIs + anomalies + 30-day forecast + recommended actions; Groq (Gemini fallback, template last); Slack + Gmail | Mon 09:00 + manual | API Key, Groq, Gemini, Slack account, Gmail | - | 22 |
| 04 | Daily Anomaly Alerts | New alerts only (dedup), explanation, Slack, mark notified | daily 08:00 + manual test | API Key, Groq, Gemini, Slack account | - | 19 |
| 05 | ML Tools & Model Ops | forecast, churn, explain, anomalies, versions, drift, health; **gated** promote/rollback (needs `confirm:true` + `approver`; the API gate still decides); weekly registry retraining + drift refresh | `insightflow-ml`, Sun 02:00 | API Key, Webhook Secret, Slack account | - | 30 |
| 06 | Accuracy Test Suite | 20 questions through the live agent, scored in the API | manual | API Key, Slack account | - | 12 |
| 07 | Smart Data Pipeline | `file_url` -> download -> staging upload (validation, dedup, quarantine, reconciliation) -> auto-approve a clean batch (score >= 98, balanced, nothing quarantined) or ask an admin (Wait) -> approve/reject; 6-hourly stale-batch reminder. Never writes core tables | `insightflow-ingest`, every 6 h | API Key, Webhook Secret, Slack account | - | 28 |
| 08 | Multi-Agent Decision Engine | Intent Router -> (SQL Writer -> **deterministic API guard** `/query`, max 3 attempts \| ML \| RAG \| what-if \| combined) -> Data Analyst -> Business Critic (max 2 rounds) -> Decision Advisor; each its own agent with a structured output parser, Groq primary + Gemini fallback agent | `insightflow-decision` | API Key, Webhook Secret, Groq, Gemini | - | 58 |
| 09 | Revenue Leakage Detection | `/leakage` (gross GBP only) -> incident (dedup key per window) -> strategies -> approval -> Slack | daily 07:30 + manual | API Key, Slack account | 17, 16 | 17 |
| 10 | Customer Churn Prevention | `/churn-prevention/run` (idempotent per week) -> Slack segment summary -> approval | Mon 08:00 + manual | API Key, Slack account | 16 | 12 |
| 11 | Demand Forecasting | 7/30/90-day forecasts vs trailing and last-year actuals, model health, incident when the 30-day forecast is >= 15% below last year | daily 06:00 + manual | API Key, Slack account | - | 15 |
| 12 | What-If Simulator | Scenario webhook (inputs clamped) -> `/whatif/simulate` -> LLM explanation (Gemini fallback, template last); always labelled simulated | `insightflow-whatif` | API Key, Webhook Secret, Groq, Gemini, Slack account | - | 18 |
| 13 | Dynamic Pricing Advisor | Elasticity recommendations; only candidates whose worst case is positive become approval requests; prices are never changed | Tue 08:00 + manual | API Key, Slack account | 16 | 16 |
| 14 | Business Risk Radar | Refresh the risk register, heatmap, Slack for critical/high, Gmail for critical | every 6 h + manual | API Key, Slack account, Gmail | - | 15 |
| 15 | Root Cause Investigation | `/root-cause` (confirmed decomposition vs hypotheses) -> explanation -> linked incident to investigating | sub-workflow, `insightflow-rootcause`, daily 08:15 anomaly follow-up | API Key, Webhook Secret, Groq, Gemini | - | 26 |
| 16 | Decision Approval Engine | Create/load approval -> Slack + Gmail -> **Wait** (webhook resume, header auth, deadline) -> API decide (role and self-approval rules enforced server-side) -> verify -> execute (idempotency key) or reject or escalate | sub-workflow, `insightflow-approval`; resume `.../webhook-waiting/<execution>/decision` | API Key, Webhook Secret, Slack account, Gmail | - | 30 |
| 17 | Recovery Strategy Optimizer | Strategies with the transparent weighted score, top strategy returned | sub-workflow, `insightflow-strategies` | API Key, Webhook Secret, Slack account | - | 15 |
| 18 | Closed-Loop Automation | Live: incident -> WF-15 -> WF-17 -> WF-16 -> outcomes. Replay: the API's historical closed loop (simulated outcome) | Wed 09:00, `insightflow-closedloop`, manual (replay) | API Key, Webhook Secret, Slack account | 15, 17, 16 | 24 |
| 19 | Self-Healing Data & ML Pipeline | Error Trigger -> extract -> classify (API) -> retry eligibility -> backoff -> retry through the n8n API -> validate -> resolve, or dead letter -> Slack (Gmail fallback) -> audit | Error Trigger | API Key, Slack account, Gmail, n8n API account | - | 24 |
| 20 | Executive Intelligence Agent | Summary + model + service + reliability facts -> LLM briefing (Gemini fallback, template last) -> Slack + Gmail, or JSON | weekdays 07:30, `insightflow-executive`, manual | API Key, Webhook Secret, Groq, Gemini, Slack account, Gmail | - | 23 |

## 4. Error handling in every workflow

- `settings.errorWorkflow` = WF-19 (section 2).
- HTTP nodes on the InsightFlow API use `onError: continueErrorOutput`. The error output feeds **Prepare Error -> Report Error
  (`POST /errors/report`) -> Log Failed Run (`/automation/runs`)**; webhook workflows also answer the caller with HTTP 502.
- `retryOnFail` (3 tries, 2 s between) only on reads and on calls that are safe to repeat: pure computation, or protected by an
  idempotency/dedup key (incidents, approvals, executions, churn run, closed-loop `run_key`, uploads). State transitions, model
  promote/rollback and the n8n execution retry are never retried by the node. The generator refuses to build a retried state-changing POST.
- LLM nodes: Groq (2 tries) -> Gemini fallback node on the error output -> deterministic template where one exists.
- WF-19 never auto-retries WF-16 or WF-18 (business side effects), non-retryable categories (auth, SQL security, permission, schema, ...)
  or an exhausted budget; backoff 5/15/30/60/120 s with jitter.

## 5. Testing

`testing/n8n_dry_run.mjs` runs every workflow against a real local API (start it from `backend/` without `--reload`, port 8010):

```bash
node testing/n8n_dry_run.mjs http://127.0.0.1:8010 "$API_KEY"
node testing/n8n_dry_run.mjs --check          # only compile all expressions and Code nodes
```

Real: every HTTP call to the InsightFlow API, Code nodes, expressions, IF/Switch, Wait resume with a webhook body, sub-workflow calls,
error outputs (a 503 is forced on one API node of every workflow and `/errors/report` must be reached). Stubbed and reported as such:
Slack, Gmail, Groq/Gemini chains and agents (deterministic output checked against the workflow's own structured-output schema),
n8n's own API (WF-19 retry) and `POST /models/{name}/retrain` (heavy training).
