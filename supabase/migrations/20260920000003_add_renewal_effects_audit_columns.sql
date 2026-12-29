-- ═══════════════════════════════════════════════════════════════════════════
-- P1-2 FIX: Add duration_days and disclosure_allowance to buyer_pro_renewal_effects
-- Root cause: Migration 20260918000000 created the table without these audit columns
--              even though atomic_renew_buyer_pro accepts them as parameters
-- Safety: Additive columns, nullable, no existing rows (0 rows in table)
-- ═══════════════════════════════════════════════════════════════════════════

-- Add audit columns
ALTER TABLE public.buyer_pro_renewal_effects
  ADD COLUMN IF NOT EXISTS duration_days INTEGER;

ALTER TABLE public.buyer_pro_renewal_effects
  ADD COLUMN IF NOT EXISTS disclosure_allowance INTEGER;

-- Update atomic_renew_buyer_pro to include these columns in the INSERT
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
  v_result JSONB;
  v_current_period_end TIMESTAMPTZ;
  v_new_period_end TIMESTAMPTZ;
  v_effect_id UUID;
BEGIN
  -- Idempotency: same stripe_invoice_id cannot renew twice
  SELECT stripe_invoice_id INTO v_result
  FROM buyer_pro_renewal_effects
  WHERE stripe_invoice_id = p_stripe_invoice_id;

  IF v_result IS NOT NULL THEN
    SELECT jsonb_build_object(
      'renewed', false,
      'reason', 'duplicate_stripe_invoice',
      'subscription_id', bps.id,
      'stripe_invoice_id', p_stripe_invoice_id,
      'current_period_end', bps.current_period_end,
      'allowance', bps.disclosure_allowance,
      'consumed', bps.disclosures_consumed
    ) INTO v_result
    FROM buyer_pro_subscriptions bps
    WHERE bps.id = p_subscription_id;

    RETURN COALESCE(v_result, jsonb_build_object('renewed', false, 'reason', 'duplicate_stripe_invoice'));
  END IF;

  -- Get current period end
  SELECT current_period_end INTO v_current_period_end
  FROM buyer_pro_subscriptions
  WHERE id = p_subscription_id
    AND status IN ('active', 'past_due');

  IF v_current_period_end IS NULL THEN
    RETURN jsonb_build_object('renewed', false, 'reason', 'no_active_subscription');
  END IF;

  v_new_period_end := v_current_period_end + (p_duration_days || ' days')::INTERVAL;

  -- Record the renewal effect (idempotency guarantee)
  INSERT INTO buyer_pro_renewal_effects (
    subscription_id, stripe_invoice_id,
    previous_period_end, new_period_end,
    duration_days, disclosure_allowance
  ) VALUES (
    p_subscription_id, p_stripe_invoice_id,
    v_current_period_end, v_new_period_end,
    p_duration_days, p_disclosure_allowance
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

INSERT INTO public.schema_migrations (id, description)
VALUES ('20260920000003', 'P1-2 fix: add duration_days and disclosure_allowance to buyer_pro_renewal_effects + update atomic_renew_buyer_pro')
ON CONFLICT (id) DO NOTHING;
