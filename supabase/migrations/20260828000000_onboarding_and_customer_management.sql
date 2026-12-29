-- Onboarding flow, company enrichment, soft-delete, suspension, RFQ archival.
-- Safe for existing data: all current users are migrated to ACTIVE.

-- ---------------------------------------------------------------------------
-- 1. Onboarding status enum
-- ---------------------------------------------------------------------------
do $$ begin
  create type public.onboarding_status as enum (
    'pending_email',
    'email_verified',
    'profile_incomplete',
    'active',
    'suspended'
  );
exception when duplicate_object then null;
end $$;

-- ---------------------------------------------------------------------------
-- 2. Add onboarding_status to users
-- ---------------------------------------------------------------------------
do $$ begin
  alter table public.users add column onboarding_status public.onboarding_status not null default 'active';
exception when duplicate_column then null;
end $$;

-- ---------------------------------------------------------------------------
-- 3. Add soft-delete columns to users
-- ---------------------------------------------------------------------------
do $$ begin
  alter table public.users add column deleted_at timestamptz;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.users add column deleted_by uuid;
exception when duplicate_column then null;
end $$;

-- ---------------------------------------------------------------------------
-- 4. Add suspension columns to users
-- ---------------------------------------------------------------------------
do $$ begin
  alter table public.users add column suspended_at timestamptz;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.users add column suspended_by uuid;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.users add column suspension_reason text;
exception when duplicate_column then null;
end $$;

-- ---------------------------------------------------------------------------
-- 5. Enrich companies table
-- ---------------------------------------------------------------------------
do $$ begin
  alter table public.companies add column industry text;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.companies add column website text;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.companies add column country text;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.companies add column employee_count text;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.companies add column sourcing_categories jsonb default '[]'::jsonb;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.companies add column contact_phone text;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.companies add column is_active boolean not null default true;
exception when duplicate_column then null;
end $$;

-- ---------------------------------------------------------------------------
-- 6. Add archival columns to rfq_projects
-- ---------------------------------------------------------------------------
do $$ begin
  alter table public.rfq_projects add column archived_at timestamptz;
exception when duplicate_column then null;
end $$;
do $$ begin
  alter table public.rfq_projects add column archived_by uuid;
exception when duplicate_column then null;
end $$;

-- ---------------------------------------------------------------------------
-- 7. Migrate existing users to ACTIVE status
-- ---------------------------------------------------------------------------
update public.users
  set onboarding_status = 'active'
  where onboarding_status = 'active' and deleted_at is null;

-- ---------------------------------------------------------------------------
-- 8. Update handle_new_user trigger to set PENDING_EMAIL
-- ---------------------------------------------------------------------------
create or replace function private.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.users (id, email, full_name, role, onboarding_status)
  values (
    new.id,
    coalesce(new.email, ''),
    coalesce(new.raw_user_meta_data ->> 'full_name', ''),
    'buyer',
    'pending_email'
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- 9. Staff-only update policy for users
-- ---------------------------------------------------------------------------
create policy users_staff_update on public.users
  for update using (private.is_muju_staff())
  with check (private.is_muju_staff());

-- ---------------------------------------------------------------------------
-- 10. Staff-only insert policy for companies
-- ---------------------------------------------------------------------------
create policy companies_staff_insert on public.companies
  for insert with check (private.is_muju_staff());
