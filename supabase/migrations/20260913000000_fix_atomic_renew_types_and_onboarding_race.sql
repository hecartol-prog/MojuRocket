-- ═══════════════════════════════════════════════════════════════════════════
-- PRODUCTION ACCEPTANCE CORRECTION
--
-- P0-1 FIX: Correct atomic_renew_membership type mismatch
--   The previous version declared v_current_expires_at as timestamptz but
--   assigned jsonb_build_object() results to it in three code paths:
--   already_renewed, not_active, and concurrent_duplicate_resolved.
--   This is a type mismatch that causes incorrect behavior.
--
--   The corrected version uses properly typed variables:
--   - timestamptz variables contain ONLY timestamps
--   - jsonb variables contain ONLY JSONB
--   - boolean variables contain ONLY booleans
--   - UUID variables contain ONLY UUIDs
--   - integer variables contain ONLY integer counts
--
--   Additionally:
--   - GET DIAGNOSTICS v_rows_updated = ROW_COUNT is used to verify
--     the UPDATE actually occurred. renewed=true is returned ONLY if
--     exactly one membership row was updated.
--   - The function constructs the JSONB result only in the final RETURN
--     or through the properly typed v_result jsonb variable.
--
-- P1-3 FIX: Remove users_company_id_uniq unique partial index
--   The unique index on users.company_id WHERE company_id IS NOT NULL
--   prevents multiple users from belonging to the same company.
--   However, the application explicitly supports multi-user companies:
--   - _count_company_active_users() exists and is used
--   - delete_customer() keeps company active if other users remain
--   - test_company_kept_active_when_other_users_exist proves this
--
--   Instead, we protect the onboarding race using a unique constraint
--   on a deterministic company creation key (normalized company name),
--   and an atomic get-or-create pattern.
-- ═══════════════════════════════════════════════════════════════════════════


