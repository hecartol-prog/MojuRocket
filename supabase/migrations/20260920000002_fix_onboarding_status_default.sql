-- ═══════════════════════════════════════════════════════════════════════════
-- P1-1 FIX: Change users.onboarding_status DEFAULT from 'active' to 'pending_email'
-- Root cause: Original migration used DEFAULT 'active' for existing-user migration
--              convenience, but new users must start in 'pending_email'
-- Safety: handle_new_user trigger and _provision_user_row already explicitly set
--         'pending_email'. This change only affects INSERT statements that omit
--         the column — a currently unsafe fallback.
-- ═══════════════════════════════════════════════════════════════════════════

-- Change the column default
ALTER TABLE public.users
  ALTER COLUMN onboarding_status SET DEFAULT 'pending_email';

-- Verify: any code path that inserts without specifying onboarding_status
-- will now correctly get 'pending_email' instead of 'active'

INSERT INTO public.schema_migrations (id, description)
VALUES ('20260920000002', 'P1-1 fix: change users.onboarding_status DEFAULT to pending_email')
ON CONFLICT (id) DO NOTHING;
