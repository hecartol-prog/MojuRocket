import { createBrowserClient } from "@supabase/ssr";
import { publicSupabaseAnonKey, publicSupabaseUrl } from "@/lib/env";

let runtimeUrl = "";
let runtimeKey = "";

export function setRuntimeSupabaseCredentials(url: string, key: string) {
  runtimeUrl = url.trim();
  runtimeKey = key.trim();
}

export function isSupabaseConfigured() {
  return Boolean((runtimeUrl || publicSupabaseUrl()) && (runtimeKey || publicSupabaseAnonKey()));
}

export function createClient() {
  const url = runtimeUrl || publicSupabaseUrl();
  const key = runtimeKey || publicSupabaseAnonKey();
  if (!url || !key) {
    throw new Error("Supabase env vars are missing.");
  }
  return createBrowserClient(url, key);
}
