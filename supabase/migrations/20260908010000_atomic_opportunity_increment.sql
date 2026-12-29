-- ═══════════════════════════════════════════════════════════════════════════
-- P0 Fix: Atomic membership opportunity counter increment
-- Replaces the read-then-write race in _increment_membership_opportunity_count
-- with a single atomic UPDATE ... SET count = count + 1.
-- ═══════════════════════════════════════════════════════════════════════════

CREATE OR REPLACE FUNCTION public.atomic_increment_opportunity_count(
    p_membership_id uuid,
    p_guarantee_target int DEFAULT 10
)
RETURNS TABLE (
    qualified_opportunities_delivered int,
    opportunities_remaining int,
    extension_active boolean
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_new_count int;
    v_remaining int;
    v_extension boolean;
BEGIN
    -- Atomic increment — single statement, no race window
    UPDATE supplier_memberships_v2
    SET
        qualified_opportunities_delivered = qualified_opportunities_delivered + 1,
        opportunities_remaining = GREATEST(0, p_guarantee_target - (qualified_opportunities_delivered + 1)),
        extension_active = (qualified_opportunities_delivered + 1) < p_guarantee_target,
        updated_at = now()
    WHERE id = p_membership_id
    RETURNING
        supplier_memberships_v2.qualified_opportunities_delivered,
        supplier_memberships_v2.opportunities_remaining,
        supplier_memberships_v2.extension_active
    INTO v_new_count, v_remaining, v_extension;

    RETURN QUERY SELECT v_new_count, v_remaining, v_extension;
END;
$$;

-- Security: Restrict execution to service_role only (same pattern as delete_rfq_cascade)
REVOKE ALL ON FUNCTION public.atomic_increment_opportunity_count FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_increment_opportunity_count TO service_role;

-- Track this migration
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260908010000', 'P0 Fix: Atomic opportunity counter RPC + security grant')
ON CONFLICT (id) DO NOTHING;
