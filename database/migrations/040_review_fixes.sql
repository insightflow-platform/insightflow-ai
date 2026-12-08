-- 040: security-review fixes (idempotent).
-- decisions.via records that a decision was made through the service key (n8n) on behalf of a real forwarded user.
ALTER TABLE app.decisions ADD COLUMN IF NOT EXISTS via text;
