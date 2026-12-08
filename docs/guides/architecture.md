# Architecture

## System overview

```mermaid
flowchart LR
    subgraph Users
        W[Web app<br/>React + Tailwind]
        S[Slack]
        M[Managers' inbox<br/>Gmail]
    end
    subgraph n8n Cloud
        WF1[WF-01 Analyst Agent<br/>Groq + Postgres memory + 7 HTTP tools]
        WF2[WF-02 Slack Bot]
        WF3[WF-03 Weekly Digest<br/>Mon 09:00 Cairo]
        WF4[WF-04 Anomaly Alerts<br/>daily 08:00]
        WF5[WF-05 ML Tools + retrain]
        WF6[WF-06 Accuracy Tests]
    end
    subgraph FastAPI on Render
        API[REST API<br/>JWT for users, X-API-Key for n8n]
        G[Pre-check guard<br/>write / PII intent]
        Q[SQL guard<br/>sqlglot AST]
        ML[XGBoost forecast + churn<br/>SHAP, anomaly detector]
        BI[Built-in agent<br/>fallback engine]
    end
    subgraph Supabase Postgres + pgvector
        A[(analytics views<br/>read-only role)]
        C[(core tables)]
        APP[(app: audit_log, query_history,<br/>alerts, reports, churn_scores,<br/>doc_chunks vector 768)]
        MEM[(n8n_chat_histories)]
    end
    W -- /chat, dashboards --> API
    S --> WF2 -- /chat --> API
    API -- engine n8n: webhook + secret --> WF1
    WF1 -- precheck / tools / finalize --> API
    WF1 --- MEM
    WF3 & WF4 & WF5 & WF6 --> API
    WF3 --> M
    WF2 & WF3 & WF4 --> S
    API --> G --> Q --> A
    API --> ML --> C
    API --> APP
    API -. QuickChart .-> QC[quickchart.io]
    API -. embeddings .-> GE[Gemini]
    WF1 & BI -. LLM .-> GR[Groq]
```

## One question, end to end

```mermaid
sequenceDiagram
    participant U as User (web / Slack)
    participant F as FastAPI /chat
    participant N as n8n WF-01
    participant L as Groq LLM
    participant D as Postgres
    U->>F: question (+ session id)
    F->>N: POST webhook (X-InsightFlow-Secret, request_id)
    N->>F: POST /agent/precheck
    F->>D: blocked? insert audit_log (status blocked)
    alt write or personal-data intent
        N->>F: /agent/finalize (status blocked)
    else allowed
        N->>L: system prompt + memory + question
        L->>N: tool call get_schema / run_sql(sql)
        N->>F: POST /query (X-API-Key, X-Request-Id)
        F->>F: sqlglot guard: 1 SELECT, allowed views, no PII, LIMIT, 3 attempts max
        F->>D: READ ONLY transaction, 5 s timeout, read-only role
        F->>D: audit_log row (ok / blocked / error / timeout / retry_limit)
        F-->>N: columns, rows, data_period or error to fix
        L->>N: final answer text
        N->>F: POST /agent/finalize
        F->>D: re-run last OK SQL read-only, infer chart, write query_history
    end
    F-->>U: answer, SQL, table, chart spec / QuickChart URL, data period
```

## Why it is built this way

| Decision | Reason |
|---|---|
| The response contract (SQL, rows, chart, data period) is built by FastAPI from the audit log, not by the LLM | The numbers shown are exactly what the database returned. The LLM cannot invent a table or a period. |
| Two guards: regex pre-check before the LLM, AST guard before the database | The pre-check refuses "delete all orders" without spending an LLM call and logs it. The AST guard is the real boundary: it parses the SQL, so comments, `;` chains, CTE writes, system catalogs and dangerous functions are rejected. |
| Third layer: database role `insightflow_readonly` | Even a guard bug cannot write: the role only has SELECT on `analytics.*`, `default_transaction_read_only = on`, `statement_timeout = 5s`. Tested in `tests/test_api.py`. |
| Personal data in a separate table (`core.customer_contacts`) the agent role cannot see | Privacy by construction, not by prompt. The contacts are synthetic and exist only to prove the block. |
| n8n is the primary agent engine, FastAPI has a built-in fallback (`AGENT_ENGINE=auto`) | The spec asks for n8n; the fallback keeps the web app working when n8n is down or not yet configured. Same prompt, same tools, same guard. |
| Workflows call the API over HTTP with a service key | n8n never holds database write credentials (its role can only use the chat-memory table). |
| Relative dates resolve to the data end (2011-12-09) | The dataset is historical; "last month" must mean November 2011, not the real calendar. |
| ML models evaluated out of time against baselines | Claims in the UI and README are backed by `docs/evaluation/ml_metrics.json` and enforced by tests. |

