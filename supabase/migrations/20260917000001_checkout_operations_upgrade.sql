-- ═══════════════════════════════════════════════════════════════════════════
-- Checkout Operations UPGRADE — Security, Concurrency, Lifecycle
-- ═══════════════════════════════════════════════════════════════════════════
--
-- This migration UPGRADES the checkout_operations table created by
-- 20260917000000_checkout_operation_id_durable.sql to add:
--
-- 1. CONCURRENCY: Three partial unique indexes enforcing at most ONE
--    pending checkout per logical business key.
--
-- 2. SECURITY: REVOKE ALL from anon/authenticated on all checkout RPCs.
--    Grant service_role ONLY. SECURITY DEFINER functions that bypass RLS
--    must NOT be callable by anon/authenticated roles.
--
-- 3. LIFECYCLE: expire_checkout_operation and
--    get_checkout_operation_by_stripe_session RPCs.
--
-- 4. SCHEMA: Additional columns for Stripe correlation and audit.
--
-- 5. CONCURRENCY-SAFE get_or_create_checkout_operation:
--    EXCEPTION WHEN unique_violation handler for concurrent INSERT races.
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. Add missing columns to checkout_operations
-- ---------------------------------------------------------------------------
DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'checkout_operations'
      AND column_name = 'idempotency_key'
  ) THEN
    ALTER TABLE public.checkout_operations
      ADD COLUMN idempotency_key TEXT;
  END IF;
END $$;

DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'checkout_operations'
      AND column_name = 'amount_cents'
  ) THEN
    ALTER TABLE public.checkout_operations
      ADD COLUMN amount_cents INTEGER NOT NULL DEFAULT 0;
  END IF;
END $$;

DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'checkout_operations'
      AND column_name = 'currency'
  ) THEN
    ALTER TABLE public.checkout_operations
      ADD COLUMN currency TEXT NOT NULL DEFAULT 'USD';
  END IF;
END $$;

DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'checkout_operations'
      AND column_name = 'result'
  ) THEN
    ALTER TABLE public.checkout_operations
      ADD COLUMN result JSONB NOT NULL DEFAULT '{}'::JSONB;
  END IF;
END $$;

DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'checkout_operations'
      AND column_name = 'completed_at'
  ) THEN
    ALTER TABLE public.checkout_operations
      ADD COLUMN completed_at TIMESTAMPTZ;
  END IF;
END $$;

DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'checkout_operations'
      AND column_name = 'stripe_subscription_id'
  ) THEN
    ALTER TABLE public.checkout_operations
      ADD COLUMN stripe_subscription_id TEXT;
  END IF;
END $$;

DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'checkout_operations'
      AND column_name = 'stripe_payment_intent_id'
  ) THEN
    ALTER TABLE public.checkout_operations
      ADD COLUMN stripe_payment_intent_id TEXT;
  END IF;
END $$;

-- Backfill idempotency_key for existing rows
UPDATE public.checkout_operations
SET idempotency_key = 'co:' || product_type || ':' || company_id || ':' || checkout_operation_id::text
WHERE idempotency_key IS NULL;


-- ---------------------------------------------------------------------------
-- 2. Concurrency-Safe Partial Unique Indexes
-- ---------------------------------------------------------------------------
-- ONE pending buyer_disclosure checkout per (company_id, rfq_project_id)
CREATE UNIQUE INDEX IF NOT EXISTS co_buyer_disclosure_pending_uniq
  ON public.checkout_operations (company_id, rfq_project_id)
  WHERE product_type = 'buyer_disclosure' AND status = 'pending';

-- ONE pending buyer_pro checkout per company_id
CREATE UNIQUE INDEX IF NOT EXISTS co_buyer_pro_pending_uniq
  ON public.checkout_operations (company_id)
  WHERE product_type = 'buyer_pro' AND status = 'pending';

-- ONE pending supplier_membership checkout per (company_id, supplier_id)
CREATE UNIQUE INDEX IF NOT EXISTS co_supplier_membership_pending_uniq
  ON public.checkout_operations (company_id, supplier_id)
  WHERE product_type = 'supplier_membership' AND status = 'pending';

-- Additional lookup indexes
CREATE INDEX IF NOT EXISTS co_idempotency_idx
  ON public.checkout_operations (idempotency_key)
  WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS co_status_idx
  ON public.checkout_operations (status);


-- ---------------------------------------------------------------------------
-- 3. SECURITY: Revoke ALL from anon/authenticated, grant service_role ONLY
-- ---------------------------------------------------------------------------
-- Table grants
REVOKE ALL ON public.checkout_operations FROM anon, authenticated;
GRANT ALL ON public.checkout_operations TO service_role;

-- Function grants — all checkout RPCs are SECURITY DEFINER
-- and must ONLY be callable by the backend (service_role)
REVOKE ALL ON FUNCTION public.get_or_create_checkout_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.get_or_create_checkout_operation TO service_role;

REVOKE ALL ON FUNCTION public.update_checkout_operation_stripe_session FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.update_checkout_operation_stripe_session TO service_role;

REVOKE ALL ON FUNCTION public.complete_checkout_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.complete_checkout_operation TO service_role;

REVOKE ALL ON FUNCTION public.fail_checkout_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.fail_checkout_operation TO service_role;


