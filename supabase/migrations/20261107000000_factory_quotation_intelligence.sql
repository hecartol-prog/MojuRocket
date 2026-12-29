-- Phase 2.2: Factory Quotation Intelligence Schema
-- Dedicated namespace: factory_quote_*
-- Enforces:
-- 1. Strict RFQ linkage: Every factory quotation must link to an existing RFQ project (rfq_project_id not null)
-- 2. Staff-only isolation: Buyers have zero access to raw supplier quotes, line items, extractions, or review events
-- 3. Immutability: Documents, revisions, extraction runs, and review events are append-only / immutable
-- 4. Supplier alias resolution: Staff reads, admin confirms alias mappings

create table public.factory_quotations (
  id uuid primary key default gen_random_uuid(),
  rfq_project_id uuid not null references public.rfq_projects(id) on delete cascade,
  company_id uuid not null references public.companies(id) on delete cascade,
  supplier_id uuid references public.suppliers(id) on delete set null,
  supplier_name_raw text not null,
  external_quote_reference text,
  currency text not null check (length(currency) = 3),
  status text not null default 'received' check (status in ('received', 'parsed', 'reviewed', 'superseded', 'rejected')),
  created_by uuid references public.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index idx_factory_quotations_rfq_project on public.factory_quotations (rfq_project_id);
create index idx_factory_quotations_company on public.factory_quotations (company_id);
create index idx_factory_quotations_supplier on public.factory_quotations (supplier_id);

alter table public.factory_quotations enable row level security;
grant select, insert, update on public.factory_quotations to service_role;

create policy factory_quotations_staff_all
  on public.factory_quotations
  for all using (private.is_muju_staff());

-- Documents: Immutable storage record for raw quote uploads
create table public.factory_quote_documents (
  id uuid primary key default gen_random_uuid(),
  quotation_id uuid not null references public.factory_quotations(id) on delete cascade,
  storage_path text not null unique,
  original_filename text not null,
  mime_type text not null,
  byte_size bigint not null check (byte_size > 0),
  sha256_checksum text not null check (length(sha256_checksum) = 64),
  uploaded_by uuid references public.users(id) on delete set null,
  uploaded_at timestamptz not null default now()
);

create index idx_factory_quote_documents_quotation on public.factory_quote_documents (quotation_id);

alter table public.factory_quote_documents enable row level security;
grant select, insert on public.factory_quote_documents to service_role;

create policy factory_quote_documents_staff_all
  on public.factory_quote_documents
  for all using (private.is_muju_staff());

-- Quotation Revisions: Immutable supplier-issued revisions
create table public.factory_quotation_revisions (
  id uuid primary key default gen_random_uuid(),
  quotation_id uuid not null references public.factory_quotations(id) on delete cascade,
  document_id uuid references public.factory_quote_documents(id) on delete set null,
  revision_number int not null check (revision_number >= 1),
  quote_date date,
  received_date date not null default current_date,
  currency text not null check (length(currency) = 3),
  total_quote_amount numeric(14, 4) check (total_quote_amount >= 0),
  mold_price numeric(14, 4) check (mold_price >= 0),
  part_price numeric(14, 4) check (part_price >= 0),
  lead_time_days int check (lead_time_days >= 0),
  payment_terms text,
  delivery_terms text,
  warranty_terms text,
  validity_days int,
  supersedes_revision_id uuid references public.factory_quotation_revisions(id) on delete set null,
  created_by uuid references public.users(id) on delete set null,
  created_at timestamptz not null default now(),
  constraint uq_factory_quote_revision unique (quotation_id, revision_number)
);

create index idx_factory_quotation_revisions_quotation on public.factory_quotation_revisions (quotation_id, revision_number desc);

alter table public.factory_quotation_revisions enable row level security;
grant select, insert on public.factory_quotation_revisions to service_role;

create policy factory_quotation_revisions_staff_all
  on public.factory_quotation_revisions
  for all using (private.is_muju_staff());

-- Line Items: Itemized source lines from the revision
create table public.factory_quotation_line_items (
  id uuid primary key default gen_random_uuid(),
  revision_id uuid not null references public.factory_quotation_revisions(id) on delete cascade,
  line_index int not null check (line_index >= 0),
  item_type text not null default 'mold' check (item_type in ('mold', 'part', 'hot_runner', 'sampling', 'packaging', 'freight', 'other')),
  description text not null,
  quantity numeric(12, 4) not null default 1,
  unit text not null default 'pcs',
  unit_price numeric(14, 4) not null default 0,
  total_amount numeric(14, 4) not null default 0,
  currency text not null check (length(currency) = 3),
  notes text,
  created_at timestamptz not null default now(),
  constraint uq_factory_quote_line_item unique (revision_id, line_index)
);

create index idx_factory_quotation_line_items_revision on public.factory_quotation_line_items (revision_id);

alter table public.factory_quotation_line_items enable row level security;
grant select, insert on public.factory_quotation_line_items to service_role;

create policy factory_quotation_line_items_staff_all
  on public.factory_quotation_line_items
  for all using (private.is_muju_staff());

-- Extraction Runs: Track automated AI/heuristic parser execution
create table public.factory_quote_extraction_runs (
  id uuid primary key default gen_random_uuid(),
  revision_id uuid not null references public.factory_quotation_revisions(id) on delete cascade,
  document_id uuid not null references public.factory_quote_documents(id) on delete cascade,
  parser_type text not null check (parser_type in ('heuristic', 'llm', 'ocr_llm', 'manual_import')),
  model_name text,
  prompt_version text,
  status text not null default 'completed' check (status in ('pending', 'completed', 'failed')),
  raw_payload jsonb not null default '{}'::jsonb,
  error_message text,
  created_by uuid references public.users(id) on delete set null,
  created_at timestamptz not null default now()
);

create index idx_factory_quote_extraction_runs_rev on public.factory_quote_extraction_runs (revision_id);

alter table public.factory_quote_extraction_runs enable row level security;
grant select, insert on public.factory_quote_extraction_runs to service_role;

create policy factory_quote_extraction_runs_staff_all
  on public.factory_quote_extraction_runs
  for all using (private.is_muju_staff());

-- Extracted Fields: Field-level evidence and confidence scores
create table public.factory_quote_extracted_fields (
  id uuid primary key default gen_random_uuid(),
  extraction_run_id uuid not null references public.factory_quote_extraction_runs(id) on delete cascade,
  field_name text not null,
  extracted_value text not null,
  normalized_value jsonb,
  confidence numeric(4, 3) check (confidence >= 0 and confidence <= 1.000),
  source_excerpt text,
  source_page int,
  created_at timestamptz not null default now()
);

create index idx_factory_quote_extracted_fields_run on public.factory_quote_extracted_fields (extraction_run_id, field_name);

alter table public.factory_quote_extracted_fields enable row level security;
grant select, insert on public.factory_quote_extracted_fields to service_role;

create policy factory_quote_extracted_fields_staff_all
  on public.factory_quote_extracted_fields
  for all using (private.is_muju_staff());

-- Review Events: Immutable human verification record (Staff can review quotes)
create table public.factory_quote_review_events (
  id uuid primary key default gen_random_uuid(),
  revision_id uuid not null references public.factory_quotation_revisions(id) on delete cascade,
  reviewer_id uuid not null references public.users(id) on delete restrict,
  decision text not null check (decision in ('accepted', 'corrected', 'rejected')),
  verified_fields jsonb not null default '{}'::jsonb,
  review_notes text,
  created_at timestamptz not null default now()
);

create index idx_factory_quote_review_events_rev on public.factory_quote_review_events (revision_id, created_at desc);

alter table public.factory_quote_review_events enable row level security;
grant select, insert on public.factory_quote_review_events to service_role;

create policy factory_quote_review_events_staff_all
  on public.factory_quote_review_events
  for all using (private.is_muju_staff());

-- Supplier Aliases: Identity deduplication (Staff reads, Admin confirms)
create table public.factory_quote_supplier_aliases (
  id uuid primary key default gen_random_uuid(),
  supplier_id uuid not null references public.suppliers(id) on delete cascade,
  alias_name text not null,
  alias_normalized_key text not null unique,
  status text not null default 'confirmed' check (status in ('pending', 'confirmed', 'rejected')),
  confirmed_by uuid references public.users(id) on delete restrict,
  notes text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index idx_factory_quote_supplier_aliases_supp on public.factory_quote_supplier_aliases (supplier_id);

alter table public.factory_quote_supplier_aliases enable row level security;
grant select, insert, update on public.factory_quote_supplier_aliases to service_role;

-- Staff can view aliases
create policy factory_quote_supplier_aliases_staff_select
  on public.factory_quote_supplier_aliases
  for select using (private.is_muju_staff());

create or replace function private.is_muju_admin()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select coalesce(private.user_role() = 'muju_admin', false);
$$;

-- Admin required for supplier alias confirmation / mutation
create policy factory_quote_supplier_aliases_admin_write
  on public.factory_quote_supplier_aliases
  for all
  using (private.is_muju_admin())
  with check (private.is_muju_admin());

-- Immutability triggers on documents, revisions, and review events
create or replace function private.prevent_factory_quote_immutability_violation()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
begin
  raise exception 'Records in % are immutable; modifications and deletions are prohibited.', tg_table_name;
end;
$$;

create trigger trg_immutable_factory_quote_documents
  before update or delete on public.factory_quote_documents
  for each row execute function private.prevent_factory_quote_immutability_violation();

create trigger trg_immutable_factory_quotation_revisions
  before update or delete on public.factory_quotation_revisions
  for each row execute function private.prevent_factory_quote_immutability_violation();

create trigger trg_immutable_factory_quote_review_events
  before update or delete on public.factory_quote_review_events
  for each row execute function private.prevent_factory_quote_immutability_violation();
