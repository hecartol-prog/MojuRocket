"use client";

import { useAuthToken } from "@/lib/use-auth";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { createClient } from "@/lib/supabase/client";

const STAFF_ROLES = new Set(["muju_operator", "muju_admin"]);

/**
 * AdminGate — P0 FIX: Client-side role check for admin pages.
 *
 * Prevents non-staff users from seeing admin UI content even briefly
 * before the middleware redirect fires. The middleware already blocks
 * at the edge, but this component provides defense-in-depth.
 *
 * Usage: Wrap admin page content with <AdminGate>...</AdminGate>
 */
export function AdminGate({ children }: { children: React.ReactNode }) {
  const { token, ready } = useAuthToken();
  const router = useRouter();
  const [authorized, setAuthorized] = useState(false);
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    if (!ready) return;
    let cancelled = false;

    async function checkRole() {
      const supabase = createClient();
      const { data } = await supabase.auth.getUser();
      if (cancelled) return;

      const role = typeof data.user?.app_metadata?.role === "string"
        ? data.user.app_metadata.role
        : "";

      if (!STAFF_ROLES.has(role)) {
        router.replace("/app");
        return;
      }
      setAuthorized(true);
      setChecked(true);
    }

    checkRole().catch(() => {
      if (!cancelled) router.replace("/app");
    });

    return () => { cancelled = true; };
  }, [ready, router]);

  if (!checked) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-slate-600 border-t-orange-500" />
      </div>
    );
  }

  if (!authorized) return null;

  return <>{children}</>;
}
