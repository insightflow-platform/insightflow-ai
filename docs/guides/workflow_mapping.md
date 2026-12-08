# Workflow mapping: what exists vs the requested 20-workflow architecture

Audited on 2026-12-04 from the live n8n instance (depi-project.duckdns.org) by reading every workflow's nodes, triggers,
connections and credentials, not by number. The team's numbering (WF01_… to WF20_…) differs from the master prompt's
(WF-01 … WF-20), so workflows are matched by what they do.

## Two sets on the instance
| Set | Count | How they work |
|---|---|---|
| Team set `WF01_…` to `WF20_…` (plus `Test`) | 19 + 1 | Small webhook micro-flows (4–8 nodes, mostly Code nodes). They use their own tables (`sales_fact`, `query_audit`, `customers`, `products`) and a JavaScript regex SQL guard. LLM calls point at placeholder hosts (`your_openai_compatible_endpoint`, `your_n8n_host`). Only 2 nodes have a credential (`Postgres account`). No workflow has an error workflow set. |
| InsightFlow set `WF-01` to `WF-06` | 6 | Orchestrate the InsightFlow API (FastAPI): AST SQL guard, read-only role, audit, ML, reports. Imported 2026-12-04, inactive. |

Credentials that already exist on the instance and that the InsightFlow workflows use by name: `Groq account` (groqApi),
`Google Gemini(PaLM) Api account` (googlePalmApi), `Gmail account` (gmailOAuth2), `Slack account` (slackOAuth2Api),
`Google Sheets account`, `Google Drive account`, `Postgres account`. Still missing: `InsightFlow API Key` (Header Auth,
`X-API-Key`) and `InsightFlow Webhook Secret`. Both need the FastAPI service deployed first.

## Mapping
| Requested | Existing team workflow(s) covering part of it | Existing InsightFlow piece | Decision |
|---|---|---|---|
| WF-01 Analyst Agent | WF03_Webchat_Analyst, WF05_Schema_Reader, WF06_SQL_Generator, WF07_SQL_Security_Guard, WF08_Read_Only_Query_Executor, WF09_SQL_Error_Recovery, WF10_Plain_Language_Answer, WF11_QuickChart_Generator, WF12_Query_Audit_Logger, WF14_Analyst_Memory, WF15_PII_Column_Filter, WF17_Write_Attempt_Block_And_Log | WF-01 (agent + 7 API tools, server-side AST guard, read-only role, 3 attempts, audit, memory) | Keep WF-01. Upgraded with the five routes (SQL, ML, RAG, what-if, combined) and the error workflow. The team's micro-flows are kept untouched; their functions are already inside WF-01 with stronger guarantees (the regex guard is replaced by the AST guard + DB role). |
| WF-02 Slack Bot | WF04_Slack_Chat_Adapter | WF-02 | Keep WF-02. Signature + timestamp verification, per-user sessions, authorisation. |
| WF-03 Weekly KPI Digest | WF13_Monday_KPI_Digest | WF-03 | Keep WF-03. Adds anomalies, forecast and recommended actions. |
| WF-04 Daily Anomaly Alerts | WF18_Daily_Anomaly_Alerts | WF-04 | Keep WF-04 (dedup and severity already there). |
| WF-05 ML Tools & Model Ops | none | WF-05 | Upgrade WF-05: versions, evaluation, drift, gated promotion, rollback. |
| WF-06 Accuracy Test Suite | WF16_20_Question_Evaluation | WF-06 | Keep WF-06 (20 cases + 11 safety cases, latency). |
| WF-07 Smart Data Pipeline | WF01_Database_Setup, WF02_Sample_Data_Load (demo seed only) | `setup_database.py` (UCI load) | New WF-07 on the new ingestion API (validation, dedup, quarantine, checkpoints, reconciliation). |
| WF-08 Multi-Agent Decision Engine | the team's split of router / generator / guard / executor / explainer | WF-01's guard and finalize contract | New WF-08: role-separated agents (Intent Router, SQL Writer, Data Analyst, deterministic Security Validator, Business Critic, Decision Advisor) with structured outputs and bounded retries. |
| WF-09 Revenue Leakage | none | none | New. |
| WF-10 Churn Prevention | none | churn model + SHAP | New, on the existing churn model. |
| WF-11 Demand Forecasting | none | WF-05 forecast action | New (scheduled 7/30/90-day forecasts, actual vs predicted, alerts). |
| WF-12 What-If Simulator | none | none | New. |
| WF-13 Dynamic Pricing Advisor | none | none | New (approval-only, never changes prices). |
| WF-14 Business Risk Radar | none | none | New. |
| WF-15 Root Cause Investigation | WF19_Anomaly_Root_Cause (category comparison + LLM explanation) | anomaly drivers in WF-04 | New WF-15 on the root-cause API (confirmed decomposition vs hypotheses). The team's WF19 is kept. |
| WF-16 Decision Approval Engine | none | none | New. |
| WF-17 Recovery Strategy Optimizer | none | none | New. |
| WF-18 Closed-Loop Automation | none | none | New. |
| WF-19 Self-Healing Pipeline | WF20_Global_Error_Handler (Error Trigger → normalise → log → Slack if critical) | retry limits in WF-01 | New WF-19 orchestrator (classify, retry policy, fallback, DLQ, circuit breakers, model health), set as the error workflow of all 20. The team's WF20 is kept. |
| WF-20 Executive Intelligence Agent | none | none | New. |

Not changed on the instance: every team workflow (same IDs, same content) and the InsightFlow WF-01 … WF-06 IDs.
