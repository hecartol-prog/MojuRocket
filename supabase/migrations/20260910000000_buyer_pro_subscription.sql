-- ═══════════════════════════════════════════════════════════════════════════
-- Buyer Pro Subscription — $199/year recurring subscription for buyers
-- ═══════════════════════════════════════════════════════════════════════════
--
-- COMMERCIAL MODEL:
--   Buyer Pro: $199 USD/year, recurring Stripe subscription
--   Provides an alternative to per-project Quote Access for repeat buyers.
--
-- This migration is ADDITIVE ONLY — it does not modify existing tables.
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. Buyer Pro Subscription Status Enum
-- ---------------------------------------------------------------------------

do $$ begin
  create type public.buyer_pro_status as enum (
    'inactive',
    'checkout_pending',
    'active',
    'past_due',
    'cancelled',
    'payment_failed',
    'expired'
  );
exception when others then
  raise notice 'buyer_pro_status enum already exists: %', sqlerrm;
end $$;

-- ---------------------------------------------------------------------------
-- 2. Extend commercial_tx_type to include buyer_pro_subscription
-- ---------------------------------------------------------------------------

do $$ begin
  alter type public.commercial_tx_type add value if not exists 'buyer_pro_subscription';
exception when others then
  raise notice 'buyer_pro_subscription tx_type note: %', sqlerrm;
end $$;


-- ---------------------------------------------------------------------------
-- 3. Buyer Pro Subscriptions Table
-- ---------------------------------------------------------------------------

create table if not exists public.buyer_pro_subscriptions (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references public.companies(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete set null,

  status public.buyer_pro_status not null default 'inactive',

  -- Stripe integration
  stripe_customer_id text,
  stripe_checkout_session_id text,
  stripe_subscription_id text,
  stripe_payment_intent_id text,

  -- Subscription timing
  started_at timestamptz,
  current_period_start timestamptz,
  current_period_end timestamptz,
  expires_at timestamptz,
  cancelled_at timestamptz,
  cancellation_reason text,
  cancel_at_period_end boolean not null default false,

  -- Idempotency
  idempotency_key text unique,

  -- Pricing (single source of truth: $199 USD/year)
  amount_cents integer not null default 19900,
  currency text not null default 'USD',
  plan_code text not null default 'buyer_pro',

  -- Metadata
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Only one active subscription per company
create unique index if not exists bps_company_active_uniq
  on public.buyer_pro_subscriptions (company_id)
  where status = 'active';

create index if not exists bps_company_idx
  on public.buyer_pro_subscriptions (company_id);

create index if not exists bps_user_idx
  on public.buyer_pro_subscriptions (user_id);

create index if not exists bps_stripe_checkout_idx
  on public.buyer_pro_subscriptions (stripe_checkout_session_id)
  where stripe_checkout_session_id is not null;

create index if not exists bps_stripe_subscription_idx
  on public.buyer_pro_subscriptions (stripe_subscription_id)
  where stripe_subscription_id is not null;

create index if not exists bps_stripe_customer_idx
  on public.buyer_pro_subscriptions (stripe_customer_id)
  where stripe_customer_id is not null;


-- ---------------------------------------------------------------------------
-- 4. Add buyer_pro plan to pricing_plans (for admin views)
-- ---------------------------------------------------------------------------

insert into public.pricing_plans (code, name, product_type, amount_cents, percentage_bps, active)
values
  ('buyer_pro', 'Buyer Pro', 'cost_intelligence', 19900, null, true)
on conflict (code) do update set
  amount_cents = excluded.amount_cents,
  active = excluded.active;


-- ---------------------------------------------------------------------------
-- 5. RLS Policies
-- ---------------------------------------------------------------------------

-- 5a. buyer_pro_subscriptions
alter table public.buyer_pro_subscriptions enable row level security;

create policy "bps_company_read" on public.buyer_pro_subscriptions
  for select using (
    private.is_muju_staff()
    or company_id = (select company_id from public.users where id = auth.uid())
  );

create policy "bps_staff_write" on public.buyer_pro_subscriptions
  for insert with check (private.is_muju_staff());

create policy "bps_staff_update" on public.buyer_pro_subscriptions
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());
