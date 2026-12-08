-- =====================================================================================
-- InsightFlow AI v2 - section B: reliability, error recovery, circuit breakers, DLQ.
-- Idempotent: safe to run repeatedly. Run as the database owner.
-- Eleven tables in schema app, a seeded error taxonomy, a dedup constraint on
-- (fingerprint, window_start) and a retention function app.purge_reliability(days).
-- =====================================================================================

CREATE SCHEMA IF NOT EXISTS app;

-- 1. error_categories: deterministic taxonomy (code -> retryable?, severity, max attempts)
CREATE TABLE IF NOT EXISTS app.error_categories (
    code         text PRIMARY KEY,
    description  text NOT NULL,
    retryable    boolean NOT NULL,
    severity     text NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    max_attempts int NOT NULL DEFAULT 0 CHECK (max_attempts >= 0),   -- max RETRIES after the first try (delays 5/15/30/60/120 s)
    created_at   timestamptz NOT NULL DEFAULT now()
);

INSERT INTO app.error_categories (code, description, retryable, severity, max_attempts) VALUES
    ('db_connectivity',   'PostgreSQL unreachable, pool exhausted or connection dropped',        true,  'critical', 5),
    ('sql_syntax',        'Generated SQL is invalid (syntax, unknown column or table)',           false, 'low',      0),
    ('sql_security',      'SQL or request blocked by the security guard (write, PII, forbidden)', false, 'high',     0),
    ('api_auth',          'Authentication or authorisation failure towards a provider or API',    false, 'high',     0),
    ('rate_limit',        'Provider answered 429 / quota exceeded',                               true,  'medium',   5),
    ('timeout',           'Request or query timed out',                                           true,  'medium',   3),
    ('invalid_ai_output', 'LLM output is not valid JSON or does not match the schema',            true,  'medium',   2),
    ('missing_data',      'Required data, file or model artifact is missing',                     false, 'medium',   0),
    ('duplicate_data',    'Duplicate record or idempotency-key collision',                        false, 'low',      0),
    ('schema_change',     'Input or database schema does not match the expected contract',        false, 'high',     0),
    ('ml_inference',      'Model inference failed',                                               true,  'medium',   2),
    ('ml_training',       'Model training failed',                                                false, 'high',     0),
    ('webhook',           'Outbound webhook or n8n call failed',                                  true,  'medium',   5),
    ('notification',      'Slack, Gmail or other notification delivery failed',                   true,  'medium',   5),
    ('permission',        'Caller lacks the role required for the operation',                     false, 'high',     0),
    ('workflow',          'Workflow or business-action failure',                                  true,  'medium',   3),
    ('frontend',          'Error reported by the web client error boundary',                      false, 'low',      0),
    ('backend',           'Unhandled backend exception',                                          false, 'high',     0),
    ('unknown',           'Unclassified error',                                                   false, 'medium',   0)
ON CONFLICT (code) DO NOTHING;

-- 2. error_events: one row per (fingerprint, 5-minute window); repeats bump occurrences (dedup)
CREATE TABLE IF NOT EXISTS app.error_events (
    event_id        bigserial PRIMARY KEY,
    error_id        text NOT NULL UNIQUE,
    correlation_id  text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    last_seen_at    timestamptz NOT NULL DEFAULT now(),
    source          text NOT NULL DEFAULT 'backend',
    service         text NOT NULL DEFAULT 'api',
    operation       text,
    category        text NOT NULL REFERENCES app.error_categories(code),
    severity        text NOT NULL,
    retryable       boolean NOT NULL,
    exception_type  text,
    message         text,                       -- ALWAYS redacted
    http_status     int,
    context         jsonb NOT NULL DEFAULT '{}'::jsonb,   -- redacted
    fingerprint     text NOT NULL,
    window_start    timestamptz NOT NULL,
    occurrences     int NOT NULL DEFAULT 1,
    occurred_at     timestamptz NOT NULL DEFAULT now(),   -- when the failure happened (reporters may send it); MTTD = detected_at - occurred_at
    status          text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'recovered', 'resolved', 'dead_lettered')),
    detected_at     timestamptz NOT NULL DEFAULT now(),
    recovered_at    timestamptz,
    resolved_at     timestamptz,
    injected        boolean NOT NULL DEFAULT false,
    CONSTRAINT error_events_dedup UNIQUE (fingerprint, window_start)
);
CREATE INDEX IF NOT EXISTS error_events_created_idx ON app.error_events (created_at DESC);
CREATE INDEX IF NOT EXISTS error_events_corr_idx ON app.error_events (correlation_id);
CREATE INDEX IF NOT EXISTS error_events_cat_idx ON app.error_events (category, created_at DESC);
CREATE INDEX IF NOT EXISTS error_events_status_idx ON app.error_events (status);

