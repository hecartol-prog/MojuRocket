-- V1 hardening: document extraction persistence, auditability, supplier provenance,
-- match reasons, quote line items, and outcome flywheel fields.

do $$ begin
  create type public.data_provenance as enum (
    'MOCK',
    'USER_PROVIDED',
    'MUJU_RESEARCHED',
    'SUPPLIER_VERIFIED',
    'TRANSACTION_VERIFIED'
  );
exception
  when duplicate_object then null;
end $$;

alter table public.rfq_files
  add column if not exists extracted_text text,
  add column if not exists extraction_metadata jsonb not null default '{}'::jsonb,
  add column if not exists extraction_status text not null default 'pending',
  add column if not exists cad_status text;

drop policy if exists rfq_files_update on public.rfq_files;
create policy rfq_files_update on public.rfq_files
  for update using (company_id = private.user_company_id() or private.is_muju_staff())
  with check (company_id = private.user_company_id() or private.is_muju_staff());

alter table public.rfq_specifications
  add column if not exists field_provenance jsonb not null default '{}'::jsonb,
  add column if not exists ai_model text,
  add column if not exists prompt_version text,
  add column if not exists input_document_ids jsonb not null default '[]'::jsonb,
  add column if not exists spec_version integer not null default 1;

alter table public.rfq_analysis
  add column if not exists prompt_version text,
  add column if not exists input_document_ids jsonb not null default '[]'::jsonb,
  add column if not exists used_mock boolean not null default false;

alter table public.cost_benchmarks
  add column if not exists specification_id uuid references public.rfq_specifications (id) on delete set null,
  add column if not exists input_parameters jsonb not null default '{}'::jsonb,
  add column if not exists calculation_factors jsonb not null default '{}'::jsonb,
  add column if not exists interpretation_model text;

alter table public.suppliers
  add column if not exists data_provenance public.data_provenance not null default 'MUJU_RESEARCHED';

update public.suppliers
set data_provenance = 'MOCK'
where source = 'muju_network';

alter table public.supplier_matches
  add column if not exists match_reasons jsonb not null default '[]'::jsonb,
  add column if not exists unknowns jsonb not null default '[]'::jsonb;

alter table public.normalized_quotes
  add column if not exists line_items jsonb not null default '[]'::jsonb,
  add column if not exists original_currency text,
  add column if not exists original_text_excerpt text,
  add column if not exists field_confidence jsonb not null default '{}'::jsonb,
  add column if not exists normalization_model text;

alter table public.recommendations
  add column if not exists scoring_factors jsonb not null default '{}'::jsonb,
  add column if not exists comparison jsonb not null default '{}'::jsonb,
  add column if not exists interpretation_model text;

alter table public.quote_outcomes
  add column if not exists buyer_decision text,
  add column if not exists quality_issues text,
  add column if not exists actual_supplier_selected uuid references public.suppliers (id);

comment on column public.suppliers.data_provenance is
  'MOCK = demo/seed; USER_PROVIDED = buyer-entered; MUJU_RESEARCHED = desk research; SUPPLIER_VERIFIED / TRANSACTION_VERIFIED require evidence.';
comment on column public.cost_benchmarks.calculation_factors is
  'Auditable inputs and multipliers used by the deterministic reference-cost engine.';
comment on column public.rfq_files.extracted_text is
  'Extracted document content passed to AI. Never substitute a filename-only marker when this is present.';
