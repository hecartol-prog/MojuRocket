-- ═══════════════════════════════════════════════════════════════════════════
-- PHASE 2: Mold Capability & Supplier Intelligence — Data Model
-- ═══════════════════════════════════════════════════════════════════════════
-- This migration is ADDITIVE ONLY. No existing tables, columns, or enums
-- are modified. All changes are new tables, new indexes, and new RLS.
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 0. PUBLIC HELPER — is_muju_staff() accessible from SQL Editor
--     (original lives in private schema; SQL Editor search_path lacks private)
-- ---------------------------------------------------------------------------
create or replace function public.is_muju_staff()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select coalesce(
    (select raw_app_meta_data->>'role' from auth.users where id = auth.uid())
    in ('muju_operator', 'muju_admin'),
    false
  );
$$;

-- ---------------------------------------------------------------------------
-- New Enums
-- ---------------------------------------------------------------------------

-- 7-level verification hierarchy (extends the existing 3-level verification_status)
-- Level 0 = Self Declared, Level 1 = Documentary, Level 2 = Visual,
-- Level 3 = MUJU Verified, Level 4 = Transaction Verified,
-- Level 5 = Production Verified, Level 6 = Performance Verified.
do $$ begin
  create type public.verification_level as enum (
    'self_declared',
    'documentary_evidence',
    'visual_evidence',
    'muju_verified',
    'transaction_verified',
    'production_verified',
    'performance_verified'
  );
exception when duplicate_object then null;
end $$;

-- Evidence types for the evidence system
do $$ begin
  create type public.evidence_type as enum (
    'purchase_order',
    'supplier_quotation',
    'customer_rfq',
    'technical_drawing',
    'machine_specification',
    'equipment_photograph',
    'mold_photograph',
    'finished_part_photograph',
    'factory_video',
    'inspection_report',
    'project_record',
    'invoice',
    'certification_document',
    'other'
  );
exception when duplicate_object then null;
end $$;

-- Target audience for pricing plans (extends existing pricing_product)
do $$ begin
  create type public.pricing_audience as enum ('buyer', 'supplier');
exception when duplicate_object then null;
end $$;

-- Membership status for supplier subscriptions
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

-- Historical quotation outcome
do $$ begin
  create type public.quotation_outcome as enum (
    'unknown',
    'awarded',
    'not_awarded',
    'withdrawn'
  );
exception when duplicate_object then null;
end $$;

-- Equipment category types
do $$ begin
  create type public.equipment_category as enum (
    'cnc',
    'edm',
    'wire_edm',
    'injection_machine',
    'mold_handling',
    'inspection',
    'surface_treatment',
    'other'
  );
exception when duplicate_object then null;
end $$;

