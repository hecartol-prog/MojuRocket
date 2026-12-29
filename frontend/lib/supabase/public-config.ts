"use client";

import { publicSupabaseAnonKey, publicSupabaseUrl } from "@/lib/env";
import { setRuntimeSupabaseCredentials } from "@/lib/supabase/client";
import { useEffect, useState } from "react";

type State = {
  ready: boolean;
  configured: boolean;
};

let resolved: boolean | null = null;
let inFlight: Promise<boolean> | null = null;

function inlineConfigured(): boolean {
  const url = publicSupabaseUrl();
  const key = publicSupabaseAnonKey();
  if (url && key) {
    setRuntimeSupabaseCredentials(url, key);
    return true;
  }
  return false;
}

async function resolveConfigured(): Promise<boolean> {
  if (resolved !== null) return resolved;
  if (inlineConfigured()) {
    resolved = true;
    return true;
  }
  try {
    const response = await fetch("/api/public-config", { cache: "no-store" });
    if (response.ok) {
      const data = (await response.json()) as { url?: string; anonKey?: string };
      const url = data.url?.trim() || "";
      const key = data.anonKey?.trim() || "";
      if (url && key) {
        setRuntimeSupabaseCredentials(url, key);
        resolved = true;
        return true;
      }
    }
  } catch {
    // Fall through — treat as unconfigured so the buyer sees the fallback screen.
  }
  resolved = false;
  return false;
}

export function useSupabaseConfig(): State {
  const [state, setState] = useState<State>(() => {
    if (resolved !== null) return { ready: true, configured: resolved };
    const configured = inlineConfigured();
    if (configured) resolved = true;
    return { ready: configured, configured };
  });

  useEffect(() => {
    if (state.ready) return;
    inFlight = inFlight || resolveConfigured();
    inFlight.then((configured) => setState({ ready: true, configured }));
  }, [state.ready]);

  return state;
}
