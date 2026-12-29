-- Commercial integrity remediation: atomic entitlements, canonical quote/match
-- compatibility, counter decrement, and analysis concurrency.

ALTER TYPE public.buyer_pro_status ADD VALUE IF NOT EXISTS 'refunded';

-- The FK uses ON DELETE SET NULL, so the column must also permit NULL.
ALTER TABLE public.disclosure_payments
  ALTER COLUMN user_id DROP NOT NULL;

-- Remove historical duplicate Buyer Pro transaction rows before enforcing the
-- business identity. The atomic activation RPC is the sole writer going forward.
DELETE FROM public.commercial_transactions newer
USING public.commercial_transactions older
WHERE newer.tx_type = 'buyer_pro_subscription'
  AND older.tx_type = 'buyer_pro_subscription'
  AND newer.stripe_checkout_session_id IS NOT NULL
  AND newer.stripe_checkout_session_id = older.stripe_checkout_session_id
  AND (
    newer.created_at > older.created_at
    OR (newer.created_at = older.created_at AND newer.id > older.id)
  );

CREATE UNIQUE INDEX IF NOT EXISTS ct_buyer_pro_checkout_uniq
  ON public.commercial_transactions (stripe_checkout_session_id)
  WHERE tx_type = 'buyer_pro_subscription'
    AND stripe_checkout_session_id IS NOT NULL;

DELETE FROM public.commercial_transactions newer
USING public.commercial_transactions older
WHERE newer.tx_type = older.tx_type
  AND newer.stripe_event_id IS NOT NULL
  AND newer.stripe_event_id = older.stripe_event_id
  AND (
    newer.created_at > older.created_at
    OR (newer.created_at = older.created_at AND newer.id > older.id)
  );

CREATE UNIQUE INDEX IF NOT EXISTS ct_type_stripe_event_uniq
  ON public.commercial_transactions (tx_type, stripe_event_id)
  WHERE stripe_event_id IS NOT NULL;

-- A successful Buyer Pro consumption and identity reveal are one transaction.
CREATE OR REPLACE FUNCTION public.atomic_consume_buyer_pro_disclosure(
  p_subscription_id uuid,
  p_company_id uuid,
  p_user_id uuid,
  p_rfq_project_id uuid,
  p_idempotency_key text,
  p_billing_period_start timestamptz DEFAULT NULL,
  p_metadata jsonb DEFAULT '{}'::jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_sub record;
  v_consumed integer;
  v_remaining integer;
  v_ledger_id uuid;
  v_period_start timestamptz;
BEGIN
  SELECT * INTO v_sub
  FROM public.buyer_pro_subscriptions
  WHERE id = p_subscription_id
    AND company_id = p_company_id
    AND status = 'active'
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('consumed', false, 'reason', 'no_active_subscription');
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.rfq_projects
    WHERE id = p_rfq_project_id AND company_id = p_company_id
  ) THEN
    RETURN jsonb_build_object('consumed', false, 'reason', 'project_not_owned');
  END IF;
  IF v_sub.current_period_end IS NOT NULL AND now() > v_sub.current_period_end THEN
    RETURN jsonb_build_object('consumed', false, 'reason', 'period_expired');
  END IF;
  v_period_start := COALESCE(p_billing_period_start, v_sub.current_period_start);
  IF v_period_start IS NULL THEN
    RETURN jsonb_build_object('consumed', false, 'reason', 'no_billing_period');
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.buyer_pro_disclosure_ledger
    WHERE subscription_id = p_subscription_id
      AND billing_period_start = v_period_start
      AND rfq_project_id = p_rfq_project_id
  ) THEN
    UPDATE public.supplier_matches
    SET identity_revealed = true, revealed_at = COALESCE(revealed_at, now())
    WHERE rfq_project_id = p_rfq_project_id AND company_id = p_company_id;
    RETURN jsonb_build_object(
      'consumed', true, 'reason', 'already_consumed_idempotent',
      'remaining', greatest(0, v_sub.disclosure_allowance - v_sub.disclosures_consumed)
    );
  END IF;

  v_remaining := v_sub.disclosure_allowance - v_sub.disclosures_consumed;
  IF v_remaining <= 0 THEN
    RETURN jsonb_build_object('consumed', false, 'reason', 'no_remaining_allowance', 'remaining', 0);
  END IF;

  UPDATE public.buyer_pro_subscriptions
  SET disclosures_consumed = disclosures_consumed + 1, updated_at = now()
  WHERE id = p_subscription_id
  RETURNING disclosures_consumed INTO v_consumed;

  v_remaining := v_sub.disclosure_allowance - v_consumed;
  INSERT INTO public.buyer_pro_disclosure_ledger (
    subscription_id, company_id, user_id, rfq_project_id, billing_period_start, sequence_number,
    remaining_after, idempotency_key, metadata
  ) VALUES (
    p_subscription_id, p_company_id, p_user_id, p_rfq_project_id, v_period_start, v_consumed,
    v_remaining, p_idempotency_key,
    p_metadata || jsonb_build_object('billing_period_start', v_period_start)
  )
  RETURNING id INTO v_ledger_id;

  UPDATE public.supplier_matches
  SET identity_revealed = true, revealed_at = COALESCE(revealed_at, now())
  WHERE rfq_project_id = p_rfq_project_id AND company_id = p_company_id;

  RETURN jsonb_build_object(
    'consumed', true, 'reason', 'ok', 'remaining', v_remaining,
    'sequence_number', v_consumed, 'ledger_id', v_ledger_id
  );