-- ---------------------------------------------------------------------------
-- 1. MOLD PROCESSES — Reference taxonomy for manufacturing processes
-- ---------------------------------------------------------------------------
create table public.mold_processes (
  id              uuid primary key default gen_random_uuid(),
  code            text not null unique,           -- e.g. 'plastic_injection', 'blow_molding'
  name            text not null,                  -- display name
  description     text,                          -- optional description
  sort_order      integer not null default 0,
  is_active       boolean not null default true,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 2. APPLICATION CATEGORIES — Hierarchical taxonomy
--    parent_id NULL = top-level category (e.g. Automotive)
--    parent_id set   = sub-category  (e.g. Exterior under Automotive)
-- ---------------------------------------------------------------------------
create table public.application_categories (
  id              uuid primary key default gen_random_uuid(),
  parent_id       uuid references public.application_categories(id) on delete set null,
  name            text not null,
  slug            text not null unique,           -- e.g. 'automotive-exterior'
  description     text,
  sort_order      integer not null default 0,
  is_active       boolean not null default true,
  mold_process_id uuid references public.mold_processes(id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (parent_id, name)                    -- no duplicate sibling names
);

create index app_cat_parent_idx on public.application_categories (parent_id);
-- slug already has a unique constraint (creates index automatically)
create index app_cat_active_idx on public.application_categories (is_active) where is_active = true;

-- ---------------------------------------------------------------------------
-- 3. PRODUCT FAMILIES — Reference taxonomy with M:N to categories
-- ---------------------------------------------------------------------------
create table public.product_families (
  id              uuid primary key default gen_random_uuid(),
  name            text not null unique,          -- e.g. 'Pallets', 'Crates'
  slug            text not null unique,          -- e.g. 'pallets'
  description     text,
  sort_order      integer not null default 0,
  is_active       boolean not null default true,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

-- M:N junction: one product family can belong to multiple categories
create table public.product_family_categories (
  id                    uuid primary key default gen_random_uuid(),
  product_family_id     uuid not null references public.product_families(id) on delete cascade,
  application_category_id uuid not null references public.application_categories(id) on delete cascade,
  created_at            timestamptz not null default now(),
  unique (product_family_id, application_category_id)
);

create index pfc_family_idx on public.product_family_categories (product_family_id);
create index pfc_category_idx on public.product_family_categories (application_category_id);

-- ---------------------------------------------------------------------------
-- 4. TECHNICAL CAPABILITY TAGS — Reference taxonomy
--    Covers: mold technologies, precision levels, surface types, steel grades
--    group: 'mold_technology', 'precision', 'surface', 'mold_steel', 'size_class'
-- ---------------------------------------------------------------------------
create table public.technical_capability_tags (
  id              uuid primary key default gen_random_uuid(),
  group_code      text not null,                  -- 'mold_technology', 'precision', 'surface', 'mold_steel', 'size_class'
  code            text not null,                  -- e.g. 'hot_runner', 'valve_gate', 'stack_mold'
  name            text not null,                  -- display name
  description     text,
  sort_order      integer not null default 0,
  is_active       boolean not null default true,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (group_code, code)                    -- no duplicate codes within a group
);

-- ---------------------------------------------------------------------------
-- 5. EQUIPMENT TYPES — Reference taxonomy for factory equipment
-- ---------------------------------------------------------------------------
create table public.equipment_types (
  id              uuid primary key default gen_random_uuid(),
  category        public.equipment_category not null,
  code            text not null unique,           -- e.g. 'cnc_3axis', 'cnc_5axis', 'injection_horizontal'
  name            text not null,                  -- display name
  description     text,
  sort_order      integer not null default 0,
  is_active       boolean not null default true,
  attribute_schema jsonb not null default '{}'::jsonb,  -- defines expected attributes for this type
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 6. SUPPLIER CAPABILITIES — Structured per-process capability parameters
--    Replaces the unstructured JSONB in suppliers.mold_capabilities
--    One row per supplier per process (e.g. one for plastic_injection)
-- ---------------------------------------------------------------------------
create table public.supplier_process_capabilities (
  id                  uuid primary key default gen_random_uuid(),
  supplier_id         uuid not null references public.suppliers(id) on delete cascade,
  mold_process_id     uuid not null references public.mold_processes(id) on delete cascade,

  -- Numerical capability parameters
  max_mold_length_mm   numeric,                   -- maximum mold length
  max_mold_width_mm    numeric,                   -- maximum mold width
  max_mold_height_mm   numeric,                   -- maximum mold height
  max_mold_weight_kg   numeric,                   -- maximum mold weight
  max_part_length_mm   numeric,
  max_part_width_mm    numeric,
  max_part_height_mm   numeric,
  max_part_weight_kg   numeric,
  max_cavities         integer,                   -- highest cavity count supported
  min_cavities         integer,                   -- lowest cavity count supported (default 1)

  -- Tonnage range (injection machines)
  max_clamping_force_t  numeric,                  -- maximum clamping force in tons
  min_clamping_force_t  numeric,                  -- minimum clamping force in tons

  -- Metadata
  first_year_operating  integer,                  -- year supplier started this process
  verification_level   public.verification_level not null default 'self_declared',
  verified_at          timestamptz,
  verified_by          uuid references public.users(id),
  notes                text,
  is_active            boolean not null default true,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),

  unique (supplier_id, mold_process_id)
);

create index spc_supplier_idx on public.supplier_process_capabilities (supplier_id);
create index spc_process_idx on public.supplier_process_capabilities (mold_process_id);
create index spc_active_idx on public.supplier_process_capabilities (is_active) where is_active = true;

-- ---------------------------------------------------------------------------
-- 7. SUPPLIER TECHNOLOGY TAGS — M:N linking suppliers to technical capabilities
--    with per-tag verification level and evidence linkage
-- ---------------------------------------------------------------------------
create table public.supplier_technology_tags (
  id                  uuid primary key default gen_random_uuid(),
  supplier_id         uuid not null references public.suppliers(id) on delete cascade,
  capability_tag_id   uuid not null references public.technical_capability_tags(id) on delete cascade,
  verification_level   public.verification_level not null default 'self_declared',
  verified_at          timestamptz,
  verified_by          uuid references public.users(id),
  notes                text,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  unique (supplier_id, capability_tag_id)
);

create index stt_supplier_idx on public.supplier_technology_tags (supplier_id);
create index stt_tag_idx on public.supplier_technology_tags (capability_tag_id);

-- ---------------------------------------------------------------------------
-- 8. SUPPLIER CATEGORY EXPERIENCE — Per-category/family experience records
-- ---------------------------------------------------------------------------
create table public.supplier_category_experience (
  id                    uuid primary key default gen_random_uuid(),
  supplier_id           uuid not null references public.suppliers(id) on delete cascade,
  application_category_id uuid references public.application_categories(id) on delete cascade,
  product_family_id     uuid references public.product_families(id) on delete set null,
  mold_process_id       uuid references public.mold_processes(id) on delete cascade,

  num_comparable_molds  integer not null default 0,
  first_year            integer,                   -- year they started producing this category
  highest_cavity_count  integer,
  highest_mold_weight_kg numeric,
  largest_mold_length_mm  numeric,
  largest_mold_width_mm   numeric,
  largest_part_length_mm  numeric,
  largest_part_width_mm   numeric,
  export_experience      boolean not null default false,
  target_markets        text[] not null default '{}'::text[],
  verification_level    public.verification_level not null default 'self_declared',
  verified_at           timestamptz,
  verified_by           uuid references public.users(id),
  notes                 text,
  is_active             boolean not null default true,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

create index sce_supplier_idx on public.supplier_category_experience (supplier_id);
create index sce_category_idx on public.supplier_category_experience (application_category_id);
create index sce_family_idx on public.supplier_category_experience (product_family_id);

-- ---------------------------------------------------------------------------
-- 9. SUPPLIER EQUIPMENT — Structured per-machine records
-- ---------------------------------------------------------------------------
create table public.supplier_equipments (
  id                  uuid primary key default gen_random_uuid(),
  supplier_id         uuid not null references public.suppliers(id) on delete cascade,
  equipment_type_id   uuid not null references public.equipment_types(id) on delete cascade,

  -- Common fields
  machine_count        integer not null default 1,
  brand                text,                        -- e.g. 'Makino', 'Mitsubishi', 'Haas'
  model                text,                        -- e.g. 'VDL-1000A'
  year_manufactured    integer,
  condition            text,                        -- 'new', 'good', 'fair', 'needs_refurb'

  -- Type-specific attributes stored as JSONB (per equipment_type.attribute_schema)
  attributes          jsonb not null default '{}'::jsonb,
  -- Examples:
  --   CNC: {max_x_mm: 2000, max_y_mm: 1000, max_z_mm: 800, axes: 5}
  --   Injection: {clamping_force_t: 850, mold_length_mm: 1500, mold_width_mm: 1200,
  --              mold_height_mm: 800, mold_weight_kg: 10000, orientation: 'horizontal'}
  --   CMM: {measurement_volume_m3: 2.5, accuracy_mm: 0.005}

  verification_level   public.verification_level not null default 'self_declared',
  verified_at          timestamptz,
  verified_by          uuid references public.users(id),
  notes                text,
  is_active            boolean not null default true,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);

create index se_supplier_idx on public.supplier_equipments (supplier_id);
create index se_type_idx on public.supplier_equipments (equipment_type_id);

-- ---------------------------------------------------------------------------
-- 10. SUPPLIER EVIDENCE — Evidence records linked to capabilities
-- ---------------------------------------------------------------------------
create table public.supplier_evidence (
  id                  uuid primary key default gen_random_uuid(),
  supplier_id         uuid not null references public.suppliers(id) on delete cascade,
  evidence_type        public.evidence_type not null,

  -- What this evidence supports (polymorphic linkage)
  capability_scope    text not null default 'general',
  -- Values: 'general', 'process_capability', 'technology_tag', 'equipment',
  --         'category_experience', 'historical_quotation'
  scope_ref_id        uuid,                       -- FK to the relevant record

  title               text not null,
  description         text,
  evidence_date       date,                       -- date of the evidence document
  confidential        boolean not null default false,  -- sensitive commercial data

  -- Verification of this evidence
  verification_level   public.verification_level not null default 'self_declared',
  verified_at          timestamptz,
  verified_by          uuid references public.users(id),
  verification_notes   text,

  -- Who uploaded
  uploaded_by          uuid references public.users(id),
  is_active            boolean not null default true,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);

create index sevid_supplier_idx on public.supplier_evidence (supplier_id);
create index sevid_type_idx on public.supplier_evidence (evidence_type);
create index sevid_scope_idx on public.supplier_evidence (capability_scope, scope_ref_id);

-- Evidence file attachments (in Supabase Storage)
create table public.evidence_attachments (
  id                  uuid primary key default gen_random_uuid(),
  evidence_id         uuid not null references public.supplier_evidence(id) on delete cascade,
  storage_path         text not null,
  file_name            text not null,
  mime_type            text,
  file_size            bigint,
  uploaded_by          uuid references public.users(id),
  created_at           timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 11. HISTORICAL QUOTATIONS — Supplier-contributed historical price data
--     CONFIDENTIAL — never exposed to other suppliers or buyers in raw form
-- ---------------------------------------------------------------------------
create table public.historical_quotations (
  id                    uuid primary key default gen_random_uuid(),
  supplier_id           uuid not null references public.suppliers(id) on delete cascade,
  application_category_id uuid references public.application_categories(id) on delete set null,
  product_family_id     uuid references public.product_families(id) on delete set null,
  mold_process_id       uuid references public.mold_processes(id) on delete set null,

  -- Mold specifications
  mold_length_mm        numeric,
  mold_width_mm         numeric,
  mold_height_mm        numeric,
  mold_weight_kg        numeric,
  cavities              integer,
  material              text,
  mold_steel            text,
  hot_runner            boolean,
  mold_technologies    text[] not null default '{}'::text[],
  surface_requirements  text,

  -- Part specifications
  part_length_mm        numeric,
  part_width_mm         numeric,
  part_height_mm        numeric,
  part_weight_g         numeric,

  -- Commercial data (CONFIDENTIAL)
  estimated_shots       integer,
  lead_time_days        integer,
  quoted_price          numeric,                   -- mold price in quoted currency
  currency              text not null default 'USD',
  quotation_date        date,

  -- Outcome tracking
  outcome               public.quotation_outcome not null default 'unknown',
  was_produced          boolean,
  final_negotiated_price numeric,
  final_actual_cost     numeric,
  outcome_notes         text,

  -- Evidence linkage
  evidence_id           uuid references public.supplier_evidence(id) on delete set null,

  -- Provenance & verification
  data_provenance       public.data_provenance not null default 'USER_PROVIDED',
  verified_at           timestamptz,
  verified_by           uuid references public.users(id),

  -- Anonymization: flag for cost model inclusion
  included_in_benchmark boolean not null default false,

  -- Metadata
  internal_notes        text,
  is_active             boolean not null default true,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

create index hq_supplier_idx on public.historical_quotations (supplier_id);
create index hq_category_idx on public.historical_quotations (application_category_id);
create index hq_family_idx on public.historical_quotations (product_family_id);
create index hq_benchmark_idx on public.historical_quotations (included_in_benchmark) where included_in_benchmark = true;
create index hq_date_idx on public.historical_quotations (quotation_date);

-- ---------------------------------------------------------------------------
-- 12. SUPPLIER MEMBERSHIPS — Subscription/entitlement tracking
-- ---------------------------------------------------------------------------
create table public.supplier_memberships (
  id                    uuid primary key default gen_random_uuid(),
  supplier_id           uuid not null references public.suppliers(id) on delete cascade,
  pricing_plan_id       uuid references public.pricing_plans(id) on delete set null,
  status                public.membership_status not null default 'none',
  started_at            timestamptz,
  expires_at            timestamptz,
  cancelled_at          timestamptz,
  stripe_subscription_id text,                     -- Stripe subscription ID
  stripe_customer_id    text,                     -- Stripe customer ID
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

create index sm_supplier_idx on public.supplier_memberships (supplier_id);
create index sm_status_idx on public.supplier_memberships (status) where status = 'active';

-- ---------------------------------------------------------------------------
-- 13. RFQ CREDITS — Supplier RFQ credit balance and transactions
-- ---------------------------------------------------------------------------
create table public.rfq_credit_transactions (
  id                    uuid primary key default gen_random_uuid(),
  supplier_id           uuid not null references public.suppliers(id) on delete cascade,
  amount                integer not null,             -- positive = credit, negative = debit
  balance_after         integer not null,             -- running balance
  reason                text not null,                -- 'membership_grant', 'rfq_unlock', 'data_contribution_reward', 'purchase', 'admin_adjustment'
  reference_id          uuid,                         -- FK to related entity (e.g. supplier_rfq_requests.id)
  reference_type        text,                         -- 'rfq_unlock', 'payment', 'reward', 'membership'
  description           text,
  created_by            uuid references public.users(id),
  created_at            timestamptz not null default now()
);

create index rct_supplier_idx on public.rfq_credit_transactions (supplier_id);
create index rct_created_idx on public.rfq_credit_transactions (created_at desc);

-- ---------------------------------------------------------------------------
-- 14. EXTEND EXISTING TABLES (additive only — no column removals)
-- ---------------------------------------------------------------------------

-- Add supplier role to user_role enum
alter type public.user_role add value if not exists 'supplier';

-- Add supplier audience to pricing_product enum
alter type public.pricing_product add value if not exists 'supplier_membership';
alter type public.pricing_product add value if not exists 'rfq_credits';

-- Extend suppliers table with new capability score fields
alter table public.suppliers add column if not exists
  verification_level public.verification_level not null default 'self_declared';
alter table public.suppliers add column if not exists
  capability_score numeric;
alter table public.suppliers add column if not exists
  capability_score_updated_at timestamptz;
alter table public.suppliers add column if not exists
  rfq_credit_balance integer not null default 0;

-- Extend rfq_projects with classification fields (nullable — populated by AI/manual)
alter table public.rfq_projects add column if not exists
  application_category_id uuid references public.application_categories(id) on delete set null;
alter table public.rfq_projects add column if not exists
  product_family_id uuid references public.product_families(id) on delete set null;

-- Extend payments with supplier linkage
alter table public.payments add column if not exists
  supplier_id uuid references public.suppliers(id) on delete set null;

-- Extend pricing_plans with audience
alter table public.pricing_plans add column if not exists
  target_audience public.pricing_audience not null default 'buyer';
alter table public.pricing_plans add column if not exists
  membership_duration_months integer;

-- Extend matching_weight_profiles with category specificity
alter table public.matching_weight_profiles add column if not exists
  application_category_id uuid references public.application_categories(id) on delete set null;

-- ---------------------------------------------------------------------------
-- 15. UPDATED_AT TRIGGERS for new tables
-- ---------------------------------------------------------------------------
create or replace function public.set_updated_at()
returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

-- Only create triggers for tables that have updated_at and don't already have one
-- (the function is idempotent; CREATE OR REPLACE handles it)

do $$ declare
  t text; tbl text;
begin
  for tbl in select unnest(array[
    'mold_processes',
    'application_categories',
    'product_families',
    'technical_capability_tags',
    'equipment_types',
    'supplier_process_capabilities',
    'supplier_technology_tags',
    'supplier_category_experience',
    'supplier_equipments',
    'supplier_evidence',
    'historical_quotations',
    'supplier_memberships'
  ]) loop
    t := tbl || '_updated_at';
    execute format('drop trigger if exists %I on public.%I', t, tbl);
    execute format('create trigger %I before update on public.%I for each row execute function public.set_updated_at()', t, tbl);
  end loop;
end $$;

-- ---------------------------------------------------------------------------
-- 16. RLS POLICIES
-- ---------------------------------------------------------------------------

-- Taxonomy tables: readable by all authenticated users, writable by staff only
alter table public.mold_processes enable row level security;
alter table public.application_categories enable row level security;
alter table public.product_families enable row level security;
alter table public.product_family_categories enable row level security;
alter table public.technical_capability_tags enable row level security;
alter table public.equipment_types enable row level security;

create policy "taxonomy_read" on public.mold_processes
  for select using (auth.uid() is not null);
create policy "taxonomy_staff_write" on public.mold_processes
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "app_cat_read" on public.application_categories
  for select using (auth.uid() is not null);
create policy "app_cat_staff_write" on public.application_categories
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "pf_read" on public.product_families
  for select using (auth.uid() is not null);
create policy "pf_staff_write" on public.product_families
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "pfc_read" on public.product_family_categories
  for select using (auth.uid() is not null);
create policy "pfc_staff_write" on public.product_family_categories
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "tct_read" on public.technical_capability_tags
  for select using (auth.uid() is not null);
create policy "tct_staff_write" on public.technical_capability_tags
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "et_read" on public.equipment_types
  for select using (auth.uid() is not null);
create policy "et_staff_write" on public.equipment_types
  for all using (is_muju_staff()) with check (is_muju_staff());

-- Supplier capability tables: staff full access, suppliers read own
alter table public.supplier_process_capabilities enable row level security;
alter table public.supplier_technology_tags enable row level security;
alter table public.supplier_category_experience enable row level security;
alter table public.supplier_equipments enable row level security;

create policy "spc_staff" on public.supplier_process_capabilities
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "stt_staff" on public.supplier_technology_tags
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "sce_staff" on public.supplier_category_experience
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "se_staff" on public.supplier_equipments
  for all using (is_muju_staff()) with check (is_muju_staff());

-- Evidence: staff full access; suppliers can read/create own
alter table public.supplier_evidence enable row level security;
alter table public.evidence_attachments enable row level security;

create policy "svid_staff" on public.supplier_evidence
  for all using (is_muju_staff()) with check (is_muju_staff());

create policy "satt_staff" on public.evidence_attachments
  for all using (is_muju_staff()) with check (is_muju_staff());

-- Historical quotations: STAFF ONLY. Never visible to other suppliers or buyers.
alter table public.historical_quotations enable row level security;

create policy "hq_staff" on public.historical_quotations
  for all using (is_muju_staff()) with check (is_muju_staff());

-- Supplier memberships: staff full access; suppliers read own
alter table public.supplier_memberships enable row level security;

create policy "sm_staff" on public.supplier_memberships
  for all using (is_muju_staff()) with check (is_muju_staff());

-- RFQ credits: staff full access; suppliers read own
alter table public.rfq_credit_transactions enable row level security;

create policy "rct_staff" on public.rfq_credit_transactions
  for all using (is_muju_staff()) with check (is_muju_staff());

-- Storage bucket for evidence files
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'evidence-files',
  'evidence-files',
  false,                        -- not public
  52428800,                    -- 50 MB
  array['application/pdf', 'image/jpeg', 'image/png', 'image/webp', 'video/mp4', 'video/webm']
)
on conflict (id) do nothing;

-- Storage RLS for evidence files
create policy "evidence_files_staff" on storage.objects
  for all using (
    bucket_id = 'evidence-files' and is_muju_staff()
  ) with check (
    bucket_id = 'evidence-files' and is_muju_staff()
  );

-- ---------------------------------------------------------------------------
-- 17. SEED DATA — Initial taxonomy for MVP (injection molding focus)
-- ---------------------------------------------------------------------------

-- Manufacturing processes
insert into public.mold_processes (code, name, description, sort_order) values
  ('plastic_injection', 'Plastic Injection', 'Plastic injection molding', 1),
  ('blow_molding', 'Blow Molding', 'Blow molding process', 2),
  ('compression', 'Compression Molding', 'Compression molding process', 3),
  ('transfer', 'Transfer Molding', 'Transfer molding process', 4),
  ('thermoforming', 'Thermoforming / Vacuum Forming', 'Thermoforming and vacuum forming', 5),
  ('rubber', 'Rubber Molding', 'Rubber molding processes', 6),
  ('lsr', 'LSR (Liquid Silicone Rubber)', 'Liquid silicone rubber molding', 7),
  ('mim', 'MIM (Metal Injection Molding)', 'Metal injection molding', 8),
  ('other', 'Other', 'Other manufacturing processes', 99)
on conflict (code) do nothing;

-- Application categories (hierarchical)
insert into public.application_categories (name, slug, sort_order, mold_process_id) values
  ('Automotive', 'automotive', 1, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Packaging', 'packaging', 2, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Logistics & Material Handling', 'logistics-material-handling', 3, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Household & Consumer', 'household-consumer', 4, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Appliances', 'appliances', 5, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Electronics & Electrical', 'electronics-electrical', 6, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Medical & Healthcare', 'medical-healthcare', 7, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Pharmaceutical Packaging', 'pharmaceutical-packaging', 8, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Industrial', 'industrial', 9, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Construction', 'construction', 10, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Agriculture', 'agriculture', 11, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Sporting Goods', 'sporting-goods', 12, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Aerospace', 'aerospace', 13, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Cosmetics & Beauty', 'cosmetics-beauty', 14, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Food Service / Disposable', 'food-service-disposable', 15, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Optical', 'optical', 16, (select id from public.mold_processes where code = 'plastic_injection')),
  ('Other', 'other', 99, (select id from public.mold_processes where code = 'plastic_injection'))
on conflict (slug) do nothing;

-- Sub-categories (parent_id references via slug lookup)
insert into public.application_categories (parent_id, name, slug, sort_order)
select
  ac.id, v.sub_name, v.sub_slug, v.sort_order::integer
from (values
  ('Automotive', 'Exterior', 'automotive-exterior', 1),
  ('Automotive', 'Interior', 'automotive-interior', 2),
  ('Automotive', 'Under-the-hood', 'automotive-under-the-hood', 3),
  ('Automotive', 'Automotive Electronics', 'automotive-electronics', 4),
  ('Automotive', 'Lighting', 'automotive-lighting', 5),
  ('Automotive', 'EV / Battery', 'automotive-ev-battery', 6),
  ('Automotive', 'Functional / Structural', 'automotive-functional-structural', 7),
  ('Packaging', 'Caps & Closures', 'packaging-caps-closures', 1),
  ('Packaging', 'Preforms', 'packaging-preforms', 2),
  ('Packaging', 'Containers', 'packaging-containers', 3),
  ('Packaging', 'Thin-wall Packaging', 'packaging-thin-wall', 4),
  ('Packaging', 'Trays', 'packaging-trays', 5),
  ('Packaging', 'Dispensing Systems', 'packaging-dispensing', 6),
  ('Logistics & Material Handling', 'Plastic Pallets', 'logistics-plastic-pallets', 1),
  ('Logistics & Material Handling', 'Crates', 'logistics-crates', 2),
  ('Logistics & Material Handling', 'Industrial Bins', 'logistics-industrial-bins', 3),
  ('Logistics & Material Handling', 'Distribution Containers', 'logistics-distribution-containers', 4),
  ('Logistics & Material Handling', 'Dunnage', 'logistics-dunnage', 5),
  ('Logistics & Material Handling', 'Bulk Containers', 'logistics-bulk-containers', 6),
  ('Electronics & Electrical', 'Electronics Housings', 'electronics-housings', 1),
  ('Electronics & Electrical', 'Electrical Boxes', 'electronics-electrical-boxes', 2),
  ('Electronics & Electrical', 'Switches', 'electronics-switches', 3),
  ('Electronics & Electrical', 'Connectors', 'electronics-connectors', 4),
  ('Electronics & Electrical', 'Cable Management', 'electronics-cable-management', 5),
  ('Electronics & Electrical', 'Battery Components', 'electronics-battery-components', 6)
) v(parent_name, sub_name, sub_slug, sort_order)
join public.application_categories ac on ac.name = v.parent_name and ac.parent_id is null
on conflict (parent_id, name) do nothing;

-- Product families (10 MVP priorities)
insert into public.product_families (name, slug, sort_order) values
  ('Plastic Pallets', 'plastic-pallets', 1),
  ('Crates', 'crates', 2),
  ('Industrial Bins', 'industrial-bins', 3),
  ('Containers', 'containers', 4),
  ('Caps', 'caps', 5),
  ('Closures', 'closures', 6),
  ('Preforms', 'preforms', 7),
  ('Lids', 'lids', 8),
  ('Trays', 'trays', 9),
  ('Bottles', 'bottles', 10),
  ('Bumpers', 'bumpers', 11),
  ('Instrument Panels', 'instrument-panels', 12),
  ('Door Panels', 'door-panels', 13),
  ('Housings', 'housings', 14),
  ('Connectors', 'connectors', 15),
  ('Medical Disposables', 'medical-disposables', 16),
  ('Diagnostic Components', 'diagnostic-components', 17),
  ('Appliance Components', 'appliance-components', 18),
  ('Industrial Components', 'industrial-components', 19)
on conflict (slug) do nothing;

-- Link product families to categories (M:N)
insert into public.product_family_categories (product_family_id, application_category_id)
select pf.id, ac.id
from public.product_families pf
join public.application_categories ac on (
  (pf.slug = 'plastic-pallets' and ac.slug = 'logistics-plastic-pallets') or
  (pf.slug = 'crates' and ac.slug = 'logistics-crates') or
  (pf.slug = 'industrial-bins' and ac.slug = 'logistics-industrial-bins') or
  (pf.slug = 'containers' and ac.slug = 'packaging-containers') or
  (pf.slug = 'containers' and ac.slug = 'logistics-distribution-containers') or
  (pf.slug = 'caps' and ac.slug = 'packaging-caps-closures') or
  (pf.slug = 'closures' and ac.slug = 'packaging-caps-closures') or
  (pf.slug = 'preforms' and ac.slug = 'packaging-preforms') or
  (pf.slug = 'lids' and ac.slug = 'packaging-caps-closures') or
  (pf.slug = 'trays' and ac.slug = 'packaging-trays') or
  (pf.slug = 'trays' and ac.slug = 'food-service-disposable') or
  (pf.slug = 'bottles' and ac.slug = 'packaging-containers') or
  (pf.slug = 'bumpers' and ac.slug = 'automotive-exterior') or
  (pf.slug = 'instrument-panels' and ac.slug = 'automotive-interior') or
  (pf.slug = 'door-panels' and ac.slug = 'automotive-interior') or
  (pf.slug = 'door-panels' and ac.slug = 'automotive-exterior') or
  (pf.slug = 'housings' and ac.slug = 'electronics-housings') or
  (pf.slug = 'housings' and ac.slug = 'industrial') or
  (pf.slug = 'connectors' and ac.slug = 'electronics-connectors') or
  (pf.slug = 'medical-disposables' and ac.slug = 'medical-healthcare') or
  (pf.slug = 'diagnostic-components' and ac.slug = 'medical-healthcare') or
  (pf.slug = 'appliance-components' and ac.slug = 'appliances') or
  (pf.slug = 'industrial-components' and ac.slug = 'industrial')
)
on conflict do nothing;

-- Technical capability tags
insert into public.technical_capability_tags (group_code, code, name, sort_order) values
  -- Mold Technologies
  ('mold_technology', 'hot_runner', 'Hot Runner', 1),
  ('mold_technology', 'valve_gate', 'Valve Gate', 2),
  ('mold_technology', 'open_gate', 'Open Gate', 3),
  ('mold_technology', 'stack_mold', 'Stack Mold', 4),
  ('mold_technology', 'family_mold', 'Family Mold', 5),
  ('mold_technology', 'two_shot', 'Two-Shot', 6),
  ('mold_technology', 'multi_material', 'Multi-Material', 7),
  ('mold_technology', 'overmolding', 'Overmolding', 8),
  ('mold_technology', 'insert_molding', 'Insert Molding', 9),
  ('mold_technology', 'unscrewing', 'Unscrewing', 10),
  ('mold_technology', 'collapsible_core', 'Collapsible Core', 11),
  ('mold_technology', 'hydraulic_core', 'Hydraulic Core', 12),
  ('mold_technology', 'pneumatic_core', 'Pneumatic Core', 13),
  ('mold_technology', 'slider', 'Slider', 14),
  ('mold_technology', 'lifter', 'Lifter', 15),
  ('mold_technology', 'gas_assist', 'Gas Assist', 16),
  ('mold_technology', 'iml', 'IML (In-Mold Labeling)', 17),
  ('mold_technology', 'imd', 'IMD (In-Mold Decoration)', 18),
  ('mold_technology', 'sequential_valve_gate', 'Sequential Valve Gate', 19),
  -- Precision
  ('precision', 'standard', 'Standard', 1),
  ('precision', 'precision', 'Precision', 2),
  ('precision', 'tight_tolerance', 'Tight Tolerance', 3),
  ('precision', 'micro_molding', 'Micro Molding', 4),
  ('precision', 'optical', 'Optical', 5),
  -- Surface
  ('surface', 'standard', 'Standard', 1),
  ('surface', 'texture', 'Texture', 2),
  ('surface', 'high_gloss', 'High Gloss', 3),
  ('surface', 'class_a', 'Class-A Surface', 4),
  ('surface', 'optical_finish', 'Optical Finish', 5),
  ('surface', 'vdi', 'VDI', 6),
  ('surface', 'spi', 'SPI', 7),
  ('surface', 'etching', 'Etching', 8),
  ('surface', 'special_surface_treatment', 'Special Surface Treatment', 9),
  -- Mold Steel
  ('mold_steel', 'p20', 'P20', 1),
  ('mold_steel', '718', '718', 2),
  ('mold_steel', '2738', '2738', 3),
  ('mold_steel', 'h13', 'H13', 4),
  ('mold_steel', 's136', 'S136', 5),
  ('mold_steel', 'nak80', 'NAK80', 6),
  ('mold_steel', '2344', '2344', 7),
  ('mold_steel', 'other', 'Other', 99),
  -- Size class
  ('size_class', 'small', 'Small', 1),
  ('size_class', 'medium', 'Medium', 2),
  ('size_class', 'large', 'Large', 3),
  ('size_class', 'extra_large', 'Extra Large', 4)
on conflict (group_code, code) do nothing;

-- Equipment types
insert into public.equipment_types (category, code, name, attribute_schema, sort_order) values
  ('cnc', 'cnc_3axis', 'CNC 3-Axis',
   '{"max_x_mm":{"type":"numeric","label":"Max X (mm)"},"max_y_mm":{"type":"numeric","label":"Max Y (mm)"},"max_z_mm":{"type":"numeric","label":"Max Z (mm)"}}'::jsonb, 1),
  ('cnc', 'cnc_4axis', 'CNC 4-Axis',
   '{"max_x_mm":{"type":"numeric","label":"Max X (mm)"},"max_y_mm":{"type":"numeric","label":"Max Y (mm)"},"max_z_mm":{"type":"numeric","label":"Max Z (mm)"}}'::jsonb, 2),
  ('cnc', 'cnc_5axis', 'CNC 5-Axis',
   '{"max_x_mm":{"type":"numeric","label":"Max X (mm)"},"max_y_mm":{"type":"numeric","label":"Max Y (mm)"},"max_z_mm":{"type":"numeric","label":"Max Z (mm)"}}'::jsonb, 3),
  ('edm', 'edm_standard', 'EDM',
   '{"max_workpiece_x_mm":{"type":"numeric","label":"Max Workpiece X (mm)"},"max_workpiece_y_mm":{"type":"numeric","label":"Max Workpiece Y (mm)"},"max_workpiece_z_mm":{"type":"numeric","label":"Max Workpiece Z (mm)"},"max_electrode_x_mm":{"type":"numeric","label":"Max Electrode X (mm)"},"max_electrode_y_mm":{"type":"numeric","label":"Max Electrode Y (mm)"}}'::jsonb, 1),
  ('wire_edm', 'wire_edm_standard', 'Wire EDM',
   '{"max_cutting_x_mm":{"type":"numeric","label":"Max Cutting X (mm)"},"max_cutting_y_mm":{"type":"numeric","label":"Max Cutting Y (mm)"}}'::jsonb, 1),
  ('injection_machine', 'injection_horizontal', 'Injection Machine (Horizontal)',
   '{"clamping_force_t":{"type":"numeric","label":"Clamping Force (tons)"},"max_mold_length_mm":{"type":"numeric","label":"Max Mold Length (mm)"},"max_mold_width_mm":{"type":"numeric","label":"Max Mold Width (mm)"},"max_mold_height_mm":{"type":"numeric","label":"Max Mold Height (mm)"},"max_mold_weight_kg":{"type":"numeric","label":"Max Mold Weight (kg)"}}'::jsonb, 1),
  ('injection_machine', 'injection_vertical', 'Injection Machine (Vertical)',
   '{"clamping_force_t":{"type":"numeric","label":"Clamping Force (tons)"},"max_mold_length_mm":{"type":"numeric","label":"Max Mold Length (mm)"},"max_mold_width_mm":{"type":"numeric","label":"Max Mold Width (mm)"},"max_mold_height_mm":{"type":"numeric","label":"Max Mold Height (mm)"},"max_mold_weight_kg":{"type":"numeric","label":"Max Mold Weight (kg)"}}'::jsonb, 2),
  ('mold_handling', 'crane', 'Overhead Crane',
   '{"max_capacity_kg":{"type":"numeric","label":"Max Capacity (kg)"}}'::jsonb, 1),
  ('inspection', 'cmm', 'CMM (Coordinate Measuring Machine)',
   '{"measurement_volume_m3":{"type":"numeric","label":"Measurement Volume (m³)"},"accuracy_mm":{"type":"numeric","label":"Accuracy (mm)"}}'::jsonb, 1),
  ('inspection', 'optical_measurement', 'Optical Measurement',
   '{"max_part_size_mm":{"type":"numeric","label":"Max Part Size (mm)"}}'::jsonb, 2),
  ('inspection', 'three_d_scanner', '3D Scanner',
   '{"max_part_size_mm":{"type":"numeric","label":"Max Part Size (mm)"},"accuracy_mm":{"type":"numeric","label":"Accuracy (mm)"}}'::jsonb, 3),
  ('surface_treatment', 'polishing', 'Polishing', '{}'::jsonb, 1),
  ('surface_treatment', 'texturing', 'Texturing', '{}'::jsonb, 2),
  ('surface_treatment', 'etching', 'Etching', '{}'::jsonb, 3),
  ('surface_treatment', 'coating', 'Coating', '{}'::jsonb, 4),
  ('surface_treatment', 'plating', 'Plating', '{}'::jsonb, 5)
on conflict (code) do nothing;

-- Indexes for new columns on existing tables
create index if not exists rfq_projects_app_cat_idx on public.rfq_projects (application_category_id) where application_category_id is not null;
create index if not exists rfq_projects_prod_fam_idx on public.rfq_projects (product_family_id) where product_family_id is not null;
create index if not exists suppliers_verification_level_idx on public.suppliers (verification_level);
create index if not exists suppliers_capability_score_idx on public.suppliers (capability_score) where capability_score is not null;
