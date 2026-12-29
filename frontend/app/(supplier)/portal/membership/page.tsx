"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { SupplierShell } from "@/components/supplier-shell";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { apiFetch, isAPIError } from "@/lib/api";
import { supplierRoutes } from "@/lib/routes";
import { formatDateTime } from "@/lib/format";
import { clientTimeZone } from "@/i18n/locales";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery, useMutation } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";

/* ================================================================== */
/*  Types                                                              */
/* ================================================================== */

type MembershipStatus = {
  has_active_membership: boolean;
  membership?: {
    id: string;
    status?: string | null;
    started_at?: string | null;
    expires_at?: string | null;
    cancel_at_period_end?: boolean | null;
  } | null;
  opportunity_count?: number | null;
  guarantee_target?: number | null;
  membership_price_cents?: number | null;
  membership_currency?: string | null;
};

/* ================================================================== */
/*  Constants                                                          */
/* ================================================================== */

const BASE = "/api/v1/supplier";

/* ================================================================== */
/*  Main Page                                                          */
/* ================================================================== */

function SupplierMembershipPage() {
  const { token, ready } = useAuthToken();
  const t = useTranslations("supplierDashboard");
  const s = useTranslations("supplier");
  const billing = useTranslations("billing");
  const common = useTranslations("common");
  const locale = useLocale();

  /* ── Membership query ────────────────────────────────────────────── */

  const membership = useQuery({
    queryKey: ["supplier-membership", token],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<MembershipStatus>(`${BASE}/membership`, { token: token || undefined }),
  });

  /* ── Checkout mutation ───────────────────────────────────────────── */

  const checkoutMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ checkout_url: string }>(`${BASE}/membership/checkout`, {
        method: "POST",
        token: token || "",
      }),
    onSuccess: (data) => {
      if (data.checkout_url) {
        window.location.href = data.checkout_url;
      }
    },
  });

  /* ── Derived state ───────────────────────────────────────────────── */

  const isActive = membership.data?.has_active_membership;
  const isCancelling = membership.data?.membership?.cancel_at_period_end;

  /* ── Auth guard ──────────────────────────────────────────────────── */

  if (ready && !token) {
    return (
      <SupplierShell>
        <p className="text-slate-400">{common("signInRequired")}</p>
      </SupplierShell>
    );
  }

  return (
    <SupplierShell>
      <div className="space-y-8 max-w-3xl">
        {/* ═══════ PAGE HEADER ═══════════════════════════════════════ */}
        <div>
          <h1 className="text-2xl font-semibold text-white">
            {t("membershipTitle")}
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            {t("membershipProposition")}
          </p>
        </div>

        {/* ═══════ MEMBERSHIP STATUS CARD ═══════════════════════════ */}
        <Card className="space-y-4">
          <h2 className="text-lg font-semibold text-white">
            {t("membershipTitle")}
          </h2>

          {membership.isPending ? (
            /* ── Loading skeleton ── */
            <div className="space-y-3">
              <div className="flex items-center gap-3">
                <div className="h-6 w-40 animate-pulse rounded bg-slate-800" />
                <div className="h-5 w-16 animate-pulse rounded-full bg-slate-800" />
              </div>
              <div className="h-4 w-3/4 animate-pulse rounded bg-slate-800" />
              <div className="h-4 w-1/2 animate-pulse rounded bg-slate-800" />
              <div className="h-10 w-36 animate-pulse rounded bg-slate-800" />
            </div>
          ) : membership.isError ? (
            /* ── Error state ── */
            <div className="space-y-2">
              <p className="text-sm text-red-400">
                {t("errorLoadMembership")}
              </p>
              <button
                type="button"
                onClick={() => membership.refetch()}
                className="text-sm text-orange-400 hover:text-orange-300"
              >
                {t("tryAgain")}
              </button>
            </div>
          ) : isActive ? (
            /* ── Active membership ── */
            <div className="space-y-4">
              <div className="flex items-center gap-3">
                <p className="text-lg font-semibold text-white">
                    {t("membershipTitle")}
                </p>
                <Badge tone="green">{t("membershipActive")}</Badge>
                {isCancelling && (
                  <Badge tone="amber">{billing("statusCancelled")}</Badge>
                )}
              </div>

              <p className="text-sm text-slate-300">
                {t("membershipPrice")}
                {" — "}
                {t("membershipGuarantee")}
              </p>

              {/* Guarantee progress */}
              {membership.data!.opportunity_count != null &&
                membership.data!.guarantee_target != null && (
                  <div className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-3 space-y-2">
                    <p className="text-sm text-slate-400">
                      {t("membershipGuarantee")}
                    </p>
                    <p className="text-2xl font-semibold text-white">
                      {membership.data!.opportunity_count}
                      <span className="text-sm font-normal text-slate-500">
                        {" "}
                        / {membership.data!.guarantee_target}{" "}
                      </span>
                      <span className="text-sm font-normal text-slate-400">
                    {t("opportunitiesWord")}
                      </span>
                    </p>
                    {/* Progress bar */}
                    <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-orange-500 transition-all"
                        style={{
                          width: `${Math.min(
                            100,
                            ((membership.data!.opportunity_count ?? 0) /
                              (membership.data!.guarantee_target ?? 1)) *
                              100,
                          )}%`,
                        }}
                      />
                    </div>
                  </div>
                )}

              {/* Membership dates */}
              {membership.data!.membership && (
                <div className="space-y-1 text-sm text-slate-500">
                  {membership.data!.membership.started_at && (
                    <p>
                      {billing("memberSince")}:{" "}
                      {formatDateTime(
                        membership.data!.membership.started_at,
                        locale,
                        clientTimeZone(),
                      )}
                    </p>
                  )}
                  {membership.data!.membership.expires_at && (
                    <p>
                      {isCancelling
                        ? `${billing("cancelAt")} `
                        : `${billing("expiresAt")} `}
                      {formatDateTime(
                        membership.data!.membership.expires_at,
                        locale,
                        clientTimeZone(),
                      )}
                    </p>
                  )}
                </div>
              )}

              {/* Manage CTA */}
              <div className="flex flex-wrap gap-3 pt-2">
                <Link href={supplierRoutes.membership}>
                  <Button
                    variant="outline"
                    data-testid="supplier-membership-manage"
                  >
                    {t("membershipManage")}
                  </Button>
                </Link>
              </div>
            </div>
          ) : (
            /* ── Inactive / no membership ── */
            <div className="space-y-4">
              <div className="flex items-center gap-3">
                <p className="text-lg font-semibold text-white">
                    {t("membershipTitle")}
                </p>
                <Badge tone="slate">{billing("statusInactive")}</Badge>
              </div>

              <p className="text-sm text-slate-300">
                {t("membershipPrice")}
              </p>
              <p className="text-sm text-slate-400">
                {t("membershipProposition")}
              </p>

              {/* Feature highlights */}
              <div className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-3 space-y-1.5">
                <p className="text-sm font-medium text-slate-300">
                  {t("includes")}
                </p>
                <ul className="list-disc list-inside text-sm text-slate-400 space-y-0.5">
                  <li>{s("featureAccess")}</li>
                  <li>{s("featureSubmit")}</li>
                  <li>{t("membershipGuarantee")}</li>
                  <li>{s("featurePriority")}</li>
                </ul>
              </div>

              {/* Checkout CTA */}
              <Button
                onClick={() => checkoutMutation.mutate()}
                disabled={checkoutMutation.isPending}
                data-testid="supplier-membership-checkout"
                className="w-full sm:w-auto"
              >
                {checkoutMutation.isPending ? "…" : t("membershipCta")}
              </Button>
              {checkoutMutation.isError && (
                <p className="text-sm text-red-400">
                  {isAPIError(checkoutMutation.error)
                    ? checkoutMutation.error.message
                    : t("checkoutFailed")}
                </p>
              )}
            </div>
          )}
        </Card>

        {/* ═══════ GUARANTEE DETAILS CARD ═══════════════════════════ */}
        {!membership.isPending && !membership.isError && isActive && (
          <Card className="space-y-3">
            <h2 className="text-lg font-semibold text-white">
              {t("membershipGuarantee")}
            </h2>
            <p className="text-sm text-slate-400">
              {s("guaranteeBody", { target: membership.data?.guarantee_target ?? 10 })}
            </p>
            {membership.data?.opportunity_count != null &&
              membership.data?.guarantee_target != null && (
                <div className="flex items-center gap-3 pt-1">
                  <div className="flex-1 h-2 rounded-full bg-slate-800 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-orange-500 transition-all"
                      style={{
                        width: `${Math.min(
                          100,
                          ((membership.data.opportunity_count ?? 0) /
                            (membership.data.guarantee_target ?? 1)) *
                            100,
                        )}%`,
                      }}
                    />
                  </div>
                  <span className="text-sm text-slate-300 whitespace-nowrap">
                    {membership.data.opportunity_count} /{" "}
                    {membership.data.guarantee_target}
                  </span>
                </div>
              )}
          </Card>
        )}
      </div>
    </SupplierShell>
  );
}

/* ================================================================== */
/*  Page boundary                                                      */
/* ================================================================== */

export default function SupplierMembershipBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <SupplierMembershipPage />
    </ClientOnly>
  );
}
