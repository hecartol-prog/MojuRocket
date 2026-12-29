-- ═══════════════════════════════════════════════════════════════════════════
-- P0 FIX: Renewal Period Idempotency + FK Contradiction Fix
-- ═══════════════════════════════════════════════════════════════════════════
--
-- PROBLEM 1 (P0): The ledger unique index (subscription_id, rfq_project_id)
--   prevents unlocking the SAME project in a NEW annual period after renewal.
--   When renew_subscription() updates the existing record (same subscription_id),
--   old ledger entries from the prior period still block new entries.
--
--   Example: Buyer unlocks project X in Year 1. On renewal, the same
--   subscription_id persists with a new current_period_start. When they
--   try to unlock project X again in Year 2, the unique constraint blocks it.
--
--   FIX: Add billing_period_start column to the ledger. Change unique index
--   from (subscription_id, rfq_project_id) to
--   (subscription_id, billing_period_start, rfq_project_id).
--   This allows the same project to be unlocked in different billing periods.
--
-- PROBLEM 2 (P0): user_id UUID NOT NULL combined with ON DELETE SET NULL
--   is contradictory. When a referenced user is deleted, PostgreSQL tries
--   to SET NULL, but the NOT NULL constraint causes a runtime error.
--
--   FIX: Make user_id nullable in both buyer_pro_subscriptions and
--   buyer_pro_disclosure_ledger. The subscription is company-level,
--   so user_id being NULL is semantically correct if the user is deleted.
--
-- PROBLEM 3 (P1): renew_subscription() lacks Stripe invoice idempotency.
--   A duplicate invoice.payment_succeeded webhook could reset the allowance
--   twice. We add a last_renewal_invoice_id column and check it.
-- ═══════════════════════════════════════════════════════════════════════════


-- ---------------------------------------------------------------------------
-- FIX 1: Add billing_period_start to ledger + update unique index
-- ---------------------------------------------------------------------------

-- Add billing_period_start column to the ledger
alter table public.buyer_pro_disclosure_ledger
  add column if not exists billing_period_start timestamptz;

-- Backfill: set billing_period_start from the subscription's current_period_start
-- for existing ledger entries
update public.buyer_pro_disclosure_ledger l
  set billing_period_start = s.current_period_start
  from public.buyer_pro_subscriptions s
  where l.subscription_id = s.id
    and l.billing_period_start is null;

-- Make billing_period_start NOT NULL now that it's backfilled
alter table public.buyer_pro_disclosure_ledger
  alter column billing_period_start set not null;

-- Drop the OLD unique index (subscription_id, rfq_project_id) — too restrictive
drop index if exists public.bpdl_subscription_project_uniq;

-- Create the NEW unique index — allows same project in different billing periods
create unique index if not exists bpdl_subscription_period_project_uniq
  on public.buyer_pro_disclosure_ledger (subscription_id, billing_period_start, rfq_project_id);


-- ---------------------------------------------------------------------------
-- FIX 2: Make user_id nullable (ON DELETE SET NULL requires it)
-- ---------------------------------------------------------------------------

-- buyer_pro_subscriptions: user_id NOT NULL → nullable
alter table public.buyer_pro_subscriptions
  alter column user_id drop not null;

-- buyer_pro_disclosure_ledger: user_id NOT NULL → nullable
alter table public.buyer_pro_disclosure_ledger
  alter column user_id drop not null;


-- ---------------------------------------------------------------------------
-- FIX 3: Add last_renewal_invoice_id for renewal idempotency
-- ---------------------------------------------------------------------------

alter table public.buyer_pro_subscriptions
  add column if not exists last_renewal_invoice_id text;


-- ---------------------------------------------------------------------------
-- Update atomic_consume_buyer_pro_disclosure RPC
--   - Accept p_billing_period_start parameter
--   - Check idempotency with (subscription_id, billing_period_start, rfq_project_id)
--   - Store billing_period_start in ledger entry
-- ---------------------------------------------------------------------------

