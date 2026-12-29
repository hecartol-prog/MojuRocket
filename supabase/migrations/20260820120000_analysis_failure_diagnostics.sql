-- Distinguish failed analysis from draft/extracting, and persist structured diagnostics.

alter type public.rfq_status add value if not exists 'analysis_failed';

alter table public.rfq_projects
  add column if not exists analysis_error jsonb,
  add column if not exists analysis_intake jsonb,
  add column if not exists analysis_attempt integer not null default 0;

comment on column public.rfq_projects.analysis_error is
  'Structured last analysis failure. Internal fields are for operators; customer message is localized and non-technical.';
comment on column public.rfq_projects.analysis_intake is
  'Buyer notes/spec captured at analyze start so retry reuses the same RFQ without duplicating the project.';
comment on column public.rfq_projects.analysis_attempt is
  'Number of analysis attempts for this project. Retry reuses files and intake; it does not create a new RFQ.';
