-- Forward-only cleanup for RPC overloads left by historical signature upgrades.
--
-- Do not use CASCADE: an unexpected dependency must fail this migration rather
-- than silently remove a live database object. Current signatures are asserted
-- after the obsolete overloads are removed.

DROP FUNCTION IF EXISTS public.claim_webhook_event(text, text);
DROP FUNCTION IF EXISTS public.release_webhook_event(text);
DROP FUNCTION IF EXISTS public.finalize_webhook_event(text, jsonb);
DROP FUNCTION IF EXISTS public.atomic_consume_buyer_pro_disclosure(
  uuid, uuid, uuid, uuid, text, jsonb
);
DROP FUNCTION IF EXISTS public.reset_buyer_pro_allowance(uuid, integer);

-- 20260917000001 attempted to change these return types with CREATE OR
-- REPLACE. PostgreSQL rejects return-type changes unless the old function is
-- dropped first. Recreate the intended JSONB contracts forward-only.
DROP FUNCTION IF EXISTS public.get_or_create_checkout_operation(
  uuid, text, uuid, uuid, uuid, uuid
);
DROP FUNCTION IF EXISTS public.update_checkout_operation_stripe_session(
  uuid, text, text
);
DROP FUNCTION IF EXISTS public.complete_checkout_operation(uuid);
DROP FUNCTION IF EXISTS public.fail_checkout_operation(uuid);

