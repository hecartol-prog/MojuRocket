-- ═══════════════════════════════════════════════════════════════════════════
-- Background Jobs Table — Section 35
-- Minimal durable job queue for RFQ analysis and other background tasks.
-- ═══════════════════════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS background_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_type text NOT NULL,
    entity_id text NOT NULL,
    entity_type text NOT NULL DEFAULT 'rfq_project',
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    payload jsonb DEFAULT '{}',
    result jsonb DEFAULT '{}',
    retry_count int NOT NULL DEFAULT 0,
    max_retries int NOT NULL DEFAULT 3,
    last_error text,
    queued_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz,
    last_failed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Indexes for job queue operations
CREATE INDEX IF NOT EXISTS idx_background_jobs_status ON background_jobs (status);
CREATE INDEX IF NOT EXISTS idx_background_jobs_type_status ON background_jobs (job_type, status);
CREATE INDEX IF NOT EXISTS idx_background_jobs_entity ON background_jobs (entity_id, entity_type);
CREATE INDEX IF NOT EXISTS idx_background_jobs_queued ON background_jobs (queued_at) WHERE status = 'queued';

-- Safety comment: No RLS needed — this table is only accessed by the backend
-- service_role, never directly by frontend or API users.

-- Track this migration
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260907000000', 'Background jobs table — durable job queue scaffolding')
ON CONFLICT (id) DO NOTHING;
