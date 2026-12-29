-- Security / data-integrity hardening.
-- Safe for existing data: additive columns, indexes, and functions only.
-- Does not drop tables or rewrite customer/RFQ history.

-- ---------------------------------------------------------------------------
-- Profile completion columns (reuse existing tables)
-- ---------------------------------------------------------------------------
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS job_title text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS city text;
ALTER TABLE public.companies ADD COLUMN IF NOT EXISTS whatsapp text;

-- Email uniqueness for live (non-deleted) users. Skip if duplicates already exist.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM public.users
    WHERE deleted_at IS NULL
    GROUP BY lower(email)
    HAVING count(*) > 1
  ) THEN
    RAISE NOTICE 'users_email_live_unique_idx skipped: duplicate live emails exist';
  ELSE
    CREATE UNIQUE INDEX IF NOT EXISTS users_email_live_unique_idx
      ON public.users (lower(email))
      WHERE deleted_at IS NULL;
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS users_onboarding_status_idx
  ON public.users (onboarding_status);

CREATE INDEX IF NOT EXISTS users_created_at_idx
  ON public.users (created_at DESC);

CREATE INDEX IF NOT EXISTS rfq_projects_created_at_idx
  ON public.rfq_projects (created_at DESC);

CREATE INDEX IF NOT EXISTS rfq_projects_created_by_idx
  ON public.rfq_projects (created_by);

CREATE INDEX IF NOT EXISTS rfq_files_project_id_idx
  ON public.rfq_files (rfq_project_id);

-- ---------------------------------------------------------------------------
-- Atomic RFQ permanent delete
-- Child tables cascade from rfq_projects. Payment/training history is preserved
-- (ON DELETE SET NULL). The audit row is written in the same transaction.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION private.delete_rfq_cascade(
  p_project_id uuid,
  p_actor_id uuid DEFAULT NULL,
  p_title text DEFAULT NULL
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_company uuid;
  v_title text;
BEGIN
  SELECT company_id, title INTO v_company, v_title
  FROM public.rfq_projects
  WHERE id = p_project_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'RFQ not found';
  END IF;

  INSERT INTO public.audit_logs (actor_id, company_id, action, entity_type, entity_id, metadata)
  VALUES (
    p_actor_id,
    v_company,
    'rfq_permanently_deleted',
    'rfq_project',
    p_project_id,
    jsonb_build_object('title', coalesce(p_title, v_title, ''))
  );

  DELETE FROM public.rfq_projects WHERE id = p_project_id;
END;
$$;

CREATE OR REPLACE FUNCTION public.delete_rfq_cascade(
  p_project_id uuid,
  p_actor_id uuid DEFAULT NULL,
  p_title text DEFAULT NULL
)
RETURNS void
LANGUAGE sql
SECURITY DEFINER
SET search_path = public, private
AS $$
  SELECT private.delete_rfq_cascade(p_project_id, p_actor_id, p_title);
$$;

REVOKE ALL ON FUNCTION public.delete_rfq_cascade(uuid, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.delete_rfq_cascade(uuid, uuid, text) TO service_role;

-- ---------------------------------------------------------------------------
-- Atomic supplier-match replacement
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION private.replace_supplier_matches(
  p_project_id uuid,
  p_rows jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.rfq_projects WHERE id = p_project_id) THEN
    RAISE EXCEPTION 'RFQ not found';
  END IF;

  DELETE FROM public.supplier_matches WHERE rfq_project_id = p_project_id;

  INSERT INTO public.supplier_matches (
    rfq_project_id,
    company_id,
    supplier_id,
    scores,
    total_score,
    match_reasons,
    unknowns
  )
  SELECT
    p_project_id,
    rec.company_id,
    rec.supplier_id,
    coalesce(rec.scores, '{}'::jsonb),
    rec.total_score,
    coalesce(rec.match_reasons, '[]'::jsonb),
    coalesce(rec.unknowns, '[]'::jsonb)
  FROM jsonb_to_recordset(coalesce(p_rows, '[]'::jsonb)) AS rec(
    company_id uuid,
    supplier_id uuid,
    scores jsonb,
    total_score numeric,
    match_reasons jsonb,
    unknowns jsonb
  );
END;
$$;

CREATE OR REPLACE FUNCTION public.replace_supplier_matches(
  p_project_id uuid,
  p_rows jsonb
)
RETURNS void
LANGUAGE sql
SECURITY DEFINER
SET search_path = public, private
AS $$
  SELECT private.replace_supplier_matches(p_project_id, p_rows);
$$;

REVOKE ALL ON FUNCTION public.replace_supplier_matches(uuid, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.replace_supplier_matches(uuid, jsonb) TO service_role;
