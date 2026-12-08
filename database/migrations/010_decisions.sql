-- v2 decision layer: incidents, strategies, approvals, decisions, executions, outcomes, risk register.
-- Idempotent: every statement is IF NOT EXISTS / OR REPLACE. Run as the DB owner.
-- Nothing here touches core.* data; executions only write app.decision_artifacts.

CREATE TABLE IF NOT EXISTS app.business_incidents (
    incident_id    bigserial PRIMARY KEY,
    incident_type  text NOT NULL CHECK (incident_type IN ('churn_risk', 'cancellation_spike', 'revenue_drop',
                       'discount_leakage', 'product_decline', 'pricing_opportunity', 'anomaly', 'other')),
    title          text NOT NULL,
    description    text,
    severity       text NOT NULL DEFAULT 'medium' CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status         text NOT NULL DEFAULT 'detected' CHECK (status IN ('detected', 'investigating', 'awaiting_approval',
                       'approved', 'executing', 'monitoring', 'resolved', 'rejected', 'failed', 'escalated')),
    source         text NOT NULL DEFAULT 'manual',
    dedup_key      text UNIQUE,                    -- one incident per detection (idempotent creates)
    as_of          date,                           -- data date the detection is based on
    scope          jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence       jsonb NOT NULL DEFAULT '{}'::jsonb,
    impact_gbp     numeric(16,2),                  -- NULL when the data cannot support a figure
    impact_note    text,
    created_by     text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS business_incidents_status_idx ON app.business_incidents (status, created_at DESC);

CREATE TABLE IF NOT EXISTS app.incident_events (
    event_id     bigserial PRIMARY KEY,
    incident_id  bigint NOT NULL REFERENCES app.business_incidents(incident_id) ON DELETE CASCADE,
    event_type   text NOT NULL,                    -- created | transition | strategies_generated | approval_requested | decision | execution | outcome | escalation | note
    from_status  text,
    to_status    text,
    actor        text NOT NULL,
    note         text,
    payload      jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS incident_events_incident_idx ON app.incident_events (incident_id, event_id);

CREATE TABLE IF NOT EXISTS app.recovery_strategies (
    strategy_id    bigserial PRIMARY KEY,
    incident_id    bigint NOT NULL REFERENCES app.business_incidents(incident_id) ON DELETE CASCADE,
    strategy_key   text NOT NULL,
    title          text NOT NULL,
    description    text,
    action_type    text NOT NULL CHECK (action_type IN ('retention_target_list', 'pricing_recommendation',
                       'notification', 'investigation_task')),
    score          numeric(6,2) NOT NULL,
    score_inputs   jsonb NOT NULL,                 -- every input with its source (data | assumption)
    weights        jsonb NOT NULL,
    expected_gbp   numeric(16,2),                  -- NULL when the incident has no GBP impact
    rank           int NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (incident_id, strategy_key)
);

CREATE TABLE IF NOT EXISTS app.approval_requests (
    approval_id      bigserial PRIMARY KEY,
    incident_id      bigint NOT NULL REFERENCES app.business_incidents(incident_id) ON DELETE CASCADE,
    strategy_id      bigint NOT NULL REFERENCES app.recovery_strategies(strategy_id) ON DELETE CASCADE,
    requested_by     text NOT NULL,
    reviewer_role    text NOT NULL DEFAULT 'manager' CHECK (reviewer_role IN ('manager', 'admin')),
    status           text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'expired', 'cancelled')),
    deadline         timestamptz NOT NULL,
    escalated        boolean NOT NULL DEFAULT false,
    idempotency_key  text NOT NULL UNIQUE,
    rationale        text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    decided_at       timestamptz
);
-- at most one pending request per incident + strategy
CREATE UNIQUE INDEX IF NOT EXISTS approval_requests_one_pending_idx
    ON app.approval_requests (incident_id, strategy_id) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS approval_requests_status_idx ON app.approval_requests (status, deadline);

