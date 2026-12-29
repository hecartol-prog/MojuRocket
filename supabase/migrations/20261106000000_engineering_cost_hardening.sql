-- Phase 2.1 hardening: immutable rate-change history and atomic estimate revisions.

alter table public.engineering_rate_registry
  add column updated_by uuid references public.users(id) on delete restrict,
  add column updated_at timestamptz not null default now();

alter table public.engineering_cost_estimates
  add column calculation_config_version text not null default 'ledger_config_v1';

revoke all on public.engineering_rate_registry,
  public.engineering_fx_observations,
  public.engineering_cost_estimates from service_role;
grant select, insert, update on public.engineering_rate_registry to service_role;
grant select, insert on public.engineering_fx_observations,
  public.engineering_cost_estimates to service_role;

create table public.engineering_rate_change_audit (
  id uuid primary key default gen_random_uuid(),
  rate_id uuid not null references public.engineering_rate_registry(id) on delete restrict,
  action text not null check (action in (
    'created',
    'approval_changed',
    'activation_changed',
    'approval_and_activation_changed'
  )),
  actor_id uuid references public.users(id) on delete restrict,
  reason text,
  before_state jsonb,
  after_state jsonb not null,
  changed_at timestamptz not null default now()
);

create index engineering_rate_change_audit_rate_idx
  on public.engineering_rate_change_audit (rate_id, changed_at desc);

alter table public.engineering_rate_change_audit enable row level security;
grant select on public.engineering_rate_change_audit to authenticated;
grant select on public.engineering_rate_change_audit to service_role;

create policy engineering_rate_change_audit_staff_select
  on public.engineering_rate_change_audit
  for select using (private.is_muju_staff());

create or replace function private.prevent_engineering_rate_content_change()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'Engineering rate records cannot be deleted; deactivate or supersede them.';
  end if;
  if (to_jsonb(new) - array[
        'approval_status', 'approved_by', 'approved_at', 'approval_reason',
        'active', 'updated_by', 'updated_at'
      ])
     is distinct from
     (to_jsonb(old) - array[
        'approval_status', 'approved_by', 'approved_at', 'approval_reason',
        'active', 'updated_by', 'updated_at'
      ]) then
    raise exception 'Engineering rate content is immutable; insert a new version instead.';
  end if;
  return new;
end;
$$;

create or replace function private.audit_engineering_rate_change()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
declare
  v_approval_changed boolean;
  v_activation_changed boolean;
  v_action text;
  v_actor uuid;
begin
  if tg_op = 'INSERT' then
    insert into public.engineering_rate_change_audit (
      rate_id, action, actor_id, after_state
    ) values (
      new.id,
      'created',
      new.created_by,
      jsonb_build_object(
        'approval_status', new.approval_status,
        'active', new.active,
        'approved_by', new.approved_by,
        'approved_at', new.approved_at,
        'approval_reason', new.approval_reason
      )
    );
    return new;
  end if;

  v_approval_changed :=
    row(new.approval_status, new.approved_by, new.approved_at, new.approval_reason)
    is distinct from
    row(old.approval_status, old.approved_by, old.approved_at, old.approval_reason);
  v_activation_changed := new.active is distinct from old.active;

  if v_approval_changed or v_activation_changed then
    v_actor := coalesce(new.updated_by, auth.uid());
    if v_actor is null then
      raise exception 'Rate approval and activation changes require an identified actor.';
    end if;
    v_action := case
      when v_approval_changed and v_activation_changed then 'approval_and_activation_changed'
      when v_approval_changed then 'approval_changed'
      else 'activation_changed'
    end;
    insert into public.engineering_rate_change_audit (
      rate_id, action, actor_id, reason, before_state, after_state
    ) values (
      new.id,
      v_action,
      v_actor,
      new.approval_reason,
      jsonb_build_object(
        'approval_status', old.approval_status,
        'active', old.active,
        'approved_by', old.approved_by,
        'approved_at', old.approved_at,
        'approval_reason', old.approval_reason
      ),
      jsonb_build_object(
        'approval_status', new.approval_status,
        'active', new.active,
        'approved_by', new.approved_by,
        'approved_at', new.approved_at,
        'approval_reason', new.approval_reason
      )
    );
  end if;
  return new;
