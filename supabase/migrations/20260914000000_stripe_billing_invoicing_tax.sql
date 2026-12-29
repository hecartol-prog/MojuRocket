-- Stripe billing/invoicing records are tenant-scoped to MUJU companies.
create table if not exists public.stripe_billing_customers (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references public.companies(id) on delete cascade,
  stripe_customer_id text not null unique,
  email text,
  name text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create unique index if not exists stripe_billing_customers_company_uniq
  on public.stripe_billing_customers(company_id);

create table if not exists public.stripe_billing_invoices (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references public.companies(id) on delete cascade,
  stripe_invoice_id text not null unique,
  stripe_customer_id text not null,
  status text not null,
  amount_cents bigint not null check (amount_cents > 0),
  currency text not null,
  description text not null,
  hosted_invoice_url text,
  invoice_pdf text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists stripe_billing_invoices_company_idx
  on public.stripe_billing_invoices(company_id, created_at desc);

alter table public.stripe_billing_customers enable row level security;
alter table public.stripe_billing_invoices enable row level security;

drop policy if exists stripe_billing_customers_select on public.stripe_billing_customers;
create policy stripe_billing_customers_select on public.stripe_billing_customers
  for select using (company_id = private.user_company_id() or private.is_muju_staff());

drop policy if exists stripe_billing_invoices_select on public.stripe_billing_invoices;
create policy stripe_billing_invoices_select on public.stripe_billing_invoices
  for select using (company_id = private.user_company_id() or private.is_muju_staff());

-- Writes are performed server-side with the Supabase service role after
-- authorization checks; end users do not receive INSERT/UPDATE policies.