## Database layout

| Schema | Objects | Who can read |
|---|---|---|
| `core` | `products`, `customers`, `customer_contacts` (synthetic PII), `invoice_lines`, `calendar_events` | app role (not contacts) |
| `analytics` | views `sales`, `cancellations`, `service_lines`, `products`, `customers`, `calendar_events`, `customer_churn_risk`, materialized view `daily_kpis` | read-only role (agent SQL) |
| `app` | `app_users`, `audit_log`, `query_history`, `reports`, `anomaly_alerts`, `model_registry`, `churn_scores`, `forecasts`, `doc_chunks` (pgvector 768 + tsvector), `automation_runs`, `eval_results` | app role |
| `public` | `n8n_chat_histories` (RLS) | n8n role |

## Mapping to the project outline

| Outline item | Where |
|---|---|
| WF-01 Chat agent with memory | n8n WF-01 (Postgres chat memory, session = user + conversation) |
| WF-02 Safe SQL tool | `/query` + `backend/app/services/sql_guard.py` + read-only role |
| WF-03 Response contract | `/agent/finalize` (answer, SQL, table, chart, data period) |
| WF-04 Charts | Recharts spec for the web, QuickChart URL for Slack / e-mail |
| WF-05 Weekly digest | n8n WF-03 |
| WF-06 Audit log + history | `app.audit_log` (every SQL attempt), `app.query_history` (every answer) |
| WF-07 Anomaly alerts (stretch) | n8n WF-04 + `backend/app/ml/anomaly.py` |
| WF-08 Automated testing | n8n WF-06 + `scripts/run_eval.py` + pytest + CI |

# v2 additions

## Decision loop and reliability
```mermaid
flowchart LR
    D[Detect<br/>anomalies, leakage, forecast, churn] --> I[Investigate<br/>root cause: confirmed vs hypotheses]
    I --> S[Strategies<br/>transparent weighted score]
    S --> A[Approval<br/>manager+, not the requester]
    A --> X[Execute<br/>internal, idempotent action]
    X --> M[Measure<br/>outcome vs baseline, control group<br/>SIMULATED on historical data]
    subgraph Reliability
      E[error_events] --> C[classifier] --> R[retry policy] --> B[circuit breakers] --> Q[dead-letter queue]
    end
    W19[WF-19 error workflow] --> E
```
- `backend/app/services/decisions/` (leakage, root_cause, whatif, pricing, risk_radar, strategies, lifecycle, closed_loop, churn_prevention, executive) are pure functions over SQL. Routers: `routers/decisions.py`.
- `backend/app/services/reliability/` (classifier, retry, circuit, redact, dlq, health, recovery, notify, faultinject, metrics). LLM calls in `services/llm.py` go Groq first, Gemini second, each behind a breaker, with JSON-schema validation of structured output.
- `backend/app/ml/` adds `isoforest.py`, `registry.py` (versions, promotion gate, rollback), `drift.py` (PSI), `pipeline.py` (train, register, promote). Routers: `routers/mlops.py`, `routers/data_pipeline.py`, `routers/reliability.py`.
- Ingestion (`services/ingestion.py`): upload, staging, validation, quarantine, quality score, admin approval. It never writes `core.*`.

## Database (migrations in `database/migrations/`, applied in name order by `setup_database.py`, idempotent)
| File | Adds |
|---|---|
| `001_roles.sql` | role check on `app.app_users`: viewer, analyst, manager, admin |
| `010_decisions.sql` | `business_incidents`, `incident_events`, `recovery_strategies`, `approval_requests`, `decisions`, `action_executions`, `decision_artifacts`, `business_outcomes`, `risk_register`, `decision_cache` |
| `020_reliability.sql` | `error_categories`, `error_events`, `retry_attempts`, `recovery_actions`, `dead_letter_queue`, `service_health`, `circuit_breaker_states`, `model_failures`, `notification_failures`, `incident_escalations`, `recovery_audit_logs` |
| `030_mlops_data.sql` | `model_versions`, `model_evaluations`, `model_drift`, `retrain_jobs`, `ingest_batches`, `ingest_files`, `ingest_rows_staging`, `ingest_rows_quarantine`, `ingest_events` |

## Roles
viewer < analyst < manager < admin; the service key (n8n) passes every check. Viewers read dashboards; analysts run what-if, create incidents and approval requests, upload data; managers approve, execute, read errors and the DLQ; admins manage users, models, circuits, DLQ actions and fault injection.

## The 20 workflows
See [n8n_workflows.md](n8n_workflows.md). Sub-workflows: 15, 16, 17 (called by 18, 09, 10, 13). WF-19 is the error workflow of all 20.
