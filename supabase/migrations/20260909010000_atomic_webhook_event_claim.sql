-- ═══════════════════════════════════════════════════════════════════════════
-- P1: Atomic webhook event claim for concurrent delivery idempotency
--
-- Replaces the two-step is_event_processed (SELECT) +
-- record_processed_event (INSERT) with a single atomic claim that
-- prevents race conditions when Stripe delivers the same event
-- concurrently to multiple workers.
--
-- Contract:
--   claim_webhook_event(event_id, event_type):
--     - INSERT ... ON CONFLICT DO NOTHING
--     - If claim succeeds: return {'claimed': true, 'already_processed': false}
--     - If conflict (already claimed): return {'claimed': false, 'already_processed': true}
--     - This is atomic — no race window between check and insert
--
--   release_webhook_event(event_id):
--     - DELETE the event claim (used when processing fails)
--     - Allows Stripe to retry the event
-- ═══════════════════════════════════════════════════════════════════════════

-- Ensure the stripe_webhook_events table has a unique constraint on stripe_event_id
-- (This should already exist, but ensure it explicitly for the ON CONFLICT to work)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'stripe_webhook_events_stripe_event_id_key'
    ) THEN
        -- Check if a unique index exists on stripe_event_id
        IF NOT EXISTS (
            SELECT 1 FROM pg_indexes
            WHERE tablename = 'stripe_webhook_events'
              AND indexdef LIKE '%UNIQUE%stripe_event_id%'
        ) THEN
            CREATE UNIQUE INDEX IF NOT EXISTS stripe_webhook_events_stripe_event_id_key
                ON stripe_webhook_events (stripe_event_id);
        END IF;
    END IF;
END;
$$;

-- Atomic event claim function
CREATE OR REPLACE FUNCTION public.claim_webhook_event(
    p_stripe_event_id text,
    p_event_type text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_inserted boolean;
BEGIN
    -- Atomic claim: INSERT with ON CONFLICT DO NOTHING
    -- If this succeeds, we are the FIRST worker to claim this event
    -- If it conflicts, another worker already claimed it
    INSERT INTO stripe_webhook_events (stripe_event_id, event_type, result)
    VALUES (p_stripe_event_id, p_event_type, '{"status": "processing"}'::jsonb)
    ON CONFLICT (stripe_event_id) DO NOTHING;

    -- Check if our INSERT succeeded
    v_inserted := FOUND;

    IF v_inserted THEN
        -- We claimed the event — proceed with processing
        RETURN jsonb_build_object(
            'claimed', true,
            'already_processed', false
        );
    ELSE
        -- Another worker already claimed this event
        RETURN jsonb_build_object(
            'claimed', false,
            'already_processed', true
        );
    END IF;
END;
$$;

-- Release event claim (delete the row so Stripe can retry)
CREATE OR REPLACE FUNCTION public.release_webhook_event(
    p_stripe_event_id text
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    DELETE FROM stripe_webhook_events
    WHERE stripe_event_id = p_stripe_event_id
      AND result = '{"status": "processing"}'::jsonb;

    RETURN FOUND;
END;
$$;

-- Mark event as successfully processed (update the claim row)
CREATE OR REPLACE FUNCTION public.finalize_webhook_event(
    p_stripe_event_id text,
    p_result jsonb
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    UPDATE stripe_webhook_events
    SET result = p_result
    WHERE stripe_event_id = p_stripe_event_id;

    RETURN FOUND;
END;
$$;

-- Security: Restrict execution to service_role only
REVOKE ALL ON FUNCTION public.claim_webhook_event FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.claim_webhook_event TO service_role;

REVOKE ALL ON FUNCTION public.release_webhook_event FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.release_webhook_event TO service_role;

REVOKE ALL ON FUNCTION public.finalize_webhook_event FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.finalize_webhook_event TO service_role;

-- Track this migration
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260909010000', 'P1: Atomic webhook event claim for concurrent delivery idempotency')
ON CONFLICT (id) DO NOTHING;
