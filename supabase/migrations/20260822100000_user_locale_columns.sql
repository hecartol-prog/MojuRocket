-- Add missing locale columns to users table
-- These are referenced by auth.py get_current_user() but were missing from initial schema

ALTER TABLE public.users
  ADD COLUMN IF NOT EXISTS preferred_language text DEFAULT 'en',
  ADD COLUMN IF NOT EXISTS communication_language text DEFAULT 'en',
  ADD COLUMN IF NOT EXISTS country text,
  ADD COLUMN IF NOT EXISTS currency text DEFAULT 'USD',
  ADD COLUMN IF NOT EXISTS timezone text DEFAULT 'UTC';

-- Add index on preferred_language for locale lookups
CREATE INDEX IF NOT EXISTS idx_users_preferred_language ON public.users(preferred_language);
