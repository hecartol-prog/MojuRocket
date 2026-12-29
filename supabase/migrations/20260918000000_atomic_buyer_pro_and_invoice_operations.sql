-- ═══════════════════════════════════════════════════════════════════════════
-- P0-2: Atomic Buyer Pro Activation + P1-2: Invoice Operation Idempotency
-- ═══════════════════════════════════════════════════════════════════════════
--
-- P0-2: atomic_activate_buyer_pro RPC
--   Atomically transitions buyer_pro_subscriptions from checkout_pending → active.
--   Sets initial allowance = 50, disclosures_consumed = 0 ONLY on activation.
--   Duplicate webhook → idempotent (already active → no-op).
--   Payment recovery → does NOT reset allowance.
--   Renewal → resets allowance (separate path via renew_subscription).
--
-- P1-2: invoice_operations table + atomic_create_invoice RPC
--   Every invoice creation MUST have a durable invoice_operation_id.
--   The Stripe idempotency key is derived from this operation ID.
--   Retries reuse the same operation ID → same Stripe idempotency key → no duplicate.
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. atomic_activate_buyer_pro RPC
-- ---------------------------------------------------------------------------
-- Atomically transitions buyer_pro_subscriptions: checkout_pending → active.
-- Sets initial 50-disclosure allowance ONLY on first activation.
-- If already active, returns idempotently WITHOUT resetting allowance.
CREATE OR REPLACE FUNCTION public.atomic_activate_buyer_pro(
  p_subscription_id UUID,
  p_stripe_customer_id TEXT DEFAULT NULL,
  p_stripe_subscription_id TEXT DEFAULT NULL,
  p_current_period_start TIMESTAMPTZ DEFAULT NULL,
  p_current_period_end TIMESTAMPTZ DEFAULT NULL,
  p_disclosure_allowance INTEGER DEFAULT 50,
  p_now TIMESTAMPTZ DEFAULT NOW()
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = PUBLIC
AS $$
DECLARE
  v_result JSONB;
  v_company_id UUID;
  v_user_id UUID;
  v_period_start TIMESTAMPTZ;
  v_period_end TIMESTAMPTZ;
BEGIN
  -- Atomic conditional UPDATE: checkout_pending → active
  -- This sets allowance=50 and consumed=0 ONLY on the pending→active transition
  -- If already active (duplicate webhook), 0 rows match → idempotent
  v_period_start := COALESCE(p_current_period_start, p_now);
  v_period_end := COALESCE(p_current_period_end, p_now + INTERVAL '365 days');

  UPDATE buyer_pro_subscriptions
  SET
    status = 'active',
    started_at = v_period_start,
    current_period_start = v_period_start,
    current_period_end = v_period_end,
    expires_at = v_period_end,
    stripe_customer_id = COALESCE(p_stripe_customer_id, stripe_customer_id),
    stripe_subscription_id = COALESCE(p_stripe_subscription_id, stripe_subscription_id),
    disclosure_allowance = p_disclosure_allowance,
    disclosures_consumed = 0,
    updated_at = p_now
  WHERE id = p_subscription_id
    AND status = 'checkout_pending'
  RETURNING
    company_id, user_id,
    jsonb_build_object(
      'id', id,
      'status', status,
      'company_id', company_id,
      'activated', true,
      'allowance', p_disclosure_allowance,
      'consumed', 0
    )
  INTO v_company_id, v_user_id, v_result;

  IF v_result IS NOT NULL THEN
    -- Record commercial transaction
    INSERT INTO commercial_transactions (
      tx_type, company_id, user_id, amount_cents, currency,
      stripe_checkout_session_id, status, metadata
    )
    SELECT
      'buyer_pro_subscription', v_company_id, v_user_id, 19900, 'USD',
      bps.stripe_checkout_session_id, 'paid',
      jsonb_build_object('action', 'buyer_pro_activated', 'allowance', p_disclosure_allowance)
    FROM buyer_pro_subscriptions bps
    WHERE bps.id = p_subscription_id
    ON CONFLICT DO NOTHING;

    RETURN v_result;
  END IF;

  -- Not in checkout_pending — check current state for idempotent return
  SELECT jsonb_build_object(
    'id', bps.id,
    'status', bps.status,
    'company_id', bps.company_id,
    'activated', false,
    'reason', CASE
      WHEN bps.status = 'active' THEN 'already_active'
      WHEN bps.status = 'cancelled' THEN 'subscription_cancelled'
      WHEN bps.status = 'expired' THEN 'subscription_expired'
      WHEN bps.status = 'past_due' THEN 'subscription_past_due'
      WHEN bps.status = 'payment_failed' THEN 'payment_failed'
      ELSE 'invalid_state:' || bps.status::text
    END,
    'allowance', bps.disclosure_allowance,
    'consumed', bps.disclosures_consumed
  ) INTO v_result
  FROM buyer_pro_subscriptions bps
  WHERE bps.id = p_subscription_id;

  RETURN COALESCE(v_result, jsonb_build_object('activated', false, 'reason', 'not_found'));
END;
$$;

REVOKE ALL ON FUNCTION public.atomic_activate_buyer_pro FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_activate_buyer_pro TO service_role;


-- ---------------------------------------------------------------------------
-- 2. atomic_renew_buyer_pro RPC
-- ---------------------------------------------------------------------------
-- Renews a Buyer Pro subscription (extends period, resets allowance).
-- Uses stripe_invoice_id for idempotency — same invoice cannot renew twice.
-- IMPORTANT: Renewal DOES reset allowance to 50 and consumed to 0.
-- This is the ONLY operation besides first activation that resets allowance.
CREATE OR REPLACE FUNCTION public.atomic_renew_buyer_pro(
  p_subscription_id UUID,
  p_stripe_invoice_id TEXT,
  p_duration_days INTEGER DEFAULT 365,
  p_disclosure_allowance INTEGER DEFAULT 50,
  p_now TIMESTAMPTZ DEFAULT NOW()
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = PUBLIC
AS $$
DECLARE
  v_current_period_end TIMESTAMPTZ;
  v_new_period_end TIMESTAMPTZ;
  v_effect_id UUID;
  v_result JSONB;
BEGIN
  -- Idempotency check: has this invoice already been processed?
  SELECT id INTO v_effect_id
  FROM buyer_pro_renewal_effects
  WHERE stripe_invoice_id = p_stripe_invoice_id
  LIMIT 1;

  IF v_effect_id IS NOT NULL THEN
    -- Already renewed for this invoice — idempotent
    SELECT jsonb_build_object(
      'renewed', false,
      'reason', 'already_renewed',
      'subscription_id', bps.id,
      'stripe_invoice_id', p_stripe_invoice_id,
      'current_period_end', bps.current_period_end,
      'allowance', bps.disclosure_allowance,
      'consumed', bps.disclosures_consumed
    ) INTO v_result
    FROM buyer_pro_subscriptions bps
    WHERE bps.id = p_subscription_id;

    RETURN COALESCE(v_result, jsonb_build_object('renewed', false, 'reason', 'already_renewed'));
  END IF;

  -- Get current subscription state
  SELECT current_period_end
  INTO v_current_period_end
  FROM buyer_pro_subscriptions
  WHERE id = p_subscription_id
    AND status IN ('active', 'past_due');

  IF v_current_period_end IS NULL THEN
    SELECT jsonb_build_object(
      'renewed', false,
      'reason', CASE
        WHEN status = 'cancelled' THEN 'subscription_cancelled'
        WHEN status = 'expired' THEN 'subscription_expired'
        WHEN status = 'checkout_pending' THEN 'checkout_pending'
        WHEN status = 'payment_failed' THEN 'payment_failed'
        ELSE 'not_active:' || status::text
      END
    ) INTO v_result
    FROM buyer_pro_subscriptions WHERE id = p_subscription_id;

    RETURN COALESCE(v_result, jsonb_build_object('renewed', false, 'reason', 'not_found'));
  END IF;

  -- Compute new period end
  v_new_period_end := GREATEST(v_current_period_end, p_now) + MAKE_INTERVAL(days => p_duration_days);

  -- Record the renewal effect FIRST (idempotency guarantee)
  INSERT INTO buyer_pro_renewal_effects (
    subscription_id, stripe_invoice_id,
    previous_period_end, new_period_end
  ) VALUES (
    p_subscription_id, p_stripe_invoice_id,
    v_current_period_end, v_new_period_end
  ) RETURNING id INTO v_effect_id;

  -- Update the subscription
  UPDATE buyer_pro_subscriptions
  SET
    current_period_end = v_new_period_end,
    expires_at = v_new_period_end,
    cancel_at_period_end = false,
    status = CASE WHEN status = 'past_due' THEN 'active' ELSE status END,
    disclosure_allowance = p_disclosure_allowance,
    disclosures_consumed = 0,
    updated_at = p_now
  WHERE id = p_subscription_id
    AND status IN ('active', 'past_due');

  RETURN jsonb_build_object(
    'renewed', true,
    'subscription_id', p_subscription_id,
    'previous_period_end', v_current_period_end,
    'new_period_end', v_new_period_end,
    'stripe_invoice_id', p_stripe_invoice_id,
    'effect_id', v_effect_id,
    'allowance', p_disclosure_allowance,
    'consumed', 0
  );

EXCEPTION
  WHEN unique_violation THEN
    -- Concurrent renewal — idempotent
    SELECT jsonb_build_object(
      'renewed', false,
      'reason', 'concurrent_duplicate_resolved',
      'subscription_id', bps.id,
      'stripe_invoice_id', p_stripe_invoice_id,
      'current_period_end', bps.current_period_end,
      'allowance', bps.disclosure_allowance,
      'consumed', bps.disclosures_consumed
    ) INTO v_result
    FROM buyer_pro_subscriptions bps
    WHERE bps.id = p_subscription_id;

    RETURN COALESCE(v_result, jsonb_build_object('renewed', false, 'reason', 'concurrent_duplicate_resolved'));
END;
$$;

REVOKE ALL ON FUNCTION public.atomic_renew_buyer_pro FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_renew_buyer_pro TO service_role;


-- ---------------------------------------------------------------------------
-- 3. Buyer Pro Renewal Effects Table (idempotency guarantee)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.buyer_pro_renewal_effects (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  subscription_id UUID NOT NULL REFERENCES public.buyer_pro_subscriptions(id) ON DELETE CASCADE,
  stripe_invoice_id TEXT NOT NULL,

  -- What was renewed
  previous_period_end TIMESTAMPTZ NOT NULL,
  new_period_end TIMESTAMPTZ NOT NULL,

  -- Audit
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- THE KEY CONSTRAINT: one renewal per Stripe invoice
CREATE UNIQUE INDEX IF NOT EXISTS bpre_stripe_invoice_uniq
  ON public.buyer_pro_renewal_effects (stripe_invoice_id);

CREATE INDEX IF NOT EXISTS bpre_subscription_idx
  ON public.buyer_pro_renewal_effects (subscription_id);

-- RLS
ALTER TABLE public.buyer_pro_renewal_effects ENABLE ROW LEVEL SECURITY;

CREATE POLICY "bpre_staff_all" ON public.buyer_pro_renewal_effects
  FOR ALL USING (private.is_muju_staff())
  WITH CHECK (private.is_muju_staff());


-- ---------------------------------------------------------------------------
-- 4. Invoice Operations Table (durable invoice identity)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.invoice_operations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id UUID NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
  user_id UUID REFERENCES public.users(id) ON DELETE SET NULL,

  -- The durable invoice operation identity
  invoice_operation_id UUID NOT NULL UNIQUE,

  -- Stripe correlation
  stripe_invoice_id TEXT,
  stripe_customer_id TEXT,

  -- Invoice details
  amount_cents INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'USD',
  description TEXT NOT NULL DEFAULT '',

  -- Status
  status TEXT NOT NULL DEFAULT 'pending',  -- pending, created, failed

  -- Idempotency key derived from operation ID
  idempotency_key TEXT NOT NULL,

  -- Metadata
  metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS io_company_idx
  ON public.invoice_operations (company_id);

CREATE INDEX IF NOT EXISTS io_stripe_invoice_idx
  ON public.invoice_operations (stripe_invoice_id)
  WHERE stripe_invoice_id IS NOT NULL;

-- RLS
ALTER TABLE public.invoice_operations ENABLE ROW LEVEL SECURITY;

CREATE POLICY "io_staff_all" ON public.invoice_operations
  FOR ALL USING (private.is_muju_staff())
  WITH CHECK (private.is_muju_staff());

CREATE POLICY "io_company_read" ON public.invoice_operations
  FOR SELECT USING (
    private.is_muju_staff()
    OR company_id = (SELECT company_id FROM public.users WHERE id = auth.uid())
  );


-- ---------------------------------------------------------------------------
-- 5. atomic_create_invoice_operation RPC
-- ---------------------------------------------------------------------------
-- Creates or returns an existing invoice operation. The caller MUST provide
-- an invoice_operation_id. If one already exists with the same ID, it is
-- returned idempotently. This prevents duplicate invoices on retry.
CREATE OR REPLACE FUNCTION public.atomic_create_invoice_operation(
  p_invoice_operation_id UUID,
  p_company_id UUID,
  p_user_id UUID DEFAULT NULL,
  p_amount_cents INTEGER,
  p_currency TEXT DEFAULT 'USD',
  p_description TEXT DEFAULT '',
  p_metadata JSONB DEFAULT '{}'::JSONB
)
RETURNS JSONB
LANGUAGE PLPGSQL
SECURITY DEFINER
SET search_path = PUBLIC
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

REVOKE ALL ON FUNCTION public.atomic_create_invoice_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_create_invoice_operation TO service_role;


-- ---------------------------------------------------------------------------
-- 6. complete_invoice_operation RPC
-- ---------------------------------------------------------------------------
-- Marks an invoice operation as created and records the Stripe invoice ID.
CREATE OR REPLACE FUNCTION public.complete_invoice_operation(
  p_invoice_operation_id UUID,
  p_stripe_invoice_id TEXT,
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
  UPDATE invoice_operations
  SET
    status = 'created',
    stripe_invoice_id = p_stripe_invoice_id,
    stripe_customer_id = COALESCE(p_stripe_customer_id, stripe_customer_id),
    updated_at = NOW()
  WHERE invoice_operation_id = p_invoice_operation_id
    AND status = 'pending'
  RETURNING jsonb_build_object(
    'id', id,
    'invoice_operation_id', invoice_operation_id,
    'status', status,
    'stripe_invoice_id', stripe_invoice_id,
    'completed', true
  ) INTO v_result;

  IF v_result IS NOT NULL THEN
    RETURN v_result;
  END IF;

  -- Already created or failed
  SELECT jsonb_build_object(
    'id', id,
    'invoice_operation_id', invoice_operation_id,
    'status', status,
    'completed', false,
    'reason', CASE
      WHEN status = 'created' THEN 'already_created'
      WHEN status = 'failed' THEN 'failed'
      ELSE status
    END
  ) INTO v_result
  FROM invoice_operations
  WHERE invoice_operation_id = p_invoice_operation_id;

  RETURN COALESCE(v_result, jsonb_build_object('completed', false, 'reason', 'not_found'));
END;
$$;

REVOKE ALL ON FUNCTION public.complete_invoice_operation FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.complete_invoice_operation TO service_role;


-- ---------------------------------------------------------------------------
-- 7. Track migration
-- ---------------------------------------------------------------------------
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260918000000', 'Atomic Buyer Pro activation + renewal idempotency effects table + invoice operations with durable identity')
ON CONFLICT (id) DO NOTHING;
