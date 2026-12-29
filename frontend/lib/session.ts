import { createClient, isSupabaseConfigured } from "@/lib/supabase/client";

const REFRESH_SKEW_MS = 60_000;

export async function getAccessToken(forceRefresh = false): Promise<string | null> {
  if (!isSupabaseConfigured()) return null;
  const supabase = createClient();
  const { data } = await supabase.auth.getSession();
  let session = data.session;
  const expiresAtMs = (session?.expires_at ?? 0) * 1000;
  const shouldRefresh = forceRefresh || !session || (expiresAtMs > 0 && expiresAtMs - Date.now() < REFRESH_SKEW_MS);
  if (shouldRefresh) {
    const refreshed = await supabase.auth.refreshSession();
    if (refreshed.data.session) session = refreshed.data.session;
  }
  return session?.access_token ?? null;
}
