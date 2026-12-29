-- Add 'deleted' to the onboarding_status enum.
-- Required by the safe customer deletion flow (Option B: Anonymize + Revoke).
-- SAFE: ALTER TYPE ... ADD VALUE is non-destructive and does not lock the table.

DO $$ BEGIN
    ALTER TYPE public.onboarding_status ADD VALUE IF NOT EXISTS 'deleted';
EXCEPTION
    WHEN duplicate_object THEN NULL;  -- already added, safe to skip
END $$;