END;
$$;

REVOKE ALL ON FUNCTION public.atomic_consume_buyer_pro_disclosure(uuid, uuid, uuid, uuid, text, timestamptz, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_consume_buyer_pro_disclosure(uuid, uuid, uuid, uuid, text, timestamptz, jsonb) TO service_role;

CREATE OR REPLACE FUNCTION public.atomic_refund_buyer_pro(
  p_subscription_id uuid,
  p_reason text DEFAULT 'stripe_charge_refunded',
  p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE v_result jsonb;
BEGIN
  UPDATE public.buyer_pro_subscriptions
  SET status = 'refunded', cancellation_reason = p_reason,
      cancelled_at = p_now, updated_at = p_now
  WHERE id = p_subscription_id
    AND status IN ('active', 'past_due', 'payment_failed')
  RETURNING jsonb_build_object('refunded', true, 'id', id, 'company_id', company_id)
  INTO v_result;
  IF v_result IS NOT NULL THEN
    UPDATE public.commercial_transactions
    SET status = 'refunded', updated_at = p_now
    WHERE tx_type = 'buyer_pro_subscription'
      AND stripe_checkout_session_id = (
        SELECT stripe_checkout_session_id FROM public.buyer_pro_subscriptions
        WHERE id = p_subscription_id
      );
    UPDATE public.supplier_matches
    SET identity_revealed = false, revealed_at = NULL
    WHERE rfq_project_id IN (
      SELECT rfq_project_id FROM public.buyer_pro_disclosure_ledger
      WHERE subscription_id = p_subscription_id
    )
      AND NOT EXISTS (
        SELECT 1 FROM public.disclosure_payments dp
        WHERE dp.rfq_project_id = supplier_matches.rfq_project_id
          AND dp.company_id = supplier_matches.company_id
          AND dp.status = 'paid' AND dp.revoked_at IS NULL
      )
      AND NOT EXISTS (
        SELECT 1
        FROM public.buyer_pro_disclosure_ledger active_ledger
        JOIN public.buyer_pro_subscriptions active_subscription
          ON active_subscription.id = active_ledger.subscription_id
        WHERE active_ledger.rfq_project_id = supplier_matches.rfq_project_id
          AND active_ledger.company_id = supplier_matches.company_id
          AND active_ledger.subscription_id <> p_subscription_id
          AND active_subscription.status = 'active'
          AND (
            active_subscription.current_period_end IS NULL
            OR active_subscription.current_period_end >= p_now
          )
      );
    RETURN v_result;
  END IF;
  SELECT jsonb_build_object(
    'refunded', status = 'refunded', 'id', id,
    'reason', CASE WHEN status = 'refunded' THEN 'already_refunded' ELSE 'invalid_state:' || status::text END
  ) INTO v_result FROM public.buyer_pro_subscriptions WHERE id = p_subscription_id;
  RETURN COALESCE(v_result, jsonb_build_object('refunded', false, 'reason', 'not_found'));
END;
$$;

REVOKE ALL ON FUNCTION public.atomic_refund_buyer_pro FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_refund_buyer_pro TO service_role;

-- Supplier payment failure is valid for both initial checkout and an active
-- recurring membership.
CREATE OR REPLACE FUNCTION public.atomic_mark_membership_payment_failed(
  p_membership_id uuid,
  p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE v_result jsonb;
BEGIN
  UPDATE public.supplier_memberships_v2
  SET status = 'payment_failed', updated_at = p_now
  WHERE id = p_membership_id AND status IN ('checkout_pending', 'active')
  RETURNING to_jsonb(supplier_memberships_v2) INTO v_result;
  IF v_result IS NOT NULL THEN RETURN v_result; END IF;
  SELECT to_jsonb(m.*) INTO v_result FROM public.supplier_memberships_v2 m WHERE id = p_membership_id;
  RETURN v_result;
END;
$$;

REVOKE ALL ON FUNCTION public.atomic_mark_membership_payment_failed FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_mark_membership_payment_failed TO service_role;

CREATE OR REPLACE FUNCTION public.atomic_decrement_opportunity_count(
  p_opportunity_id uuid,
  p_reason text DEFAULT 'invalidated',
  p_now timestamptz DEFAULT now()
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE v_opp record; v_count integer;
BEGIN
  SELECT * INTO v_opp FROM public.rfq_opportunities
  WHERE id = p_opportunity_id FOR UPDATE;
  IF NOT FOUND THEN RETURN jsonb_build_object('decremented', false, 'reason', 'not_found'); END IF;
  IF v_opp.status::text IN ('invalidated', 'duplicate', 'rejected') THEN
    RETURN jsonb_build_object('decremented', false, 'reason', 'already_invalidated');
  END IF;
  UPDATE public.rfq_opportunities
  SET status = 'invalidated', invalidated_at = p_now,
      invalidation_reason = p_reason, counts_toward_guarantee = false,
      counter_incremented = false, updated_at = p_now
  WHERE id = p_opportunity_id;
  IF v_opp.counter_incremented THEN
    UPDATE public.supplier_memberships_v2
    SET qualified_opportunities_delivered = greatest(0, qualified_opportunities_delivered - 1),
        opportunities_remaining = least(guarantee_target, opportunities_remaining + 1),
        updated_at = p_now
    WHERE supplier_id = v_opp.supplier_id AND status = 'active'
    RETURNING qualified_opportunities_delivered INTO v_count;
  END IF;
  RETURN jsonb_build_object(
    'decremented', COALESCE(v_opp.counter_incremented, false),
    'opportunity_id', p_opportunity_id, 'new_count', v_count
  );
END;
$$;

REVOKE ALL ON FUNCTION public.atomic_decrement_opportunity_count FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.atomic_decrement_opportunity_count TO service_role;

CREATE OR REPLACE FUNCTION public.claim_analysis_attempt(
  p_project_id uuid,
  p_expected_attempt integer
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE v_attempt integer;
BEGIN
  UPDATE public.rfq_projects
  SET analysis_attempt = analysis_attempt + 1, status = 'extracting',
      analysis_error = NULL, updated_at = now()
  WHERE id = p_project_id
    AND analysis_attempt = p_expected_attempt
    AND status::text IN ('draft', 'uploaded', 'pending_review', 'analysis_failed')
  RETURNING analysis_attempt INTO v_attempt;
  IF v_attempt IS NULL THEN
    RETURN jsonb_build_object('claimed', false, 'reason', 'concurrent_or_invalid_state');
  END IF;
  RETURN jsonb_build_object('claimed', true, 'attempt', v_attempt);
END;
$$;

REVOKE ALL ON FUNCTION public.claim_analysis_attempt FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.claim_analysis_attempt TO service_role;

-- Compatibility bridge: supplier portal submissions automatically enter the
-- canonical raw and normalized quote tables in the same transaction.
ALTER TABLE public.supplier_quotes
  ADD COLUMN IF NOT EXISTS supplier_quotation_id uuid
    REFERENCES public.supplier_quotations(id) ON DELETE CASCADE;
CREATE UNIQUE INDEX IF NOT EXISTS supplier_quotes_portal_quotation_uniq
  ON public.supplier_quotes (supplier_quotation_id)
  WHERE supplier_quotation_id IS NOT NULL;

ALTER TABLE public.normalized_quotes
  ADD COLUMN IF NOT EXISTS supplier_quotation_id uuid
    REFERENCES public.supplier_quotations(id) ON DELETE CASCADE;
CREATE UNIQUE INDEX IF NOT EXISTS normalized_quotes_portal_quotation_uniq
  ON public.normalized_quotes (supplier_quotation_id)
  WHERE supplier_quotation_id IS NOT NULL;

CREATE OR REPLACE FUNCTION public.sync_supplier_portal_quotation()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE v_raw_id uuid;
BEGIN
  INSERT INTO public.supplier_quotes (
    rfq_project_id, company_id, supplier_id, source_type, raw_payload,
    uploaded_by, supplier_quotation_id
  ) VALUES (
    NEW.rfq_project_id, NEW.company_id, NEW.supplier_id, 'manual',
    jsonb_build_object(
      'amount', NEW.amount, 'currency', NEW.currency, 'version', NEW.version,
      'lead_time_days', NEW.lead_time_days, 'validity_days', NEW.validity_days,
      'notes', NEW.notes, 'commercial_terms', NEW.commercial_terms
    ),
    NEW.submitted_by, NEW.id
  )
  ON CONFLICT (supplier_quotation_id) WHERE supplier_quotation_id IS NOT NULL
  DO UPDATE SET raw_payload = EXCLUDED.raw_payload
  RETURNING id INTO v_raw_id;

  INSERT INTO public.normalized_quotes (
    supplier_quote_id, supplier_quotation_id, rfq_project_id, company_id,
    supplier_id, currency, mold_price, lead_time_days, payment_terms,
    assumptions, reviewed
  ) VALUES (
    v_raw_id, NEW.id, NEW.rfq_project_id, NEW.company_id, NEW.supplier_id,
    upper(NEW.currency), NEW.amount, NEW.lead_time_days,
    NEW.commercial_terms->>'payment_terms',
    COALESCE(NEW.commercial_terms->'assumptions', '[]'::jsonb), false
  )
  ON CONFLICT (supplier_quotation_id) WHERE supplier_quotation_id IS NOT NULL
  DO UPDATE SET
    currency = EXCLUDED.currency, mold_price = EXCLUDED.mold_price,
    lead_time_days = EXCLUDED.lead_time_days,
    payment_terms = EXCLUDED.payment_terms, assumptions = EXCLUDED.assumptions,
    updated_at = now();
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS sync_supplier_portal_quotation_trigger ON public.supplier_quotations;
CREATE TRIGGER sync_supplier_portal_quotation_trigger
AFTER INSERT ON public.supplier_quotations
FOR EACH ROW EXECUTE FUNCTION public.sync_supplier_portal_quotation();

-- Canonical matching columns are always populated, including admin-created
-- and legacy fallback rows.
ALTER TABLE public.supplier_matches
  ALTER COLUMN matching_version SET DEFAULT 'legacy_v1',
  ALTER COLUMN evidence_tier SET DEFAULT 'claimed_only';
UPDATE public.supplier_matches
SET matching_version = COALESCE(matching_version, 'legacy_v1'),
    evidence_tier = COALESCE(evidence_tier, 'claimed_only');

INSERT INTO public.schema_migrations (id, description)
VALUES ('20260922000000', 'Commercial integrity remediation')
ON CONFLICT (id) DO NOTHING;
