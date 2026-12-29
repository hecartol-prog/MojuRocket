-- ═══════════════════════════════════════════════════════════════════════════
-- PHASE 2: Commercial Monetization — Year-1 Authoritative Model
-- ═══════════════════════════════════════════════════════════════════════════
--
-- COMMERCIAL MODEL:
--   Supplier: $299 USD/year membership, 10-opportunity guarantee
--   Buyer: FREE MUJU Reference Cost + 0.07% disclosure fee
--
-- This migration is ADDITIVE ONLY for new tables/columns.
-- It also retires legacy pricing_plans by setting active=false.
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. New Enums
-- ---------------------------------------------------------------------------

-- Supplier membership status lifecycle
do $$ begin
  create type public.membership_status as enum (
    'none',
    'inactive',
    'checkout_pending',
    'active',
    'cancelled',
    'payment_failed',
    'expired'
  );
exception when duplicate_object then null;
end $$;

-- Commercial transaction type
do $$ begin
  create type public.commercial_tx_type as enum (
    'supplier_membership',
    'buyer_disclosure'
  );
exception when others then
  raise notice 'commercial_tx_type enum already exists: %', sqlerrm;
end $$;

-- RFQ opportunity qualification status
do $$ begin
  create type public.opportunity_status as enum (
    'match',           -- algorithm returned a match
    'qualified',       -- meets qualification criteria
    'dispatched',      -- sent to supplier
    'duplicate',       -- duplicate of another opportunity
    'rejected',        -- does not meet qualification criteria
    'invalidated'      -- later invalidated (buyer cancelled, etc.)
  );
exception when others then
  raise notice 'opportunity_status enum already exists: %', sqlerrm;
end $$;

-- Disclosure payment status (extended from payment_status)
do $$ begin
  create type public.disclosure_status as enum (
    'pending',
    'paid',
    'failed',
    'expired',
    'refunded'
  );
exception when others then
  raise notice 'disclosure_status enum already exists: %', sqlerrm;
end $$;


-- ---------------------------------------------------------------------------
-- 2. Supplier Memberships (authoritative, replaces legacy per-RFQ model)
-- ---------------------------------------------------------------------------

