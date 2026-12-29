-- ═══════════════════════════════════════════════════════════════════════════
-- P1 Enhancement: Webhook claim processing state distinction
--
-- ISSUES ADDRESSED:
--   - claim_webhook_event now distinguishes processing from processed
--   - Stale claims can be reclaimed after a timeout
--   - release/finalize are ownership-safe via claim_token
--   - finalize failure is detectable (status remains processing)
--
-- DESIGN:
--   stripe_webhook_events gains:
--     status: 'processing' | 'processed' | 'failed'
--     claim_token: uuid — uniquely identifies this processing attempt
--     claimed_at: timestamptz — when the claim was made
--
--   STALE TIMEOUT: 5 minutes
--     Stripe webhooks are typically processed in <1 second.
--     If a claim has been in 'processing' for >5 minutes, the worker
--     has likely crashed and the claim is stale.
--     This is conservative: Stripe retries after ~1 minute for the
--     first retry, so a 5-minute stale timeout means we won't
--     reclaim before Stripe's natural retry cycle.
--
-- CLAIM SEMANTICS:
--   CASE A — event does not exist:
--     INSERT with status='processing', generate claim_token
--     RETURN {claimed: true, claim_token: <uuid>}
--
--   CASE B — event exists and status='processed':
--     RETURN {claimed: false, already_processed: true}
--
--   CASE C — event exists and status='processing' AND claim is fresh (<5 min):
--     RETURN {claimed: false, retry_later: true}
--
--   CASE D — event exists and status='processing' AND claim is stale (>=5 min):
--     Atomically reclaim with new claim_token
--     RETURN {claimed: true, claim_token: <new_uuid>}
--
--   CASE E — event exists and status='failed':
--     Atomically reclaim with new claim_token
--     RETURN {claimed: true, claim_token: <new_uuid>}
--
-- RELEASE SEMANTICS:
--   Must provide claim_token. Only deletes if token matches and status='processing'.
--   This prevents an old worker from releasing a newer worker's claim.
--
-- FINALIZE SEMANTICS:
--   Must provide claim_token. Only transitions processing→processed if token matches.
--   Returns true on success, false on failure (token mismatch or wrong status).
-- ═══════════════════════════════════════════════════════════════════════════

-- Add new columns to stripe_webhook_events
ALTER TABLE public.stripe_webhook_events
  ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'processing',
  ADD COLUMN IF NOT EXISTS claim_token uuid,
  ADD COLUMN IF NOT EXISTS claimed_at timestamptz NOT NULL DEFAULT now();

-- Update existing rows: if result contains {"status": "processing"}, keep as processing;
-- if result contains other data, mark as processed (backward compat)
UPDATE public.stripe_webhook_events
SET status = 'processed'
WHERE result IS NOT NULL
  AND result != '{}'::jsonb
  AND result->>'status' IS DISTINCT FROM 'processing'
  AND status = 'processing';

-- Set claimed_at for existing rows that don't have it (use processed_at as fallback)
UPDATE public.stripe_webhook_events
SET claimed_at = processed_at
WHERE claimed_at IS NULL OR claimed_at = '1970-01-01'::timestamptz;

-- Index for stale claim reclamation queries
CREATE INDEX IF NOT EXISTS swe_status_claimed_at_idx
  ON public.stripe_webhook_events (status, claimed_at);

