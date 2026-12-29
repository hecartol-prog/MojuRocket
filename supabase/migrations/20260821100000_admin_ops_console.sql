-- Admin operations console: extend supplier outreach lifecycle and supplier CRM fields.
-- Additive only. Preserves existing rfq_status, provenance, and verification enums.

-- ---------------------------------------------------------------------------
-- Suppliers: CRM fields for internal intelligence records
-- ---------------------------------------------------------------------------
alter table public.suppliers
  add column if not exists website text,
  add column if not exists is_active boolean not null default true,
  add column if not exists preferred boolean not null default false,
  add column if not exists verified_by uuid references public.users (id),
  add column if not exists tooling_specialties text[] not null default '{}'::text[],
  add column if not exists evidence text,
  add column if not exists capacity_notes text;

create index if not exists suppliers_is_active_idx on public.suppliers (is_active);
create index if not exists suppliers_preferred_idx on public.suppliers (preferred);
create index if not exists suppliers_verification_idx on public.suppliers (verification_status);
create index if not exists suppliers_provenance_idx on public.suppliers (data_provenance);

-- ---------------------------------------------------------------------------
-- supplier_rfq_requests: richer outreach/quote lifecycle (keep legacy values)
-- ---------------------------------------------------------------------------
alter table public.supplier_rfq_requests
  drop constraint if exists supplier_rfq_requests_status_check;

alter table public.supplier_rfq_requests
  add column if not exists outreach_at timestamptz,
  add column if not exists response_at timestamptz,
  add column if not exists quote_at timestamptz,
  add column if not exists reason text,
  add column if not exists internal_notes text,
  add column if not exists supplier_assumptions text,
  add column if not exists supplier_risks text,
  add column if not exists updated_at timestamptz not null default now();

alter table public.supplier_rfq_requests
  add constraint supplier_rfq_requests_status_check check (
    status in (
      'pending',
      'sent',
      'responded',
      'declined',
      'expired',
      'invited',
      'contacted',
      'acknowledged',
      'clarification_requested',
      'quote_pending',
      'quote_received',
      'quote_rejected',
      'quote_normalized',
      'selected',
      'not_selected'
    )
  );

drop trigger if exists supplier_rfq_requests_set_updated_at on public.supplier_rfq_requests;
create trigger supplier_rfq_requests_set_updated_at
  before update on public.supplier_rfq_requests
  for each row execute function private.set_updated_at();

create index if not exists supplier_rfq_requests_project_idx
  on public.supplier_rfq_requests (rfq_project_id);
create index if not exists supplier_rfq_requests_supplier_idx
  on public.supplier_rfq_requests (supplier_id);
create index if not exists supplier_rfq_requests_status_idx
  on public.supplier_rfq_requests (status);

-- Backfill outreach_at from sent_at where present
update public.supplier_rfq_requests
  set outreach_at = coalesce(outreach_at, sent_at)
  where sent_at is not null and outreach_at is null;

-- ---------------------------------------------------------------------------
-- RFQ operational priority (optional admin field; does not change rfq_status)
-- ---------------------------------------------------------------------------
alter table public.rfq_projects
  add column if not exists priority text not null default 'normal'
    check (priority in ('low', 'normal', 'high', 'urgent')),
  add column if not exists admin_notes text;

create index if not exists rfq_projects_priority_idx on public.rfq_projects (priority);
create index if not exists rfq_projects_status_created_idx
  on public.rfq_projects (status, created_at desc);

-- ---------------------------------------------------------------------------
-- Audit log helper index for activity timelines
-- ---------------------------------------------------------------------------
create index if not exists audit_logs_created_at_idx on public.audit_logs (created_at desc);
