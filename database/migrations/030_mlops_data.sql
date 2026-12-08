-- 030_mlops_data.sql - model registry, drift, retrain jobs (agent C) and data ingestion staging (WF-07).
-- Idempotent: safe to run repeatedly. Grants come from security.sql (insightflow_app has CRUD on schema app).

-- ------------------------------------------------------------------ model registry
CREATE TABLE IF NOT EXISTS app.model_versions (
    id                bigserial PRIMARY KEY,
    model_name        text NOT NULL,
    version           int  NOT NULL,
    artifact_version  text,                         -- label written by the trainer (timestamp)
    artifact_path     text,                         -- relative to the model dir
    artifact_sha256   text,
    features          jsonb NOT NULL DEFAULT '[]',
    trained_at        timestamptz NOT NULL DEFAULT now(),
    data_window       jsonb NOT NULL DEFAULT '{}',
    metrics           jsonb NOT NULL DEFAULT '{}',
    validation_metric text,                         -- name of the metric the promotion gate compares
    validation_value  double precision,
    higher_is_better  boolean NOT NULL DEFAULT false,
    status            text NOT NULL DEFAULT 'candidate'
                      CHECK (status IN ('candidate', 'active', 'retired', 'rejected')),
    extra             jsonb NOT NULL DEFAULT '{}',  -- meta file sha256, notes, rollback info
    created_by        text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    promoted_at       timestamptz,
    retired_at        timestamptz,
    UNIQUE (model_name, version)
);
CREATE UNIQUE INDEX IF NOT EXISTS model_versions_one_active ON app.model_versions (model_name) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS model_versions_name_idx ON app.model_versions (model_name, version DESC);

CREATE TABLE IF NOT EXISTS app.model_evaluations (
    id          bigserial PRIMARY KEY,
    model_name  text NOT NULL,
    version     int  NOT NULL,
    kind        text NOT NULL,                      -- training_evaluation | promotion_gate | rollback
    passed      boolean,
    metrics     jsonb NOT NULL DEFAULT '{}',
    created_by  text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS model_evaluations_idx ON app.model_evaluations (model_name, version, created_at DESC);

CREATE TABLE IF NOT EXISTS app.model_drift (
    id            bigserial PRIMARY KEY,
    model_name    text NOT NULL,
    version       int,
    feature       text NOT NULL,
    psi           double precision NOT NULL,
    status        text NOT NULL CHECK (status IN ('stable', 'moderate', 'significant')),
    reference_window jsonb NOT NULL DEFAULT '{}',
    latest_window    jsonb NOT NULL DEFAULT '{}',
    computed_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS model_drift_idx ON app.model_drift (model_name, computed_at DESC);

CREATE TABLE IF NOT EXISTS app.retrain_jobs (
    id            bigserial PRIMARY KEY,
    model_name    text NOT NULL,
    status        text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    requested_by  text,
    candidate_version int,
    outcome       text,                             -- promoted | rejected_by_gate | candidate_only
    result        jsonb NOT NULL DEFAULT '{}',
    error         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    started_at    timestamptz,
    finished_at   timestamptz
);
CREATE INDEX IF NOT EXISTS retrain_jobs_idx ON app.retrain_jobs (model_name, created_at DESC);

-- ------------------------------------------------------------------ ingestion staging (WF-07)
CREATE TABLE IF NOT EXISTS app.ingest_batches (
    id             bigserial PRIMARY KEY,
    source_name    text NOT NULL,
    filename       text NOT NULL,
    file_sha256    text NOT NULL,
    file_bytes     int  NOT NULL,
    status         text NOT NULL DEFAULT 'received'
                   CHECK (status IN ('received', 'processing', 'awaiting_approval', 'approved', 'rejected', 'failed')),
    counts         jsonb NOT NULL DEFAULT '{}',     -- total, imported, rejected, duplicate, pending
    quality        jsonb NOT NULL DEFAULT '{}',
    quality_score  numeric(5,2),
    checkpoint     jsonb NOT NULL DEFAULT '{}',     -- {rows_done, chunk_size, ...}: resume point
    error          text,
    uploaded_by    text,
    approved_by    text,
    approved_at    timestamptz,
    core_loaded    boolean NOT NULL DEFAULT false,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ingest_batches_idx ON app.ingest_batches (created_at DESC);
CREATE INDEX IF NOT EXISTS ingest_batches_sha_idx ON app.ingest_batches (file_sha256);

CREATE TABLE IF NOT EXISTS app.ingest_files (
    batch_id  bigint PRIMARY KEY REFERENCES app.ingest_batches(id) ON DELETE CASCADE,
    content   bytea NOT NULL                        -- raw upload, kept so a batch can be resumed or reprocessed
);

CREATE TABLE IF NOT EXISTS app.ingest_rows_staging (
    batch_id      bigint NOT NULL REFERENCES app.ingest_batches(id) ON DELETE CASCADE,
    row_no        int    NOT NULL,                  -- 1-based data row in the file
    natural_key   text   NOT NULL,                  -- sha256 of invoice_no|stock_code|invoice_ts|quantity|unit_price|customer_id
    invoice_no    text   NOT NULL,
    invoice_type  text   NOT NULL CHECK (invoice_type IN ('sale', 'cancellation')),
    invoice_ts    timestamp NOT NULL,
    stock_code    text   NOT NULL,
    description   text,
    quantity      int    NOT NULL,
    unit_price    numeric(12,2) NOT NULL,
    customer_id   text,
    country       text   NOT NULL,
    coerced       boolean NOT NULL DEFAULT false,   -- a value was coerced or filled by a missing-value rule
    status        text   NOT NULL CHECK (status IN ('pending', 'imported', 'duplicate')),
    duplicate_of  text,                             -- 'file' | 'batch:<id>' | 'core'
    PRIMARY KEY (batch_id, row_no)
);
CREATE INDEX IF NOT EXISTS ingest_rows_key_idx ON app.ingest_rows_staging (natural_key);

CREATE TABLE IF NOT EXISTS app.ingest_rows_quarantine (
    batch_id  bigint NOT NULL REFERENCES app.ingest_batches(id) ON DELETE CASCADE,
    row_no    int    NOT NULL,
    raw       jsonb  NOT NULL,
    reasons   jsonb  NOT NULL,                      -- list of {field, code, message}
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (batch_id, row_no)
);

CREATE TABLE IF NOT EXISTS app.ingest_events (
    id         bigserial PRIMARY KEY,
    batch_id   bigint NOT NULL REFERENCES app.ingest_batches(id) ON DELETE CASCADE,
    action     text NOT NULL,                       -- uploaded | processed | resumed | approved | rejected | reprocessed | core_load
    actor      text,
    detail     jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ingest_events_idx ON app.ingest_events (batch_id, created_at);

-- belt and braces: security.sql grants CRUD on app tables via default privileges; make sure new tables have it too
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'insightflow_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO insightflow_app;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO insightflow_app;
    END IF;
END $$;
