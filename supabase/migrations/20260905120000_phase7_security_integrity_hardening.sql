-- ═══════════════════════════════════════════════════════════════════════════
-- Phase 7: Security & Integrity Hardening Migration
-- Date: 2026-09-05
-- Scope: RLS hardening, missing indexes, FK fixes, schema additions
-- ═══════════════════════════════════════════════════════════════════════════

-- ── P2-01: RLS Hardening ─────────────────────────────────────────────────
-- Add deleted_at IS NULL check to all user-facing RLS policies.
-- This prevents soft-deleted users from accessing data via direct PostgREST.

-- First, identify and replace RLS policies that don't check deleted_at.
-- We use DROP + CREATE to avoid conflicts with existing policy names.

-- Users table: self-access policy
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_policies WHERE policyname = 'users_self_access') THEN
        EXECUTE 'DROP POLICY users_self_access ON public.users';
    END IF;
END $$;

CREATE POLICY users_self_access ON public.users
    FOR ALL
    USING (auth.uid() = id AND deleted_at IS NULL)
    WITH CHECK (auth.uid() = id AND deleted_at IS NULL);

-- RFQ projects: buyer access
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_policies WHERE policyname = 'rfq_projects_buyer_access' AND tablename = 'rfq_projects') THEN
        EXECUTE 'DROP POLICY rfq_projects_buyer_access ON public.rfq_projects';
    END IF;
END $$;

CREATE POLICY rfq_projects_buyer_access ON public.rfq_projects
    FOR ALL
    USING (
        created_by IN (
            SELECT id FROM public.users
            WHERE id = auth.uid() AND deleted_at IS NULL
        )
    );

-- RFQ files: buyer access
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_policies WHERE policyname = 'rfq_files_buyer_access' AND tablename = 'rfq_files') THEN
        EXECUTE 'DROP POLICY rfq_files_buyer_access ON public.rfq_files';
    END IF;
END $$;

CREATE POLICY rfq_files_buyer_access ON public.rfq_files
    FOR ALL
    USING (
        rfq_project_id IN (
            SELECT id FROM public.rfq_projects
            WHERE created_by IN (
                SELECT id FROM public.users
                WHERE id = auth.uid() AND deleted_at IS NULL
            )
        )
    );

-- Supplier quotes: buyer access
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_policies WHERE policyname = 'supplier_quotes_buyer_access' AND tablename = 'supplier_quotes') THEN
        EXECUTE 'DROP POLICY supplier_quotes_buyer_access ON public.supplier_quotes';
    END IF;
END $$;

CREATE POLICY supplier_quotes_buyer_access ON public.supplier_quotes
    FOR SELECT
    USING (
        rfq_project_id IN (
            SELECT id FROM public.rfq_projects
            WHERE created_by IN (
                SELECT id FROM public.users
                WHERE id = auth.uid() AND deleted_at IS NULL
            )
        )
    );


-- ── P1: Missing Indexes ──────────────────────────────────────────────────
-- 17+ indexes identified as missing in the audit. These are critical for
-- query performance on filtered/scanned columns.

-- Users table indexes
CREATE INDEX IF NOT EXISTS idx_users_onboarding_status
    ON public.users (onboarding_status)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_users_company_id_active
    ON public.users (company_id)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_users_email_live
    ON public.users (email)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_users_role_active
    ON public.users (role)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_users_suspended
    ON public.users (suspended_at)
    WHERE suspended_at IS NOT NULL AND deleted_at IS NULL;

-- RFQ files index
CREATE INDEX IF NOT EXISTS idx_rfq_files_rfq_project_id
    ON public.rfq_files (rfq_project_id);

-- RFQ projects indexes
CREATE INDEX IF NOT EXISTS idx_rfq_projects_created_by
    ON public.rfq_projects (created_by);

CREATE INDEX IF NOT EXISTS idx_rfq_projects_company_id
    ON public.rfq_projects (company_id);

CREATE INDEX IF NOT EXISTS idx_rfq_projects_status
    ON public.rfq_projects (status);

CREATE INDEX IF NOT EXISTS idx_rfq_projects_archived
    ON public.rfq_projects (archived_at)
    WHERE archived_at IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_rfq_projects_created_at
    ON public.rfq_projects (created_at DESC);

-- Supplier quotes indexes
CREATE INDEX IF NOT EXISTS idx_supplier_quotes_rfq_project_id
    ON public.supplier_quotes (rfq_project_id);

CREATE INDEX IF NOT EXISTS idx_supplier_quotes_supplier_id
    ON public.supplier_quotes (supplier_id);

-- Audit logs indexes
CREATE INDEX IF NOT EXISTS idx_audit_logs_actor_id
    ON public.audit_logs (actor_id);

CREATE INDEX IF NOT EXISTS idx_audit_logs_entity
    ON public.audit_logs (entity_type, entity_id);

CREATE INDEX IF NOT EXISTS idx_audit_logs_action
    ON public.audit_logs (action);

CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at
    ON public.audit_logs (created_at DESC);

-- Companies indexes
CREATE INDEX IF NOT EXISTS idx_companies_is_active
    ON public.companies (is_active)
    WHERE is_active = true;

-- Training pairs indexes
CREATE INDEX IF NOT EXISTS idx_training_pairs_is_valid
    ON public.training_pairs (is_valid);

CREATE INDEX IF NOT EXISTS idx_training_pairs_project_id
    ON public.training_pairs (project_id);


