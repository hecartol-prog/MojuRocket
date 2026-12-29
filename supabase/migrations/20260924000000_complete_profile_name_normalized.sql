-- Controlled company-name normalization for complete_profile_atomic.
--
-- Problem: complete_profile_atomic inserted companies without name_normalized.
-- 20260913 added the column and attempted companies_name_normalized_uniq, but
-- uniqueness is wrapped in EXCEPTION WHEN OTHERS because existing duplicate
-- names (documented M5/M6) would make the index fail.
--
-- This migration does NOT consolidate companies and does NOT reassign
-- users/projects/orders by name match. It:
--   1. Inventories historical normalized-name collisions (preserve all rows).
--   2. Drops companies_name_normalized_uniq if present so uniqueness is not
--      enforced while those collisions remain unresolved (M6 is a business
--      decision). complete_profile_atomic must still create a NEW company per
--      user even when names match.
--   3. Backfills remaining NULL name_normalized with lower(trim(name)).
--   4. Makes complete_profile_atomic always write
--      name_normalized = lower(trim(p_company_name)).

-- ---------------------------------------------------------------------------
-- 1. Collision inventory (detect only — never merge or delete)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.company_name_normalized_collisions (
  name_normalized text PRIMARY KEY,
  company_ids uuid[] NOT NULL,
  company_count integer NOT NULL,
  detected_at timestamptz NOT NULL DEFAULT now(),
  resolution text NOT NULL DEFAULT 'unresolved_requires_business_decision'
);

COMMENT ON TABLE public.company_name_normalized_collisions IS
  'Historical duplicate lower(trim(company.name)) groups. Rows are preserved; ownership is not moved. Resolution requires a business decision.';

ALTER TABLE public.company_name_normalized_collisions ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.company_name_normalized_collisions FROM PUBLIC;

INSERT INTO public.company_name_normalized_collisions (
  name_normalized,
  company_ids,
  company_count,
  resolution
)
SELECT
  lower(trim(c.name)) AS name_normalized,
  array_agg(c.id ORDER BY c.created_at NULLS LAST, c.id) AS company_ids,
  count(*)::integer AS company_count,
  'unresolved_requires_business_decision'
FROM public.companies c
WHERE c.name IS NOT NULL
  AND trim(c.name) <> ''
GROUP BY lower(trim(c.name))
HAVING count(*) > 1
ON CONFLICT (name_normalized) DO NOTHING;


-- ---------------------------------------------------------------------------
-- 2. Do not enforce uniqueness while historical collisions are unresolved
-- ---------------------------------------------------------------------------
DROP INDEX IF EXISTS public.companies_name_normalized_uniq;


-- ---------------------------------------------------------------------------
-- 3. Backfill remaining NULL normalized names (duplicates stay duplicates)
-- ---------------------------------------------------------------------------
UPDATE public.companies
SET name_normalized = lower(trim(name))
WHERE name_normalized IS NULL
  AND name IS NOT NULL
  AND trim(name) <> '';


