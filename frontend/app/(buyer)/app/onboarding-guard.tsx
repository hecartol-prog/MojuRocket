"use client";

import { apiFetch } from "@/lib/api";
import { isSupplierAccount } from "@/lib/account-role";
import { useAuthToken } from "@/lib/use-auth";
import { useTranslations } from "next-intl";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

type OnboardingStatus = {
  needs_email_verification: boolean;
  needs_profile_completion: boolean;
  is_active_buyer: boolean;
  is_suspended: boolean;
  is_deleted: boolean;
  is_supplier: boolean;
  role: string;
};

/**
 * AppOnboardingGuard — Security-critical gate for /app routes.
 *
 * P0-03 FIX: On API error, the guard now fails CLOSED (redirects to /login)
 * instead of silently allowing access. This prevents deleted/suspended users
 * or users with invalid sessions from accessing protected routes when the
 * backend is unreachable.
 *
 * A brief loading state is shown while the onboarding check is in progress
 * to prevent flash-of-protected-content.
 */
export function AppOnboardingGuard({ children }: { children: React.ReactNode }) {
  const { token, ready } = useAuthToken();
  const router = useRouter();
  const pathname = usePathname();
  const t = useTranslations("common");
  const [checkComplete, setCheckComplete] = useState(false);

  useEffect(() => {
    if (!ready || !token) return;
    let cancelled = false;

    apiFetch<OnboardingStatus>("/api/v1/auth/onboarding-status", { token })
      .then((status) => {
        if (cancelled) return;
        if (isSupplierAccount(status)) {
          router.replace("/portal");
          return;
        }
        if (status.is_deleted) {
          router.replace("/login");
          return;
        }
        if (status.is_suspended) {
          router.replace("/login");
          return;
        }
        if (status.needs_email_verification) {
          router.replace("/verify-email");
          return;
        }
        if (status.needs_profile_completion) {
          const next = pathname && pathname.startsWith("/app") ? pathname : "/app";
          router.replace(`/complete-profile?next=${encodeURIComponent(next)}`);
          return;
        }
        setCheckComplete(true);
      })
      .catch(() => {
        // P0-03 FIX: Fail CLOSED — redirect to /login on any API error.
        // If the backend is down or the token is invalid, we must NOT
        // allow access to protected routes. The user will need to
        // re-authenticate to establish a valid session.
        if (!cancelled) {
          router.replace("/login");
        }
      });

    return () => { cancelled = true; };
  }, [token, ready, router, pathname]);

  // Show a loading state while the onboarding check is in progress.
  // This prevents flash-of-protected-content before the redirect fires.
  if (!checkComplete) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="text-center">
          <div className="mb-3 h-8 w-8 animate-spin rounded-full border-2 border-slate-600 border-t-orange-500 mx-auto" />
          <p className="text-sm text-slate-400">{t("loading")}</p>
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
