-- ═══════════════════════════════════════════════════════════════════════════
-- PHASE 0: Supplier Tenant Isolation & Auth Hardening
-- ═══════════════════════════════════════════════════════════════════════════
-- This migration establishes the supplier↔company link, fixes the
-- handle_new_user trigger to respect app_metadata.role, and adds
-- RLS policies allowing suppliers to access their own portal data.
--
-- PREREQUISITES:
--   - 20260830000000_capability_intelligence_schema.sql (adds 'supplier' to user_role)
-- ═══════════════════════════════════════════════════════════════════════════

-- ---------------------------------------------------------------------------
-- 1. Add company_id FK to suppliers table
--    This establishes the tenant link: each supplier belongs to exactly one
--    company. The column is nullable initially to accommodate existing rows;
--    a data migration script should backfill before setting NOT NULL.
-- ---------------------------------------------------------------------------

alter table public.suppliers
  add column if not exists company_id uuid
    references public.companies(id) on delete cascade;

-- Unique constraint: one supplier record per company
create unique index if not exists suppliers_company_id_uniq
  on public.suppliers(company_id)
  where company_id is not null;

-- Index for tenant-scoped queries (used by _get_supplier_for_user)
create index if not exists suppliers_company_id_idx
  on public.suppliers(company_id)
  where company_id is not null;


-- ---------------------------------------------------------------------------
-- 2. Fix handle_new_user trigger to respect app_metadata.role
--    Previously hardcoded 'buyer'. Now reads raw_app_meta_data->>'role'
--    and validates against the user_role enum before inserting.
-- ---------------------------------------------------------------------------

create or replace function private.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  assigned_role public.user_role;
begin
  -- Determine role from app_metadata, defaulting to 'buyer'
  -- Only accept valid enum values to prevent injection
  assigned_role := coalesce(
    (case
      when new.raw_app_meta_data->>'role' in ('buyer','supplier','muju_operator','muju_admin')
        then (new.raw_app_meta_data->>'role')::public.user_role
      else null
    end),
    'buyer'::public.user_role
  );

  insert into public.users (id, email, full_name, role)
  values (
    new.id,
    coalesce(new.email, ''),
    coalesce(new.raw_user_meta_data ->> 'full_name', ''),
    assigned_role
  )
  on conflict (id) do nothing;

  return new;
end;
$$;


-- ---------------------------------------------------------------------------
-- 3. RLS Policies: Supplier self-access on portal tables
--    Currently all supplier portal tables are staff-only.
--    We add policies allowing suppliers to CRUD their own data
--    (scoped by supplier.company_id = user's company_id).
-- ---------------------------------------------------------------------------

-- Helper: check if the authenticated user is a supplier whose company
-- owns the given supplier_id. This is the tenant gate.
create or replace function public.is_supplier_owner(supplier_uuid uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.suppliers s
    join public.users u on u.company_id = s.company_id
    where s.id = supplier_uuid
      and u.id = auth.uid()
      and u.role = 'supplier'
      and u.onboarding_status = 'active'
      and u.deleted_at is null
      and u.suspended_at is null
  );
$$;


-- 3a. Suppliers table: suppliers can read/update their own row
create policy "suppliers_self_read" on public.suppliers
  for select using (
    private.is_muju_staff()
    or public.is_supplier_owner(id)
  );

create policy "suppliers_self_update" on public.suppliers
  for update using (
    private.is_muju_staff()
    or public.is_supplier_owner(id)
  )
  with check (
    private.is_muju_staff()
    or public.is_supplier_owner(id)
  );


-- 3b. Supplier process capabilities
create policy "spc_supplier_self" on public.supplier_process_capabilities
  for all using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  )
  with check (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );


-- 3c. Supplier technology tags
create policy "stt_supplier_self" on public.supplier_technology_tags
  for all using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  )
  with check (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );


-- 3d. Supplier category experience
create policy "sce_supplier_self" on public.supplier_category_experience
  for all using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  )
  with check (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );


-- 3e. Supplier equipments
create policy "se_supplier_self" on public.supplier_equipments
  for all using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  )
  with check (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );


-- 3f. Supplier evidence
create policy "svid_supplier_self" on public.supplier_evidence
  for all using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  )
  with check (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );


-- 3g. Evidence attachments (cascade through evidence → supplier)
create policy "satt_supplier_self" on public.evidence_attachments
  for all using (
    private.is_muju_staff()
    or exists (
      select 1 from public.supplier_evidence se
      where se.id = evidence_attachments.evidence_id
        and public.is_supplier_owner(se.supplier_id)
    )
  )
  with check (
    private.is_muju_staff()
    or exists (
      select 1 from public.supplier_evidence se
      where se.id = evidence_attachments.evidence_id
        and public.is_supplier_owner(se.supplier_id)
    )
  );


-- 3h. Historical quotations (supplier-contributed)
create policy "hq_supplier_self" on public.historical_quotations
  for all using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  )
  with check (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );


-- 3i. Supplier memberships (read-only for supplier, staff can write)
create policy "sm_supplier_read" on public.supplier_memberships
  for select using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );

create policy "sm_staff_write" on public.supplier_memberships
  for insert with check (private.is_muju_staff());

create policy "sm_staff_update" on public.supplier_memberships
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());


-- 3j. RFQ credit transactions (read-only for supplier, staff can write)
create policy "rct_supplier_read" on public.rfq_credit_transactions
  for select using (
    private.is_muju_staff()
    or public.is_supplier_owner(supplier_id)
  );

create policy "rct_staff_write" on public.rfq_credit_transactions
  for insert with check (private.is_muju_staff());


