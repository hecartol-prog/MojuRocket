-- ═══════════════════════════════════════════════════════════════════════════
-- P1-A FIX: Durable Checkout Operation IDs
--
-- Creates a checkout_operations table to persist the operation identity
-- BEFORE the external Stripe side effect. This ensures:
--   1. Same logical checkout retry reuses the same operation ID
--   2. New checkout attempt gets a new operation ID
--   3. Stripe idempotency keys derive from durable operation IDs
--   4. Webhook correlation uses operation IDs
--
-- Also adds checkout_operation_id columns to:
--   - disclosure_payments
--   - buyer_pro_subscriptions
--   - supplier_memberships_v2
-- ═══════════════════════════════════════════════════════════════════════════

-- 1. Create checkout_operations table
create table if not exists public.checkout_operations (
  id uuid primary key default gen_random_uuid(),
  checkout_operation_id uuid not null,
  product_type text not null check (product_type in ('buyer_disclosure', 'buyer_pro', 'supplier_membership')),
  company_id uuid not null,
  user_id uuid,
  status text not null default 'pending' check (status in ('pending', 'completed', 'failed', 'expired')),

  -- Correlation fields (filled in as the checkout progresses)
  stripe_checkout_session_id text,
  stripe_customer_id text,

  -- Context fields (for entity correlation)
  rfq_project_id uuid,            -- For buyer_disclosure
  supplier_id uuid,               -- For supplier_membership

  metadata jsonb default '{}',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Unique index: one pending operation per (product_type, checkout_operation_id)
create unique index if not exists checkout_operations_op_id_uniq
  on public.checkout_operations (checkout_operation_id);

-- Index for looking up pending operations for a company+product
create index if not exists checkout_operations_company_product_idx
  on public.checkout_operations (company_id, product_type, status)
  where status = 'pending';

-- Index for webhook correlation via Stripe checkout session ID
create index if not exists checkout_operations_stripe_session_idx
  on public.checkout_operations (stripe_checkout_session_id)
  where stripe_checkout_session_id is not null;

-- RLS
alter table public.checkout_operations enable row level security;

-- Tenants can only see their own checkout operations
create policy checkout_operations_company_isolation on public.checkout_operations
  for all
  using (company_id = (select current_setting('request.jwt.claims', true)::json ->> 'company_id')::uuid);

-- Service role can do everything
create policy checkout_operations_service_role on public.checkout_operations
  for all
  using (auth.role() = 'service_role');

-- 2. Add checkout_operation_id to disclosure_payments
do $$ begin
  if not exists (
    select 1 from information_schema.columns
    where table_schema = 'public'
      and table_name = 'disclosure_payments'
      and column_name = 'checkout_operation_id'
  ) then
    alter table public.disclosure_payments
      add column checkout_operation_id uuid;
  end if;
end $$;

create index if not exists disclosure_payments_checkout_op_idx
  on public.disclosure_payments (checkout_operation_id)
  where checkout_operation_id is not null;

-- 3. Add checkout_operation_id to buyer_pro_subscriptions
do $$ begin
  if not exists (
    select 1 from information_schema.columns
    where table_schema = 'public'
      and table_name = 'buyer_pro_subscriptions'
      and column_name = 'checkout_operation_id'
  ) then
    alter table public.buyer_pro_subscriptions
      add column checkout_operation_id uuid;
  end if;
end $$;

create index if not exists buyer_pro_subscriptions_checkout_op_idx
  on public.buyer_pro_subscriptions (checkout_operation_id)
  where checkout_operation_id is not null;

-- 4. Add checkout_operation_id to supplier_memberships_v2
do $$ begin
  if not exists (
    select 1 from information_schema.columns
    where table_schema = 'public'
      and table_name = 'supplier_memberships_v2'
      and column_name = 'checkout_operation_id'
  ) then
    alter table public.supplier_memberships_v2
      add column checkout_operation_id uuid;
  end if;
end $$;

create index if not exists supplier_memberships_v2_checkout_op_idx
  on public.supplier_memberships_v2 (checkout_operation_id)
  where checkout_operation_id is not null;

-- 5. RPC: Create or retrieve a pending checkout operation
-- If a pending operation already exists for the same (product_type, company_id, entity),
-- return it instead of creating a new one. This handles the retry case.
create or replace function public.get_or_create_checkout_operation(
  p_checkout_operation_id uuid,
  p_product_type text,
  p_company_id uuid,
  p_user_id uuid,
  p_rfq_project_id uuid default null,
  p_supplier_id uuid default null
)
returns public.checkout_operations
language plpgsql
security definer
set search_path = public
as $$
declare
  v_op public.checkout_operations%rowtype;
begin
  -- First, try to find by the provided operation ID (retry case)
  select * into v_op
  from checkout_operations
  where checkout_operation_id = p_checkout_operation_id
  limit 1;

  if found then
    return v_op;
  end if;

  -- Second, for disclosure: check if there's a pending operation for the same project+company
  if p_product_type = 'buyer_disclosure' and p_rfq_project_id is not null then
    select * into v_op
    from checkout_operations
    where product_type = 'buyer_disclosure'
      and company_id = p_company_id
      and rfq_project_id = p_rfq_project_id
      and status = 'pending'
    order by created_at desc
    limit 1;

    if found then
      return v_op;
    end if;
  end if;

  -- For buyer_pro: check if there's a pending operation for the same company
  if p_product_type = 'buyer_pro' then
    select * into v_op
    from checkout_operations
    where product_type = 'buyer_pro'
      and company_id = p_company_id
      and status = 'pending'
    order by created_at desc
    limit 1;

    if found then
      return v_op;
    end if;
  end if;

  -- For supplier_membership: check if there's a pending operation for the same supplier
  if p_product_type = 'supplier_membership' and p_supplier_id is not null then
    select * into v_op
    from checkout_operations
    where product_type = 'supplier_membership'
      and company_id = p_company_id
      and supplier_id = p_supplier_id
      and status = 'pending'
    order by created_at desc
    limit 1;

    if found then
      return v_op;
    end if;
  end if;

  -- No existing pending operation — create a new one
  insert into checkout_operations (
    checkout_operation_id, product_type, company_id, user_id,
    rfq_project_id, supplier_id, status
  ) values (
    p_checkout_operation_id, p_product_type, p_company_id, p_user_id,
    p_rfq_project_id, p_supplier_id, 'pending'
  ) returning * into v_op;

  return v_op;
end;
$$;

-- 6. RPC: Update checkout operation with Stripe session ID
create or replace function public.update_checkout_operation_stripe_session(
  p_checkout_operation_id uuid,
  p_stripe_checkout_session_id text,
  p_stripe_customer_id text default null
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
  update checkout_operations
  set stripe_checkout_session_id = p_stripe_checkout_session_id,
      stripe_customer_id = coalesce(p_stripe_customer_id, stripe_customer_id),
      updated_at = now()
  where checkout_operation_id = p_checkout_operation_id
    and status = 'pending';

  return found;
end;
$$;

-- 7. RPC: Complete a checkout operation
create or replace function public.complete_checkout_operation(
  p_checkout_operation_id uuid
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
  update checkout_operations
  set status = 'completed',
      updated_at = now()
  where checkout_operation_id = p_checkout_operation_id
    and status in ('pending', 'completed');  -- idempotent: already completed is OK

  return found;
end;
$$;

-- 8. RPC: Fail a checkout operation
create or replace function public.fail_checkout_operation(
  p_checkout_operation_id uuid
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
  update checkout_operations
  set status = 'failed',
      updated_at = now()
  where checkout_operation_id = p_checkout_operation_id
    and status = 'pending';

  return found;
end;
$$;

-- Grant access
grant select, insert, update on public.checkout_operations to anon, authenticated, service_role;
grant execute on function public.get_or_create_checkout_operation to anon, authenticated, service_role;
grant execute on function public.update_checkout_operation_stripe_session to anon, authenticated, service_role;
grant execute on function public.complete_checkout_operation to anon, authenticated, service_role;
grant execute on function public.fail_checkout_operation to anon, authenticated, service_role;
