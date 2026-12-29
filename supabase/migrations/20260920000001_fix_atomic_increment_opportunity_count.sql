-- ═══════════════════════════════════════════════════════════════════════════
-- P0-3 FIX: Resolve ambiguous column reference in atomic_increment_opportunity_count
-- Root cause: RETURNS TABLE column names shadow supplier_memberships_v2 column names
-- Fix: Table-qualify all column references in SET and WHERE clauses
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
    -- All column references are table-qualified to avoid ambiguity with RETURN TABLE columns
    UPDATE supplier_memberships_v2
    SET
        qualified_opportunities_delivered = supplier_memberships_v2.qualified_opportunities_delivered + 1,
        opportunities_remaining = GREATEST(0, p_guarantee_target - (supplier_memberships_v2.qualified_opportunities_delivered + 1)),
        extension_active = (supplier_memberships_v2.qualified_opportunities_delivered + 1) < p_guarantee_target,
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

REVOKE ALL ON FUNCTION public.atomic_increment_opportunity_count FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_increment_opportunity_count TO service_role;

INSERT INTO public.schema_migrations (id, description)
VALUES ('20260920000001', 'P0-3 fix: resolve ambiguous column reference in atomic_increment_opportunity_count')
ON CONFLICT (id) DO NOTHING;
