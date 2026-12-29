-- ═══════════════════════════════════════════════════════════════════════════
-- PHASE 2.5: Business Idempotency Hardening
--
-- BLOCKER A FIX:
--   Every financially meaningful business operation must have database-enforced
--   idempotency. The webhook claim system prevents concurrent processing, but
--   stale-claim recovery creates an AT-LEAST-ONCE execution model. Business
--   effects must execute exactly once even if the webhook is delivered more
--   than once or a stale claim is reclaimed.
--
-- CHANGES:
--   1. Add stripe_event_id to supplier_memberships_v2 for cross-reference
--   2. Add counter_incremented to rfq_opportunities for redispatch tracking
--   3. Create atomic_activate_membership RPC — atomic state transition
--   4. Create atomic_complete_disclosure RPC — atomic state transition
--   5. Create atomic_cancel_membership RPC — atomic state transition
--   6. Create atomic_refund_disclosure RPC — atomic state transition
--
-- BLOCKER B FIX:
--   7. Migrate historical webhook rows with deterministic status assignment
--      - Rows with result != '{}' and result->>'status' != 'processing' → processed
--      - Rows with result = '{}' or result IS NULL → processed (legacy default)
--      - Set claim_token = gen_random_uuid() for all historical rows
--        (ensures NULL comparison bugs cannot occur in stale recovery)
--
-- BLOCKER C FIX:
--   8. Enhanced atomic_dispatch_opportunity with redispatch accounting
--      - Tracks counter_incremented per opportunity
--      - FALSE→TRUE transition increments counter exactly once
--      - TRUE→TRUE does not increment (no double-counting)
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. Add stripe_event_id to supplier_memberships_v2
-- ---------------------------------------------------------------------------
ALTER TABLE public.supplier_memberships_v2
  ADD COLUMN IF NOT EXISTS stripe_event_id text;

CREATE INDEX IF NOT EXISTS sm_v2_stripe_event_idx
  ON public.supplier_memberships_v2 (stripe_event_id)
  WHERE stripe_event_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 2. Add counter_incremented to rfq_opportunities for redispatch tracking
-- ---------------------------------------------------------------------------
ALTER TABLE public.rfq_opportunities
  ADD COLUMN IF NOT EXISTS counter_incremented boolean NOT NULL DEFAULT false;

-- ---------------------------------------------------------------------------
-- 3. BLOCKER B: Fix historical webhook migration — deterministic status
-- ---------------------------------------------------------------------------
-- Historical rows MUST have a valid claim_token to prevent NULL comparison
-- bugs in stale recovery. All historical rows are marked as 'processed'
-- because they were created under the old schema where processed_at was
-- NOT NULL DEFAULT now() — meaning every row was considered processed.

-- Step 3a: Ensure ALL historical rows have a valid claim_token
UPDATE public.stripe_webhook_events
SET claim_token = gen_random_uuid()
WHERE claim_token IS NULL;

-- Step 3b: Historical rows with non-trivial result → processed
-- (they contain evidence of having been processed)
UPDATE public.stripe_webhook_events
SET status = 'processed'
WHERE status = 'processing'
  AND result IS NOT NULL
  AND result != '{}'::jsonb
  AND result->>'status' IS DISTINCT FROM 'processing';

-- Step 3c: Historical rows with empty/null result → processed
-- Under old schema, processed_at NOT NULL DEFAULT now() means ALL rows
-- were considered processed. The empty result '{}' is the default,
-- not evidence of non-processing. Marking them processed is the safe
-- choice: re-processing could duplicate financial effects.
UPDATE public.stripe_webhook_events
SET status = 'processed'
WHERE status = 'processing'
  AND (result IS NULL OR result = '{}'::jsonb)
  AND claimed_at < now() - interval '5 minutes';

-- Step 3d: Ensure claimed_at is never NULL (defensive)
UPDATE public.stripe_webhook_events
SET claimed_at = COALESCE(claimed_at, processed_at, now() - interval '1 hour')
WHERE claimed_at IS NULL;

