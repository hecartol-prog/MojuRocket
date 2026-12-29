-- ═══════════════════════════════════════════════════════════════════════════
-- Buyer Pro Disclosure Ledger — 50 annual company-level Supplier & Quote Access unlocks
-- ═══════════════════════════════════════════════════════════════════════════
--
-- COMMERCIAL MODEL:
--   Buyer Pro: $199 USD/year
--   50 Supplier & Quote Access unlocks per subscription period
--   Shared at company level (NOT per-user, NOT per-project)
--   Non-rollover: new period gets fresh 50 allowance
--
-- This migration:
--   1. Adds disclosure allowance columns to buyer_pro_subscriptions
--   2. Creates buyer_pro_disclosure_ledger for auditable consumption tracking
--   3. Creates atomic_consume_buyer_pro_disclosure RPC for TOCTOU-safe consumption
--   4. Creates reset_buyer_pro_allowance RPC for period-start allowance initialization
--   5. Creates get_buyer_pro_allowance_status RPC
--   6. Adds RLS policies for new table
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. Add disclosure allowance columns to buyer_pro_subscriptions
-- ---------------------------------------------------------------------------

alter table public.buyer_pro_subscriptions
  add column if not exists disclosure_allowance integer not null default 50,
  add column if not exists disclosures_consumed integer not null default 0;

-- Backfill existing active subscriptions with default allowance
update public.buyer_pro_subscriptions
  set disclosure_allowance = 50, disclosures_consumed = 0
  where disclosure_allowance is null or disclosures_consumed is null;


-- ---------------------------------------------------------------------------
-- 2. Buyer Pro Disclosure Ledger (auditable consumption log)
-- ---------------------------------------------------------------------------

create table if not exists public.buyer_pro_disclosure_ledger (
  id uuid primary key default gen_random_uuid(),
  subscription_id uuid not null references public.buyer_pro_subscriptions(id) on delete cascade,
  company_id uuid not null references public.companies(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete set null,
  rfq_project_id uuid not null references public.rfq_projects(id) on delete cascade,

  -- Consumption tracking
  consumed_at timestamptz not null default now(),

  -- Which unlock number this is (1-50 within the period)
  sequence_number integer not null,

  -- Remaining AFTER this consumption
  remaining_after integer not null,

  -- Idempotency: same rfq_project_id cannot consume twice in same subscription
  idempotency_key text not null,

  -- Metadata
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

-- Prevent duplicate consumption: one ledger entry per (subscription, rfq_project)
create unique index if not exists bpdl_subscription_project_uniq
  on public.buyer_pro_disclosure_ledger (subscription_id, rfq_project_id);

-- Idempotency key uniqueness
create unique index if not exists bpdl_idempotency_uniq
  on public.buyer_pro_disclosure_ledger (idempotency_key)
  where idempotency_key is not null;

-- Lookup indexes
create index if not exists bpdl_subscription_idx
  on public.buyer_pro_disclosure_ledger (subscription_id);

create index if not exists bpdl_company_idx
  on public.buyer_pro_disclosure_ledger (company_id);

create index if not exists bpdl_user_idx
  on public.buyer_pro_disclosure_ledger (user_id);

create index if not exists bpdl_project_idx
  on public.buyer_pro_disclosure_ledger (rfq_project_id);


-- ---------------------------------------------------------------------------
-- 3. Atomic Disclosure Consumption RPC
--    Prevents TOCTOU: check + decrement in single atomic operation
-- ---------------------------------------------------------------------------

create or replace function public.atomic_consume_buyer_pro_disclosure(
  p_subscription_id uuid,
  p_company_id uuid,
  p_user_id uuid,
  p_rfq_project_id uuid,
  p_idempotency_key text,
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

  -- Check idempotency: has this project already consumed for this subscription?
  if exists (
    select 1 from public.buyer_pro_disclosure_ledger
    where subscription_id = p_subscription_id
      and rfq_project_id = p_rfq_project_id
  ) then
    -- Already consumed for this project — idempotent success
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

  -- Create ledger entry
  insert into public.buyer_pro_disclosure_ledger (
    subscription_id, company_id, user_id, rfq_project_id,
    sequence_number, remaining_after, idempotency_key, metadata
  ) values (
    p_subscription_id, p_company_id, p_user_id, p_rfq_project_id,
    v_sequence, v_remaining, p_idempotency_key, p_metadata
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

-- Restrict to service_role only
revoke all on function public.atomic_consume_buyer_pro_disclosure from public;
grant execute on function public.atomic_consume_buyer_pro_disclosure to service_role;


-- ---------------------------------------------------------------------------
-- 4. Reset Allowance on Renewal RPC
-- ---------------------------------------------------------------------------

create or replace function public.reset_buyer_pro_allowance(
  p_subscription_id uuid,
  p_new_allowance integer default 50
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_old_consumed int;
  v_old_allowance int;
begin
  select disclosures_consumed, disclosure_allowance
    into v_old_consumed, v_old_allowance
    from public.buyer_pro_subscriptions
    where id = p_subscription_id
    for update;

  if not found then
    return jsonb_build_object('reset', false, 'reason', 'not_found');
  end if;

  -- Reset: fresh allowance, zero consumed (NO rollover)
  update public.buyer_pro_subscriptions
    set disclosure_allowance = p_new_allowance,
        disclosures_consumed = 0,
        updated_at = now()
    where id = p_subscription_id;

  return jsonb_build_object(
    'reset', true,
    'old_allowance', v_old_allowance,
    'old_consumed', v_old_consumed,
    'new_allowance', p_new_allowance,
    'new_consumed', 0
  );
end;
$$;

revoke all on function public.reset_buyer_pro_allowance from public;
grant execute on function public.reset_buyer_pro_allowance to service_role;


-- ---------------------------------------------------------------------------
-- 5. Get Disclosure Allowance Status RPC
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


-- ---------------------------------------------------------------------------
-- 6. RLS Policies for buyer_pro_disclosure_ledger
-- ---------------------------------------------------------------------------

alter table public.buyer_pro_disclosure_ledger enable row level security;

-- Company users can read their own company's ledger entries
create policy "bpdl_company_read" on public.buyer_pro_disclosure_ledger
  for select using (
    private.is_muju_staff()
    or company_id = (select company_id from public.users where id = auth.uid())
  );

-- Only staff (service-role) can insert/update — consumption happens via RPC
create policy "bpdl_staff_write" on public.buyer_pro_disclosure_ledger
  for insert with check (private.is_muju_staff());

create policy "bpdl_staff_update" on public.buyer_pro_disclosure_ledger
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());