create or replace function public.atomic_consume_buyer_pro_disclosure(
  p_subscription_id uuid,
  p_company_id uuid,
  p_user_id uuid,
  p_rfq_project_id uuid,
  p_idempotency_key text,
  p_billing_period_start timestamptz,
  p_metadata jsonb default '{}'::jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_sub record;
  v_consumed int;
  v_remaining int;
  v_sequence int;
  v_ledger_id uuid;
begin
  -- Lock the subscription row FOR UPDATE to prevent concurrent consumption
  select *
    into v_sub
    from public.buyer_pro_subscriptions
    where id = p_subscription_id
      and company_id = p_company_id
      and status = 'active'
    for update;

  if not found then
    return jsonb_build_object(
      'consumed', false,
      'reason', 'no_active_subscription'
    );
  end if;

  -- Check period: subscription must not be expired
  if v_sub.current_period_end is not null and now() > v_sub.current_period_end then
    return jsonb_build_object(
      'consumed', false,
      'reason', 'period_expired'
    );
  end if;

  -- Check remaining allowance
  v_remaining := v_sub.disclosure_allowance - v_sub.disclosures_consumed;

  if v_remaining <= 0 then
    return jsonb_build_object(
      'consumed', false,
      'reason', 'no_remaining_allowance',
      'allowance', v_sub.disclosure_allowance,
      'consumed', v_sub.disclosures_consumed,
      'remaining', 0
    );
  end if;

  -- Check idempotency: has this project already consumed in THIS billing period?
  -- This is the P0 FIX: we now include billing_period_start in the check.
  if exists (
    select 1 from public.buyer_pro_disclosure_ledger
    where subscription_id = p_subscription_id
      and billing_period_start = p_billing_period_start
      and rfq_project_id = p_rfq_project_id
  ) then
    -- Already consumed for this project in this period — idempotent success
    return jsonb_build_object(
      'consumed', true,
      'reason', 'already_consumed_idempotent',
      'remaining', v_remaining
    );
  end if;

  -- Also check idempotency_key uniqueness
  if exists (
    select 1 from public.buyer_pro_disclosure_ledger
    where idempotency_key = p_idempotency_key
  ) then
    return jsonb_build_object(
      'consumed', true,
      'reason', 'idempotency_key_exists',
      'remaining', v_remaining
    );
  end if;

  -- ATOMIC CONSUMPTION: increment disclosures_consumed
  v_sequence := v_sub.disclosures_consumed + 1;

  update public.buyer_pro_subscriptions
    set disclosures_consumed = disclosures_consumed + 1,
        updated_at = now()
    where id = p_subscription_id
    returning disclosures_consumed into v_consumed;

  v_remaining := v_sub.disclosure_allowance - v_consumed;

  -- Create ledger entry WITH billing_period_start
  insert into public.buyer_pro_disclosure_ledger (
    subscription_id, company_id, user_id, rfq_project_id,
    billing_period_start, sequence_number, remaining_after,
    idempotency_key, metadata
  ) values (
    p_subscription_id, p_company_id, p_user_id, p_rfq_project_id,
    p_billing_period_start, v_sequence, v_remaining,
    p_idempotency_key, p_metadata
  ) returning id into v_ledger_id;

  return jsonb_build_object(
    'consumed', true,
    'reason', 'ok',
    'sequence_number', v_sequence,
    'remaining', v_remaining,
    'allowance', v_sub.disclosure_allowance,
    'ledger_id', v_ledger_id
  );
end;
$$;

-- Keep service_role-only restriction
revoke all on function public.atomic_consume_buyer_pro_disclosure from public;
grant execute on function public.atomic_consume_buyer_pro_disclosure to service_role;


-- ---------------------------------------------------------------------------
-- Update reset_buyer_pro_allowance RPC
--   - Add p_stripe_invoice_id for renewal idempotency
--   - Check last_renewal_invoice_id to prevent duplicate reset
--   - Store last_renewal_invoice_id
-- ---------------------------------------------------------------------------

create or replace function public.reset_buyer_pro_allowance(
  p_subscription_id uuid,
  p_new_allowance integer default 50,
  p_stripe_invoice_id text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_old_consumed int;
  v_old_allowance int;
  v_current_invoice_id text;
begin
  select disclosures_consumed, disclosure_allowance, last_renewal_invoice_id
    into v_old_consumed, v_old_allowance, v_current_invoice_id
    from public.buyer_pro_subscriptions
    where id = p_subscription_id
    for update;

  if not found then
    return jsonb_build_object('reset', false, 'reason', 'not_found');
  end if;

  -- P1 FIX: If this invoice was already processed, skip (idempotent).
  -- This prevents duplicate invoice.payment_succeeded from resetting
  -- the allowance twice.
  if p_stripe_invoice_id is not null and v_current_invoice_id = p_stripe_invoice_id then
    return jsonb_build_object(
      'reset', false,
      'reason', 'invoice_already_processed',
      'last_renewal_invoice_id', v_current_invoice_id
    );
  end if;

  -- Reset: fresh allowance, zero consumed (NO rollover)
  update public.buyer_pro_subscriptions
    set disclosure_allowance = p_new_allowance,
        disclosures_consumed = 0,
        last_renewal_invoice_id = p_stripe_invoice_id,
        updated_at = now()
    where id = p_subscription_id;

  return jsonb_build_object(
    'reset', true,
    'old_allowance', v_old_allowance,
    'old_consumed', v_old_consumed,
    'new_allowance', p_new_allowance,
    'new_consumed', 0,
    'stripe_invoice_id', p_stripe_invoice_id
  );
end;
$$;

revoke all on function public.reset_buyer_pro_allowance from public;
grant execute on function public.reset_buyer_pro_allowance to service_role;


-- ---------------------------------------------------------------------------
-- Update get_buyer_pro_allowance_status RPC (unchanged, just refresh)
-- ---------------------------------------------------------------------------

create or replace function public.get_buyer_pro_allowance_status(
  p_company_id uuid
)
returns jsonb
language plpgsql
stable
security definer
set search_path = public
as $$
declare
  v_sub record;
begin
  select id, status, disclosure_allowance, disclosures_consumed,
         current_period_start, current_period_end,
         cancel_at_period_end
    into v_sub
    from public.buyer_pro_subscriptions
    where company_id = p_company_id
      and status = 'active'
    order by created_at desc
    limit 1;

  if not found then
    return jsonb_build_object(
      'is_active', false,
      'allowance', 0,
      'consumed', 0,
      'remaining', 0
    );
  end if;

  return jsonb_build_object(
    'is_active', true,
    'subscription_id', v_sub.id,
    'allowance', v_sub.disclosure_allowance,
    'consumed', v_sub.disclosures_consumed,
    'remaining', greatest(0, v_sub.disclosure_allowance - v_sub.disclosures_consumed),
    'current_period_start', v_sub.current_period_start,
    'current_period_end', v_sub.current_period_end,
    'cancel_at_period_end', v_sub.cancel_at_period_end
  );
end;
$$;

revoke all on function public.get_buyer_pro_allowance_status from public;
grant execute on function public.get_buyer_pro_allowance_status to service_role;
