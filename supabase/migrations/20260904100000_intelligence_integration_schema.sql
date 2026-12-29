-- ═══════════════════════════════════════════════════════════════════════════
-- PHASE 1: Intelligence Integration Schema
-- Adds intelligence versioning and matching metadata columns
-- ═══════════════════════════════════════════════════════════════════════════
-- This migration is ADDITIVE ONLY. No existing columns are modified.
-- All changes add new nullable columns for intelligence versioning
-- and matching metadata.
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. Intelligence versioning on rfq_projects
--    Tracks which classifier/cost/matching version produced results
-- ---------------------------------------------------------------------------

alter table public.rfq_projects
  add column if not exists classifier_version text;
alter table public.rfq_projects
  add column if not exists classifier_method text;
alter table public.rfq_projects
  add column if not exists classifier_confidence numeric;

-- ---------------------------------------------------------------------------
-- 2. Cost intelligence metadata on cost_benchmarks
--    Stores historical benchmark augmentation alongside deterministic cost
-- ---------------------------------------------------------------------------

alter table public.cost_benchmarks
  add column if not exists historical_intelligence jsonb default '{}'::jsonb;
alter table public.cost_benchmarks
  add column if not exists benchmark_available boolean default false;
alter table public.cost_benchmarks
  add column if not exists cost_intelligence_version text;

-- ---------------------------------------------------------------------------
-- 3. Matching metadata on supplier_matches
--    Stores evidence tier, matching version, capability evidence
-- ---------------------------------------------------------------------------

alter table public.supplier_matches
  add column if not exists matching_version text;
alter table public.supplier_matches
  add column if not exists evidence_tier text;
alter table public.supplier_matches
  add column if not exists capability_evidence jsonb default '{}'::jsonb;
alter table public.supplier_matches
  add column if not exists data_provenance_assessment text;

-- ---------------------------------------------------------------------------
-- 4. Indexes for new columns
-- ---------------------------------------------------------------------------

create index if not exists rfq_projects_classifier_version_idx
  on public.rfq_projects(classifier_version)
  where classifier_version is not null;

create index if not exists supplier_matches_matching_version_idx
  on public.supplier_matches(matching_version)
  where matching_version is not null;

create index if not exists supplier_matches_evidence_tier_idx
  on public.supplier_matches(evidence_tier)
  where evidence_tier is not null;
