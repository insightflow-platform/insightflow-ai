-- =====================================================================================
-- InsightFlow AI - least-privilege roles (run AFTER schema.sql and the data load)
--
--   insightflow_readonly  used ONLY for agent SQL. Sees the analytics schema, nothing else.
--                         Read-only transactions, 5 s statement timeout.
--   insightflow_app       used by FastAPI for its own tables (app schema) and ML reads.
--                         Cannot read personal data (core.customer_contacts).
--   insightflow_n8n       used by n8n's Postgres Chat Memory node. One table only.
--
-- Passwords are NOT in this file. backend/scripts/setup_database.py sets them from
-- environment variables. In the Supabase SQL editor run, for each role:
--   ALTER ROLE insightflow_readonly WITH LOGIN PASSWORD '<a long random password>';
-- =====================================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'insightflow_readonly') THEN
        CREATE ROLE insightflow_readonly NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'insightflow_app') THEN
        CREATE ROLE insightflow_app NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'insightflow_n8n') THEN
        CREATE ROLE insightflow_n8n NOLOGIN;
    END IF;
END $$;

-- ------------------------------------------------------------------ agent: read-only
REVOKE ALL ON SCHEMA core, app FROM insightflow_readonly;
REVOKE ALL ON ALL TABLES IN SCHEMA core, app FROM insightflow_readonly;
REVOKE CREATE ON SCHEMA public FROM insightflow_readonly;
GRANT USAGE ON SCHEMA analytics TO insightflow_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO insightflow_readonly;   -- views + materialized views
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT ON TABLES TO insightflow_readonly;
ALTER ROLE insightflow_readonly SET default_transaction_read_only = on;
ALTER ROLE insightflow_readonly SET statement_timeout = '5s';
ALTER ROLE insightflow_readonly SET idle_in_transaction_session_timeout = '15s';
ALTER ROLE insightflow_readonly SET search_path = analytics;
ALTER ROLE insightflow_readonly SET timezone = 'UTC';
ALTER ROLE insightflow_readonly CONNECTION LIMIT 10;

-- ------------------------------------------------------------------ FastAPI app role
GRANT USAGE ON SCHEMA core, analytics, app, extensions TO insightflow_app;
GRANT SELECT ON ALL TABLES IN SCHEMA core TO insightflow_app;
REVOKE ALL ON core.customer_contacts FROM insightflow_app;                  -- personal data: owner only
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO insightflow_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO insightflow_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO insightflow_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA app GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO insightflow_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA app GRANT USAGE, SELECT ON SEQUENCES TO insightflow_app;
ALTER ROLE insightflow_app SET statement_timeout = '60s';
ALTER ROLE insightflow_app SET search_path = app, analytics, extensions;
ALTER ROLE insightflow_app SET timezone = 'UTC';

-- ------------------------------------------------------------------ n8n chat memory role
-- n8n's memory node always runs CREATE TABLE IF NOT EXISTS, which needs CREATE on the
-- schema even though the table already exists. Tables this role could create get no
-- grants for Supabase's anon/authenticated roles (default privileges apply to postgres only).
GRANT USAGE, CREATE ON SCHEMA public TO insightflow_n8n;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.n8n_chat_histories TO insightflow_n8n;
GRANT USAGE, SELECT ON SEQUENCE public.n8n_chat_histories_id_seq TO insightflow_n8n;
DROP POLICY IF EXISTS n8n_memory_rw ON public.n8n_chat_histories;
CREATE POLICY n8n_memory_rw ON public.n8n_chat_histories
    FOR ALL TO insightflow_n8n USING (true) WITH CHECK (true);
ALTER ROLE insightflow_n8n SET statement_timeout = '10s';
ALTER ROLE insightflow_n8n SET timezone = 'UTC';
