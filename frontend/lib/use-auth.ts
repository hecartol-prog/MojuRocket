"use client";

import { createClient } from "@/lib/supabase/client";
import { useSupabaseConfig } from "@/lib/supabase/public-config";
import { getAccessToken } from "@/lib/session";
import { useEffect, useState } from "react";

export { getAccessToken } from "@/lib/session";

const REFRESH_SKEW_MS = 60_000;

export function useAuthToken() {
  const { ready: configReady, configured } = useSupabaseConfig();
  const [token, setToken] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!configReady) return;
    if (!configured) {
      setReady(true);
      return;
    }
    const supabase = createClient();
    let cancelled = false;

    function applySession(accessToken: string | null, nextEmail: string | null) {
      if (cancelled) return;
      setToken(accessToken);
      setEmail(nextEmail);
    }

    supabase.auth.getSession().then(async ({ data }) => {
      let session = data.session;
      if (session?.expires_at && session.expires_at * 1000 - Date.now() < REFRESH_SKEW_MS) {
        const refreshed = await supabase.auth.refreshSession();
        if (refreshed.data.session) session = refreshed.data.session;
      }
      applySession(session?.access_token ?? null, session?.user.email ?? null);
      if (!cancelled) setReady(true);
    });

    const { data: sub } = supabase.auth.onAuthStateChange((event, session) => {
      if (event === "SIGNED_OUT") {
        applySession(null, null);
        return;
      }
      if (session?.access_token) {
        applySession(session.access_token, session.user.email ?? null);
      }
    });

    function onVisible() {
      if (document.visibilityState !== "visible") return;
      void getAccessToken().then((next) => {
        if (next) setToken(next);
      });
    }
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      cancelled = true;
      sub.subscription.unsubscribe();
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [configReady, configured]);

  return { token, email, ready };
}
