-- Additive, versioned storage for the separate engineering should-cost engine.
-- Existing cost_benchmarks and all historical quotation records remain untouched.

create table public.engineering_rate_registry (
  id uuid primary key default gen_random_uuid(),
  category text not null check (category in (
    'mold_steel', 'mold_base', 'cnc_machining', 'edm', 'wire_cutting',
    'heat_treatment', 'standard_components', 'hot_runner', 'mechanisms',
    'cooling_ejection', 'finishing', 'assembly', 'trials_validation',
    'inspection_qc', 'packaging'
  )),
  item_code text not null,
  unit text not null,
  unit_rate numeric(20, 6) not null check (unit_rate > 0),
  currency char(3) not null check (currency = upper(currency)),
  region_code text not null,
  evidence_type text not null check (evidence_type in (
    'manufacturer_rate_sheet', 'material_invoice', 'machine_rate_card',
    'component_supplier_quote', 'internal_verified_rate', 'other'
  )),
  source text not null,
  source_reference text not null,
  source_date date not null,
  effective_from date not null,
  effective_to date,
  approval_status text not null default 'unapproved'
    check (approval_status in ('unverified', 'unapproved', 'approved', 'rejected')),
  version text not null,
  active boolean not null default true,
  assumptions text,
  created_by uuid references public.users(id) on delete restrict,
  approved_by uuid references public.users(id) on delete restrict,
  approved_at timestamptz,
  approval_reason text,
  created_at timestamptz not null default now(),
  check (effective_to is null or effective_to >= effective_from),
  unique (category, item_code, region_code, version)
);

create index engineering_rates_lookup_idx
  on public.engineering_rate_registry (category, item_code, region_code, effective_from desc)
  where active = true;
create index engineering_rates_approval_idx
  on public.engineering_rate_registry (approval_status, active);

create table public.engineering_fx_observations (
  id uuid primary key default gen_random_uuid(),
  base_currency char(3) not null check (base_currency = upper(base_currency)),
  quote_currency char(3) not null check (quote_currency = upper(quote_currency)),
  exchange_rate numeric(24, 12) not null check (exchange_rate > 0),
  rate_direction text not null default 'quote_per_base'
    check (rate_direction = 'quote_per_base'),
  observed_at timestamptz not null,
  effective_date date not null,
  effective_to date,
  source text not null,
  source_reference text not null,
  retrieved_at timestamptz not null,
  rate_type text not null check (rate_type in ('reference', 'market', 'user_confirmed', 'other')),
  source_version text not null,
  created_by uuid references public.users(id) on delete restrict,
  created_at timestamptz not null default now(),
  check (base_currency <> quote_currency),
  check (effective_to is null or effective_to >= effective_date)
);

create index engineering_fx_lookup_idx
  on public.engineering_fx_observations (base_currency, quote_currency, effective_date desc);

create table public.engineering_cost_estimates (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects(id) on delete restrict,
  company_id uuid not null references public.companies(id) on delete restrict,
  specification_id uuid references public.rfq_specifications(id) on delete restrict,
  revision integer not null check (revision > 0),
  engine_name text not null,
  engine_version text not null,
  rules_version text not null,
  eligibility text not null check (eligibility in ('CALCULABLE', 'PROVISIONAL', 'INSUFFICIENT DATA')),
  eligibility_reasons jsonb not null default '[]'::jsonb,
  currency char(3) not null check (currency = upper(currency)),
  total_amount numeric(20, 2),
  content_hash char(64) not null,
  calculation_snapshot jsonb not null,
  created_by uuid references public.users(id) on delete restrict,
  created_at timestamptz not null default now(),
  check (total_amount is null or total_amount >= 0),
  unique (rfq_project_id, revision),
  unique (rfq_project_id, content_hash)
);

create index engineering_cost_estimates_project_revision_idx
  on public.engineering_cost_estimates (rfq_project_id, revision desc);
create index engineering_cost_estimates_company_idx
  on public.engineering_cost_estimates (company_id, created_at desc);

create or replace function private.prevent_engineering_rate_content_change()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'Engineering rate records cannot be deleted; deactivate or supersede them.';
  end if;
  if (to_jsonb(new) - array['approval_status', 'approved_by', 'approved_at', 'approval_reason', 'active'])
     is distinct from
     (to_jsonb(old) - array['approval_status', 'approved_by', 'approved_at', 'approval_reason', 'active']) then
    raise exception 'Engineering rate content is immutable; insert a new version instead.';
  end if;
  return new;
end;
$$;

create trigger engineering_rate_content_immutable
  before update or delete on public.engineering_rate_registry
  for each row execute function private.prevent_engineering_rate_content_change();

create or replace function private.prevent_engineering_record_mutation()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
begin
  raise exception '% rows are immutable; insert a new version instead.', tg_table_name;
  return null;
end;
$$;

create trigger engineering_fx_observation_immutable
  before update or delete on public.engineering_fx_observations
  for each row execute function private.prevent_engineering_record_mutation();
create trigger engineering_cost_estimate_immutable
  before update or delete on public.engineering_cost_estimates
  for each row execute function private.prevent_engineering_record_mutation();

alter table public.engineering_rate_registry enable row level security;
alter table public.engineering_fx_observations enable row level security;
alter table public.engineering_cost_estimates enable row level security;

grant select on public.engineering_rate_registry,
  public.engineering_fx_observations,
  public.engineering_cost_estimates to authenticated;
grant select, insert, update on public.engineering_rate_registry to service_role;
grant select, insert on public.engineering_fx_observations,
  public.engineering_cost_estimates to service_role;

create policy engineering_rates_staff_select on public.engineering_rate_registry
  for select using (private.is_muju_staff());
create policy engineering_fx_staff_select on public.engineering_fx_observations
  for select using (private.is_muju_staff());
create policy engineering_estimates_select on public.engineering_cost_estimates
  for select using (
    company_id = private.user_company_id()
    or private.is_muju_staff()
  );

-- Mutations use the service-role API after explicit server-side staff and
-- project-ownership checks. No authenticated write policy is intentionally
-- defined for rates, FX observations, or immutable estimate snapshots.

comment on table public.engineering_rate_registry is
  'Evidence-backed, effective-dated manufacturing rates. New records default to unapproved; no rates are seeded.';
comment on table public.engineering_fx_observations is
  'Immutable dated FX observations used only when a calculation must convert a rate into USD.';
comment on table public.engineering_cost_estimates is
  'Append-only, reproducible engineering estimate revisions. Snapshot includes exact inputs, rates, FX and ledger.';
