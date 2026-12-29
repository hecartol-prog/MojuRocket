-- ═══════════════════════════════════════════════════════════════════════════
-- PART 8: Opportunity State Machine + Supplier Quotations
-- ═══════════════════════════════════════════════════════════════════════════
--
-- 1. Extends opportunity_status enum with new states
-- 2. Adds columns to rfq_opportunities for the state machine
-- 3. Creates supplier_quotations table (versioned, opportunity-linked)
-- 4. Adds RLS policies for supplier_quotations
-- 5. Adds missing indexes
--
-- COMMERCIAL MODEL (authoritative):
--   Supplier: $299/year, 10-opportunity guarantee, NO credits
--   Buyer: FREE reference cost + 0.07% disclosure fee
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. Extend opportunity_status enum with new states
-- ---------------------------------------------------------------------------

do $$ begin
  alter type public.opportunity_status add value if not exists 'assigned';
exception when others then
  raise notice 'assigned value note: %', sqlerrm;
end $$;

do $$ begin
  alter type public.opportunity_status add value if not exists 'viewed';
exception when others then
  raise notice 'viewed value note: %', sqlerrm;
end $$;

do $$ begin
  alter type public.opportunity_status add value if not exists 'accepted';
exception when others then
  raise notice 'accepted value note: %', sqlerrm;
end $$;

do $$ begin
  alter type public.opportunity_status add value if not exists 'declined';
exception when others then
  raise notice 'declined value note: %', sqlerrm;
end $$;

do $$ begin
  alter type public.opportunity_status add value if not exists 'quotation_submitted';
exception when others then
  raise notice 'quotation_submitted value note: %', sqlerrm;
end $$;

do $$ begin
  alter type public.opportunity_status add value if not exists 'quotation_revised';
exception when others then
  raise notice 'quotation_revised value note: %', sqlerrm;
end $$;

do $$ begin
  alter type public.opportunity_status add value if not exists 'expired';
exception when others then
  raise notice 'expired value note: %', sqlerrm;
end $$;


-- ---------------------------------------------------------------------------
-- 2. Add state machine columns to rfq_opportunities
-- ---------------------------------------------------------------------------

alter table public.rfq_opportunities
  add column if not exists viewed_at timestamptz,
  add column if not exists accepted_at timestamptz,
  add column if not exists declined_at timestamptz,
  add column if not exists decline_reason text,
  add column if not exists quotation_id uuid,
  add column if not exists match_reasons jsonb not null default '[]'::jsonb,
  add column if not exists qualification_basis text,
  add column if not exists responded_at timestamptz;


-- ---------------------------------------------------------------------------
-- 3. Create supplier_quotations table
-- ---------------------------------------------------------------------------

create table if not exists public.supplier_quotations (
  id uuid primary key default gen_random_uuid(),

  -- Links to opportunity and RFQ
  rfq_opportunity_id uuid not null references public.rfq_opportunities(id) on delete cascade,
  rfq_project_id uuid not null references public.rfq_projects(id) on delete cascade,
  supplier_id uuid not null references public.suppliers(id) on delete cascade,
  company_id uuid not null references public.companies(id) on delete cascade,

  -- Versioning (immutable submissions — revisions create new versions)
  version integer not null default 1,

  -- Quotation content
  amount numeric(15,2) not null,
  currency text not null default 'USD',
  lead_time_days integer,
  validity_days integer,
  notes text,
  commercial_terms jsonb not null default '{}'::jsonb,
  quotation_date date,

  -- Original supplier-submitted values (preserved even after normalization)
  original_amount numeric(15,2),
  original_currency text,
  original_lead_time_days integer,
  original_notes text,

  -- Normalized values (filled by normalization engine)
  normalized_amount numeric(15,2),
  normalized_currency text,

  -- Metadata
  submitted_by uuid references public.users(id) on delete set null,
  submitted_at timestamptz not null default now(),
  status text not null default 'submitted',  -- submitted, superseded, invalidated

  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Indexes
create index if not exists sq_opportunity_idx
  on public.supplier_quotations (rfq_opportunity_id);

create index if not exists sq_project_idx
  on public.supplier_quotations (rfq_project_id);

create index if not exists sq_supplier_idx
  on public.supplier_quotations (supplier_id);

create index if not exists sq_company_idx
  on public.supplier_quotations (company_id);

-- One latest version per opportunity
create unique index if not exists sq_opportunity_version_uniq
  on public.supplier_quotations (rfq_opportunity_id, version);


-- ---------------------------------------------------------------------------
-- 4. RLS Policies for supplier_quotations
-- ---------------------------------------------------------------------------

alter table public.supplier_quotations enable row level security;

-- Suppliers can read their own quotations
create policy "sq_supplier_read" on public.supplier_quotations
  for select using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );

-- Staff can insert (system creates on supplier's behalf)
create policy "sq_staff_write" on public.supplier_quotations
  for insert with check (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );

-- Staff can update (normalization, status changes)
create policy "sq_staff_update" on public.supplier_quotations
  for update using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  )
  with check (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );


-- ---------------------------------------------------------------------------
-- 5. Additional indexes on rfq_opportunities for state queries
-- ---------------------------------------------------------------------------

create index if not exists ro_status_idx
  on public.rfq_opportunities (status);

create index if not exists ro_project_idx
  on public.rfq_opportunities (rfq_project_id);

create index if not exists ro_company_idx
  on public.rfq_opportunities (company_id);

create index if not exists ro_dispatched_idx
  on public.rfq_opportunities (supplier_id, dispatched_at)
  where dispatched_at is not null;


-- ---------------------------------------------------------------------------
-- 6. Add disclosure_revoke support to disclosure_payments
-- ---------------------------------------------------------------------------

alter table public.disclosure_payments
  add column if not exists revoked_at timestamptz,
  add column if not exists revoke_reason text;


-- ---------------------------------------------------------------------------
-- 7. Track this migration
-- ---------------------------------------------------------------------------

insert into public.schema_migrations (id, description)
values ('20260906000000', 'Part 8: opportunity state machine + supplier_quotations')
on conflict (id) do nothing;