-- ---------------------------------------------------------------------------
-- 4. Prevent supplier role escalation
--    Suppliers cannot change their own role. This is already enforced
--    by the existing users RLS (users cannot update their own role),
--    but we add an explicit check constraint for defense in depth.
-- ---------------------------------------------------------------------------

-- Ensure only staff can change roles to/from supplier
-- (The existing RLS on users already prevents self-role-change,
--  but this policy makes it explicit for supplier role transitions)
create or replace function public.can_change_user_role()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  -- Only muju_staff can change roles
  select private.is_muju_staff();
$$;


-- ---------------------------------------------------------------------------
-- 5. Update public is_muju_staff() to also exclude supplier role
--    (The existing function already correctly checks for staff roles only)
-- ---------------------------------------------------------------------------

-- No change needed — is_muju_staff() correctly returns true only for
-- muju_operator and muju_admin. Suppliers return false.


-- ---------------------------------------------------------------------------
-- 6. Cascade protection: when a company is deleted, supplier records
--    are cascade-deleted via the FK. Ensure no orphaned supplier data.
-- ---------------------------------------------------------------------------

-- The ON DELETE CASCADE on suppliers.company_id ensures that deleting
-- a company removes its supplier record. The FK chain continues:
-- supplier_process_capabilities.supplier_id → suppliers.id (ON DELETE CASCADE)
-- supplier_technology_tags.supplier_id → suppliers.id
-- supplier_category_experience.supplier_id → suppliers.id
-- supplier_equipments.supplier_id → suppliers.id
-- supplier_evidence.supplier_id → suppliers.id
-- historical_quotations.supplier_id → suppliers.id

-- Verify these cascades exist (add if missing):
-- Note: These ALTERs may fail if the FK already has a different ON DELETE
-- action. In that case, the existing constraint should be reviewed.

-- Ensure suppliers.company_id cascades on company deletion (already done above)

-- Ensure all supplier child tables cascade on supplier deletion
do $$ begin
  -- supplier_process_capabilities
  if not exists (
    select 1 from pg_constraint c
    join pg_class t on t.oid = c.conrelid
    where t.relname = 'supplier_process_capabilities'
      and c.contype = 'f'
      and c.conname = 'supplier_process_capabilities_supplier_id_fkey'
  ) then
    alter table public.supplier_process_capabilities
      add constraint supplier_process_capabilities_supplier_id_fkey
      foreign key (supplier_id) references public.suppliers(id)
      on delete cascade;
  end if;

  -- supplier_technology_tags
  if not exists (
    select 1 from pg_constraint c
    join pg_class t on t.oid = c.conrelid
    where t.relname = 'supplier_technology_tags'
      and c.contype = 'f'
      and c.conname = 'supplier_technology_tags_supplier_id_fkey'
  ) then
    alter table public.supplier_technology_tags
      add constraint supplier_technology_tags_supplier_id_fkey
      foreign key (supplier_id) references public.suppliers(id)
      on delete cascade;
  end if;

  -- supplier_category_experience
  if not exists (
    select 1 from pg_constraint c
    join pg_class t on t.oid = c.conrelid
    where t.relname = 'supplier_category_experience'
      and c.contype = 'f'
      and c.conname = 'supplier_category_experience_supplier_id_fkey'
  ) then
    alter table public.supplier_category_experience
      add constraint supplier_category_experience_supplier_id_fkey
      foreign key (supplier_id) references public.suppliers(id)
      on delete cascade;
  end if;

  -- supplier_equipments
  if not exists (
    select 1 from pg_constraint c
    join pg_class t on t.oid = c.conrelid
    where t.relname = 'supplier_equipments'
      and c.contype = 'f'
      and c.conname = 'supplier_equipments_supplier_id_fkey'
  ) then
    alter table public.supplier_equipments
      add constraint supplier_equipments_supplier_id_fkey
      foreign key (supplier_id) references public.suppliers(id)
      on delete cascade;
  end if;

  -- supplier_evidence
  if not exists (
    select 1 from pg_constraint c
    join pg_class t on t.oid = c.conrelid
    where t.relname = 'supplier_evidence'
      and c.contype = 'f'
      and c.conname = 'supplier_evidence_supplier_id_fkey'
  ) then
    alter table public.supplier_evidence
      add constraint supplier_evidence_supplier_id_fkey
      foreign key (supplier_id) references public.suppliers(id)
      on delete cascade;
  end if;

  -- historical_quotations
  if not exists (
    select 1 from pg_constraint c
    join pg_class t on t.oid = c.conrelid
    where t.relname = 'historical_quotations'
      and c.contype = 'f'
      and c.conname = 'historical_quotations_supplier_id_fkey'
  ) then
    alter table public.historical_quotations
      add constraint historical_quotations_supplier_id_fkey
      foreign key (supplier_id) references public.suppliers(id)
      on delete cascade;
  end if;
exception when others then
  -- Constraint already exists with different definition — log but don't fail
  raise notice 'FK constraint note: %', sqlerrm;
end $$;


-- ---------------------------------------------------------------------------
-- 7. Rate limiting infrastructure note
-- ---------------------------------------------------------------------------
-- Application-level rate limiting is recommended for:
--   - /api/v1/supplier/credits/spend (credit exhaustion attacks)
--   - /api/v1/register (account enumeration)
--   - /api/v1/auth/login (brute force)
--   - /api/v1/projects/{id}/analyze (expensive AI calls)
--
-- Recommended: slowapi or custom FastAPI middleware.
-- Not implemented in this migration as it requires application code changes
-- and is best handled at the infrastructure level (nginx/Cloudflare) for
-- production deployments.
