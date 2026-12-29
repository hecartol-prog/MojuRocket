-- Compatibility shim for a previously duplicated onboarding migration filename.
-- Canonical schema lives in 20260828000000_onboarding_and_customer_management.sql.
-- This file is idempotent and only fills gaps if that migration was applied via
-- the SQL editor with the older v2 script (which omitted companies.country).

ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS country text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS industry text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS website text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS employee_count text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS sourcing_categories jsonb DEFAULT '[]'::jsonb;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS contact_phone text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS is_active boolean NOT NULL DEFAULT true;

ALTER TABLE public.users ADD COLUMN IF NOT EXISTS deleted_at timestamptz;
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS deleted_by uuid;
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS suspended_at timestamptz;
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS suspended_by uuid;
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS suspension_reason text;

ALTER TABLE public.users ADD COLUMN IF NOT EXISTS job_title text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS city text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS whatsapp text;

ALTER TABLE public.rfq_projects ADD COLUMN IF NOT EXISTS archived_at timestamptz;
ALTER TABLE public.rfq_projects ADD COLUMN IF NOT EXISTS archived_by uuid;