CREATE TABLE IF NOT EXISTS app.decisions (
    decision_id  bigserial PRIMARY KEY,
    approval_id  bigint NOT NULL UNIQUE REFERENCES app.approval_requests(approval_id) ON DELETE CASCADE,  -- one final decision
    decided_by   text NOT NULL,
    decision     text NOT NULL CHECK (decision IN ('approve', 'reject')),
    comment      text,
    decided_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app.action_executions (
    execution_id     bigserial PRIMARY KEY,
    approval_id      bigint NOT NULL UNIQUE REFERENCES app.approval_requests(approval_id),   -- one execution per approval
    incident_id      bigint NOT NULL REFERENCES app.business_incidents(incident_id) ON DELETE CASCADE,
    strategy_id      bigint NOT NULL REFERENCES app.recovery_strategies(strategy_id),
    action_type      text NOT NULL,
    idempotency_key  text NOT NULL UNIQUE,
    state            text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'running', 'succeeded', 'failed', 'unknown')),
    requested_by     text NOT NULL,
    result           jsonb,
    error            text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    started_at       timestamptz,
    finished_at      timestamptz
);

-- everything an execution produces: target lists, recommendation records, queued notifications (internal only)
CREATE TABLE IF NOT EXISTS app.decision_artifacts (
    artifact_id   bigserial PRIMARY KEY,
    execution_id  bigint NOT NULL REFERENCES app.action_executions(execution_id) ON DELETE CASCADE,
    incident_id   bigint NOT NULL REFERENCES app.business_incidents(incident_id) ON DELETE CASCADE,
    kind          text NOT NULL CHECK (kind IN ('target_list', 'recommendation', 'notification', 'investigation_task')),
    payload       jsonb NOT NULL,
    status        text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sent', 'cancelled')),
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS decision_artifacts_exec_idx ON app.decision_artifacts (execution_id);

CREATE TABLE IF NOT EXISTS app.business_outcomes (
    outcome_id    bigserial PRIMARY KEY,
    incident_id   bigint NOT NULL REFERENCES app.business_incidents(incident_id) ON DELETE CASCADE,
    execution_id  bigint REFERENCES app.action_executions(execution_id) ON DELETE SET NULL,
    as_of         date NOT NULL,
    metric        text NOT NULL,
    baseline      double precision,
    expected      double precision,              -- includes an ASSUMED effect when simulated
    actual        double precision,              -- measured from real data in the outcome window
    control_actual double precision,             -- same metric for the non-treated comparison group
    unit          text,
    simulated     boolean NOT NULL DEFAULT true,
    explanation   text NOT NULL,
    details       jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (incident_id, metric)
);

CREATE TABLE IF NOT EXISTS app.risk_register (
    risk_id      bigserial PRIMARY KEY,
    dedup_key    text NOT NULL UNIQUE,
    category     text NOT NULL CHECK (category IN ('leakage', 'churn', 'forecast', 'anomaly', 'data_quality', 'operations')),
    title        text NOT NULL,
    description  text,
    severity     text NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    likelihood   double precision NOT NULL CHECK (likelihood >= 0 AND likelihood <= 1),
    confidence   double precision CHECK (confidence >= 0 AND confidence <= 1),
    impact_gbp   numeric(16,2),
    impact_note  text,
    status       text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'mitigating', 'accepted', 'resolved')),
    source       text NOT NULL DEFAULT 'auto',
    evidence     jsonb NOT NULL DEFAULT '{}'::jsonb,
    first_seen   timestamptz NOT NULL DEFAULT now(),
    last_seen    timestamptz NOT NULL DEFAULT now(),
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS risk_register_status_idx ON app.risk_register (status, severity);

-- persisted result of an expensive, deterministic computation (e.g. product elasticities); valid for one data end date
CREATE TABLE IF NOT EXISTS app.decision_cache (
    cache_key    text PRIMARY KEY,
    version      text NOT NULL,                 -- data end date + method signature; a mismatch means recompute
    payload      jsonb NOT NULL,
    computed_at  timestamptz NOT NULL DEFAULT now()
);

-- grants (the default privileges in security.sql cover tables created by the owner; this makes the file self-contained)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'insightflow_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO insightflow_app;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO insightflow_app;
    END IF;
END $$;
