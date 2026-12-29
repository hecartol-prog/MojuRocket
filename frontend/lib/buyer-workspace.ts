/**
 * Legacy stub — buyer workspace is now set up via /auth/complete-profile.
 * This module is kept for any remaining imports but is a no-op.
 */

export async function ensureBuyerWorkspace(_user?: unknown, _token?: string | null): Promise<void> {
  // No-op: profile creation is handled by /auth/complete-profile endpoint
}
