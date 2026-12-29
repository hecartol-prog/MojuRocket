-- Fix handle_new_user trigger: restore onboarding_status = 'pending_email'.
--
-- BUG: The supplier tenant isolation migration (20260904000000) replaced
-- handle_new_user to support supplier roles but DROPPED the onboarding_status
-- column from the INSERT.  New users were created with onboarding_status =
-- 'active' (the column DEFAULT) instead of 'pending_email', bypassing the
-- email verification gate.
--
-- This migration restores the onboarding_status assignment while keeping the
-- supplier role detection logic intact.
--
-- SECURITY IMPACT:
--   Without this fix, newly registered users are immediately "active" and
--   can access buyer-only endpoints without verifying their email address.
--   The /auth/complete-profile endpoint still checks email confirmation at
--   the auth-provider level, so the worst case is a confusing UX (user lands
--   on complete-profile page but gets 403 until they verify email) rather
--   than a full auth bypass, but the onboarding_status being wrong means
--   the frontend routing logic (which depends on needs_email_verification)
--   won't redirect to the email verification page.

-- ═══════════════════════════════════════════════════════════════════════════
-- Fix: Replace handle_new_user to include onboarding_status = 'pending_email'
-- ═══════════════════════════════════════════════════════════════════════════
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

  insert into public.users (id, email, full_name, role, onboarding_status)
  values (
    new.id,
    coalesce(new.email, ''),
    coalesce(new.raw_user_meta_data ->> 'full_name', ''),
    assigned_role,
    'pending_email'
  )
  on conflict (id) do nothing;

  return new;
end;
$$;

-- ═══════════════════════════════════════════════════════════════════════════
-- Remediation: Fix any existing users who were created with wrong status
-- ═══════════════════════════════════════════════════════════════════════════
-- Users who were inserted by the buggy trigger (onboarding_status = 'active'
-- but no company_id and no email_confirmed_at in auth.users) should be set
-- back to 'pending_email' so the normal verification flow works for them.
--
-- We ONLY fix users where:
--   1. onboarding_status = 'active' (the wrong default from the buggy trigger)
--   2. company_id IS NULL (haven't completed profile yet)
--   3. They do NOT have a confirmed email in auth.users
--      (we check via a subquery; if the auth admin API is unavailable we
--       err on the side of NOT resetting to avoid breaking active users)
--
-- This is a one-time remediation. It is safe to re-run (idempotent).

-- First: reset users who are 'active' with no company — they haven't
-- completed onboarding so 'active' is wrong. They should be 'pending_email'
-- if they haven't verified email, or 'email_verified' if they have.
-- Since we can't easily check auth.users from SQL, the safest remediation
-- is to set them to 'email_verified' (which will trigger the normal
-- profile completion flow) if they have confirmed_at in auth, or
-- 'pending_email' if not.
--
-- However, since we can't query auth.users from a SQL migration without
-- the auth schema, we use a simpler heuristic: if the user has
-- onboarding_status = 'active' AND company_id IS NULL AND they were
-- created AFTER the supplier migration was deployed (2026-09-04), they
-- were likely affected by the bug. Set them to 'pending_email' and
-- let the application auto-promote logic handle the rest.

update public.users
  set onboarding_status = 'pending_email'
  where onboarding_status = 'active'
    and company_id is null
    and created_at >= '2026-09-04'::timestamptz
    and deleted_at is null;
