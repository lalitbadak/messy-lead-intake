BEGIN;

CREATE TABLE IF NOT EXISTS leads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source TEXT NOT NULL
        CHECK (source IN ('email', 'form', 'dm', 'transcript', 'other')),
    raw_text TEXT NOT NULL CHECK (char_length(raw_text) <= 10000),
    external_id TEXT,
    content_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'PROCESSING'
        CHECK (status IN (
            'PROCESSING', 'AUTO_QUALIFIED', 'NEEDS_REVIEW',
            'APPROVED', 'REJECTED'
        )),
    extracted_original JSONB,
    extracted_current JSONB,
    enrichment JSONB,
    routing_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE leads
    ADD COLUMN IF NOT EXISTS extraction_meta JSONB,
    ADD COLUMN IF NOT EXISTS reviewer_note TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS ingest_response JSONB;

CREATE TABLE IF NOT EXISTS lead_events (
    id BIGSERIAL PRIMARY KEY,
    lead_id UUID NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    ts TIMESTAMPTZ NOT NULL DEFAULT now(),
    step TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('ok', 'warn', 'error')),
    detail JSONB,
    duration_ms INTEGER
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id BIGSERIAL PRIMARY KEY,
    lead_id UUID NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    event TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    url_masked TEXT NOT NULL,
    status_code INTEGER,
    response_snippet TEXT,
    error TEXT,
    duration_ms INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (lead_id, event, attempt)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS rate_limits (
    ip TEXT NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (ip, window_start)
);

CREATE INDEX IF NOT EXISTS leads_status_created_idx
    ON leads (status, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS leads_created_idx
    ON leads (created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS lead_events_lead_idx
    ON lead_events (lead_id, ts, id);
CREATE INDEX IF NOT EXISTS rate_limits_window_idx
    ON rate_limits (window_start);

COMMIT;