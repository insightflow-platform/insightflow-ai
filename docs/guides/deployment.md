# Deployment guide

Target setup: **Supabase** (database) → **Render** (FastAPI, Docker) → **Vercel** (web app) → **n8n Cloud** (automations).
Total time about 45 minutes. Every value you need to copy is listed in `credentials.md`.

## 0. Prerequisites
Python 3.12+, Node 20+, git. Accounts: Supabase, Render, Vercel, n8n Cloud, Groq, Slack (workspace admin), Google (Gmail), optionally Google AI Studio (Gemini embeddings).

```bash
git clone <repo> && cd insightflow-ai
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
cp .env.example .env
```

## 1. Database (Supabase)
1. Create a project (any region). **Database → Extensions**: nothing to do, the script enables `vector` itself.
2. **Project Settings → Database → Connection string → Session pooler** (port 5432). Put it in `.env` as `ADMIN_DATABASE_URL` (user `postgres.<project-ref>`).
3. Choose three long random passwords and put them in `.env`: `READONLY_DB_PASSWORD`, `APP_DB_PASSWORD`, `N8N_DB_PASSWORD`.
4. Load everything (schema, **migrations 001-030 in name order**, 1,027,022 cleaned invoice lines, roles, permissions). The migrations are idempotent; on an existing database `python backend/scripts/setup_database.py --skip-data` applies only schema and migrations:
   ```bash
   python backend/scripts/setup_database.py          # about 3 minutes
   python backend/scripts/train_models.py            # about 4 minutes: trains, evaluates, registers versions, scores churn, backfills alerts
   python backend/scripts/ingest_docs.py             # business docs for search_docs (Gemini key optional)
   ```
   The cleaned data is in `data/cleaned/` (committed). To rebuild it from the UCI source: `python data/prepare_data.py`.
5. Build the runtime URLs (same pooler host, different users):
   `DATABASE_URL=postgresql://insightflow_app.<ref>:<APP_DB_PASSWORD>@<pooler-host>:5432/postgres`
   `READONLY_DATABASE_URL=postgresql://insightflow_readonly.<ref>:<READONLY_DB_PASSWORD>@<pooler-host>:5432/postgres`

## 2. API (Render)
1. Push the repo to GitHub. Render → **New → Blueprint** → select the repo (uses `render.yaml`).
2. Fill the secret env vars: `API_KEY`, `ADMIN_PASSWORD`, `CORS_ORIGINS` (your Vercel URL), `DATABASE_URL`, `READONLY_DATABASE_URL`, `GROQ_API_KEY`, `GEMINI_API_KEY` (now also the fallback chat LLM). Optional: `SLACK_WEBHOOK_URL`, `SLACK_BOT_TOKEN`, `GMAIL_ACCESS_TOKEN`. Leave `FAULT_INJECTION_ENABLED=false` (set `true` only to run Demo 2 live). Leave the `N8N_*` values empty for now. All variables: `.env.example`.
3. Deploy. Check `https://<api>.onrender.com/health` → `"database": true, "llm_configured": true`.
   Without n8n configured the API answers with its built-in agent (`agent_engine: builtin`), so the web app already works.

Any Docker host works the same way: `docker build -f backend/Dockerfile -t insightflow-api .` from the repo root.

## 3. Web app (Vercel)
1. Vercel → **Add New Project** → the repo → **Root Directory `frontend`** (Vite is detected).
2. Env var `VITE_API_URL=https://<api>.onrender.com`. Deploy.
3. Add the Vercel URL to the API's `CORS_ORIGINS` and redeploy the API.
4. Log in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`.

## 4. Automations (n8n Cloud)
1. Update the API URL, Slack channel ID, and email recipient placeholders in `n8n/workflows/*.json` (or via `backend/scripts/repoint_n8n.py` after import).
2. Follow `n8n_workflows.md`: create the credentials, import the **20** JSON files in the order given there (WF-19 first), set **Settings -> Error workflow -> WF-19** on every workflow, then activate what you need (WF-06 is manual).
3. Set on Render: `N8N_CHAT_WEBHOOK_URL` (WF-01 production URL), `N8N_WEBHOOK_SECRET`, and for the Automation Center `N8N_API_URL` + `N8N_API_KEY` (n8n → Settings → n8n API). Redeploy. `/health` now shows `agent_engine: n8n`.
4. Slack app: Event Subscriptions → WF-02 trigger URL, event `app_mention`; invite the bot to the channel.

## 5. Acceptance check
1. Run **WF-06 Agent Accuracy Test Suite** in n8n (or `python scripts/run_eval.py --api-url … --api-key …`). Target ≥ 17/20.
2. Run **WF-04 → Simulate Anomaly (test)**: one Slack alert labelled TEST DATA; run it again: nothing is sent (dedup).
3. Run **WF-03 → Run Now**: digest in Slack and Gmail.
4. In the web app ask "delete all orders": blocked, and visible in the Audit log.

## 6. Approved ingestion batches
`POST /data/batches/{id}/approve` marks staged rows `imported` in `app.ingest_rows_staging`. Loading them into `core.invoice_lines` is a separate step run with the database owner role (the API role cannot INSERT into `core`), then `REFRESH MATERIALIZED VIEW analytics.daily_kpis`. This is not automated.

## Local development without cloud accounts
Any Postgres 15+ with pgvector works (`docker run -p 5432:5432 -e POSTGRES_PASSWORD=postgres pgvector/pgvector:pg16`).
Set `ADMIN_DATABASE_URL`, run the three scripts above, then:
```bash
cd backend && APP_ENV=development uvicorn app.main:app --port 8000     # no --reload on Windows: it hangs
cd frontend && npm install && npm run dev          # http://localhost:5173 (proxies /api to :8000; set VITE_PROXY_TARGET if needed)
docker compose up --build                          # or both containers: web on :8080, API on :8000
```
Tests: `cd backend && python -m pytest -q` (282 tests, needs the database), `python backend/scripts/run_fault_injection.py` (25 scenarios, rewrites `docs/evaluation/fault_injection.*`), `node testing/n8n_dry_run.mjs http://127.0.0.1:8000 <API_KEY>` (20 workflows).
