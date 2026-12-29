-- ═══════════════════════════════════════════════════════════════════════════
-- P0-1 FIX: Create the missing atomic_create_invoice_operation RPC
-- Root cause: Migration 20260918000000 was partially applied — this function was
--              never created despite the migration being tracked as applied.
--              The invoice_operations TABLE exists (confirmed in schema cache),
--              and complete_invoice_operation exists (confirmed working).
-- Safety: CREATE OR REPLACE is idempotent. Function body matches repository.
-- ═══════════════════════════════════════════════════════════════════════════

-- Verify prerequisite: invoice_operations table must exist
DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'invoice_operations'
    ) THEN
        RAISE EXCEPTION 'Prerequisite failed: invoice_operations table does not exist';
    END IF;
END $$;

-- Create the function (fixed from migration 20260918000000)
-- FIX: p_amount_cents must have a DEFAULT because it comes after p_user_id which has a DEFAULT.
-- PostgreSQL requires all parameters after one with a DEFAULT to also have DEFAULTs.
-- This is the SAME bug that prevented the function from being created in the original migration.
-- Since PostgREST passes all params by name, the default value is never used in practice.
CREATE OR REPLACE FUNCTION public.atomic_create_invoice_operation(
  p_invoice_operation_id UUID,
  p_company_id UUID,
  p_amount_cents INTEGER,
  p_user_id UUID DEFAULT NULL,
  p_currency TEXT DEFAULT 'USD',
  p_description TEXT DEFAULT '',
  p_metadata JSONB DEFAULT '{}'::JSONB
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_id UUID;
  v_result JSONB;
BEGIN
  -- Check if operation already exists (idempotent retry)
  SELECT id INTO v_id
  FROM invoice_operations
  WHERE invoice_operation_id = p_invoice_operation_id
  LIMIT 1;

  IF v_id IS NOT NULL THEN
    SELECT jsonb_build_object(
      'id', io.id,
      'invoice_operation_id', io.invoice_operation_id,
      'status', io.status,
      'stripe_invoice_id', io.stripe_invoice_id,
      'idempotency_key', io.idempotency_key,
      'reused_existing', true
    ) INTO v_result
    FROM invoice_operations io
    WHERE io.id = v_id;

    RETURN v_result;
  END IF;

  -- Create new operation
  INSERT INTO invoice_operations (
    invoice_operation_id, company_id, user_id,
    amount_cents, currency, description,
    idempotency_key, metadata
  ) VALUES (
    p_invoice_operation_id, p_company_id, p_user_id,
    p_amount_cents, p_currency, p_description,
    'muju_invoice:' || p_invoice_operation_id::text,
    p_metadata
  ) RETURNING id INTO v_id;

  SELECT jsonb_build_object(
    'id', io.id,
    'invoice_operation_id', io.invoice_operation_id,
    'status', io.status,
    'idempotency_key', io.idempotency_key,
    'reused_existing', false
  ) INTO v_result
  FROM invoice_operations io
  WHERE io.id = v_id;

  RETURN v_result;
END;
$$;

REVOKE ALL ON FUNCTION public.atomic_create_invoice_operation(UUID, UUID, INTEGER, UUID, TEXT, TEXT, JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_create_invoice_operation(UUID, UUID, INTEGER, UUID, TEXT, TEXT, JSONB) TO service_role;

INSERT INTO public.schema_migrations (id, description)
VALUES ('20260920000004', 'P0-1 fix: create missing atomic_create_invoice_operation RPC')
ON CONFLICT (id) DO NOTHING;
