/** Hosted MUJU Rocket project. Used only for local development fallbacks. */
export const DEFAULT_SUPABASE_URL = "https://crainipemxbsozpydizb.supabase.co";

/** Current public publishable key. Safe in the browser; RLS still protects data. */
export const DEFAULT_SUPABASE_PUBLISHABLE_KEY = "sb_publishable_VIx8IW8-f_Y4jYjTF7hFNw_WyqAc75k";

/** Legacy JWT anon key. Used only if a publishable key is not set in development. */
export const DEFAULT_SUPABASE_ANON_KEY =
  "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImNyYWluaXBlbXhic296cHlkaXpiIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODcwNDI0MzAsImV4cCI6MjEwMjYxODQzMH0.IrgF-23KgcLfRaWaFH-5oFeFAgbs5xMrwSRLl_pHVzE";

function allowDevFallbacks(): boolean {
  return process.env.NODE_ENV !== "production";
}

/**
 * Hostinger's Supabase wizard sets SUPABASE_URL / SUPABASE_ANON_KEY (no NEXT_PUBLIC_ prefix).
 * Access env vars with static `process.env.NAME` reads so Next.js can inline NEXT_PUBLIC_*
 * into the browser bundle. Production builds must receive these at Docker build time — they
 * do not silently fall back to baked-in project credentials.
 */
export function publicSupabaseUrl(): string {
  return (
    process.env.NEXT_PUBLIC_SUPABASE_URL?.trim() ||
    process.env.SUPABASE_URL?.trim() ||
    (allowDevFallbacks() ? DEFAULT_SUPABASE_URL : "")
  );
}

export function publicSupabaseAnonKey(): string {
  return (
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY?.trim() ||
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim() ||
    process.env.SUPABASE_ANON_KEY?.trim() ||
    (allowDevFallbacks() ? DEFAULT_SUPABASE_PUBLISHABLE_KEY || DEFAULT_SUPABASE_ANON_KEY : "")
  );
}

/** Empty in production when nginx or Next.js proxies /api to FastAPI. */
export function publicApiBase(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
  if (configured) return configured.replace(/\/$/, "");
  if (process.env.NODE_ENV === "development") return "http://localhost:8000";
  return "";
}