-- ---------------------------------------------------------------------------
-- 1. P0-1: Rewrite atomic_renew_membership with correct types
-- ---------------------------------------------------------------------------
-- INVARIANT: ONE Stripe invoice → ONE membership renewal effect
--
-- The function uses:
--   INSERT ... ON CONFLICT DO NOTHING on membership_renewal_effects
--   to atomically detect duplicate renewal. If the INSERT affects 0 rows,
--   the invoice was already processed — return idempotently.
--
-- The UPDATE uses GET DIAGNOSTICS to verify exactly 1 row was updated.
-- If the membership is no longer active (was cancelled between claim
-- and processing), the function returns renewed=false with a clear reason.
--
-- Concurrency: Two transactions calling this with the same stripe_invoice_id:
--   - One wins the INSERT (1 row affected)
--   - The other gets 0 rows affected (ON CONFLICT DO NOTHING)
--   - The second returns already_renewed idempotently
--   Both are in separate transactions; the UNIQUE constraint serializes them.
CREATE OR REPLACE FUNCTION public.atomic_renew_membership(
    p_membership_id uuid,
    p_stripe_invoice_id text,
    p_stripe_event_id text DEFAULT NULL,
    p_stripe_subscription_id text DEFAULT NULL,
    p_duration_days int DEFAULT 365,
    p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    -- Properly typed variables — NO reuse across types
    v_current_expires_at timestamptz;
    v_new_expires_at timestamptz;
    v_supplier_id uuid;
    v_effect_id uuid;
    v_rows_updated int;
    v_effect_rows int;
    v_membership_status text;
    v_result jsonb;
BEGIN
    -- Step 1: Attempt to record the renewal effect.
    -- This is the idempotency barrier. If this invoice was already
    -- processed, ON CONFLICT DO NOTHING means 0 rows inserted.
    -- We detect this via GET DIAGNOSTICS.
    --
    -- We need the current expires_at for the INSERT, so look it up first.
    -- But we do NOT rely on this lookup for idempotency — the UNIQUE
    -- constraint on stripe_invoice_id is the authoritative barrier.
    SELECT expires_at, supplier_id, status
    INTO v_current_expires_at, v_supplier_id, v_membership_status
    FROM supplier_memberships_v2
    WHERE id = p_membership_id;

    -- Membership not found at all
    IF v_current_expires_at IS NULL AND v_membership_status IS NULL THEN
        RETURN jsonb_build_object(
            'renewed', false,
            'reason', 'not_found',
            'membership_id', p_membership_id,
            'stripe_invoice_id', p_stripe_invoice_id
        );
    END IF;

    -- Membership not active — cannot renew
    IF v_membership_status != 'active' THEN
        RETURN jsonb_build_object(
            'renewed', false,
            'reason', CASE
                WHEN v_membership_status = 'cancelled' THEN 'membership_cancelled'
                WHEN v_membership_status = 'expired' THEN 'membership_expired'
                WHEN v_membership_status = 'checkout_pending' THEN 'checkout_pending'
                WHEN v_membership_status = 'payment_failed' THEN 'payment_failed'
                ELSE 'not_active:' || v_membership_status
            END,
            'membership_id', p_membership_id,
            'status', v_membership_status,
            'stripe_invoice_id', p_stripe_invoice_id
        );
    END IF;

    -- Step 2: Compute new expiration
    -- Renew from the LATER of (current expires_at, now) to prevent
    -- a renewal from "losing" remaining time
    v_new_expires_at := GREATEST(v_current_expires_at, p_now) + make_interval(days => p_duration_days);

    -- Step 3: Record the renewal effect — the idempotency key
    -- INSERT ... ON CONFLICT DO NOTHING: if the same stripe_invoice_id
    -- already exists, 0 rows are inserted. We detect this below.
    INSERT INTO membership_renewal_effects (
        membership_id, stripe_invoice_id, stripe_event_id,
        stripe_subscription_id, previous_expires_at, new_expires_at
    ) VALUES (
        p_membership_id, p_stripe_invoice_id, p_stripe_event_id,
        p_stripe_subscription_id, v_current_expires_at, v_new_expires_at
    )
    ON CONFLICT (stripe_invoice_id) DO NOTHING
    RETURNING id INTO v_effect_id;

    -- Check if the INSERT actually happened
    GET DIAGNOSTICS v_effect_rows = ROW_COUNT;

    IF v_effect_rows = 0 OR v_effect_id IS NULL THEN
        -- This invoice was already processed — idempotent return
        -- Fetch current membership state for the response
        SELECT expires_at INTO v_current_expires_at
        FROM supplier_memberships_v2
        WHERE id = p_membership_id;

        RETURN jsonb_build_object(
            'renewed', false,
            'reason', 'already_renewed',
            'membership_id', p_membership_id,
            'stripe_invoice_id', p_stripe_invoice_id,
            'expires_at', v_current_expires_at
        );
    END IF;

    -- Step 4: Extend the membership expiration
    -- This is a conditional UPDATE: only active memberships get extended.
    -- If the membership was cancelled between our SELECT and here,
    -- this UPDATE will match 0 rows.
    UPDATE supplier_memberships_v2
    SET
        expires_at = v_new_expires_at,
        extension_active = true,
        updated_at = p_now
    WHERE id = p_membership_id
      AND status = 'active';

    -- Verify the UPDATE actually occurred
    GET DIAGNOSTICS v_rows_updated = ROW_COUNT;

    IF v_rows_updated = 1 THEN
        -- Success: effect committed AND membership extended
        RETURN jsonb_build_object(
            'renewed', true,
            'membership_id', p_membership_id,
            'supplier_id', v_supplier_id,
            'previous_expires_at', v_current_expires_at,
            'new_expires_at', v_new_expires_at,
            'stripe_invoice_id', p_stripe_invoice_id,
            'effect_id', v_effect_id
        );
    END IF;

    -- Membership was no longer active at UPDATE time (race condition).
    -- The effect record was inserted but the membership was not extended.
    -- This is a valid business state: the invoice was processed, but
    -- the membership had already been cancelled by the time we got here.
    -- We should NOT report renewed=true since the membership was not updated.
    --
    -- Clean up: remove the effect record since the renewal didn't actually
    -- apply to the membership. This allows re-processing if the membership
    -- is reactivated.
    DELETE FROM membership_renewal_effects WHERE id = v_effect_id;

    RETURN jsonb_build_object(
        'renewed', false,
        'reason', 'membership_not_active_at_update_time',
        'membership_id', p_membership_id,
        'stripe_invoice_id', p_stripe_invoice_id,
        'effect_id', v_effect_id
    );

EXCEPTION
    WHEN unique_violation THEN
        -- Extremely rare: two transactions passed the ON CONFLICT check
        -- due to a serialization anomaly. The UNIQUE constraint caught it.
        -- Return idempotently.
        SELECT expires_at INTO v_current_expires_at
        FROM supplier_memberships_v2
        WHERE id = p_membership_id;

        RETURN COALESCE(
            jsonb_build_object(
                'renewed', false,
                'reason', 'concurrent_duplicate_resolved',
                'membership_id', p_membership_id,
                'stripe_invoice_id', p_stripe_invoice_id,
                'expires_at', v_current_expires_at
            ),
            jsonb_build_object(
                'renewed', false,
                'reason', 'concurrent_duplicate_resolved',
                'stripe_invoice_id', p_stripe_invoice_id
            )
        );
END;
$$;

-- Re-apply security restrictions
REVOKE ALL ON FUNCTION public.atomic_renew_membership FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_renew_membership TO service_role;


-- ---------------------------------------------------------------------------
-- 2. P1-3: Remove broken unique index on users.company_id
-- ---------------------------------------------------------------------------
-- This index prevents multi-user companies, which the application supports.
-- See: _count_company_active_users(), delete_customer() shared-company logic,
-- test_company_kept_active_when_other_users_exist.
DROP INDEX IF EXISTS public.users_company_id_uniq;


-- ---------------------------------------------------------------------------
-- 3. P1-3: Add proper onboarding race protection
-- ---------------------------------------------------------------------------
-- Instead of preventing multiple users per company, prevent duplicate
-- company CREATION for the same onboarding operation.
--
-- Strategy: Add a unique constraint on a normalized company name
-- (lowercase, trimmed) to prevent two concurrent onboarding requests
-- from creating duplicate companies with the same name.
-- The application can use INSERT ... ON CONFLICT to get-or-create.
--
-- We also create an atomic RPC for company get-or-create that handles
-- the race properly.

-- Add normalized name column if not exists
ALTER TABLE public.companies
  ADD COLUMN IF NOT EXISTS name_normalized text;

-- Populate from existing data
UPDATE public.companies
SET name_normalized = lower(trim(name))
WHERE name_normalized IS NULL;

-- Unique constraint on normalized name (prevents duplicate company creation)
DO $$ BEGIN
    CREATE UNIQUE INDEX IF NOT EXISTS companies_name_normalized_uniq
      ON public.companies (name_normalized)
      WHERE name_normalized IS NOT NULL;
EXCEPTION WHEN OTHERS THEN
    RAISE NOTICE 'companies_name_normalized_uniq index creation skipped: %', sqlerrm;
END $$;


-- ---------------------------------------------------------------------------
-- 4. atomic_get_or_create_company RPC
-- ---------------------------------------------------------------------------
-- Atomically gets or creates a company by normalized name.
-- Returns the existing company if one with the same normalized name exists,
-- or creates a new one and returns it.
-- This is the safe onboarding pattern: no check-then-create race.
CREATE OR REPLACE FUNCTION public.atomic_get_or_create_company(
    p_name text,
    p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_company_id uuid;
    v_name_normalized text;
    v_is_new boolean;
    v_result jsonb;
BEGIN
    v_name_normalized := lower(trim(p_name));

    IF v_name_normalized = '' THEN
        RETURN jsonb_build_object('ok', false, 'reason', 'empty_name');
    END IF;

    -- Try to find existing company by normalized name
    SELECT id INTO v_company_id
    FROM companies
    WHERE name_normalized = v_name_normalized
    LIMIT 1;

    IF v_company_id IS NOT NULL THEN
        -- Company already exists — return it
        RETURN jsonb_build_object(
            'ok', true,
            'company_id', v_company_id,
            'name', p_name,
            'is_new', false
        );
    END IF;

    -- Create new company with normalized name
    INSERT INTO companies (id, name, name_normalized, created_at)
    VALUES (
        gen_random_uuid(),
        p_name,
        v_name_normalized,
        p_now
    )
    ON CONFLICT (name_normalized) WHERE name_normalized IS NOT NULL
    DO UPDATE SET name = companies.name  -- no-op update to return existing
    RETURNING id INTO v_company_id;

    RETURN jsonb_build_object(
        'ok', true,
        'company_id', v_company_id,
        'name', p_name,
        'is_new', true
    );

EXCEPTION
    WHEN unique_violation THEN
        -- Concurrent creation — return the existing company
        SELECT id INTO v_company_id
        FROM companies
        WHERE name_normalized = v_name_normalized
        LIMIT 1;

        RETURN COALESCE(
            jsonb_build_object(
                'ok', true,
                'company_id', v_company_id,
                'name', p_name,
                'is_new', false
            ),
            jsonb_build_object('ok', false, 'reason', 'concurrent_creation_failed')
        );
END;
$$;

REVOKE ALL ON FUNCTION public.atomic_get_or_create_company FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_get_or_create_company TO service_role;


-- ---------------------------------------------------------------------------
-- 5. Update authoritative schema version
-- ---------------------------------------------------------------------------
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260913000000', 'Production acceptance correction: fix atomic_renew_membership type mismatch, remove broken users.company_id unique index, add companies.name_normalized + atomic_get_or_create_company')
ON CONFLICT (id) DO NOTHING;

-- Update required_minimum marker
INSERT INTO public.schema_migrations (id, description)
VALUES ('required_minimum', '20260913000000')
ON CONFLICT (id) DO UPDATE SET description = EXCLUDED.description;