create table if not exists public.supplier_memberships_v2 (
  id uuid primary key default gen_random_uuid(),
  supplier_id uuid not null references public.suppliers(id) on delete cascade,
  company_id uuid not null references public.companies(id) on delete cascade,
  status public.membership_status not null default 'inactive',

  -- Stripe integration
  stripe_customer_id text,
  stripe_checkout_session_id text,
  stripe_subscription_id text,
  stripe_payment_intent_id text,

  -- Membership timing
  started_at timestamptz,
  expires_at timestamptz,
  cancelled_at timestamptz,
  cancellation_reason text,

  -- 10-opportunity guarantee
  qualified_opportunities_delivered integer not null default 0,
  opportunities_remaining integer not null default 10,
  guarantee_target integer not null default 10,
  extension_active boolean not null default false,

  -- Idempotency
  idempotency_key text unique,

  -- Pricing (single source of truth: $299 USD)
  amount_cents integer not null default 29900,
  currency text not null default 'USD',

  -- Metadata
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create unique index if not exists sm_v2_supplier_active_uniq
  on public.supplier_memberships_v2 (supplier_id)
  where status = 'active';

create index if not exists sm_v2_company_idx
  on public.supplier_memberships_v2 (company_id);

create index if not exists sm_v2_stripe_checkout_idx
  on public.supplier_memberships_v2 (stripe_checkout_session_id)
  where stripe_checkout_session_id is not null;

create index if not exists sm_v2_stripe_customer_idx
  on public.supplier_memberships_v2 (stripe_customer_id)
  where stripe_customer_id is not null;


-- ---------------------------------------------------------------------------
-- 3. Commercial Transactions (unified record for all money flows)
-- ---------------------------------------------------------------------------

create table if not exists public.commercial_transactions (
  id uuid primary key default gen_random_uuid(),
  tx_type public.commercial_tx_type not null,

  -- Parties
  company_id uuid not null references public.companies(id) on delete cascade,
  user_id uuid references public.users(id) on delete set null,
  supplier_id uuid references public.suppliers(id) on delete set null,

  -- RFQ context (for buyer disclosures)
  rfq_project_id uuid references public.rfq_projects(id) on delete set null,

  -- Amount
  amount_cents integer not null,
  currency text not null default 'USD',
  reference_amount_cents integer,  -- for buyer: the reference cost this fee is based on

  -- Stripe
  stripe_checkout_session_id text,
  stripe_payment_intent_id text,
  stripe_event_id text,            -- for idempotency

  -- Status
  status public.disclosure_status not null default 'pending',
  expires_at timestamptz,          -- checkout session expiration

  -- Membership link (for supplier payments)
  membership_id uuid references public.supplier_memberships_v2(id) on delete set null,

  -- Metadata
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists ct_company_idx
  on public.commercial_transactions (company_id);

create index if not exists ct_rfq_idx
  on public.commercial_transactions (rfq_project_id)
  where rfq_project_id is not null;

create index if not exists ct_membership_idx
  on public.commercial_transactions (membership_id)
  where membership_id is not null;

create index if not exists ct_stripe_event_idx
  on public.commercial_transactions (stripe_event_id)
  where stripe_event_id is not null;

create index if not exists ct_stripe_checkout_idx
  on public.commercial_transactions (stripe_checkout_session_id)
  where stripe_checkout_session_id is not null;


-- ---------------------------------------------------------------------------
-- 4. RFQ Opportunities (qualified opportunity tracking for suppliers)
-- ---------------------------------------------------------------------------

create table if not exists public.rfq_opportunities (
  id uuid primary key default gen_random_uuid(),
  supplier_id uuid not null references public.suppliers(id) on delete cascade,
  rfq_project_id uuid not null references public.rfq_projects(id) on delete cascade,
  company_id uuid not null references public.companies(id) on delete cascade,

  -- Qualification
  status public.opportunity_status not null default 'match',
  capability_match_score numeric(5,4),
  qualification_threshold numeric(5,4) not null default 0.5,

  -- Deduplication
  dedup_hash text,  -- hash of (supplier_id, rfq_project_id) to detect duplicates

  -- Counting: only 'qualified' opportunities count toward guarantee
  counts_toward_guarantee boolean not null default false,

  -- Metadata
  matched_at timestamptz not null default now(),
  qualified_at timestamptz,
  dispatched_at timestamptz,
  invalidated_at timestamptz,
  invalidation_reason text,

  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Prevent duplicate opportunity records for same supplier+rfq
create unique index if not exists ro_supplier_rfq_uniq
  on public.rfq_opportunities (supplier_id, rfq_project_id);

create index if not exists ro_supplier_qualified_idx
  on public.rfq_opportunities (supplier_id)
  where status = 'qualified';

create index if not exists ro_dedup_idx
  on public.rfq_opportunities (dedup_hash)
  where dedup_hash is not null;


-- ---------------------------------------------------------------------------
-- 5. Disclosure Payments (buyer unlock tracking)
-- ---------------------------------------------------------------------------

create table if not exists public.disclosure_payments (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects(id) on delete cascade,
  company_id uuid not null references public.companies(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete set null,

  -- Fee calculation
  reference_cost_cents integer not null,
  disclosure_fee_cents integer not null,
  currency text not null default 'USD',

  -- Stripe
  stripe_checkout_session_id text,
  stripe_payment_intent_id text,
  stripe_event_id text,

  -- Status
  status public.disclosure_status not null default 'pending',
  unlocked_at timestamptz,
  expires_at timestamptz,

  -- Idempotency
  idempotency_key text unique,

  -- Metadata
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- One active disclosure per project per company
create unique index if not exists dp_active_project_company_uniq
  on public.disclosure_payments (rfq_project_id, company_id)
  where status in ('pending', 'paid');

create index if not exists dp_company_idx
  on public.disclosure_payments (company_id);

create index if not exists dp_stripe_checkout_idx
  on public.disclosure_payments (stripe_checkout_session_id)
  where stripe_checkout_session_id is not null;

create index if not exists dp_stripe_event_idx
  on public.disclosure_payments (stripe_event_id)
  where stripe_event_id is not null;


-- ---------------------------------------------------------------------------
-- 6. Webhook Event Log (idempotency)
-- ---------------------------------------------------------------------------

create table if not exists public.stripe_webhook_events (
  id uuid primary key default gen_random_uuid(),
  stripe_event_id text not null unique,
  event_type text not null,
  processed_at timestamptz not null default now(),
  result jsonb not null default '{}'::jsonb
);

create index if not exists swe_event_id_idx
  on public.stripe_webhook_events (stripe_event_id);


-- ---------------------------------------------------------------------------
-- 7. Retire Legacy Pricing Plans
--    Set active=false on all legacy buyer-side products.
--    The new model: cost_intelligence = FREE, buyer disclosure = 0.07%
-- ---------------------------------------------------------------------------

update public.pricing_plans
  set active = false
  where code in ('supplier_discovery', 'competitive_rfq', 'managed_procurement');

-- Add the new authoritative plans
insert into public.pricing_plans (code, name, product_type, amount_cents, percentage_bps, active)
values
  ('supplier_membership', 'Supplier Membership', 'cost_intelligence', 29900, null, true),
  ('buyer_disclosure', 'Buyer Disclosure', 'cost_intelligence', null, 7, true)
on conflict (code) do update set
  amount_cents = excluded.amount_cents,
  percentage_bps = excluded.percentage_bps,
  active = excluded.active;

-- Ensure cost_intelligence_free remains active (it's the free reference cost)
update public.pricing_plans
  set active = true, amount_cents = 0
  where code = 'cost_intelligence_free';


-- ---------------------------------------------------------------------------
-- 8. RLS Policies
-- ---------------------------------------------------------------------------

-- 8a. supplier_memberships_v2
alter table public.supplier_memberships_v2 enable row level security;

create policy "sm_v2_supplier_read" on public.supplier_memberships_v2
  for select using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );

create policy "sm_v2_staff_write" on public.supplier_memberships_v2
  for insert with check (private.is_muju_staff());

create policy "sm_v2_staff_update" on public.supplier_memberships_v2
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());


-- 8b. commercial_transactions
alter table public.commercial_transactions enable row level security;

create policy "ct_company_read" on public.commercial_transactions
  for select using (
    private.is_muju_staff()
    or company_id = (select company_id from public.users where id = auth.uid())
  );

create policy "ct_staff_write" on public.commercial_transactions
  for insert with check (private.is_muju_staff());

create policy "ct_staff_update" on public.commercial_transactions
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());


-- 8c. rfq_opportunities
alter table public.rfq_opportunities enable row level security;

create policy "ro_supplier_read" on public.rfq_opportunities
  for select using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );

create policy "ro_staff_write" on public.rfq_opportunities
  for insert with check (private.is_muju_staff());

create policy "ro_staff_update" on public.rfq_opportunities
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());


-- 8d. disclosure_payments
alter table public.disclosure_payments enable row level security;

create policy "dp_buyer_read" on public.disclosure_payments
  for select using (
    private.is_muju_staff()
    or company_id = (select company_id from public.users where id = auth.uid())
  );

create policy "dp_staff_write" on public.disclosure_payments
  for insert with check (private.is_muju_staff());

create policy "dp_staff_update" on public.disclosure_payments
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());


-- 8e. stripe_webhook_events (staff only)
alter table public.stripe_webhook_events enable row level security;

create policy "swe_staff_only" on public.stripe_webhook_events
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());


-- ---------------------------------------------------------------------------
-- 9. Add payment_status enum value 'expired' if not present
-- ---------------------------------------------------------------------------
do $$ begin
  alter type public.payment_status add value if not exists 'expired';
exception when others then
  raise notice 'expired value note: %', sqlerrm;
end $$;
