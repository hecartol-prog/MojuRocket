-- Training model infrastructure, admin file management, and admin extensions.
-- Migration: 20260826000000

-- ---------------------------------------------------------------------------
-- 1. TRAINING PAIRS table
-- ---------------------------------------------------------------------------
create table if not exists public.training_pairs (
  id uuid primary key default gen_random_uuid(),
  project_id uuid references public.rfq_projects(id) on delete set null,
  step_file_id uuid references public.rfq_files(id) on delete set null,

  -- Geometry features extracted from STEP file
  geometry_features jsonb default '{}'::jsonb,

  -- Full specification at time of costing
  specification jsonb default '{}'::jsonb,

  -- Cost engine output (what we predicted)
  predicted_target real,
  predicted_low real,
  predicted_high real,
  predicted_confidence real,
  calc_factors jsonb default '{}'::jsonb,
  engine_version text default 'injection_mold_v2',

  -- Ground truth from real factory quote
  actual_mold_price real,
  actual_part_price real,
  actual_currency text default 'USD',
  supplier_id uuid references public.suppliers(id) on delete set null,
  supplier_name text,
  quote_date timestamptz,
  normalized_quote jsonb default '{}'::jsonb,

  -- Computed error metrics
  error_ratio real generated always as (
    case when predicted_target is not null and predicted_target != 0
         then (actual_mold_price - predicted_target) / predicted_target
         else null end
  ) stored,
  abs_error_ratio real generated always as (
    case when predicted_target is not null and predicted_target != 0
         then abs(actual_mold_price - predicted_target) / predicted_target
         else null end
  ) stored,

  -- Quality
  is_valid boolean not null default true,
  validation_notes text[] not null default '{}'::text[],
  reviewed_by uuid references public.users(id),
  reviewed_at timestamptz,

  created_at timestamptz not null default now()
);

create index if not exists training_pairs_project_idx on public.training_pairs (project_id);
create index if not exists training_pairs_valid_idx on public.training_pairs (is_valid);
create index if not exists training_pairs_created_idx on public.training_pairs (created_at desc);
create index if not exists training_pairs_error_idx on public.training_pairs (abs_error_ratio);

-- ---------------------------------------------------------------------------
-- 2. ML MODELS table (versioned model registry)
-- ---------------------------------------------------------------------------
create table if not exists public.ml_models (
  id uuid primary key default gen_random_uuid(),
  version text not null,
  algorithm text not null default 'xgboost_residual_corrector',
  model_path text,                  -- path to serialized model file
  metrics jsonb default '{}'::jsonb, -- {mae, mape, rmse, r2, train_size, test_size}
  feature_importance jsonb default '{}'::jsonb,
  training_config jsonb default '{}'::jsonb,
  is_active boolean not null default false,
  trained_by uuid references public.users(id),
  trained_at timestamptz,
  deployed_at timestamptz,
  notes text,
  created_at timestamptz not null default now(),

  unique (version)
);

create index if not exists ml_models_active_idx on public.ml_models (is_active) where is_active = true;

-- ---------------------------------------------------------------------------
-- 3. ADMIN FILE MANAGEMENT: add extraction status and storage path
-- ---------------------------------------------------------------------------
alter table public.rfq_files
  add column if not exists extraction_status text default 'pending'
    check (extraction_status in ('pending', 'extracting', 'done', 'failed', 'cad_pending', 'not_supported')),
  add column if not exists extraction_text text,
  add column if not exists extraction_metadata jsonb default '{}'::jsonb,
  add column if not exists geometry_features jsonb default '{}'::jsonb;

-- ---------------------------------------------------------------------------
-- 4. ADMIN SETTINGS table
-- ---------------------------------------------------------------------------
create table if not exists public.admin_settings (
  key text primary key,
  value jsonb not null,
  updated_by uuid references public.users(id),
  updated_at timestamptz not null default now()
);

-- Insert default settings
insert into public.admin_settings (key, value)
values
  ('ml_model_active', 'false'::jsonb),
  ('ml_blend_alpha', '0.0'::jsonb),
  ('auto_retrain_threshold', '10'::jsonb),
  ('cost_engine_version', '"injection_mold_v2"'::jsonb)
on conflict (key) do nothing;

-- ---------------------------------------------------------------------------
-- 5. DATA EXPORT/IMPORT audit
-- ---------------------------------------------------------------------------
create table if not exists public.data_exports (
  id uuid primary key default gen_random_uuid(),
  exported_by uuid references public.users(id),
  entity_type text not null,
  format text not null default 'json',
  record_count int,
  file_path text,
  filters jsonb default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create table if not exists public.data_imports (
  id uuid primary key default gen_random_uuid(),
  imported_by uuid references public.users(id),
  entity_type text not null,
  format text not null default 'json',
  record_count int,
  success_count int default 0,
  error_count int default 0,
  errors jsonb default '[]'::jsonb,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 6. RLS policies for new tables
-- ---------------------------------------------------------------------------
alter table public.training_pairs enable row level security;
alter table public.ml_models enable row level security;
alter table public.admin_settings enable row level security;
alter table public.data_exports enable row level security;
alter table public.data_imports enable row level security;

create policy "Staff full access on training_pairs" on public.training_pairs
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy "Staff full access on ml_models" on public.ml_models
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy "Staff full access on admin_settings" on public.admin_settings
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy "Staff full access on data_exports" on public.data_exports
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

create policy "Staff full access on data_imports" on public.data_imports
  for all using (private.is_muju_staff())
  with check (private.is_muju_staff());

-- Allow rfq_files updates for extraction data (staff or owner)
create policy "Staff update extraction on rfq_files" on public.rfq_files
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());

-- ---------------------------------------------------------------------------
-- 7. Updated at trigger for ml_models
-- ---------------------------------------------------------------------------
create or replace function private.set_updated_at()
returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

-- ---------------------------------------------------------------------------
-- 8. View: training pair summary stats
-- ---------------------------------------------------------------------------
create or replace view public.training_pair_stats as
select
  count(*) filter (where is_valid) as valid_count,
  count(*) filter (where not is_valid) as invalid_count,
  count(*) as total_count,
  avg(abs_error_ratio) filter (where is_valid and abs_error_ratio is not null) as mape,
  avg(error_ratio) filter (where is_valid and error_ratio is not null) as mean_bias,
  percentile_cont(0.5) within group (order by abs_error_ratio) filter (where is_valid and abs_error_ratio is not null) as median_ape,
  min(created_at) as earliest,
  max(created_at) as latest,
  count(*) filter (where geometry_features != '{}'::jsonb) as with_geometry
from public.training_pairs;