-- ── P1: Missing Foreign Keys ─────────────────────────────────────────────
-- deleted_by, suspended_by, archived_by should reference users(id)

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'users_deleted_by_fkey' AND table_name = 'users'
    ) THEN
        ALTER TABLE public.users
            ADD CONSTRAINT users_deleted_by_fkey
            FOREIGN KEY (deleted_by) REFERENCES public.users(id)
            ON DELETE SET NULL;
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'users_suspended_by_fkey' AND table_name = 'users'
    ) THEN
        ALTER TABLE public.users
            ADD CONSTRAINT users_suspended_by_fkey
            FOREIGN KEY (suspended_by) REFERENCES public.users(id)
            ON DELETE SET NULL;
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'rfq_projects_archived_by_fkey' AND table_name = 'rfq_projects'
    ) THEN
        ALTER TABLE public.rfq_projects
            ADD CONSTRAINT rfq_projects_archived_by_fkey
            FOREIGN KEY (archived_by) REFERENCES public.users(id)
            ON DELETE SET NULL;
    END IF;
END $$;


-- ── P1: Missing columns on companies ─────────────────────────────────────
-- city and employee_count are referenced in CustomerPatchIn but may not exist

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'companies' AND column_name = 'city'
    ) THEN
        ALTER TABLE public.companies ADD COLUMN city text;
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'companies' AND column_name = 'employee_count'
    ) THEN
        ALTER TABLE public.companies ADD COLUMN employee_count integer;
    END IF;
END $$;

-- ── P1: Missing columns on users ─────────────────────────────────────────
-- contact_phone, whatsapp, job_title referenced in CustomerPatchIn

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'users' AND column_name = 'contact_phone'
    ) THEN
        ALTER TABLE public.users ADD COLUMN contact_phone text;
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'users' AND column_name = 'whatsapp'
    ) THEN
        ALTER TABLE public.users ADD COLUMN whatsapp text;
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'users' AND column_name = 'job_title'
    ) THEN
        ALTER TABLE public.users ADD COLUMN job_title text;
    END IF;
END $$;


-- ── P1: Audit log action/entity_type constraints ─────────────────────────
-- Add CHECK constraints for known action and entity_type values

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'audit_logs_action_check' AND table_name = 'audit_logs'
    ) THEN
        ALTER TABLE public.audit_logs ADD CONSTRAINT audit_logs_action_check
            CHECK (action IN (
                'customer_deleted', 'customer_suspended', 'customer_reactivated', 'customer_updated',
                'staff_role_updated', 'rfq_archived', 'rfq_restored', 'rfq_permanent_deleted',
                'setting_updated', 'data_exported', 'classify_rfq', 'classify_rfq_batch',
                'approve_benchmark', 'supplier_membership_checkout', 'supplier_membership_cancel',
                'user_registered', 'profile_completed', 'email_verified', 'login',
                'file_uploaded', 'file_deleted', 'project_created', 'project_updated',
                'spec_updated', 'drawing_uploaded', 'analysis_started', 'analysis_completed',
                'recommendation_saved', 'recommendation_approved'
            )) NOT VALID;
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'audit_logs_entity_type_check' AND table_name = 'audit_logs'
    ) THEN
        ALTER TABLE public.audit_logs ADD CONSTRAINT audit_logs_entity_type_check
            CHECK (entity_type IN (
                'user', 'company', 'rfq_project', 'rfq_file', 'supplier_quote',
                'recommendation', 'admin_settings', 'training_pair', 'historical_quotations',
                'payment', 'audit_log'
            )) NOT VALID;
    END IF;
END $$;


-- ── P1: Schema migration tracking ────────────────────────────────────────
-- Add a table to track which migrations have been applied, enabling
-- automatic migration detection and preventing missed migrations.

CREATE TABLE IF NOT EXISTS public.schema_migrations (
    id text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now(),
    checksum text,
    description text
);
-- Ensure columns exist if table was created by bootstrap with different schema
ALTER TABLE public.schema_migrations ADD COLUMN IF NOT EXISTS checksum text;
ALTER TABLE public.schema_migrations ADD COLUMN IF NOT EXISTS description text;
-- Bootstrap may have created id as VARCHAR(14); change to TEXT for long IDs like 'required_minimum'
DO $$ BEGIN
    ALTER TABLE public.schema_migrations ALTER COLUMN id TYPE text;
EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'schema_migrations.id type change: %', sqlerrm;
END $$;

-- Record this migration
INSERT INTO public.schema_migrations (id, checksum, description)
VALUES (
    '20260905120000',
    'phase7_security_integrity_hardening',
    'Phase 7: RLS hardening, missing indexes, FK fixes, schema additions, audit constraints, migration tracking'
) ON CONFLICT (id) DO NOTHING;


-- ── P2: Fix extraction_status CHECK constraint ────────────────────────────
-- M2 added extraction_status without a-CONSTRAINT, M8 tried with IF NOT EXISTS
-- which skips. Add the constraint if missing.

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'rfq_projects_extraction_status_check' AND table_name = 'rfq_projects'
    ) AND EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'rfq_projects' AND column_name = 'extraction_status'
    ) THEN
        ALTER TABLE public.rfq_projects ADD CONSTRAINT rfq_projects_extraction_status_check
            CHECK (extraction_status IN ('pending', 'processing', 'completed', 'failed', 'skipped')) NOT VALID;
    END IF;
END $$;
