-- =====================================================================================
-- InsightFlow AI - database schema (Supabase PostgreSQL 15+/16 with pgvector)
-- Dataset: UCI "Online Retail II" (UK online gift-ware retailer, 2009-12-01 .. 2011-12-09)
--
-- Run order (scripts/setup_database.py does all of it):
--   1. schema.sql      tables, views, indexes, pgvector
--   2. load data       backend/scripts/load_data.py   (COPY from data/cleaned/*.csv.gz)
--   3. security.sql    login roles + grants (read-only agent role, app role, n8n role)
-- Idempotent: safe to run again.
--
-- Schemas
--   core       business tables. core.customer_contacts holds personal data and is never
--              reachable by the agent.
--   analytics  views WITHOUT personal data: the ONLY schema the AI agent can query.
--   app        platform tables: audit log, history, reports, alerts, ML outputs, RAG.
--   public     only n8n_chat_histories (n8n Postgres Chat Memory), locked by RLS.
-- Supabase's Data API exposes only `public`, so core/app/analytics are not reachable
-- with the anon key.
-- =====================================================================================

CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS analytics;
CREATE SCHEMA IF NOT EXISTS app;

-- ------------------------------------------------------------------ core
CREATE TABLE IF NOT EXISTS core.products (
    stock_code      text PRIMARY KEY,
    description     text NOT NULL,
    product_family  text NOT NULL,          -- derived from description keywords (see data dictionary)
    is_product      boolean NOT NULL,       -- false for postage, fees, manual adjustments
    est_cost_ratio  numeric(5,4) NOT NULL   -- SIMULATED cost/price ratio (dataset has no costs)
);

CREATE TABLE IF NOT EXISTS core.customers (
    customer_id          text PRIMARY KEY,
    country              text NOT NULL,     -- most frequent invoice country
    first_invoice_date   date NOT NULL
);

-- Personal data. The source dataset is anonymised, so these contact details are
-- SYNTHETIC (generated in data/prepare_data.py) and exist only to prove that the
-- privacy guard keeps names, e-mails and phone numbers away from the agent.
CREATE TABLE IF NOT EXISTS core.customer_contacts (
    customer_id  text PRIMARY KEY REFERENCES core.customers(customer_id),
    full_name    text NOT NULL,
    email        text NOT NULL,
    phone        text NOT NULL
);

-- one row per invoice line, all invoice types (single wide fact table: fast scans,
-- no joins needed for the common questions)
CREATE TABLE IF NOT EXISTS core.invoice_lines (
    line_id        bigint PRIMARY KEY,
    invoice_no     text NOT NULL,
    invoice_type   text NOT NULL CHECK (invoice_type IN ('sale', 'cancellation', 'adjustment')),
    invoice_ts     timestamp NOT NULL,      -- UK local time
    invoice_date   date NOT NULL,
    customer_id    text REFERENCES core.customers(customer_id),   -- NULL = guest checkout
    country        text NOT NULL,
    market         text NOT NULL CHECK (market IN ('United Kingdom', 'Europe', 'Rest of World')),
    stock_code     text NOT NULL REFERENCES core.products(stock_code),
    line_type      text NOT NULL CHECK (line_type IN ('product', 'postage', 'fee', 'manual', 'discount', 'other')),
    quantity       int NOT NULL,
    unit_price     numeric(12,2) NOT NULL,
    line_amount    numeric(14,2) NOT NULL,  -- quantity * unit_price (negative for cancellations)
    est_unit_cost  numeric(12,4) NOT NULL   -- SIMULATED (unit_price * est_cost_ratio)
);
CREATE INDEX IF NOT EXISTS invoice_lines_date_idx     ON core.invoice_lines (invoice_date);
CREATE INDEX IF NOT EXISTS invoice_lines_customer_idx ON core.invoice_lines (customer_id, invoice_date);
CREATE INDEX IF NOT EXISTS invoice_lines_stock_idx    ON core.invoice_lines (stock_code);
CREATE INDEX IF NOT EXISTS invoice_lines_invoice_idx  ON core.invoice_lines (invoice_no);
CREATE INDEX IF NOT EXISTS invoice_lines_type_idx     ON core.invoice_lines (invoice_type, line_type, invoice_date);

CREATE TABLE IF NOT EXISTS core.calendar_events (
    event_id     serial PRIMARY KEY,
    start_date   date NOT NULL,
    end_date     date NOT NULL,
    event_name   text NOT NULL,
    event_type   text NOT NULL,
    description  text,
    UNIQUE (start_date, event_name)
);

-- ------------------------------------------------------------------ app
CREATE TABLE IF NOT EXISTS app.app_users (
    user_id        bigserial PRIMARY KEY,
    username       text NOT NULL UNIQUE,
    display_name   text NOT NULL,
    password_hash  text NOT NULL,
    role           text NOT NULL DEFAULT 'analyst' CHECK (role IN ('admin', 'analyst')),
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- every SQL attempt made by the agent: allowed, blocked or failed
CREATE TABLE IF NOT EXISTS app.audit_log (
    audit_id       bigserial PRIMARY KEY,
    created_at     timestamptz NOT NULL DEFAULT now(),
    request_id     text,
    user_id        text,
    session_id     text,
    channel        text,
    question       text,
    sql_text       text,
    executed_sql   text,
    status         text NOT NULL CHECK (status IN ('ok', 'blocked', 'error', 'timeout', 'retry_limit')),
    block_reason   text,
    error_message  text,
    row_count      int,
    duration_ms    int,
    tables_used    text[],
    data_period    jsonb
);
CREATE INDEX IF NOT EXISTS audit_log_created_idx ON app.audit_log (created_at DESC);
CREATE INDEX IF NOT EXISTS audit_log_request_idx ON app.audit_log (request_id);
CREATE INDEX IF NOT EXISTS audit_log_status_idx  ON app.audit_log (status, created_at DESC);

-- one row per answered question (web, Slack, API, test runs)
CREATE TABLE IF NOT EXISTS app.query_history (
    history_id   bigserial PRIMARY KEY,
    created_at   timestamptz NOT NULL DEFAULT now(),
    request_id   text NOT NULL UNIQUE,
    user_id      text NOT NULL,
    session_id   text NOT NULL,
    channel      text NOT NULL,
    question     text NOT NULL,
    answer       text,
    sql_text     text,
    data_period  jsonb,
    row_count    int,
    result       jsonb,          -- {columns, rows} capped at 100 rows
    chart        jsonb,
    status       text NOT NULL,
    engine       text,           -- n8n | builtin
    latency_ms   int
);
CREATE INDEX IF NOT EXISTS query_history_user_idx    ON app.query_history (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS query_history_session_idx ON app.query_history (session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS app.reports (
    report_id     bigserial PRIMARY KEY,
    created_at    timestamptz NOT NULL DEFAULT now(),
    report_type   text NOT NULL DEFAULT 'weekly_kpi',
    period_start  date NOT NULL,
    period_end    date NOT NULL,
    payload       jsonb NOT NULL,
    summary       text,
    chart_urls    jsonb,
    delivery      jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (report_type, period_start, period_end)
);

-- detected anomalies; alert_key = metric|scope|date prevents duplicate notifications
CREATE TABLE IF NOT EXISTS app.anomaly_alerts (
    alert_id        bigserial PRIMARY KEY,
    alert_key       text NOT NULL UNIQUE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    alert_date      date NOT NULL,
    metric          text NOT NULL,
    scope           text NOT NULL,
    direction       text NOT NULL CHECK (direction IN ('spike', 'drop')),
    observed        double precision,
    expected        double precision,
    deviation_pct   double precision,
    robust_z        double precision,
    anomaly_score   double precision,
    severity        text NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    known_event     text,
    drivers         jsonb,
    facts           text,
    explanation     text,
    source          text NOT NULL DEFAULT 'daily_job',
    notified_at     timestamptz,
    status          text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved'))
);
CREATE INDEX IF NOT EXISTS anomaly_alerts_date_idx ON app.anomaly_alerts (alert_date DESC);

CREATE TABLE IF NOT EXISTS app.model_registry (
    model_name   text NOT NULL,
    version      text NOT NULL,
    trained_at   timestamptz NOT NULL DEFAULT now(),
    metrics      jsonb NOT NULL,
    params       jsonb,
    is_active    boolean NOT NULL DEFAULT true,
    PRIMARY KEY (model_name, version)
);

CREATE TABLE IF NOT EXISTS app.churn_scores (
    snapshot_date      date NOT NULL,
    customer_id        text NOT NULL,
    churn_probability  double precision NOT NULL,
    risk_level         text NOT NULL CHECK (risk_level IN ('healthy', 'amber', 'risk')),
    top_drivers        jsonb,
    model_version      text NOT NULL,
    PRIMARY KEY (snapshot_date, customer_id)
);
CREATE INDEX IF NOT EXISTS churn_scores_customer_idx ON app.churn_scores (customer_id, snapshot_date);

CREATE TABLE IF NOT EXISTS app.forecasts (
    created_at     timestamptz NOT NULL DEFAULT now(),
    model_version  text NOT NULL,
    target         text NOT NULL,
    forecast_date  date NOT NULL,
    predicted      double precision NOT NULL,
    lower_bound    double precision,
    upper_bound    double precision,
    PRIMARY KEY (model_version, target, forecast_date)
);

-- RAG knowledge base: Gemini embeddings (768 dims) + full-text fallback
CREATE TABLE IF NOT EXISTS app.doc_chunks (
    chunk_id     bigserial PRIMARY KEY,
    source       text NOT NULL,
    title        text NOT NULL,
    chunk_index  int NOT NULL,
    content      text NOT NULL,
    embedding    extensions.vector(768),
    tsv          tsvector GENERATED ALWAYS AS (to_tsvector('english', title || ' ' || content)) STORED,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, chunk_index)
);
CREATE INDEX IF NOT EXISTS doc_chunks_tsv_idx ON app.doc_chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS doc_chunks_embedding_idx ON app.doc_chunks
    USING hnsw (embedding extensions.vector_cosine_ops);

-- n8n workflow runs, reported by the workflows themselves (works on every n8n plan)
CREATE TABLE IF NOT EXISTS app.automation_runs (
    run_id       bigserial PRIMARY KEY,
    created_at   timestamptz NOT NULL DEFAULT now(),
    workflow     text NOT NULL,
    status       text NOT NULL CHECK (status IN ('success', 'error', 'skipped')),
    trigger      text,
    duration_ms  int,
    details      jsonb
);
CREATE INDEX IF NOT EXISTS automation_runs_created_idx ON app.automation_runs (created_at DESC);

CREATE TABLE IF NOT EXISTS app.eval_results (
    eval_id     bigserial PRIMARY KEY,
    run_id      text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    case_id     text NOT NULL,
    category    text,
    question    text NOT NULL,
    passed      boolean NOT NULL,
    expected    jsonb,
    actual      jsonb,
    sql_text    text,
    engine      text,
    notes       text
);

-- n8n "Postgres Chat Memory" table (LangChain layout). Created here so the n8n role
-- needs no CREATE privilege. RLS on with no policies = invisible to Supabase API keys.
CREATE TABLE IF NOT EXISTS public.n8n_chat_histories (
    id          serial PRIMARY KEY,
    session_id  varchar(255) NOT NULL,
    message     jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS n8n_chat_histories_session_idx ON public.n8n_chat_histories (session_id);
ALTER TABLE public.n8n_chat_histories ENABLE ROW LEVEL SECURITY;

-- ------------------------------------------------------------------ analytics (agent-visible, no personal data)
-- Product sale lines: THE source for revenue, units, product and market analysis.
CREATE OR REPLACE VIEW analytics.sales AS
SELECT line_id, invoice_no, invoice_ts, invoice_date, customer_id, country, market,
       l.stock_code, p.description, p.product_family,
       quantity, unit_price, line_amount AS revenue,
       round(quantity * est_unit_cost, 2)                 AS est_cost,
       round(line_amount - quantity * est_unit_cost, 2)   AS est_profit
FROM core.invoice_lines l
JOIN core.products p USING (stock_code)
WHERE invoice_type = 'sale' AND line_type = 'product';

-- Cancelled / returned product lines (C-invoices). quantity and value are POSITIVE.
CREATE OR REPLACE VIEW analytics.cancellations AS
SELECT line_id, invoice_no, invoice_ts, invoice_date, customer_id, country, market,
       l.stock_code, p.description, p.product_family,
       -quantity AS quantity, unit_price, -line_amount AS cancelled_value
FROM core.invoice_lines l
JOIN core.products p USING (stock_code)
WHERE invoice_type = 'cancellation' AND line_type = 'product';

-- Postage, marketplace fees, manual lines, discounts (not product revenue)
CREATE OR REPLACE VIEW analytics.service_lines AS
SELECT line_id, invoice_no, invoice_type, invoice_date, customer_id, country, market,
       stock_code, line_type, quantity, unit_price, line_amount
FROM core.invoice_lines
WHERE line_type <> 'product';

CREATE OR REPLACE VIEW analytics.products AS
SELECT stock_code, description, product_family, is_product FROM core.products;

CREATE OR REPLACE VIEW analytics.customers AS
SELECT customer_id, country,
       CASE WHEN country = 'United Kingdom' THEN 'United Kingdom'
            WHEN country IN ('Austria','Belgium','Channel Islands','Cyprus','Czech Republic','Denmark','EIRE',
                             'Finland','France','Germany','Greece','Iceland','Italy','Lithuania','Malta',
                             'Netherlands','Norway','Poland','Portugal','Spain','Sweden','Switzerland',
                             'European Community') THEN 'Europe'
            ELSE 'Rest of World' END AS market,
       first_invoice_date
FROM core.customers;

-- Pre-aggregated daily KPIs (materialized: the dashboard and digest read this)
DROP MATERIALIZED VIEW IF EXISTS analytics.daily_kpis;
CREATE MATERIALIZED VIEW analytics.daily_kpis AS
WITH s AS (
    SELECT invoice_date, sum(line_amount) AS revenue,
           sum(line_amount - quantity * est_unit_cost) AS est_profit,
           count(DISTINCT invoice_no) AS orders,
           count(DISTINCT customer_id) AS customers,
           sum(quantity) AS units
    FROM core.invoice_lines
    WHERE invoice_type = 'sale' AND line_type = 'product'
    GROUP BY invoice_date
), c AS (
    SELECT invoice_date, -sum(line_amount) AS cancelled_value, count(DISTINCT invoice_no) AS cancelled_invoices
    FROM core.invoice_lines
    WHERE invoice_type = 'cancellation' AND line_type = 'product'
    GROUP BY invoice_date
), n AS (
    SELECT first_invoice_date AS invoice_date, count(*) AS new_customers
    FROM core.customers GROUP BY first_invoice_date
)
SELECT s.invoice_date AS kpi_date,
       round(s.revenue, 2)                                   AS revenue,
       round(s.revenue - coalesce(c.cancelled_value, 0), 2)  AS net_revenue,
       round(s.est_profit, 2)                                AS est_profit,
       s.orders, s.customers, s.units,
       round(s.revenue / NULLIF(s.orders, 0), 2)             AS avg_order_value,
       round(coalesce(c.cancelled_value, 0), 2)              AS cancelled_value,
       coalesce(c.cancelled_invoices, 0)                     AS cancelled_invoices,
       coalesce(n.new_customers, 0)                          AS new_customers
FROM s
LEFT JOIN c USING (invoice_date)
LEFT JOIN n USING (invoice_date);
CREATE UNIQUE INDEX IF NOT EXISTS daily_kpis_date_idx ON analytics.daily_kpis (kpi_date);

CREATE OR REPLACE VIEW analytics.calendar_events AS
SELECT start_date, end_date, event_name, event_type, description FROM core.calendar_events;

-- latest churn-model scores (written by the ML service)
CREATE OR REPLACE VIEW analytics.customer_churn_risk AS
SELECT s.customer_id, s.snapshot_date, s.churn_probability, s.risk_level, s.model_version
FROM app.churn_scores s
WHERE s.snapshot_date = (SELECT max(snapshot_date) FROM app.churn_scores);
