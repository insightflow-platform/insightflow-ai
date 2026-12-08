# Credentials guide

Nothing secret is committed. Secrets live in Render (API), Vercel (one public URL only), n8n credentials and your local `.env`.
Generate random values with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

| Secret | Where it is created | Where it goes | Used for |
|---|---|---|---|
| `API_KEY` | you generate | Render env; n8n credential **InsightFlow API Key** (header `X-API-Key`) | n8n → API calls |
| `N8N_WEBHOOK_SECRET` | you generate | Render env; n8n credential **InsightFlow Webhook Secret** (header `X-InsightFlow-Secret`) | API → n8n WF-01 webhook |
| `JWT_SECRET` | you generate (Render can generate it) | Render env | signing web login tokens |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | you choose | Render env | first web admin (created at start if missing) |
| Supabase `postgres` password | Supabase project | local `.env` only (`ADMIN_DATABASE_URL`) | one-time setup script |
| `APP_DB_PASSWORD` | you generate | `.env` for setup; inside `DATABASE_URL` on Render | API reads core data, writes `app.*` |
| `READONLY_DB_PASSWORD` | you generate | `.env` for setup; inside `READONLY_DATABASE_URL` on Render | agent SQL only (SELECT on analytics views, read-only, 5 s timeout) |
| `N8N_DB_PASSWORD` | you generate | `.env` for setup; n8n credential **InsightFlow Memory DB** | chat memory table only |
| `GROQ_API_KEY` | console.groq.com → API Keys | Render env; n8n credential **Groq account** | LLM |
| `GEMINI_API_KEY` (optional) | aistudio.google.com → Get API key | Render env | embeddings for document search (without it, search uses full text) |
| Slack bot token `xoxb-…` | api.slack.com/apps → your app → OAuth & Permissions (scopes `chat:write`, `app_mentions:read`, `channels:history`) → Install | n8n credential **Slack bot** | digests, alerts, bot replies |
| Gmail OAuth | n8n credential **Gmail account** → Sign in with Google | n8n only | weekly e-mail |
| `N8N_API_KEY` (optional) | n8n → Settings → n8n API | Render env with `N8N_API_URL` | live workflow list in the Automation Center |

## Rules
- The API never asks a user for a password other than the web login, and stores only PBKDF2 hashes (310,000 rounds).
- Rotate `API_KEY`: change it on Render and in the n8n credential, nothing else.
- Login is rate limited (10 tries per 5 minutes per IP), chat 30 questions per minute per user.
- In production (`APP_ENV=production`) the API refuses to start with a `JWT_SECRET` shorter than 32 characters or an `API_KEY` shorter than 24, and hides `/docs`.

## v2 additions
| Secret | Where it is created | Where it goes | Used for |
|---|---|---|---|
| `GEMINI_API_KEY` | aistudio.google.com | Render env; n8n credential **Google Gemini(PaLM) Api account** | now also the **fallback chat LLM** (embeddings stay optional) |
| `SLACK_WEBHOOK_URL`, `SLACK_BOT_TOKEN` | Slack app | Render env (optional) | API-side failure notices, health check |
| `GMAIL_ACCESS_TOKEN`, `GMAIL_SENDER` | Google OAuth | Render env (optional) | e-mail fallback for notices |
| `FAULT_INJECTION_ENABLED` | you | Render env, keep `false` | enables the admin fault-injection endpoint in production (needed for Demo 2) |
| n8n credential **n8n API account** | n8n -> Settings -> n8n API | n8n | WF-19 retries failed executions |
| n8n credential **Slack bot** | Slack app (bot token + signing secret) | n8n | Slack Trigger of WF-02 only |

Credential names must match exactly (list in [n8n_workflows.md](n8n_workflows.md) section 1). Still to create on the team instance:
InsightFlow API Key, InsightFlow Webhook Secret, InsightFlow Memory DB, Slack bot, n8n API account. Groq, Gemini, Gmail and Slack
(OAuth) credentials exist but have not been exercised live.

Roles: create web users in the Users page (admin) or `POST /users` with role viewer, analyst, manager or admin. The first admin comes from `ADMIN_USERNAME` / `ADMIN_PASSWORD`.
Reliability, Slack/Gmail and ingestion variables are read from the process environment, not from a local `.env` file (Render and docker compose pass them through).

WF-18 needs one value set after import (not a credential): the `Config` node's `REVIEWER_USERNAME`, the username of a real InsightFlow manager or admin used for scheduled/manual replays (see [n8n_workflows.md](n8n_workflows.md) section 2, step 5). WF-16 reviewers must give their InsightFlow username as `approver`.
