-- Structured quotation scenarios: optional alternatives on one RFQ / one base spec.
-- Additive only. Existing RFQs without rows behave exactly as before.

create table public.quotation_scenarios (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  scenario_code text not null,
  name text not null,
  description text,
  overrides jsonb not null default '{}'::jsonb,
  overrides_hash text not null,
  status text not null default 'active' check (status in ('active', 'withdrawn')),
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index quotation_scenarios_project_idx
  on public.quotation_scenarios (rfq_project_id, sort_order);

create unique index quotation_scenarios_active_code_idx
  on public.quotation_scenarios (rfq_project_id, scenario_code)
  where status = 'active';

create unique index quotation_scenarios_active_hash_idx
  on public.quotation_scenarios (rfq_project_id, overrides_hash)
  where status = 'active';

create trigger quotation_scenarios_updated_at
  before update on public.quotation_scenarios
  for each row execute function private.set_updated_at();

comment on table public.quotation_scenarios is
  'Buyer-requested quotation alternatives. overrides JSONB holds only fields that differ from rfq_specifications.spec.';
comment on column public.quotation_scenarios.overrides is
  'Partial InjectionMoldSpecification fields. Unspecified values inherit from the base specification at read/cost time.';

alter table public.cost_benchmarks
  add column if not exists quotation_scenario_id uuid references public.quotation_scenarios (id) on delete set null;

create index cost_benchmarks_scenario_idx
  on public.cost_benchmarks (rfq_project_id, quotation_scenario_id, created_at desc);

alter table public.normalized_quotes
  add column if not exists quotation_scenario_id uuid references public.quotation_scenarios (id) on delete set null;

alter table public.normalized_quotes
  drop constraint if exists normalized_quotes_supplier_quote_id_key;

create unique index normalized_quotes_legacy_quote_idx
  on public.normalized_quotes (supplier_quote_id)
  where quotation_scenario_id is null;

create unique index normalized_quotes_quote_scenario_idx
  on public.normalized_quotes (supplier_quote_id, quotation_scenario_id)
  where quotation_scenario_id is not null;

create index normalized_quotes_scenario_idx
  on public.normalized_quotes (rfq_project_id, quotation_scenario_id);

comment on column public.cost_benchmarks.quotation_scenario_id is
  'Null for historical single-spec RFQs. When set, this reference estimate applies only to that quotation scenario.';
comment on column public.normalized_quotes.quotation_scenario_id is
  'Null for historical single-spec quotes. When set, this factory price applies only to that quotation scenario.';

alter table public.quotation_scenarios enable row level security;

create policy quotation_scenarios_select on public.quotation_scenarios
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy quotation_scenarios_write on public.quotation_scenarios
  for all using (company_id = private.user_company_id() or private.is_muju_staff())
  with check (company_id = private.user_company_id() or private.is_muju_staff());
