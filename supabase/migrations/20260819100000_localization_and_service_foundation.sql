-- Localization profile, communication ledger, and managed service-case foundation.
-- Additive and backward compatible. Does not alter rfq_status or supplier provenance.

do $$ begin
  create type public.buyer_locale as enum ('en', 'es', 'pt', 'fr', 'it', 'de', 'ru');
exception
  when duplicate_object then null;
end $$;

do $$ begin
  create type public.communication_direction as enum (
    'buyer_to_muju',
    'muju_to_buyer',
    'muju_to_supplier',
    'supplier_to_muju',
    'internal'
  );
exception
  when duplicate_object then null;
end $$;

do $$ begin
  create type public.translation_review_status as enum (
    'drafted',
    'reviewed',
    'approved',
    'sent',
    'rejected'
  );
exception
  when duplicate_object then null;
end $$;

do $$ begin
  create type public.service_type as enum (
    'cost_intelligence',
    'managed_sourcing',
    'mold_audit',
    'shipping_coordination'
  );
exception
  when duplicate_object then null;
end $$;

do $$ begin
  create type public.customer_service_status as enum (
    'submitted',
    'under_review',
    'rfq_ready',
    'sourcing',
    'supplier_responses',
    'quote_comparison',
    'recommendation_ready',
    'completed',
    'cancelled'
  );
exception
  when duplicate_object then null;
end $$;

do $$ begin
  create type public.sla_control as enum ('muju_controlled', 'supplier_dependent');
exception
  when duplicate_object then null;
end $$;

alter table public.users
  add column if not exists preferred_language public.buyer_locale not null default 'en',
  add column if not exists communication_language public.buyer_locale not null default 'en',
  add column if not exists country text,
  add column if not exists currency text not null default 'USD',
  add column if not exists timezone text not null default 'UTC';

alter table public.companies
  add column if not exists country text,
  add column if not exists currency_preference text not null default 'USD';

alter table public.rfq_files
  add column if not exists original_file_name text,
  add column if not exists original_language text,
  add column if not exists source_preserved boolean not null default true;

update public.rfq_files
  set original_file_name = file_name
  where original_file_name is null;

create table if not exists public.document_translations (
  id uuid primary key default gen_random_uuid(),
  rfq_file_id uuid not null references public.rfq_files (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  target_language public.buyer_locale not null,
  translated_text text,
  storage_path text,
  translator_type text not null default 'model',
  translator_model text,
  translation_version integer not null default 1,
  review_status public.translation_review_status not null default 'drafted',
  created_at timestamptz not null default now()
);

create table if not exists public.service_cases (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null unique references public.rfq_projects (id) on delete cascade,
  company_id uuid not null references public.companies (id) on delete cascade,
  customer_id uuid not null references public.users (id),
  service_type public.service_type not null default 'cost_intelligence',
  owner_id uuid references public.users (id),
  status text not null default 'open',
  customer_status public.customer_service_status not null default 'submitted',
  scope text,
  accepted_at timestamptz,
  target_date date,
  sla_status text not null default 'on_track',
  current_milestone text,
  blocked_reason text,
  customer_update_status text not null default 'none',
  qa_required boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists service_cases_company_id_idx on public.service_cases (company_id);
create index if not exists service_cases_owner_id_idx on public.service_cases (owner_id);
create index if not exists service_cases_customer_status_idx on public.service_cases (customer_status);

create table if not exists public.service_sla_events (
  id uuid primary key default gen_random_uuid(),
  service_case_id uuid not null references public.service_cases (id) on delete cascade,
  event_type text not null,
  control public.sla_control not null default 'muju_controlled',
  due_at timestamptz,
  completed_at timestamptz,
  status text not null default 'pending',
  created_at timestamptz not null default now()
);

create table if not exists public.communications (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects (id) on delete cascade,
  service_case_id uuid references public.service_cases (id) on delete set null,
  company_id uuid not null references public.companies (id) on delete cascade,
  supplier_id uuid references public.suppliers (id) on delete set null,
  direction public.communication_direction not null,
  original_text text not null,
  translated_text text,
  source_language text not null,
  target_language text not null,
  translator_type text not null default 'human',
  translator_model text,
  translation_version integer not null default 1,
  review_status public.translation_review_status not null default 'drafted',
  approved_by uuid references public.users (id),
  approved_at timestamptz,
  sent_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists communications_project_idx on public.communications (rfq_project_id);
create index if not exists communications_case_idx on public.communications (service_case_id);

drop trigger if exists service_cases_set_updated_at on public.service_cases;
create trigger service_cases_set_updated_at
  before update on public.service_cases
  for each row execute function private.set_updated_at();

alter table public.document_translations enable row level security;
alter table public.service_cases enable row level security;
alter table public.service_sla_events enable row level security;
alter table public.communications enable row level security;

drop policy if exists document_translations_select on public.document_translations;
create policy document_translations_select on public.document_translations
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
drop policy if exists document_translations_write on public.document_translations;
create policy document_translations_write on public.document_translations
  for all using (private.is_muju_staff()) with check (private.is_muju_staff());

drop policy if exists service_cases_select on public.service_cases;
create policy service_cases_select on public.service_cases
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
drop policy if exists service_cases_insert on public.service_cases;
create policy service_cases_insert on public.service_cases
  for insert with check (company_id = private.user_company_id() or private.is_muju_staff());
drop policy if exists service_cases_update on public.service_cases;
create policy service_cases_update on public.service_cases
  for update using (private.is_muju_staff()) with check (private.is_muju_staff());

drop policy if exists service_sla_events_select on public.service_sla_events;
create policy service_sla_events_select on public.service_sla_events
  for select using (
    exists (
      select 1 from public.service_cases c
      where c.id = service_case_id
        and (c.company_id = private.user_company_id() or private.is_muju_staff())
    )
  );
drop policy if exists service_sla_events_write on public.service_sla_events;
create policy service_sla_events_write on public.service_sla_events
  for all using (private.is_muju_staff()) with check (private.is_muju_staff());

drop policy if exists communications_select on public.communications;
create policy communications_select on public.communications
  for select using (company_id = private.user_company_id() or private.is_muju_staff());
drop policy if exists communications_write on public.communications;
create policy communications_write on public.communications
  for all using (private.is_muju_staff()) with check (private.is_muju_staff());