-- 3. retry_attempts
CREATE TABLE IF NOT EXISTS app.retry_attempts (
    attempt_id      bigserial PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    correlation_id  text NOT NULL,
    error_id        text,
    service         text NOT NULL,
    operation       text,
    attempt_no      int NOT NULL CHECK (attempt_no >= 1),
    delay_s         numeric(8,3) NOT NULL DEFAULT 0,
    retry_after_s   numeric(8,3),
    outcome         text NOT NULL CHECK (outcome IN ('success', 'failed', 'not_retryable', 'exhausted', 'circuit_open')),
    error_code      text,
    injected        boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS retry_attempts_corr_idx ON app.retry_attempts (correlation_id);
CREATE INDEX IF NOT EXISTS retry_attempts_created_idx ON app.retry_attempts (created_at DESC);

-- 4. recovery_actions
CREATE TABLE IF NOT EXISTS app.recovery_actions (
    action_id       bigserial PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    correlation_id  text NOT NULL,
    error_id        text,
    action          text NOT NULL,      -- retry | failover | dead_letter | circuit_open | circuit_reset | rollback | manual_retry ...
    status          text NOT NULL CHECK (status IN ('started', 'succeeded', 'failed', 'skipped')),
    actor           text NOT NULL DEFAULT 'system',
    details         jsonb NOT NULL DEFAULT '{}'::jsonb,
    injected        boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS recovery_actions_corr_idx ON app.recovery_actions (correlation_id);
CREATE INDEX IF NOT EXISTS recovery_actions_created_idx ON app.recovery_actions (created_at DESC);

-- 5. dead_letter_queue
CREATE TABLE IF NOT EXISTS app.dead_letter_queue (
    dlq_id           bigserial PRIMARY KEY,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    correlation_id   text NOT NULL,
    error_id         text,
    service          text NOT NULL,
    operation        text NOT NULL,
    payload          jsonb NOT NULL DEFAULT '{}'::jsonb,   -- redacted
    error_code       text NOT NULL,
    attempts         int NOT NULL DEFAULT 0,
    retry_eligible   boolean NOT NULL DEFAULT true,         -- false for security / auth / validation / unknown-state
    status           text NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'retried', 'resolved', 'archived')),
    idempotency_key  text,
    resolved_by      text,
    resolved_at      timestamptz,
    injected         boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX IF NOT EXISTS dlq_idem_uidx ON app.dead_letter_queue (idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS dlq_status_idx ON app.dead_letter_queue (status, created_at DESC);

-- 6. service_health: append-only check history
CREATE TABLE IF NOT EXISTS app.service_health (
    check_id    bigserial PRIMARY KEY,
    checked_at  timestamptz NOT NULL DEFAULT now(),
    service     text NOT NULL,
    status      text NOT NULL CHECK (status IN ('healthy', 'degraded', 'down', 'unconfigured')),
    latency_ms  int,
    detail      text
);
CREATE INDEX IF NOT EXISTS service_health_svc_idx ON app.service_health (service, checked_at DESC);

-- 7. circuit_breaker_states: persisted so a restart does not forget an open breaker
CREATE TABLE IF NOT EXISTS app.circuit_breaker_states (
    service           text PRIMARY KEY,
    state             text NOT NULL DEFAULT 'CLOSED' CHECK (state IN ('CLOSED', 'OPEN', 'HALF_OPEN')),
    failure_count     int NOT NULL DEFAULT 0,
    success_count     int NOT NULL DEFAULT 0,
    opened_at         timestamptz,
    last_failure_at   timestamptz,
    last_error        text,
    updated_at        timestamptz NOT NULL DEFAULT now(),
    created_at        timestamptz NOT NULL DEFAULT now()
);

-- 8. model_failures
CREATE TABLE IF NOT EXISTS app.model_failures (
    failure_id      bigserial PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    correlation_id  text,
    error_id        text,
    model_name      text NOT NULL,
    model_version   text,
    kind            text NOT NULL CHECK (kind IN ('inference', 'training', 'missing_artifact', 'invalid_input', 'rollback')),
    message         text,
    injected        boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS model_failures_created_idx ON app.model_failures (created_at DESC);

-- 9. notification_failures
CREATE TABLE IF NOT EXISTS app.notification_failures (
    notification_id  bigserial PRIMARY KEY,
    created_at       timestamptz NOT NULL DEFAULT now(),
    correlation_id   text,
    error_id         text,
    channel          text NOT NULL,          -- slack | gmail | webhook
    target           text,
    attempts         int NOT NULL DEFAULT 1,
    status           text NOT NULL DEFAULT 'failed' CHECK (status IN ('failed', 'dead_lettered', 'delivered_later')),
    payload          jsonb NOT NULL DEFAULT '{}'::jsonb,   -- redacted
    injected         boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS notification_failures_created_idx ON app.notification_failures (created_at DESC);

-- 10. incident_escalations
CREATE TABLE IF NOT EXISTS app.incident_escalations (
    escalation_id   bigserial PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    correlation_id  text,
    error_id        text,
    level           int NOT NULL DEFAULT 1 CHECK (level BETWEEN 1 AND 3),
    reason          text NOT NULL,
    escalated_to    text,
    status          text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'closed')),
    injected        boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS incident_escalations_created_idx ON app.incident_escalations (created_at DESC);

-- 11. recovery_audit_logs: who did what on the reliability surface (retry, resolve, reset ...)
CREATE TABLE IF NOT EXISTS app.recovery_audit_logs (
    audit_id        bigserial PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    correlation_id  text,
    actor           text NOT NULL,
    actor_role      text,
    action          text NOT NULL,
    target_type     text NOT NULL,
    target_id       text,
    outcome         text NOT NULL DEFAULT 'ok',
    details         jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS recovery_audit_created_idx ON app.recovery_audit_logs (created_at DESC);

-- ---------------------------------------------------------------- retention
CREATE OR REPLACE FUNCTION app.purge_reliability(days int DEFAULT 90) RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    cutoff timestamptz := now() - make_interval(days => days);
    n int := 0;
    c int;
BEGIN
    IF days < 1 THEN RAISE EXCEPTION 'days must be >= 1'; END IF;
    DELETE FROM app.retry_attempts       WHERE created_at < cutoff;                              GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
    DELETE FROM app.recovery_actions     WHERE created_at < cutoff;                              GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
    DELETE FROM app.service_health       WHERE checked_at < cutoff;                              GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
    DELETE FROM app.model_failures       WHERE created_at < cutoff;                              GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
    DELETE FROM app.notification_failures WHERE created_at < cutoff;                             GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
    DELETE FROM app.incident_escalations WHERE created_at < cutoff AND status = 'closed';        GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
    DELETE FROM app.dead_letter_queue    WHERE created_at < cutoff AND status IN ('resolved', 'archived'); GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
    DELETE FROM app.error_events         WHERE created_at < cutoff AND status IN ('recovered', 'resolved'); GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
    DELETE FROM app.recovery_audit_logs  WHERE created_at < now() - make_interval(days => GREATEST(days, 365)); GET DIAGNOSTICS c = ROW_COUNT; n := n + c;  -- audit trail: kept at least a year
    RETURN n;
END $$;

-- grants (security.sql sets default privileges, but be explicit so the migration is self-contained)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'insightflow_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO insightflow_app;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO insightflow_app;
        GRANT EXECUTE ON FUNCTION app.purge_reliability(int) TO insightflow_app;
    END IF;
END $$;
