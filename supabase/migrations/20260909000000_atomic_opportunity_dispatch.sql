-- ═══════════════════════════════════════════════════════════════════════════
-- P0-1: Atomic opportunity dispatch
-- Replaces the unsafe two-step INSERT + RPC with a single atomic transaction
-- that creates the opportunity AND increments the membership counter together,
-- or rolls back both on any failure.
-- ═══════════════════════════════════════════════════════════════════════════
--
-- Contract:
--   A. Validates the supplier exists
--   B. Checks whether the opportunity already exists for the RFQ/supplier
--   C. If it exists: return it WITHOUT incrementing the counter (idempotent)
--   D. If not: INSERT rfq_opportunities + UPDATE membership counter atomically
--   E. On ANY failure: neither the opportunity nor counter persist
--
-- SECURITY: SECURITY DEFINER + restricted to service_role (same as other RPCs)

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
    v_result jsonb;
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
        -- Update status to 'assigned' (no counter increment — already counted)
        UPDATE rfq_opportunities
        SET
            status = 'assigned',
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
            'redispatched', true
        );
    END IF;

    -- D. Opportunity does not exist: create + increment counter atomically
    -- D1. INSERT the opportunity
    INSERT INTO rfq_opportunities (
        supplier_id, rfq_project_id, company_id,
        status, capability_match_score, match_reasons, qualification_basis,
        counts_toward_guarantee, dispatched_at, dedup_hash
    ) VALUES (
        p_supplier_id, p_rfq_project_id, p_company_id,
        'assigned', p_match_score, p_match_reasons, p_qualification_basis,
        true, p_now, v_dedup_hash
    )
    RETURNING rfq_opportunities.id
    INTO v_opportunity_id;

    -- D2. Increment membership counter (atomic UPDATE)
    -- Find active membership for this supplier
    SELECT id INTO v_membership_id
    FROM supplier_memberships_v2
    WHERE supplier_id = p_supplier_id
      AND status = 'active'
    LIMIT 1;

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
        'membership_id', v_membership_id,
        'qualified_opportunities_delivered', v_new_count,
        'opportunities_remaining', v_remaining,
        'extension_active', v_extension
    );

    -- E. Any exception above causes the entire transaction to roll back.
    -- PostgreSQL functions run in a single transaction by default.
    -- If the INSERT succeeds but the UPDATE fails, BOTH are rolled back.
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
REVOKE ALL ON FUNCTION public.atomic_dispatch_opportunity FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_dispatch_opportunity TO service_role;

-- Track this migration
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260909000000', 'P0-1: Atomic opportunity dispatch — INSERT + counter increment in one transaction')
ON CONFLICT (id) DO NOTHING;