-- ---------------------------------------------------------------------------
-- 4. Atomic membership activation RPC
-- ---------------------------------------------------------------------------
-- Atomically transitions membership from checkout_pending → active.
-- Returns the updated row if successful, or the current state if already active.
-- Prevents duplicate activation even if webhook is delivered twice.
CREATE OR REPLACE FUNCTION public.atomic_activate_membership(
    p_membership_id uuid,
    p_stripe_payment_intent_id text DEFAULT NULL,
    p_stripe_customer_id text DEFAULT NULL,
    p_stripe_subscription_id text DEFAULT NULL,
    p_stripe_event_id text DEFAULT NULL,
    p_guarantee_target int DEFAULT 10,
    p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_result jsonb;
BEGIN
    -- Atomic conditional UPDATE: only transitions checkout_pending → active
    -- If status is already 'active', this UPDATE matches 0 rows
    UPDATE supplier_memberships_v2
    SET
        status = 'active',
        started_at = p_now,
        expires_at = p_now + interval '365 days',
        extension_active = true,
        opportunities_remaining = p_guarantee_target,
        stripe_payment_intent_id = COALESCE(p_stripe_payment_intent_id, stripe_payment_intent_id),
        stripe_customer_id = COALESCE(p_stripe_customer_id, stripe_customer_id),
        stripe_subscription_id = COALESCE(p_stripe_subscription_id, stripe_subscription_id),
        stripe_event_id = COALESCE(p_stripe_event_id, stripe_event_id),
        updated_at = p_now
    WHERE id = p_membership_id
      AND status = 'checkout_pending'
    RETURNING jsonb_build_object(
        'id', id,
        'supplier_id', supplier_id,
        'status', status,
        'started_at', started_at,
        'expires_at', expires_at,
        'activated', true
    ) INTO v_result;

    IF v_result IS NOT NULL THEN
        RETURN v_result;
    END IF;

    -- Not in checkout_pending state — check current state for idempotent return
    SELECT jsonb_build_object(
        'id', m.id,
        'supplier_id', m.supplier_id,
        'status', m.status,
        'activated', false,
        'reason', CASE
            WHEN m.status = 'active' THEN 'already_active'
            WHEN m.status = 'cancelled' THEN 'membership_cancelled'
            WHEN m.status = 'expired' THEN 'membership_expired'
            WHEN m.status = 'payment_failed' THEN 'payment_failed'
            ELSE 'invalid_state:' || m.status
        END
    ) INTO v_result
    FROM supplier_memberships_v2 m
    WHERE m.id = p_membership_id;

    IF v_result IS NULL THEN
        RETURN jsonb_build_object('activated', false, 'reason', 'not_found');
    END IF;

    RETURN v_result;
END;
$$;

-- ---------------------------------------------------------------------------
-- 5. Atomic disclosure payment completion RPC
-- ---------------------------------------------------------------------------
-- Atomically transitions disclosure from pending → paid.
-- Returns the updated row if successful, or current state if already paid.
CREATE OR REPLACE FUNCTION public.atomic_complete_disclosure(
    p_rfq_project_id uuid,
    p_company_id uuid,
    p_stripe_payment_intent_id text DEFAULT NULL,
    p_stripe_event_id text DEFAULT NULL,
    p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_disclosure_id uuid;
    v_result jsonb;
BEGIN
    -- Atomic conditional UPDATE: only transitions pending → paid
    UPDATE disclosure_payments
    SET
        status = 'paid',
        unlocked_at = p_now,
        stripe_payment_intent_id = COALESCE(p_stripe_payment_intent_id, stripe_payment_intent_id),
        stripe_event_id = COALESCE(p_stripe_event_id, stripe_event_id),
        updated_at = p_now
    WHERE rfq_project_id = p_rfq_project_id
      AND company_id = p_company_id
      AND status = 'pending'
    RETURNING jsonb_build_object(
        'id', id,
        'rfq_project_id', rfq_project_id,
        'company_id', company_id,
        'status', status,
        'completed', true
    ) INTO v_result;

    IF v_result IS NOT NULL THEN
        -- Also update commercial_transactions atomically
        UPDATE commercial_transactions
        SET
            status = 'paid',
            stripe_payment_intent_id = COALESCE(p_stripe_payment_intent_id, stripe_payment_intent_id),
            stripe_event_id = COALESCE(p_stripe_event_id, stripe_event_id),
            updated_at = p_now
        WHERE rfq_project_id = p_rfq_project_id
          AND company_id = p_company_id
          AND tx_type = 'buyer_disclosure'
          AND status = 'pending';

        -- Reveal supplier identities
        UPDATE supplier_matches
        SET identity_revealed = true
        WHERE rfq_project_id = p_rfq_project_id;

        RETURN v_result;
    END IF;

    -- Not in pending state — check for already paid (idempotent)
    SELECT jsonb_build_object(
        'id', d.id,
        'rfq_project_id', d.rfq_project_id,
        'company_id', d.company_id,
        'status', d.status,
        'completed', false,
        'reason', CASE
            WHEN d.status = 'paid' THEN 'already_paid'
            WHEN d.status = 'refunded' THEN 'already_refunded'
            WHEN d.status = 'failed' THEN 'payment_failed'
            ELSE 'invalid_state:' || d.status
        END
    ) INTO v_result
    FROM disclosure_payments d
    WHERE d.rfq_project_id = p_rfq_project_id
      AND d.company_id = p_company_id
    LIMIT 1;

    IF v_result IS NULL THEN
        RETURN jsonb_build_object('completed', false, 'reason', 'not_found');
    END IF;

    RETURN v_result;
END;
$$;

-- ---------------------------------------------------------------------------
-- 6. Atomic membership cancellation RPC
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.atomic_cancel_membership(
    p_membership_id uuid,
    p_reason text DEFAULT 'user_cancelled',
    p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_result jsonb;
BEGIN
    -- Atomic conditional UPDATE: only transitions active → cancelled
    UPDATE supplier_memberships_v2
    SET
        status = 'cancelled',
        cancelled_at = p_now,
        cancellation_reason = p_reason,
        updated_at = p_now
    WHERE id = p_membership_id
      AND status = 'active'
    RETURNING jsonb_build_object(
        'id', id,
        'supplier_id', supplier_id,
        'status', status,
        'cancelled', true
    ) INTO v_result;

    IF v_result IS NOT NULL THEN
        RETURN v_result;
    END IF;

    -- Not active — idempotent return
    SELECT jsonb_build_object(
        'id', m.id,
        'supplier_id', m.supplier_id,
        'status', m.status,
        'cancelled', false,
        'reason', CASE
            WHEN m.status = 'cancelled' THEN 'already_cancelled'
            WHEN m.status = 'expired' THEN 'already_expired'
            ELSE 'not_active:' || m.status
        END
    ) INTO v_result
    FROM supplier_memberships_v2 m
    WHERE m.id = p_membership_id;

    RETURN COALESCE(v_result, jsonb_build_object('cancelled', false, 'reason', 'not_found'));
END;
$$;

-- ---------------------------------------------------------------------------
-- 7. Atomic disclosure refund RPC
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.atomic_refund_disclosure(
    p_disclosure_id uuid,
    p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_rfq_project_id uuid;
    v_company_id uuid;
    v_result jsonb;
BEGIN
    -- Atomic conditional UPDATE: only transitions paid → refunded
    UPDATE disclosure_payments
    SET
        status = 'refunded',
        revoked_at = p_now,
        updated_at = p_now
    WHERE id = p_disclosure_id
      AND status = 'paid'
    RETURNING rfq_project_id, company_id INTO v_rfq_project_id, v_company_id;

    IF v_rfq_project_id IS NOT NULL THEN
        -- Re-lock supplier identities
        UPDATE supplier_matches
        SET identity_revealed = false
        WHERE rfq_project_id = v_rfq_project_id;

        -- Update commercial_transaction
        UPDATE commercial_transactions
        SET status = 'refunded', updated_at = p_now
        WHERE rfq_project_id = v_rfq_project_id
          AND company_id = v_company_id
          AND tx_type = 'buyer_disclosure'
          AND status = 'paid';

        RETURN jsonb_build_object(
            'id', p_disclosure_id,
            'refunded', true,
            'rfq_project_id', v_rfq_project_id
        );
    END IF;

    -- Not in paid state — idempotent return
    SELECT jsonb_build_object(
        'id', d.id,
        'status', d.status,
        'refunded', false,
        'reason', CASE
            WHEN d.status = 'refunded' THEN 'already_refunded'
            WHEN d.status = 'pending' THEN 'not_paid_yet'
            WHEN d.status = 'failed' THEN 'payment_failed'
            ELSE 'not_paid:' || d.status
        END
    ) INTO v_result
    FROM disclosure_payments d
    WHERE d.id = p_disclosure_id;

    RETURN COALESCE(v_result, jsonb_build_object('refunded', false, 'reason', 'not_found'));
END;
$$;

-- ---------------------------------------------------------------------------
-- 8. BLOCKER C: Enhanced atomic_dispatch_opportunity with redispatch accounting
-- ---------------------------------------------------------------------------
-- Replaces the previous version with proper FALSE→TRUE transition tracking.
--
-- INVARIANT:
--   For every opportunity where counts_toward_guarantee = TRUE:
--     membership.qualified_opportunities_delivered MUST reflect that
--     qualifying opportunity exactly once.
--
-- TRANSITIONS:
--   FALSE → TRUE (redispatch after activation): increment counter exactly once
--   TRUE  → TRUE (already counting): do not increment
--   FALSE → FALSE (still inactive): do not increment
--   TRUE  → FALSE (deactivation): decrement counter (handled by decrement_opportunity)
CREATE OR REPLACE FUNCTION public.atomic_dispatch_opportunity(
    p_rfq_project_id uuid,
    p_supplier_id uuid,
    p_company_id uuid,
    p_match_score double precision DEFAULT NULL,
    p_match_reasons jsonb DEFAULT '[]'::jsonb,
    p_qualification_basis text DEFAULT NULL,
    p_operator_id uuid DEFAULT NULL,
    p_guarantee_target int DEFAULT 10,
    p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_opportunity_id uuid;
    v_existing_status text;
    v_existing_counts_toward boolean;
    v_existing_counter_incremented boolean;
    v_membership_id uuid;
    v_new_count int;
    v_remaining int;
    v_extension boolean;
    v_dedup_hash text;
    v_counts_toward_guarantee boolean;
    v_should_increment boolean;
BEGIN
    v_dedup_hash := p_supplier_id::text || ':' || p_rfq_project_id::text;

    -- Determine membership status FIRST
    SELECT id INTO v_membership_id
    FROM supplier_memberships_v2
    WHERE supplier_id = p_supplier_id
      AND status = 'active'
    LIMIT 1;

    v_counts_toward_guarantee := v_membership_id IS NOT NULL;

    -- Check if opportunity already exists
    SELECT id, status, counts_toward_guarantee, counter_incremented
    INTO v_opportunity_id, v_existing_status, v_existing_counts_toward, v_existing_counter_incremented
    FROM rfq_opportunities
    WHERE supplier_id = p_supplier_id
      AND rfq_project_id = p_rfq_project_id
    LIMIT 1;

    -- CASE 1: Opportunity exists in an active/final state
    IF v_opportunity_id IS NOT NULL AND v_existing_status IN (
        'assigned', 'viewed', 'accepted', 'quotation_submitted', 'quotation_revised'
    ) THEN
        -- Check for FALSE→TRUE redispatch transition
        v_should_increment := v_counts_toward_guarantee AND NOT v_existing_counts_toward;

        IF v_should_increment THEN
            -- FALSE → TRUE: Update opportunity AND increment counter atomically
            UPDATE rfq_opportunities
            SET
                counts_toward_guarantee = true,
                counter_incremented = true,
                updated_at = p_now
            WHERE id = v_opportunity_id
              AND counts_toward_guarantee = false
              AND counter_incremented = false;

            IF FOUND AND v_membership_id IS NOT NULL THEN
                -- Increment membership counter
                UPDATE supplier_memberships_v2
                SET
                    qualified_opportunities_delivered = qualified_opportunities_delivered + 1,
                    opportunities_remaining = GREATEST(0, p_guarantee_target - (qualified_opportunities_delivered + 1)),
                    extension_active = (qualified_opportunities_delivered + 1) < p_guarantee_target,
                    updated_at = p_now
                WHERE id = v_membership_id
                RETURNING
                    supplier_memberships_v2.qualified_opportunities_delivered,
                    supplier_memberships_v2.opportunities_remaining,
                    supplier_memberships_v2.extension_active
                INTO v_new_count, v_remaining, v_extension;
            END IF;

            RETURN jsonb_build_object(
                'opportunity_id', v_opportunity_id,
                'status', v_existing_status,
                'already_dispatched', true,
                'counter_incremented', true,
                'counts_toward_guarantee', true,
                'redispatch_transition', 'false_to_true',
                'qualified_opportunities_delivered', v_new_count
            );
        END IF;

        -- No counter change needed (TRUE→TRUE or FALSE→FALSE)
        RETURN jsonb_build_object(
            'opportunity_id', v_opportunity_id,
            'status', v_existing_status,
            'already_dispatched', true,
            'counter_incremented', false,
            'counts_toward_guarantee', v_existing_counts_toward
        );
    END IF;

    -- CASE 2: Opportunity exists but in declined/expired/invalidated state — redispatch
    IF v_opportunity_id IS NOT NULL THEN
        -- Determine if counter needs incrementing (FALSE→TRUE transition)
        v_should_increment := v_counts_toward_guarantee AND NOT COALESCE(v_existing_counts_toward, false);

        UPDATE rfq_opportunities
        SET
            status = 'assigned',
            counts_toward_guarantee = v_counts_toward_guarantee,
            counter_incremented = v_should_increment,
            dispatched_at = p_now,
            capability_match_score = p_match_score,
            match_reasons = p_match_reasons,
            qualification_basis = p_qualification_basis,
            updated_at = p_now
        WHERE id = v_opportunity_id;

        IF v_should_increment AND v_membership_id IS NOT NULL THEN
            UPDATE supplier_memberships_v2
            SET
                qualified_opportunities_delivered = qualified_opportunities_delivered + 1,
                opportunities_remaining = GREATEST(0, p_guarantee_target - (qualified_opportunities_delivered + 1)),
                extension_active = (qualified_opportunities_delivered + 1) < p_guarantee_target,
                updated_at = p_now
            WHERE id = v_membership_id
            RETURNING
                supplier_memberships_v2.qualified_opportunities_delivered,
                supplier_memberships_v2.opportunities_remaining,
                supplier_memberships_v2.extension_active
            INTO v_new_count, v_remaining, v_extension;
        END IF;

        RETURN jsonb_build_object(
            'opportunity_id', v_opportunity_id,
            'status', 'assigned',
            'already_dispatched', false,
            'counter_incremented', v_should_increment,
            'counts_toward_guarantee', v_counts_toward_guarantee,
            'redispatched', true,
            'qualified_opportunities_delivered', v_new_count,
            'opportunities_remaining', v_remaining
        );
    END IF;

    -- CASE 3: New opportunity — create + increment counter atomically
    INSERT INTO rfq_opportunities (
        supplier_id, rfq_project_id, company_id,
        status, capability_match_score, match_reasons, qualification_basis,
        counts_toward_guarantee, counter_incremented, dispatched_at, dedup_hash
    ) VALUES (
        p_supplier_id, p_rfq_project_id, p_company_id,
        'assigned', p_match_score, p_match_reasons, p_qualification_basis,
        v_counts_toward_guarantee, v_counts_toward_guarantee, p_now, v_dedup_hash
    )
    RETURNING rfq_opportunities.id
    INTO v_opportunity_id;

    -- Increment membership counter ONLY if counts_toward_guarantee
    IF v_membership_id IS NOT NULL THEN
        UPDATE supplier_memberships_v2
        SET
            qualified_opportunities_delivered = qualified_opportunities_delivered + 1,
            opportunities_remaining = GREATEST(0, p_guarantee_target - (qualified_opportunities_delivered + 1)),
            extension_active = (qualified_opportunities_delivered + 1) < p_guarantee_target,
            updated_at = p_now
        WHERE id = v_membership_id
        RETURNING
            supplier_memberships_v2.qualified_opportunities_delivered,
            supplier_memberships_v2.opportunities_remaining,
            supplier_memberships_v2.extension_active
        INTO v_new_count, v_remaining, v_extension;
    END IF;

    RETURN jsonb_build_object(
        'opportunity_id', v_opportunity_id,
        'status', 'assigned',
        'already_dispatched', false,
        'counter_incremented', v_counts_toward_guarantee,
        'counts_toward_guarantee', v_counts_toward_guarantee,
        'membership_id', v_membership_id,
        'qualified_opportunities_delivered', v_new_count,
        'opportunities_remaining', v_remaining,
        'extension_active', v_extension
    );

EXCEPTION
    WHEN unique_violation THEN
        -- Concurrent insert race — return existing (idempotent)
        SELECT id, status, counts_toward_guarantee
        INTO v_opportunity_id, v_existing_status, v_existing_counts_toward
        FROM rfq_opportunities
        WHERE supplier_id = p_supplier_id
          AND rfq_project_id = p_rfq_project_id
        LIMIT 1;

        RETURN jsonb_build_object(
            'opportunity_id', v_opportunity_id,
            'status', v_existing_status,
            'already_dispatched', true,
            'counter_incremented', false,
            'concurrent_dispatch_resolved', true
        );
END;
$$;

-- ---------------------------------------------------------------------------
-- Security: Restrict execution to service_role only
-- ---------------------------------------------------------------------------
REVOKE ALL ON FUNCTION public.atomic_activate_membership FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_activate_membership TO service_role;

REVOKE ALL ON FUNCTION public.atomic_complete_disclosure FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_complete_disclosure TO service_role;

REVOKE ALL ON FUNCTION public.atomic_cancel_membership FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_cancel_membership TO service_role;

REVOKE ALL ON FUNCTION public.atomic_refund_disclosure FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_refund_disclosure TO service_role;

REVOKE ALL ON FUNCTION public.atomic_dispatch_opportunity FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_dispatch_opportunity TO service_role;

-- Track this migration
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260911000000', 'Phase 2.5: Business idempotency hardening, historical webhook migration fix, redispatch accounting')
ON CONFLICT (id) DO NOTHING;