-- ---------------------------------------------------------------------------
-- 4. Upgrade get_or_create_checkout_operation — concurrency-safe
-- ---------------------------------------------------------------------------
-- Same parameter signature as the original (p_checkout_operation_id, etc.)
-- to remain compatible with the Python checkout_operations.py code.
-- Added: EXCEPTION WHEN unique_violation for concurrent INSERT races.
CREATE OR REPLACE FUNCTION public.get_or_create_checkout_operation(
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

  -- Second: check for an existing pending operation with the same business key
  -- This uses the unique partial indexes defined above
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

-- Re-grant after function replacement (CREATE OR REPLACE resets grants)
REVOKE ALL ON FUNCTION public.get_or_create_checkout_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.get_or_create_checkout_operation TO service_role;


-- ---------------------------------------------------------------------------
-- 5. Upgrade complete_checkout_operation — JSONB return, idempotent
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.complete_checkout_operation(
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

REVOKE ALL ON FUNCTION public.complete_checkout_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.complete_checkout_operation TO service_role;


-- ---------------------------------------------------------------------------
-- 6. Upgrade fail_checkout_operation — JSONB return, idempotent
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.fail_checkout_operation(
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

REVOKE ALL ON FUNCTION public.fail_checkout_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.fail_checkout_operation TO service_role;


-- ---------------------------------------------------------------------------
-- 7. expire_checkout_operation — NEW RPC
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.expire_checkout_operation(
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
  SET status = 'expired', updated_at = NOW()
  WHERE checkout_operation_id = p_checkout_operation_id
    AND status = 'pending'
  RETURNING jsonb_build_object(
    'id', id,
    'checkout_operation_id', checkout_operation_id,
    'status', status,
    'expired', true
  ) INTO v_result;

  IF v_result IS NOT NULL THEN
    RETURN v_result;
  END IF;

  SELECT jsonb_build_object(
    'id', id,
    'checkout_operation_id', checkout_operation_id,
    'status', status,
    'expired', false,
    'reason', CASE
      WHEN status = 'completed' THEN 'already_completed'
      WHEN status = 'expired' THEN 'already_expired'
      WHEN status = 'failed' THEN 'already_failed'
      ELSE 'not_pending:' || status::text
    END
  ) INTO v_result
  FROM checkout_operations
  WHERE checkout_operation_id = p_checkout_operation_id;

  RETURN COALESCE(v_result, jsonb_build_object('expired', false, 'reason', 'not_found'));
END;
$$;

REVOKE ALL ON FUNCTION public.expire_checkout_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.expire_checkout_operation TO service_role;


-- ---------------------------------------------------------------------------
-- 8. get_checkout_operation_by_stripe_session — NEW RPC
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.get_checkout_operation_by_stripe_session(
  p_stripe_checkout_session_id TEXT
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = PUBLIC
STABLE
AS $$
DECLARE
  v_result JSONB;
BEGIN
  SELECT jsonb_build_object(
    'id', op.id,
    'checkout_operation_id', op.checkout_operation_id,
    'status', op.status,
    'product_type', op.product_type,
    'company_id', op.company_id,
    'user_id', op.user_id,
    'rfq_project_id', op.rfq_project_id,
    'supplier_id', op.supplier_id,
    'stripe_checkout_session_id', op.stripe_checkout_session_id,
    'stripe_customer_id', op.stripe_customer_id,
    'idempotency_key', op.idempotency_key,
    'amount_cents', op.amount_cents,
    'currency', op.currency,
    'result', op.result,
    'created_at', op.created_at
  ) INTO v_result
  FROM checkout_operations op
  WHERE op.stripe_checkout_session_id = p_stripe_checkout_session_id
  LIMIT 1;

  RETURN COALESCE(v_result, jsonb_build_object('found', false));
END;
$$;

REVOKE ALL ON FUNCTION public.get_checkout_operation_by_stripe_session FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.get_checkout_operation_by_stripe_session TO service_role;


-- ---------------------------------------------------------------------------
-- 9. Upgrade update_checkout_operation_stripe_session — JSONB return
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.update_checkout_operation_stripe_session(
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

REVOKE ALL ON FUNCTION public.update_checkout_operation_stripe_session FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.update_checkout_operation_stripe_session TO service_role;


-- ---------------------------------------------------------------------------
-- 10. Update RLS policies
-- ---------------------------------------------------------------------------
-- Drop the old JWT-claim-based policy (does not work with service_role)
DROP POLICY IF EXISTS checkout_operations_company_isolation ON public.checkout_operations;
DROP POLICY IF EXISTS checkout_operations_service_role ON public.checkout_operations;

-- Staff can do everything
CREATE POLICY "co_staff_all" ON public.checkout_operations
  FOR ALL USING (private.is_muju_staff())
  WITH CHECK (private.is_muju_staff());

-- Company users can read their own company's operations
CREATE POLICY "co_company_read" ON public.checkout_operations
  FOR SELECT USING (
    private.is_muju_staff()
    OR company_id = (SELECT company_id FROM public.users WHERE id = auth.uid())
  );


-- ---------------------------------------------------------------------------
-- 11. Track migration
-- ---------------------------------------------------------------------------
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260917000001', 'Checkout operations upgrade: partial unique indexes for concurrency, REVOKE anon/authenticated grants, add expire + lookup RPCs, upgrade existing RPCs to JSONB returns')
ON CONFLICT (id) DO NOTHING;