-- ---------------------------------------------------------------------------
-- 4. complete_profile_atomic always writes name_normalized
--    Company is always NEW (never looked up or joined by name).
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION private.complete_profile_atomic(
  p_user_id       uuid,
  p_full_name     text,
  p_company_name  text,
  p_industry      text DEFAULT NULL,
  p_website       text DEFAULT NULL,
  p_country       text DEFAULT NULL,
  p_city          text DEFAULT NULL,
  p_contact_phone text DEFAULT NULL,
  p_whatsapp      text DEFAULT NULL,
  p_sourcing_categories jsonb DEFAULT NULL,
  p_job_title     text DEFAULT NULL,
  p_preferred_language text DEFAULT NULL,
  p_communication_language text DEFAULT NULL,
  p_currency      text DEFAULT NULL,
  p_user_country  text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_company_id    uuid;
  v_existing_company_id uuid;
  v_is_suspended  boolean;
  v_is_deleted    boolean;
  v_rows_updated  int;
  v_name_normalized text;
BEGIN
  -- ── Lock the user row FOR UPDATE for the entire transaction.
  --    This prevents concurrent complete_profile_atomic calls from
  --    both seeing company_id IS NULL and both creating companies.
  --    The second caller will block until the first commits, then
  --    see the now-populated company_id and return idempotently. ──
  SELECT
    company_id,
    (suspended_at IS NOT NULL),
    (deleted_at IS NOT NULL)
  INTO
    v_existing_company_id,
    v_is_suspended,
    v_is_deleted
  FROM public.users
  WHERE id = p_user_id
  FOR UPDATE;

  -- ── Guard 1: user must exist ──
  IF NOT FOUND THEN
    RETURN jsonb_build_object(
      'ok', false,
      'error', 'user_not_found'
    );
  END IF;

  -- ── Guard 2: user must not be deleted ──
  IF v_is_deleted THEN
    RETURN jsonb_build_object(
      'ok', false,
      'error', 'user_not_found'
    );
  END IF;

  -- ── Guard 3: suspended users cannot complete profile ──
  IF v_is_suspended THEN
    RETURN jsonb_build_object(
      'ok', false,
      'error', 'user_suspended'
    );
  END IF;

  -- ── Guard 4: idempotency — if user already has a company, return it ──
  IF v_existing_company_id IS NOT NULL THEN
    RETURN jsonb_build_object(
      'ok', true,
      'company_id', v_existing_company_id,
      'already_complete', true
    );
  END IF;

  v_name_normalized := lower(trim(p_company_name));

  -- ── Step 1: Create a NEW company (always, never lookup by name) ──
  INSERT INTO public.companies (
    name, name_normalized, is_active, industry, website, country, city,
    contact_phone, whatsapp, sourcing_categories
  ) VALUES (
    p_company_name,
    v_name_normalized,
    true,
    p_industry,
    p_website,
    p_country,
    p_city,
    p_contact_phone,
    p_whatsapp,
    COALESCE(p_sourcing_categories, '[]'::jsonb)
  ) RETURNING id INTO v_company_id;

  -- ── Step 2: Link user to company and activate onboarding ──
  --    The row is already locked by FOR UPDATE, so no concurrent
  --    modification is possible. The WHERE clause is defensive. ──
  UPDATE public.users SET
    company_id            = v_company_id,
    full_name             = p_full_name,
    onboarding_status     = 'active',
    job_title             = p_job_title,
    preferred_language    = p_preferred_language,
    communication_language = p_communication_language,
    currency              = p_currency,
    country               = p_user_country,
    updated_at            = now()
  WHERE id = p_user_id AND deleted_at IS NULL;

  GET DIAGNOSTICS v_rows_updated = ROW_COUNT;

  -- ── If the user update affected 0 rows, the user was deleted between
  --    our lock and the update (shouldn't happen under FOR UPDATE, but
  --    defensive). Delete the orphan company. ──
  IF v_rows_updated = 0 THEN
    DELETE FROM public.companies WHERE id = v_company_id;
    RETURN jsonb_build_object(
      'ok', false,
      'error', 'user_update_failed'
    );
  END IF;

  RETURN jsonb_build_object(
    'ok', true,
    'company_id', v_company_id,
    'already_complete', false
  );
END;
$$;

CREATE OR REPLACE FUNCTION public.complete_profile_atomic(
  p_user_id       uuid,
  p_full_name     text,
  p_company_name  text,
  p_industry      text DEFAULT NULL,
  p_website       text DEFAULT NULL,
  p_country       text DEFAULT NULL,
  p_city          text DEFAULT NULL,
  p_contact_phone text DEFAULT NULL,
  p_whatsapp      text DEFAULT NULL,
  p_sourcing_categories jsonb DEFAULT NULL,
  p_job_title     text DEFAULT NULL,
  p_preferred_language text DEFAULT NULL,
  p_communication_language text DEFAULT NULL,
  p_currency      text DEFAULT NULL,
  p_user_country  text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE sql
SECURITY DEFINER
SET search_path = public, private
AS $$
  SELECT private.complete_profile_atomic(
    p_user_id, p_full_name, p_company_name,
    p_industry, p_website, p_country, p_city,
    p_contact_phone, p_whatsapp, p_sourcing_categories,
    p_job_title, p_preferred_language, p_communication_language,
    p_currency, p_user_country
  );
$$;

REVOKE ALL ON FUNCTION public.complete_profile_atomic(
  uuid, text, text, text, text, text, text, text, text, jsonb,
  text, text, text, text, text
) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.complete_profile_atomic(
  uuid, text, text, text, text, text, text, text, text, jsonb,
  text, text, text, text, text
) TO service_role;


INSERT INTO public.schema_migrations (id, description)
VALUES (
  '20260924000000',
  'Populate companies.name_normalized from complete_profile_atomic; inventory historical collisions without merging'
)
ON CONFLICT (id) DO UPDATE
SET description = EXCLUDED.description;