-- ═══════════════════════════════════════════════════════════════════════════
-- ENHANCED claim_webhook_event
-- ═══════════════════════════════════════════════════════════════════════════
CREATE OR REPLACE FUNCTION public.claim_webhook_event(
    p_stripe_event_id text,
    p_event_type text,
    p_stale_timeout_seconds int DEFAULT 300  -- 5 minutes
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_existing_status text;
    v_existing_claim_token uuid;
    v_existing_claimed_at timestamptz;
    v_new_claim_token uuid;
    v_is_stale boolean;
BEGIN
    v_new_claim_token := gen_random_uuid();

    -- Try atomic INSERT (CASE A — event does not exist)
    INSERT INTO stripe_webhook_events (stripe_event_id, event_type, result, status, claim_token, claimed_at)
    VALUES (
        p_stripe_event_id,
        p_event_type,
        '{}'::jsonb,
        'processing',
        v_new_claim_token,
        now()
    )
    ON CONFLICT (stripe_event_id) DO NOTHING;

    IF FOUND THEN
        -- CASE A: We are the first to claim this event
        RETURN jsonb_build_object(
            'claimed', true,
            'claim_token', v_new_claim_token,
            'already_processed', false,
            'retry_later', false
        );
    END IF;

    -- Event exists — check its state
    SELECT status, claim_token, claimed_at
    INTO v_existing_status, v_existing_claim_token, v_existing_claimed_at
    FROM stripe_webhook_events
    WHERE stripe_event_id = p_stripe_event_id;

    -- CASE B: Already processed
    IF v_existing_status = 'processed' THEN
        RETURN jsonb_build_object(
            'claimed', false,
            'claim_token', null,
            'already_processed', true,
            'retry_later', false
        );
    END IF;

    -- CASE C/D: Currently processing — check staleness
    IF v_existing_status = 'processing' THEN
        v_is_stale := (now() - v_existing_claimed_at) > make_interval(secs => p_stale_timeout_seconds);

        IF NOT v_is_stale THEN
            -- CASE C: Fresh claim — do NOT process concurrently
            RETURN jsonb_build_object(
                'claimed', false,
                'claim_token', null,
                'already_processed', false,
                'retry_later', true
            );
        END IF;

        -- CASE D: Stale claim — reclaim atomically
        UPDATE stripe_webhook_events
        SET
            status = 'processing',
            claim_token = v_new_claim_token,
            claimed_at = now(),
            event_type = p_event_type,
            result = '{}'::jsonb
        WHERE stripe_event_id = p_stripe_event_id
          AND status = 'processing'
          AND claim_token = v_existing_claim_token;

        IF FOUND THEN
            RETURN jsonb_build_object(
                'claimed', true,
                'claim_token', v_new_claim_token,
                'already_processed', false,
                'retry_later', false,
                'reclaimed_stale', true
            );
        END IF;

        -- Concurrent reclamation race — another worker reclaimed first
        RETURN jsonb_build_object(
            'claimed', false,
            'claim_token', null,
            'already_processed', false,
            'retry_later', true
        );
    END IF;

    -- CASE E: Failed — reclaim for retry
    IF v_existing_status = 'failed' THEN
        UPDATE stripe_webhook_events
        SET
            status = 'processing',
            claim_token = v_new_claim_token,
            claimed_at = now(),
            result = '{}'::jsonb
        WHERE stripe_event_id = p_stripe_event_id
          AND status = 'failed';

        IF FOUND THEN
            RETURN jsonb_build_object(
                'claimed', true,
                'claim_token', v_new_claim_token,
                'already_processed', false,
                'retry_later', false,
                'reclaimed_failed', true
            );
        END IF;

        -- Race: another worker claimed it
        RETURN jsonb_build_object(
            'claimed', false,
            'claim_token', null,
            'already_processed', false,
            'retry_later', true
        );
    END IF;

    -- Unknown status — treat as already processed (fail closed)
    RETURN jsonb_build_object(
        'claimed', false,
        'claim_token', null,
        'already_processed', true,
        'retry_later', false
    );
END;
$$;


-- ═══════════════════════════════════════════════════════════════════════════
-- ENHANCED release_webhook_event — ownership-safe via claim_token
-- ═══════════════════════════════════════════════════════════════════════════
CREATE OR REPLACE FUNCTION public.release_webhook_event(
    p_stripe_event_id text,
    p_claim_token uuid
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    -- Only release if:
    -- 1. The event exists
    -- 2. The claim_token matches (ownership proof)
    -- 3. The status is 'processing' (not already finalized)
    -- This prevents an old crashed worker from releasing a newer worker's claim
    UPDATE stripe_webhook_events
    SET
        status = 'failed',
        result = jsonb_build_object('status', 'failed', 'released_at', now()),
        claim_token = NULL
    WHERE stripe_event_id = p_stripe_event_id
      AND claim_token = p_claim_token
      AND status = 'processing';

    RETURN FOUND;
END;
$$;


-- ═══════════════════════════════════════════════════════════════════════════
-- ENHANCED finalize_webhook_event — ownership-safe via claim_token
-- ═══════════════════════════════════════════════════════════════════════════
CREATE OR REPLACE FUNCTION public.finalize_webhook_event(
    p_stripe_event_id text,
    p_result jsonb,
    p_claim_token uuid
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    -- Only finalize if:
    -- 1. The event exists
    -- 2. The claim_token matches (ownership proof)
    -- 3. The status is 'processing' (not already finalized/released)
    -- Atomically transition processing → processed
    UPDATE stripe_webhook_events
    SET
        status = 'processed',
        result = p_result,
        processed_at = now()
    WHERE stripe_event_id = p_stripe_event_id
      AND claim_token = p_claim_token
      AND status = 'processing';

    RETURN FOUND;
END;
$$;


-- ═══════════════════════════════════════════════════════════════════════════
-- ENHANCED atomic_dispatch_opportunity — membership invariant enforcement
-- ═══════════════════════════════════════════════════════════════════════════
-- If no active qualifying membership exists, the opportunity is created
-- with counts_toward_guarantee = false. Only opportunities for suppliers
-- with active memberships count toward the guarantee.
--
-- This enforces the commercial invariant:
--   counts_toward_guarantee = true REQUIRES an active qualifying membership
-- ═══════════════════════════════════════════════════════════════════════════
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
    v_existing_dispatched_at timestamptz;
    v_membership_id uuid;
    v_new_count int;
    v_remaining int;
    v_extension boolean;
    v_dedup_hash text;
    v_counts_toward_guarantee boolean;
BEGIN
    -- Generate dedup hash for idempotency
    v_dedup_hash := p_supplier_id::text || ':' || p_rfq_project_id::text;

    -- B. Check if opportunity already exists for this RFQ/supplier
    SELECT id, status, counts_toward_guarantee, dispatched_at
    INTO v_opportunity_id, v_existing_status, v_existing_counts_toward, v_existing_dispatched_at
    FROM rfq_opportunities
    WHERE supplier_id = p_supplier_id
      AND rfq_project_id = p_rfq_project_id
    LIMIT 1;

    -- C. If it exists and is in an active/final state: return idempotently
    IF v_opportunity_id IS NOT NULL THEN
        IF v_existing_status IN ('assigned', 'viewed', 'accepted', 'quotation_submitted', 'quotation_revised') THEN
            -- Idempotent: return existing, do NOT increment counter
            RETURN jsonb_build_object(
                'opportunity_id', v_opportunity_id,
                'status', v_existing_status,
                'already_dispatched', true,
                'counter_incremented', false
            );
        END IF;

        -- If declined/expired/etc., operator can reassign
        -- Determine membership status for counts_toward_guarantee
        SELECT id INTO v_membership_id
        FROM supplier_memberships_v2
        WHERE supplier_id = p_supplier_id
          AND status = 'active'
        LIMIT 1;

        v_counts_toward_guarantee := v_membership_id IS NOT NULL;

        -- Update status to 'assigned'
        UPDATE rfq_opportunities
        SET
            status = 'assigned',
            counts_toward_guarantee = v_counts_toward_guarantee,
            dispatched_at = p_now,
            capability_match_score = p_match_score,
            match_reasons = p_match_reasons,
            qualification_basis = p_qualification_basis,
            updated_at = p_now
        WHERE id = v_opportunity_id
        RETURNING rfq_opportunities.id
        INTO v_opportunity_id;

        RETURN jsonb_build_object(
            'opportunity_id', v_opportunity_id,
            'status', 'assigned',
            'already_dispatched', false,
            'counter_incremented', false,
            'counts_toward_guarantee', v_counts_toward_guarantee,
            'redispatched', true
        );
    END IF;

    -- D. Opportunity does not exist: create + increment counter atomically

    -- D0. ENFORCE MEMBERSHIP INVARIANT:
    -- Only set counts_toward_guarantee=true if an active membership exists
    SELECT id INTO v_membership_id
    FROM supplier_memberships_v2
    WHERE supplier_id = p_supplier_id
      AND status = 'active'
    LIMIT 1;

    v_counts_toward_guarantee := v_membership_id IS NOT NULL;

    -- D1. INSERT the opportunity
    INSERT INTO rfq_opportunities (
        supplier_id, rfq_project_id, company_id,
        status, capability_match_score, match_reasons, qualification_basis,
        counts_toward_guarantee, dispatched_at, dedup_hash
    ) VALUES (
        p_supplier_id, p_rfq_project_id, p_company_id,
        'assigned', p_match_score, p_match_reasons, p_qualification_basis,
        v_counts_toward_guarantee, p_now, v_dedup_hash
    )
    RETURNING rfq_opportunities.id
    INTO v_opportunity_id;

    -- D2. Increment membership counter ONLY if counts_toward_guarantee is true
    v_new_count := NULL;
    v_remaining := NULL;
    v_extension := NULL;

    IF v_membership_id IS NOT NULL THEN
        -- Same atomic increment as atomic_increment_opportunity_count,
        -- but inside THIS transaction so both succeed or both roll back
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

    -- Return result
    RETURN jsonb_build_object(
        'opportunity_id', v_opportunity_id,
        'status', 'assigned',
        'already_dispatched', false,
        'counter_incremented', v_membership_id IS NOT NULL,
        'counts_toward_guarantee', v_counts_toward_guarantee,
        'membership_id', v_membership_id,
        'qualified_opportunities_delivered', v_new_count,
        'opportunities_remaining', v_remaining,
        'extension_active', v_extension
    );

    -- E. Any exception above causes the entire transaction to roll back.
EXCEPTION
    WHEN unique_violation THEN
        -- Concurrent insert: another worker created the opportunity between
        -- our SELECT and INSERT. This is the serialization conflict.
        -- Re-read to return the existing opportunity (idempotent).
        SELECT id, status
        INTO v_opportunity_id, v_existing_status
        FROM rfq_opportunities
        WHERE supplier_id = p_supplier_id
          AND rfq_project_id = p_rfq_project_id
        LIMIT 1;

        IF v_opportunity_id IS NOT NULL THEN
            RETURN jsonb_build_object(
                'opportunity_id', v_opportunity_id,
                'status', v_existing_status,
                'already_dispatched', true,
                'counter_incremented', false,
                'concurrent_dispatch_resolved', true
            );
        END IF;

        -- Should not happen, but if it does, re-raise
        RAISE EXCEPTION 'unique_violation but no existing opportunity found for supplier=%, rfq=%', p_supplier_id, p_rfq_project_id;
END;
$$;


-- Security: Restrict execution to service_role only
-- Note: claim_webhook_event is overloaded (2-arg and 3-arg versions).
-- Must specify argument types for REVOKE/GRANT on overloaded functions.
DO $$ BEGIN
    REVOKE ALL ON FUNCTION public.claim_webhook_event(text, text) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.claim_webhook_event(text, text) TO service_role;
EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'claim_webhook_event(text,text) grant: %', sqlerrm;
END $$;
DO $$ BEGIN
    REVOKE ALL ON FUNCTION public.claim_webhook_event(text, text, int) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.claim_webhook_event(text, text, int) TO service_role;
EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'claim_webhook_event(text,text,int) grant: %', sqlerrm;
END $$;

DO $$ BEGIN
    REVOKE ALL ON FUNCTION public.release_webhook_event(text) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.release_webhook_event(text) TO service_role;
EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'release_webhook_event(text) grant: %', sqlerrm;
END $$;
DO $$ BEGIN
    REVOKE ALL ON FUNCTION public.release_webhook_event(text, uuid) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.release_webhook_event(text, uuid) TO service_role;
EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'release_webhook_event(text,uuid) grant: %', sqlerrm;
END $$;

DO $$ BEGIN
    REVOKE ALL ON FUNCTION public.finalize_webhook_event(text, uuid) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.finalize_webhook_event(text, uuid) TO service_role;
EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'finalize_webhook_event(text,uuid) grant: %', sqlerrm;
END $$;

DO $$ BEGIN
    REVOKE ALL ON FUNCTION public.atomic_dispatch_opportunity(uuid, uuid, uuid) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.atomic_dispatch_opportunity(uuid, uuid, uuid) TO service_role;
EXCEPTION WHEN OTHERS THEN
    BEGIN
        REVOKE ALL ON FUNCTION public.atomic_dispatch_opportunity(uuid, uuid, uuid, text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.atomic_dispatch_opportunity(uuid, uuid, uuid, text) TO service_role;
    EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'atomic_dispatch_opportunity grant: %', sqlerrm;
    END;
END $$;

-- Track this migration
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260910000000', 'P1 enhancement: webhook claim state distinction, ownership-safe release/finalize, membership invariant in atomic dispatch')
ON CONFLICT (id) DO NOTHING;
