-- ═══════════════════════════════════════════════════════════════════════════
-- P2 FIX: Add fail_invoice_operation RPC for durable invoice lifecycle
--
-- The invoice lifecycle requires:
--   atomic_create_invoice_operation → Stripe processing → complete_invoice_operation
--   OR on failure:                    fail_invoice_operation
--
-- Without this, a failed invoice operation remains 'pending' forever,
-- blocking idempotent retry of the same operation.
-- ═══════════════════════════════════════════════════════════════════════════

-- Prerequisite: invoice_operations table must exist
DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'invoice_operations'
    ) THEN
        RAISE EXCEPTION 'Prerequisite failed: invoice_operations table does not exist';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION public.fail_invoice_operation(
  p_invoice_operation_id UUID,
  p_reason TEXT DEFAULT NULL
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_result JSONB;
BEGIN
  -- Only transition pending → failed
  UPDATE invoice_operations
  SET
    status = 'failed',
    metadata = jsonb_set(
      COALESCE(metadata, '{}'::jsonb),
      '{failure_reason}',
      to_jsonb(COALESCE(p_reason, 'unknown'))
    ),
    updated_at = NOW()
  WHERE invoice_operation_id = p_invoice_operation_id
    AND status = 'pending'
  RETURNING jsonb_build_object(
    'id', id,
    'invoice_operation_id', invoice_operation_id,
    'status', status,
    'failed', true
  ) INTO v_result;

  IF v_result IS NOT NULL THEN
    RETURN v_result;
  END IF;

  -- Already in terminal state (created or failed)
  SELECT jsonb_build_object(
    'id', id,
    'invoice_operation_id', invoice_operation_id,
    'status', status,
    'failed', false,
    'reason', CASE
      WHEN status = 'created' THEN 'already_created'
      WHEN status = 'failed' THEN 'already_failed'
      ELSE status
    END
  ) INTO v_result
  FROM invoice_operations
  WHERE invoice_operation_id = p_invoice_operation_id;

  RETURN COALESCE(v_result, jsonb_build_object('failed', false, 'reason', 'not_found'));
END;
$$;

REVOKE ALL ON FUNCTION public.fail_invoice_operation(UUID, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.fail_invoice_operation(UUID, TEXT) TO service_role;

-- Also add a recovery RPC: get_invoice_operation_by_id for status checks
CREATE OR REPLACE FUNCTION public.get_invoice_operation_by_id(
  p_invoice_operation_id UUID
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_result JSONB;
BEGIN
  SELECT jsonb_build_object(
    'id', id,
    'invoice_operation_id', invoice_operation_id,
    'company_id', company_id,
    'user_id', user_id,
    'status', status,
    'stripe_invoice_id', stripe_invoice_id,
    'stripe_customer_id', stripe_customer_id,
    'amount_cents', amount_cents,
    'currency', currency,
    'description', description,
    'idempotency_key', idempotency_key,
    'metadata', metadata,
    'created_at', created_at,
    'updated_at', updated_at,
    'found', true
  ) INTO v_result
  FROM invoice_operations
  WHERE invoice_operation_id = p_invoice_operation_id;

  RETURN COALESCE(v_result, jsonb_build_object('found', false));
END;
$$;

REVOKE ALL ON FUNCTION public.get_invoice_operation_by_id(UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.get_invoice_operation_by_id(UUID) TO service_role;

INSERT INTO public.schema_migrations (id, description)
VALUES ('20260921000000', 'Add fail_invoice_operation + get_invoice_operation_by_id RPCs')
ON CONFLICT (id) DO NOTHING;
