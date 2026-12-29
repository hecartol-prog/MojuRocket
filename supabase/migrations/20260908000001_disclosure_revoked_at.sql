-- ═══════════════════════════════════════════════════════════════════════════
-- P0 Fix: Add revoked_at column to disclosure_payments
-- Provides authoritative revocation tracking for the disclosure gate.
-- Condition 7 of the gate now checks revoked_at IS NULL instead of
-- relying solely on supplier_matches.identity_revealed.
-- ═══════════════════════════════════════════════════════════════════════════

-- Add revoked_at timestamp for authoritative revocation tracking
ALTER TABLE disclosure_payments
ADD COLUMN IF NOT EXISTS revoked_at timestamptz;

-- Add revoked_by for audit trail
ALTER TABLE disclosure_payments
ADD COLUMN IF NOT EXISTS revoked_by uuid;

-- Add index for the gate query (common pattern: check revoked_at IS NULL)
CREATE INDEX IF NOT EXISTS idx_disclosure_payments_revoked_at
ON disclosure_payments (revoked_at)
WHERE revoked_at IS NOT NULL;

-- Add comment for documentation
COMMENT ON COLUMN disclosure_payments.revoked_at IS
'Timestamp when disclosure was revoked (e.g., after refund). Gate condition 7 checks revoked_at IS NULL. If NULL, disclosure is not revoked.';

-- Track this migration
INSERT INTO public.schema_migrations (id, description)
VALUES ('20260908000000', 'P0 Fix: Add revoked_at/revoked_by to disclosure_payments')
ON CONFLICT (id) DO NOTHING;