end;
$$;

create trigger engineering_rate_change_audit_log
  after insert or update on public.engineering_rate_registry
  for each row execute function private.audit_engineering_rate_change();

create or replace function private.prevent_engineering_rate_audit_mutation()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
begin
  raise exception 'Engineering rate audit rows are immutable.';
  return null;
end;
$$;

create trigger engineering_rate_change_audit_immutable
  before update or delete on public.engineering_rate_change_audit
  for each row execute function private.prevent_engineering_rate_audit_mutation();

create or replace function private.validate_engineering_estimate_snapshot()
returns trigger
language plpgsql
set search_path = pg_catalog, public
as $$
begin
  if new.calculation_snapshot->>'content_hash' is distinct from new.content_hash then
    raise exception 'Estimate content_hash must match the calculation snapshot.';
  end if;
  if new.calculation_snapshot->>'calculation_config_version'
     is distinct from new.calculation_config_version then
    raise exception 'Estimate calculation_config_version must match the calculation snapshot.';
  end if;
  return new;
end;
$$;

create trigger engineering_estimate_snapshot_consistent
  before insert on public.engineering_cost_estimates
  for each row execute function private.validate_engineering_estimate_snapshot();

create or replace function public.persist_engineering_cost_estimate_atomic(p_estimate jsonb)
returns setof public.engineering_cost_estimates
language plpgsql
security definer
set search_path = pg_catalog, public, private
as $$
declare
  v_project_id uuid := (p_estimate->>'rfq_project_id')::uuid;
  v_company_id uuid := (p_estimate->>'company_id')::uuid;
  v_project_company_id uuid;
  v_existing public.engineering_cost_estimates%rowtype;
  v_revision integer;
begin
  select company_id
    into v_project_company_id
    from public.rfq_projects
   where id = v_project_id
   for update;
  if not found then
    raise exception 'RFQ project does not exist.';
  end if;
  if v_project_company_id is distinct from v_company_id then
    raise exception 'Estimate company does not own the RFQ project.';
  end if;

  select *
    into v_existing
    from public.engineering_cost_estimates
   where rfq_project_id = v_project_id
     and content_hash = p_estimate->>'content_hash';
  if found then
    return next v_existing;
    return;
  end if;

  select coalesce(max(revision), 0) + 1
    into v_revision
    from public.engineering_cost_estimates
   where rfq_project_id = v_project_id;

  return query
  insert into public.engineering_cost_estimates (
    rfq_project_id, company_id, specification_id, revision,
    engine_name, engine_version, rules_version, calculation_config_version,
    eligibility, eligibility_reasons, currency, total_amount, content_hash,
    calculation_snapshot, created_by
  ) values (
    v_project_id,
    v_company_id,
    nullif(p_estimate->>'specification_id', '')::uuid,
    v_revision,
    p_estimate->>'engine_name',
    p_estimate->>'engine_version',
    p_estimate->>'rules_version',
    p_estimate->>'calculation_config_version',
    p_estimate->>'eligibility',
    p_estimate->'eligibility_reasons',
    p_estimate->>'currency',
    nullif(p_estimate->>'total_amount', '')::numeric,
    p_estimate->>'content_hash',
    p_estimate->'calculation_snapshot',
    nullif(p_estimate->>'created_by', '')::uuid
  )
  returning *;
end;
$$;

revoke all on function public.persist_engineering_cost_estimate_atomic(jsonb)
  from public, anon, authenticated;
grant execute on function public.persist_engineering_cost_estimate_atomic(jsonb)
  to service_role;