-- Restore the canonical JSONB contracts from 20260917000001. Production may
-- still have TABLE/boolean return types if CREATE OR REPLACE could not change
-- them; DROP above makes this recreation possible. Do not invent a second body.
CREATE FUNCTION public.get_or_create_checkout_operation(
  p_checkout_operation_id UUID,
  p_product_type TEXT,
  p_company_id UUID,
  p_user_id UUID,
  p_rfq_project_id UUID DEFAULT NULL,
  p_supplier_id UUID DEFAULT NULL
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = PUBLIC
AS $$
DECLARE
  v_id UUID;
  v_existing_id UUID;
  v_result JSONB;
BEGIN
  -- First: check for an existing operation with the provided checkout_operation_id
  SELECT id INTO v_existing_id
  FROM checkout_operations
  WHERE checkout_operation_id = p_checkout_operation_id
  LIMIT 1;

  IF v_existing_id IS NOT NULL THEN
    SELECT jsonb_build_object(
      'id', op.id,
      'checkout_operation_id', op.checkout_operation_id,
      'status', op.status,
      'product_type', op.product_type,
      'company_id', op.company_id,
      'rfq_project_id', op.rfq_project_id,
      'supplier_id', op.supplier_id,
      'stripe_checkout_session_id', op.stripe_checkout_session_id,
      'idempotency_key', op.idempotency_key,
      'reused_existing', true
    ) INTO v_result
    FROM checkout_operations op
    WHERE op.id = v_existing_id;

    RETURN v_result;
  END IF;

  -- Second: check for an existing pending operation with the same business key.
  -- buyer_pro is company-scoped: a pending checkout is reused on retry.
  SELECT id INTO v_existing_id
  FROM checkout_operations
  WHERE company_id = p_company_id
    AND product_type = p_product_type
    AND status = 'pending'
    AND (
      (p_product_type = 'buyer_disclosure' AND rfq_project_id = p_rfq_project_id)
      OR (p_product_type = 'buyer_pro')
      OR (p_product_type = 'supplier_membership' AND supplier_id = p_supplier_id)
    )
  LIMIT 1;

  IF v_existing_id IS NOT NULL THEN
    SELECT jsonb_build_object(
      'id', op.id,
      'checkout_operation_id', op.checkout_operation_id,
      'status', op.status,
      'product_type', op.product_type,
      'company_id', op.company_id,
      'rfq_project_id', op.rfq_project_id,
      'supplier_id', op.supplier_id,
      'stripe_checkout_session_id', op.stripe_checkout_session_id,
      'idempotency_key', op.idempotency_key,
      'reused_existing', true
    ) INTO v_result
    FROM checkout_operations op
    WHERE op.id = v_existing_id;

    RETURN v_result;
  END IF;

  -- No existing pending operation — create one
  INSERT INTO checkout_operations (
    checkout_operation_id, product_type, company_id, user_id,
    rfq_project_id, supplier_id, status,
    idempotency_key
  ) VALUES (
    p_checkout_operation_id, p_product_type, p_company_id, p_user_id,
    p_rfq_project_id, p_supplier_id, 'pending',
    'co:' || p_product_type || ':' || p_company_id || ':' || p_checkout_operation_id::text
  ) RETURNING id INTO v_id;

  SELECT jsonb_build_object(
    'id', op.id,
    'checkout_operation_id', op.checkout_operation_id,
    'status', op.status,
    'product_type', op.product_type,
    'company_id', op.company_id,
    'rfq_project_id', op.rfq_project_id,
    'supplier_id', op.supplier_id,
    'stripe_checkout_session_id', op.stripe_checkout_session_id,
    'idempotency_key', op.idempotency_key,
    'reused_existing', false
  ) INTO v_result
  FROM checkout_operations op
  WHERE op.id = v_id;

  RETURN v_result;

EXCEPTION
  WHEN unique_violation THEN
    -- Concurrent insert race — the partial unique index caught a duplicate
    -- Return the existing pending operation
    SELECT jsonb_build_object(
      'id', op.id,
      'checkout_operation_id', op.checkout_operation_id,
      'status', op.status,
      'product_type', op.product_type,
      'company_id', op.company_id,
      'rfq_project_id', op.rfq_project_id,
      'supplier_id', op.supplier_id,
      'stripe_checkout_session_id', op.stripe_checkout_session_id,
      'idempotency_key', op.idempotency_key,
      'reused_existing', true,
      'concurrent_create_resolved', true
    ) INTO v_result
    FROM checkout_operations op
    WHERE op.company_id = p_company_id
      AND op.product_type = p_product_type
      AND op.status = 'pending'
      AND (
        (p_product_type = 'buyer_disclosure' AND op.rfq_project_id = p_rfq_project_id)
        OR (p_product_type = 'buyer_pro')
        OR (p_product_type = 'supplier_membership' AND op.supplier_id = p_supplier_id)
      )
    LIMIT 1;

    RETURN COALESCE(v_result, jsonb_build_object('error', 'concurrent_create_failed'));
END;
$$;

CREATE FUNCTION public.update_checkout_operation_stripe_session(
  p_checkout_operation_id UUID,
  p_stripe_checkout_session_id TEXT,
  p_stripe_customer_id TEXT DEFAULT NULL
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = PUBLIC
AS $$
DECLARE
  v_result JSONB;
BEGIN
  UPDATE checkout_operations
  SET stripe_checkout_session_id = p_stripe_checkout_session_id,
      stripe_customer_id = COALESCE(p_stripe_customer_id, stripe_customer_id),
      updated_at = NOW()
  WHERE checkout_operation_id = p_checkout_operation_id
    AND status = 'pending'
  RETURNING jsonb_build_object(
    'id', id,
    'checkout_operation_id', checkout_operation_id,
    'status', status,
    'stripe_checkout_session_id', stripe_checkout_session_id,
    'updated', true
  ) INTO v_result;

  IF v_result IS NOT NULL THEN
    RETURN v_result;
  END IF;

  SELECT jsonb_build_object(
    'id', id,
    'checkout_operation_id', checkout_operation_id,
    'status', status,
    'updated', false,
    'reason', CASE
      WHEN status = 'completed' THEN 'already_completed'
      WHEN status = 'expired' THEN 'already_expired'
      WHEN status = 'failed' THEN 'already_failed'
      ELSE 'not_pending:' || status::text
    END
  ) INTO v_result
  FROM checkout_operations
  WHERE checkout_operation_id = p_checkout_operation_id;

  RETURN COALESCE(v_result, jsonb_build_object('updated', false, 'reason', 'not_found'));
END;
$$;

CREATE FUNCTION public.complete_checkout_operation(
  p_checkout_operation_id UUID
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = PUBLIC
AS $$
DECLARE
  v_result JSONB;
BEGIN
  -- Atomic conditional UPDATE: only pending → completed
  UPDATE checkout_operations
  SET status = 'completed',
      completed_at = NOW(),
      updated_at = NOW()
  WHERE checkout_operation_id = p_checkout_operation_id
    AND status = 'pending'
  RETURNING jsonb_build_object(
    'id', id,
    'checkout_operation_id', checkout_operation_id,
    'status', status,
    'product_type', product_type,
    'company_id', company_id,
    'completed', true
  ) INTO v_result;

  IF v_result IS NOT NULL THEN
    RETURN v_result;
  END IF;

  -- Check for already completed (idempotent)
  SELECT jsonb_build_object(
    'id', id,
    'checkout_operation_id', checkout_operation_id,
    'status', status,
    'product_type', product_type,
    'company_id', company_id,
    'completed', false,
    'reason', CASE
      WHEN status = 'completed' THEN 'already_completed'
      WHEN status = 'expired' THEN 'already_expired'
      WHEN status = 'failed' THEN 'already_failed'
      ELSE 'not_pending:' || status::text
    END
  ) INTO v_result
  FROM checkout_operations
  WHERE checkout_operation_id = p_checkout_operation_id;

  RETURN COALESCE(v_result, jsonb_build_object('completed', false, 'reason', 'not_found'));
END;
$$;

CREATE FUNCTION public.fail_checkout_operation(
  p_checkout_operation_id UUID
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = PUBLIC
AS $$
DECLARE
  v_result JSONB;
BEGIN
  UPDATE checkout_operations
  SET status = 'failed', updated_at = NOW()
  WHERE checkout_operation_id = p_checkout_operation_id
    AND status = 'pending'
  RETURNING jsonb_build_object(
    'id', id,
    'checkout_operation_id', checkout_operation_id,
    'status', status,
    'failed', true
  ) INTO v_result;

  IF v_result IS NOT NULL THEN
    RETURN v_result;
  END IF;

  SELECT jsonb_build_object(
    'id', id,
    'checkout_operation_id', checkout_operation_id,
    'status', status,
    'failed', false,
    'reason', CASE
      WHEN status = 'completed' THEN 'already_completed'
      WHEN status = 'expired' THEN 'already_expired'
      WHEN status = 'failed' THEN 'already_failed'
      ELSE 'not_pending:' || status::text
    END
  ) INTO v_result
  FROM checkout_operations
  WHERE checkout_operation_id = p_checkout_operation_id;

  RETURN COALESCE(v_result, jsonb_build_object('failed', false, 'reason', 'not_found'));
END;
$$;

REVOKE ALL ON FUNCTION public.get_or_create_checkout_operation(
  uuid, text, uuid, uuid, uuid, uuid
) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.update_checkout_operation_stripe_session(
  uuid, text, text
) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.complete_checkout_operation(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.fail_checkout_operation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.get_or_create_checkout_operation(
  uuid, text, uuid, uuid, uuid, uuid
) TO service_role;
GRANT EXECUTE ON FUNCTION public.update_checkout_operation_stripe_session(
  uuid, text, text
) TO service_role;
GRANT EXECUTE ON FUNCTION public.complete_checkout_operation(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.fail_checkout_operation(uuid) TO service_role;

DO $$
BEGIN
  IF to_regprocedure('public.claim_webhook_event(text,text,integer)') IS NULL THEN
    RAISE EXCEPTION 'Required claim_webhook_event(text,text,integer) is missing';
  END IF;
  IF to_regprocedure('public.release_webhook_event(text,uuid)') IS NULL THEN
    RAISE EXCEPTION 'Required release_webhook_event(text,uuid) is missing';
  END IF;
  IF to_regprocedure('public.finalize_webhook_event(text,jsonb,uuid)') IS NULL THEN
    RAISE EXCEPTION 'Required finalize_webhook_event(text,jsonb,uuid) is missing';
  END IF;
  IF to_regprocedure(
    'public.atomic_consume_buyer_pro_disclosure(uuid,uuid,uuid,uuid,text,timestamp with time zone,jsonb)'
  ) IS NULL THEN
    RAISE EXCEPTION 'Required seven-argument Buyer Pro consumption RPC is missing';
  END IF;
  IF to_regprocedure('public.reset_buyer_pro_allowance(uuid,integer,text)') IS NULL THEN
    RAISE EXCEPTION 'Required reset_buyer_pro_allowance(uuid,integer,text) is missing';
  END IF;
  IF pg_get_function_result(
    'public.get_or_create_checkout_operation(uuid,text,uuid,uuid,uuid,uuid)'::regprocedure
  ) <> 'jsonb' THEN
    RAISE EXCEPTION 'get_or_create_checkout_operation must return jsonb';
  END IF;
  IF pg_get_function_result(
    'public.update_checkout_operation_stripe_session(uuid,text,text)'::regprocedure
  ) <> 'jsonb' THEN
    RAISE EXCEPTION 'update_checkout_operation_stripe_session must return jsonb';
  END IF;
  IF pg_get_function_result(
    'public.complete_checkout_operation(uuid)'::regprocedure
  ) <> 'jsonb' THEN
    RAISE EXCEPTION 'complete_checkout_operation must return jsonb';
  END IF;
  IF pg_get_function_result(
    'public.fail_checkout_operation(uuid)'::regprocedure
  ) <> 'jsonb' THEN
    RAISE EXCEPTION 'fail_checkout_operation must return jsonb';
  END IF;
END;
$$;

INSERT INTO public.schema_migrations (id, description)
VALUES (
  '20260923000000',
  'Remove obsolete webhook and Buyer Pro RPC overloads'
)
ON CONFLICT (id) DO UPDATE
SET description = EXCLUDED.description;
