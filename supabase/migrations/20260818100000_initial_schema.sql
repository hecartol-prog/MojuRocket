-- MUJU ROCKET initial schema, RLS, storage, and seed configuration.
-- Roles live in public.users AND auth.users.raw_app_meta_data (never user_metadata).

create extension if not exists pgcrypto with schema extensions;

create schema if not exists private;

-- ---------------------------------------------------------------------------
-- Enums
-- ---------------------------------------------------------------------------
create type public.user_role as enum ('buyer', 'muju_operator', 'muju_admin');
create type public.rfq_status as enum (
  'draft',
  'uploaded',
  'extracting',
  'pending_review',
  'specs_approved',
  'cost_ready',
  'matching',
  'discovery_unlocked',
  'rfq_dispatched',
  'quotes_received',
  'normalized',
  'recommended',
  'completed',
  'cancelled'
);
create type public.verification_status as enum ('unverified', 'desktop_verified', 'audited');
create type public.quote_source as enum ('pdf', 'excel', 'email', 'image', 'manual');
create type public.payment_status as enum ('pending', 'paid', 'failed', 'refunded');
create type public.pricing_product as enum (
  'cost_intelligence',
  'supplier_discovery',
  'competitive_rfq',
  'managed_procurement'
);

-- ---------------------------------------------------------------------------
-- Identity
-- ---------------------------------------------------------------------------
create table public.companies (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.users (
  id uuid primary key references auth.users (id) on delete cascade,
  company_id uuid references public.companies (id) on delete set null,
  email text not null,
  full_name text,
  role public.user_role not null default 'buyer',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index users_company_id_idx on public.users (company_id);

-- ---------------------------------------------------------------------------
-- RFQ
-- ---------------------------------------------------------------------------
create table public.rfq_projects (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references public.companies (id) on delete cascade,
  created_by uuid not null references public.users (id),
  process_code text not null default 'injection_mold',
  title text not null,
  status public.rfq_status not null default 'draft',
  needs_human_review boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index rfq_projects_company_id_idx on public.rfq_projects (company_id);
create index rfq_projects_status_idx on public.rfq_projects (status);

create table public.rfq_files (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  storage_path text not null,
  file_name text not null,
  mime_type text,
  file_size bigint,
  uploaded_by uuid references public.users (id),
  created_at timestamptz not null default now()
);

create table public.rfq_specifications (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null unique references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  process_code text not null default 'injection_mold',
  spec jsonb not null default '{}'::jsonb,
  extraction_confidence numeric,
  status text not null default 'draft' check (status in ('draft', 'pending_review', 'approved')),
  extracted_at timestamptz,
  approved_at timestamptz,
  approved_by uuid references public.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.rfq_analysis (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  classification jsonb,
  missing_information jsonb,
  complexity jsonb,
  cost_drivers jsonb,
  red_flags jsonb,
  procurement_guidance jsonb,
  confidence numeric,
  needs_human_review boolean not null default false,
  ai_model text,
  created_at timestamptz not null default now()
);

-- REFERENCE / SHOULD-COST — never a factory quote
create table public.cost_benchmarks (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  estimate_type text not null default 'REFERENCE_SHOULD_COST',
  currency text not null default 'USD',
  low_amount numeric not null,
  target_amount numeric not null,
  high_amount numeric not null,
  confidence numeric,
  complexity text,
  cost_drivers jsonb not null default '[]'::jsonb,
  assumptions jsonb not null default '[]'::jsonb,
  missing_information jsonb not null default '[]'::jsonb,
  red_flags jsonb not null default '[]'::jsonb,
  engine_version text not null default 'injection_mold_v1',
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Suppliers (private database, not a marketplace)
-- ---------------------------------------------------------------------------
create table public.suppliers (
  id uuid primary key default gen_random_uuid(),
  company_name text not null,
  legal_name text,
  location_city text,
  location_province text,
  location_country text not null default 'China',
  manufacturing_processes text[] not null default array['injection_mold']::text[],
  mold_capabilities jsonb not null default '{}'::jsonb,
  cnc_capabilities jsonb not null default '{}'::jsonb,
  materials text[] not null default '{}'::text[],
  equipment jsonb not null default '[]'::jsonb,
  machine_capacity text,
  certifications text[] not null default '{}'::text[],
  export_experience boolean,
  industries text[] not null default '{}'::text[],
  typical_project_size text,
  estimated_price_positioning text,
  lead_time_capability text,
  communication_rating numeric,
  technical_rating numeric,
  reliability_rating numeric,
  verification_status public.verification_status not null default 'unverified',
  internal_notes text,
  source text,
  last_verified_date date,
  contact_name text,
  contact_email text,
  contact_phone text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.supplier_capabilities (
  id uuid primary key default gen_random_uuid(),
  supplier_id uuid not null references public.suppliers (id) on delete cascade,
  process_code text not null,
  details jsonb not null default '{}'::jsonb,
  unique (supplier_id, process_code)
);

create table public.matching_weight_profiles (
  id uuid primary key default gen_random_uuid(),
  process_code text not null unique,
  technical_fit numeric not null default 0.30,
  process_capability numeric not null default 0.20,
  material_experience numeric not null default 0.10,
  complexity_fit numeric not null default 0.10,
  historical_performance numeric not null default 0.15,
  price_competitiveness numeric not null default 0.10,
  lead_time_capability numeric not null default 0.05,
  updated_at timestamptz not null default now()
);

create table public.supplier_matches (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  supplier_id uuid not null references public.suppliers (id) on delete cascade,
  scores jsonb not null default '{}'::jsonb,
  total_score numeric not null,
  selected_for_rfq boolean not null default false,
  identity_revealed boolean not null default false,
  revealed_at timestamptz,
  created_at timestamptz not null default now(),
  unique (rfq_project_id, supplier_id)
);

create table public.supplier_rfq_requests (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  supplier_id uuid not null references public.suppliers (id) on delete cascade,
  status text not null default 'pending' check (status in ('pending', 'sent', 'responded', 'declined', 'expired')),
  sent_at timestamptz,
  package_notes text,
  created_at timestamptz not null default now()
);

-- FACTORY QUOTE — commercial ground truth
create table public.supplier_quotes (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  supplier_id uuid not null references public.suppliers (id) on delete cascade,
  source_type public.quote_source not null default 'manual',
  storage_path text,
  file_name text,
  raw_text text,
  raw_payload jsonb,
  uploaded_by uuid references public.users (id),
  created_at timestamptz not null default now()
);

create table public.normalized_quotes (
  id uuid primary key default gen_random_uuid(),
  supplier_quote_id uuid not null unique references public.supplier_quotes (id) on delete cascade,
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  supplier_id uuid not null references public.suppliers (id) on delete cascade,
  currency text not null default 'USD',
  mold_price numeric,
  part_price numeric,
  material text,
  steel text,
  cavities integer,
  hot_runner text,
  included_operations jsonb not null default '[]'::jsonb,
  excluded_operations jsonb not null default '[]'::jsonb,
  surface_treatment text,
  texture text,
  inspection text,
  packaging text,
  lead_time_days integer,
  payment_terms text,
  warranty text,
  tooling_life text,
  certifications jsonb not null default '[]'::jsonb,
  assumptions jsonb not null default '[]'::jsonb,
  exceptions jsonb not null default '[]'::jsonb,
  anomalies jsonb not null default '[]'::jsonb,
  reviewed boolean not null default false,
  reviewed_by uuid references public.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- MUJU RECOMMENDATION — distinct from estimate and factory quote
create table public.recommendations (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null unique references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  recommended_supplier_id uuid references public.suppliers (id),
  alternative_supplier_id uuid references public.suppliers (id),
  lowest_price_supplier_id uuid references public.suppliers (id),
  payload jsonb not null default '{}'::jsonb,
  status text not null default 'draft' check (status in ('draft', 'approved')),
  approved_by uuid references public.users (id),
  approved_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.pricing_plans (
  id uuid primary key default gen_random_uuid(),
  code text not null unique,
  name text not null,
  product_type public.pricing_product not null,
  amount_cents integer,
  percentage_bps integer,
  currency text not null default 'USD',
  active boolean not null default true,
  created_at timestamptz not null default now()
);

create table public.payments (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references public.companies (id) on delete cascade,
  rfq_project_id uuid references public.rfq_projects (id) on delete set null,
  pricing_plan_id uuid references public.pricing_plans (id),
  stripe_checkout_session_id text,
  stripe_payment_intent_id text,
  amount_cents integer,
  currency text not null default 'USD',
  status public.payment_status not null default 'pending',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.projects (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null unique references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  status text not null default 'active',
  fee_percentage numeric,
  notes text,
  started_at timestamptz not null default now()
);

create table public.audit_logs (
  id uuid primary key default gen_random_uuid(),
  actor_id uuid references public.users (id),
  company_id uuid references public.companies (id),
  action text not null,
  entity_type text not null,
  entity_id uuid,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index audit_logs_company_id_idx on public.audit_logs (company_id);
create index audit_logs_entity_idx on public.audit_logs (entity_type, entity_id);

create table public.human_corrections (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  field_path text not null,
  ai_value jsonb,
  human_value jsonb,
  corrected_by uuid references public.users (id),
  created_at timestamptz not null default now()
);

create table public.quote_outcomes (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  selected_supplier_id uuid references public.suppliers (id),
  factory_quoted_amount numeric,
  final_price numeric,
  quality_result text,
  delivery_result text,
  customer_feedback text,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- updated_at trigger
-- ---------------------------------------------------------------------------
create or replace function private.set_updated_at()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create trigger companies_updated_at before update on public.companies
  for each row execute function private.set_updated_at();
create trigger users_updated_at before update on public.users
  for each row execute function private.set_updated_at();
create trigger rfq_projects_updated_at before update on public.rfq_projects
  for each row execute function private.set_updated_at();
create trigger rfq_specifications_updated_at before update on public.rfq_specifications
  for each row execute function private.set_updated_at();
create trigger suppliers_updated_at before update on public.suppliers
  for each row execute function private.set_updated_at();
create trigger normalized_quotes_updated_at before update on public.normalized_quotes
  for each row execute function private.set_updated_at();
create trigger recommendations_updated_at before update on public.recommendations
  for each row execute function private.set_updated_at();
create trigger payments_updated_at before update on public.payments
  for each row execute function private.set_updated_at();

-- ---------------------------------------------------------------------------
-- Auth helpers (SECURITY DEFINER lives in private schema)
-- ---------------------------------------------------------------------------
create or replace function private.user_role()
returns text
language sql
stable
security definer
set search_path = public
as $$
  select coalesce(
    auth.jwt() -> 'app_metadata' ->> 'role',
    (select role::text from public.users where id = auth.uid())
  );
$$;

create or replace function private.user_company_id()
returns uuid
language sql
stable
security definer
set search_path = public
as $$
  select coalesce(
    nullif(auth.jwt() -> 'app_metadata' ->> 'company_id', '')::uuid,
    (select company_id from public.users where id = auth.uid())
  );
$$;

create or replace function private.is_muju_staff()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select coalesce(private.user_role() in ('muju_operator', 'muju_admin'), false);
$$;

create or replace function private.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.users (id, email, full_name, role)
  values (
    new.id,
    coalesce(new.email, ''),
    coalesce(new.raw_user_meta_data ->> 'full_name', ''),
    'buyer'
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function private.handle_new_user();

-- ---------------------------------------------------------------------------
-- RLS
-- ---------------------------------------------------------------------------
alter table public.companies enable row level security;
alter table public.users enable row level security;
alter table public.rfq_projects enable row level security;
alter table public.rfq_files enable row level security;
alter table public.rfq_specifications enable row level security;
alter table public.rfq_analysis enable row level security;
alter table public.cost_benchmarks enable row level security;
alter table public.suppliers enable row level security;
alter table public.supplier_capabilities enable row level security;
alter table public.matching_weight_profiles enable row level security;
alter table public.supplier_matches enable row level security;
alter table public.supplier_rfq_requests enable row level security;
alter table public.supplier_quotes enable row level security;
alter table public.normalized_quotes enable row level security;
alter table public.recommendations enable row level security;
alter table public.pricing_plans enable row level security;
alter table public.payments enable row level security;
alter table public.projects enable row level security;
alter table public.audit_logs enable row level security;
alter table public.human_corrections enable row level security;
alter table public.quote_outcomes enable row level security;

-- companies
create policy companies_select on public.companies
  for select using (id = private.user_company_id() or private.is_muju_staff());
create policy companies_update on public.companies
  for update using (id = private.user_company_id() or private.is_muju_staff());

-- users
create policy users_select on public.users
  for select using (
    id = auth.uid()
    or company_id = private.user_company_id()
    or private.is_muju_staff()
  );
create policy users_update_self on public.users
  for update using (id = auth.uid())
  with check (id = auth.uid() and role = (select u.role from public.users u where u.id = auth.uid()));

-- tenant-scoped helper pattern for RFQ tables
create policy rfq_projects_select on public.rfq_projects
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy rfq_projects_insert on public.rfq_projects
  for insert with check (company_id = private.user_company_id() or private.is_muju_staff());
create policy rfq_projects_update on public.rfq_projects
  for update using (company_id = private.user_company_id() or private.is_muju_staff());

create policy rfq_files_select on public.rfq_files
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy rfq_files_insert on public.rfq_files
  for insert with check (company_id = private.user_company_id() or private.is_muju_staff());

create policy rfq_specifications_select on public.rfq_specifications
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy rfq_specifications_write on public.rfq_specifications
  for all using (company_id = private.user_company_id() or private.is_muju_staff())
  with check (company_id = private.user_company_id() or private.is_muju_staff());

create policy rfq_analysis_select on public.rfq_analysis
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy rfq_analysis_write on public.rfq_analysis
  for all using (company_id = private.user_company_id() or private.is_muju_staff())
  with check (company_id = private.user_company_id() or private.is_muju_staff());

create policy cost_benchmarks_select on public.cost_benchmarks
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy cost_benchmarks_write on public.cost_benchmarks
  for all using (company_id = private.user_company_id() or private.is_muju_staff())
  with check (company_id = private.user_company_id() or private.is_muju_staff());

-- suppliers: staff only. Buyers receive redacted payloads from the API after payment.
create policy suppliers_staff_all on public.suppliers
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy supplier_capabilities_staff on public.supplier_capabilities
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy matching_weights_select on public.matching_weight_profiles
  for select using (auth.uid() is not null);
create policy matching_weights_staff_write on public.matching_weight_profiles
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy supplier_matches_select on public.supplier_matches
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy supplier_matches_write on public.supplier_matches
  for all using (company_id = private.user_company_id() or private.is_muju_staff())
  with check (company_id = private.user_company_id() or private.is_muju_staff());

create policy supplier_rfq_requests_select on public.supplier_rfq_requests
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy supplier_rfq_requests_write on public.supplier_rfq_requests
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy supplier_quotes_select on public.supplier_quotes
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy supplier_quotes_write on public.supplier_quotes
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy normalized_quotes_select on public.normalized_quotes
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy normalized_quotes_write on public.normalized_quotes
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy recommendations_select on public.recommendations
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy recommendations_write on public.recommendations
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy pricing_plans_select on public.pricing_plans
  for select using (active = true or private.is_muju_staff());

create policy payments_select on public.payments
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy payments_insert on public.payments
  for insert with check (company_id = private.user_company_id() or private.is_muju_staff());

create policy projects_select on public.projects
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy projects_write on public.projects
  for all using (company_id = private.user_company_id() or private.is_muju_staff())
  with check (company_id = private.user_company_id() or private.is_muju_staff());

create policy audit_logs_select on public.audit_logs
  for select using (private.is_muju_staff() or (company_id = private.user_company_id() and actor_id = auth.uid()));
create policy audit_logs_insert on public.audit_logs
  for insert with check (auth.uid() is not null);

create policy human_corrections_select on public.human_corrections
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy human_corrections_insert on public.human_corrections
  for insert with check (company_id = private.user_company_id() or private.is_muju_staff());

create policy quote_outcomes_select on public.quote_outcomes
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
create policy quote_outcomes_write on public.quote_outcomes
  for all using (company_id = private.user_company_id() or private.is_muju_staff())
  with check (company_id = private.user_company_id() or private.is_muju_staff());

-- ---------------------------------------------------------------------------
-- Storage
-- ---------------------------------------------------------------------------
insert into storage.buckets (id, name, public)
values
  ('rfq-files', 'rfq-files', false),
  ('quote-files', 'quote-files', false),
  ('reports', 'reports', false)
on conflict (id) do nothing;

create policy rfq_files_storage_select on storage.objects
  for select using (
    bucket_id = 'rfq-files'
    and (
      private.is_muju_staff()
      or (storage.foldername(name))[1] = private.user_company_id()::text
    )
  );
create policy rfq_files_storage_insert on storage.objects
  for insert with check (
    bucket_id = 'rfq-files'
    and (
      private.is_muju_staff()
      or (storage.foldername(name))[1] = private.user_company_id()::text
    )
  );
create policy rfq_files_storage_update on storage.objects
  for update using (
    bucket_id = 'rfq-files'
    and (
      private.is_muju_staff()
      or (storage.foldername(name))[1] = private.user_company_id()::text
    )
  );

create policy quote_files_staff on storage.objects
  for all using (bucket_id = 'quote-files' and private.is_muju_staff())
  with check (bucket_id = 'quote-files' and private.is_muju_staff());

create policy reports_select on storage.objects
  for select using (
    bucket_id = 'reports'
    and (
      private.is_muju_staff()
      or (storage.foldername(name))[1] = private.user_company_id()::text
    )
  );
create policy reports_staff_write on storage.objects
  for insert with check (bucket_id = 'reports' and private.is_muju_staff());
create policy reports_staff_update on storage.objects
  for update using (bucket_id = 'reports' and private.is_muju_staff());

-- ---------------------------------------------------------------------------
-- Seed configuration (not commercial hard-coding in UI)
-- ---------------------------------------------------------------------------
insert into public.matching_weight_profiles (process_code)
values ('injection_mold');

insert into public.pricing_plans (code, name, product_type, amount_cents, percentage_bps, active)
values
  ('cost_intelligence_free', 'Cost Intelligence', 'cost_intelligence', 0, null, true),
  ('supplier_discovery', 'Supplier Discovery', 'supplier_discovery', 49000, null, true),
  ('competitive_rfq', 'Competitive RFQ', 'competitive_rfq', 149000, null, true),
  ('managed_procurement', 'Managed Procurement', 'managed_procurement', null, 400, true);

insert into public.suppliers (
  company_name, legal_name, location_city, location_province, location_country,
  manufacturing_processes, mold_capabilities, materials, certifications,
  export_experience, industries, typical_project_size, estimated_price_positioning,
  lead_time_capability, communication_rating, technical_rating, reliability_rating,
  verification_status, internal_notes, source, last_verified_date,
  contact_name, contact_email, contact_phone
) values
(
  'Hengda Precision Molds',
  'Ningbo Hengda Precision Mould Co., Ltd.',
  'Ningbo', 'Zhejiang', 'China',
  array['injection_mold']::text[],
  '{"max_tonnage": 800, "hot_runner": true, "classes": ["101","102","103"], "max_cavities": 16}'::jsonb,
  array['ABS','PC','PP','PA','POM','PC/ABS']::text[],
  array['ISO 9001','IATF 16949']::text[],
  true, array['automotive','consumer','industrial']::text[],
  'mid_to_high', 'mid', '4-8 weeks tooling',
  8.5, 9.0, 8.7, 'desktop_verified',
  'Strong on automotive Class 101. Do not expose this note to buyers.',
  'muju_network', '2026-06-01',
  'Ms. Chen', 'sales@hengda.example', '+86-574-0000001'
),
(
  'Suzhou Apex Tooling',
  'Suzhou Apex Mould & Plastic Co., Ltd.',
  'Suzhou', 'Jiangsu', 'China',
  array['injection_mold']::text[],
  '{"max_tonnage": 450, "hot_runner": true, "classes": ["102","103"], "max_cavities": 8}'::jsonb,
  array['ABS','PP','PE','TPE']::text[],
  array['ISO 9001']::text[],
  true, array['consumer','packaging']::text[],
  'low_to_mid', 'aggressive', '3-6 weeks tooling',
  7.5, 7.8, 7.2, 'desktop_verified',
  'Price-aggressive. Watch exclusions on texture and hot runner.',
  'muju_network', '2026-05-15',
  'Mr. Liu', 'quote@apex.example', '+86-512-0000002'
),
(
  'Dongguan WeiChuang Mould',
  'Dongguan WeiChuang Precision Mould Co., Ltd.',
  'Dongguan', 'Guangdong', 'China',
  array['injection_mold']::text[],
  '{"max_tonnage": 1200, "hot_runner": true, "classes": ["101","102"], "max_cavities": 32, "texture": true}'::jsonb,
  array['PC','ABS','PA66','PBT','POM','PMMA']::text[],
  array['ISO 9001','ISO 14001','IATF 16949']::text[],
  true, array['automotive','medical','electronics']::text[],
  'high', 'premium', '6-10 weeks tooling',
  9.0, 9.2, 9.1, 'audited',
  'Best technical fit for complex slides/lifters. Premium price.',
  'muju_network', '2026-07-01',
  'Ms. Wang', 'projects@weichuang.example', '+86-769-0000003'
),
(
  'Taizhou Haihe Molds',
  'Taizhou Haihe Mould Factory',
  'Taizhou', 'Zhejiang', 'China',
  array['injection_mold']::text[],
  '{"max_tonnage": 320, "hot_runner": false, "classes": ["103","104"], "max_cavities": 4}'::jsonb,
  array['PP','PE','PS']::text[],
  array[]::text[],
  false, array['household','packaging']::text[],
  'low', 'budget', '2-5 weeks tooling',
  6.0, 6.5, 6.2, 'unverified',
  'Limited export English. Not for tight-tolerance automotive.',
  'muju_network', '2026-03-20',
  'Mr. Zhang', 'haihe@example.com', '+86-576-0000004'
),
(
  'Wuxi Northstar Precision',
  'Wuxi Northstar Precision Industry Co., Ltd.',
  'Wuxi', 'Jiangsu', 'China',
  array['injection_mold']::text[],
  '{"max_tonnage": 650, "hot_runner": true, "classes": ["102","103"], "max_cavities": 8}'::jsonb,
  array['ABS','PC','PA','POM']::text[],
  array['ISO 9001']::text[],
  true, array['industrial','consumer','electronics']::text[],
  'mid', 'mid', '5-7 weeks tooling',
  8.0, 8.2, 8.4, 'desktop_verified',
  'Reliable mid-tier. Good communication.',
  'muju_network', '2026-04-12',
  'Mr. Zhou', 'info@northstar.example', '+86-510-0000005'
);

insert into public.supplier_capabilities (supplier_id, process_code, details)
select id, 'injection_mold', mold_capabilities from public.suppliers;

grant usage on schema private to authenticated, anon, service_role;
grant execute on function private.user_role() to authenticated, anon, service_role;
grant execute on function private.user_company_id() to authenticated, anon, service_role;
grant execute on function private.is_muju_staff() to authenticated, anon, service_role;
