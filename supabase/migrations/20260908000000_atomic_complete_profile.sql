-- Atomic complete-profile: creates company + links user + activates onboarding
-- in a single transaction. Prevents orphan companies and onboarding loops.
--
-- SECURITY: Runs as SECURITY DEFINER with service_role privileges.
-- Tenant safety: the authenticated user's ID is a required parameter;
-- the function ONLY modifies the row belonging to that user.
-- Company is always NEW (never looked up by name).
--
-- CONCURRENCY: Uses SELECT ... FOR UPDATE to lock the user row at the
-- start of the transaction. This prevents the TOCTOU race where two
-- concurrent requests both see company_id IS NULL, both create companies,
-- and the second UPDATE overwrites the first — leaving an orphan.

-- ---------------------------------------------------------------------------
-- 1. Private implementation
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

  -- ── Step 1: Create a NEW company (always, never lookup by name) ──
  INSERT INTO public.companies (
    name, is_active, industry, website, country, city,
    contact_phone, whatsapp, sourcing_categories
  ) VALUES (
    p_company_name,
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

-- ---------------------------------------------------------------------------
-- 2. Public wrapper (callable by service_role via PostgREST RPC)
-- ---------------------------------------------------------------------------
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

-- ---------------------------------------------------------------------------
-- 3. Grant execution only to service_role (never to anon/authenticated)
-- ---------------------------------------------------------------------------
REVOKE ALL ON FUNCTION public.complete_profile_atomic(
  uuid, text, text, text, text, text, text, text, text, jsonb,
  text, text, text, text, text
) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.complete_profile_atomic(
  uuid, text, text, text, text, text, text, text, text, jsonb,
  text, text, text, text, text
) TO service_role;
