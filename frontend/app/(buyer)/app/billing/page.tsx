"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { AppShell } from "@/components/app-shell";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { apiFetch, isAPIError } from "@/lib/api";
import { appRoutes } from "@/lib/routes";
import { formatDateTime, formatMoney } from "@/lib/format";
import { clientTimeZone } from "@/i18n/locales";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery, useMutation } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";

/* ================================================================== */
/*  Types                                                              */
/* ================================================================== */

type BuyerProStatus = {
  is_active: boolean;
  plan_code: string;
  amount_cents: number;
  currency: string;
  duration_days: number;
  disclosure_allowance: number;
  allowance: {
    is_active: boolean;
    allowance: number;
    consumed: number;
    remaining: number;
    current_period_end?: string | null;
    cancel_at_period_end?: boolean | null;
  };
  subscription?: {
    current_period_end?: string | null;
    cancel_at_period_end?: boolean | null;
  } | null;
};

type Invoice = {
  id: string;
  number?: string | null;
  amount_paid?: number | null;
  currency?: string | null;
  status?: string | null;
  created_at?: string | null;
};

/* ================================================================== */
/*  Main Page                                                          */
/* ================================================================== */

function BillingPage() {
  const { token, ready } = useAuthToken();
  const t = useTranslations("billing");
  const common = useTranslations("common");
  const locale = useLocale();

  /* ── Buyer Pro query ──────────────────────────────────────────────── */

  const buyerPro = useQuery({
    queryKey: ["buyer-pro", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<BuyerProStatus>("/api/v1/buyer/pro", { token: token || undefined }),
  });

  /* ── Invoices query ───────────────────────────────────────────────── */

  const invoices = useQuery({
    queryKey: ["billing-invoices", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<Invoice[]>("/api/v1/billing/invoices", { token: token || undefined }),
  });

  /* ── Checkout mutation ────────────────────────────────────────────── */

  const checkoutMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ checkout_url: string }>("/api/v1/buyer/pro/checkout", {
        method: "POST",
        token: token || "",
      }),
    onSuccess: (data) => {
      if (data.checkout_url) {
        window.location.href = data.checkout_url;
      }
    },
  });

  /* ── Cancel mutation ──────────────────────────────────────────────── */

  const cancelMutation = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/buyer/pro/cancel", {
        method: "POST",
        token: token || "",
      }),
    onSuccess: () => {
      buyerPro.refetch();
    },
  });

  /* ── Derived state ────────────────────────────────────────────────── */

  const isActive = buyerPro.data?.is_active && buyerPro.data?.allowance?.is_active;
  const isCancelling = buyerPro.data?.allowance?.cancel_at_period_end;

  /* ── Auth guard ───────────────────────────────────────────────────── */

  if (ready && !token) {
    return (
      <AppShell>
        <p className="text-slate-400">{common("signInRequired")}</p>
      </AppShell>
    );
  }

  return (
    <AppShell>
      <div className="space-y-8 max-w-3xl">
        <div>
          <h1 className="text-2xl font-semibold text-white">{t("title")}</h1>
          <p className="mt-1 text-sm text-slate-400">{t("subtitle")}</p>
        </div>

        {/* ═══════ CURRENT PLAN ═══════════════════════════════════════ */}
        <Card className="space-y-4">
          <h2 className="text-lg font-semibold text-white">{t("currentPlan")}</h2>

          {buyerPro.isPending ? (
            <div className="space-y-2">
              <div className="h-5 w-32 animate-pulse rounded bg-slate-800" />
              <div className="h-4 w-48 animate-pulse rounded bg-slate-800" />
            </div>
          ) : buyerPro.isError ? (
            <div className="space-y-2">
              <p className="text-sm text-red-400">{t("errorLoadPlan")}</p>
              <button
                type="button"
                onClick={() => buyerPro.refetch()}
                className="text-sm text-orange-400 hover:text-orange-300"
              >
                {t("tryAgain")}
              </button>
            </div>
          ) : isActive ? (
            /* ── Active Buyer Pro ── */
            <div className="space-y-3">
              <div className="flex items-center gap-3">
                <p className="text-lg font-semibold text-white">{t("buyerProPlan")}</p>
                <Badge tone="green">{t("statusActive")}</Badge>
                {isCancelling && <Badge tone="amber">{t("statusCancelled")}</Badge>}
              </div>
              <p className="text-sm text-slate-400">{t("buyerProPlanDescription")}</p>

              {/* Remaining unlocks */}
              <div className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-3">
                <p className="text-sm text-slate-400">{t("remainingUnlocks")}</p>
                <p className="text-2xl font-semibold text-white">
                  {buyerPro.data!.allowance.remaining}
                  <span className="text-sm font-normal text-slate-500"> {t("ofLabel")} </span>
                  {buyerPro.data!.allowance.allowance}
                </p>
              </div>

              {/* Period info */}
              {buyerPro.data!.allowance.current_period_end && (
                <p className="text-sm text-slate-500">
                  {isCancelling
                    ? `${t("cancelAt")} ${formatDateTime(buyerPro.data!.allowance.current_period_end, locale, clientTimeZone())}`
                    : `${t("renewsOn")} ${formatDateTime(buyerPro.data!.allowance.current_period_end, locale, clientTimeZone())}`}
                </p>
              )}

              {/* Actions */}
              <div className="flex flex-wrap gap-3 pt-2">
                <Link href={appRoutes.billing}>
                  <Button variant="outline">{t("manageCta")}</Button>
                </Link>
                {!isCancelling && (
                  <Button
                    variant="danger"
                    onClick={() => {
                      if (window.confirm(t("cancelConfirm"))) {
                        cancelMutation.mutate();
                      }
                    }}
                    disabled={cancelMutation.isPending}
                    data-testid="buyer-pro-cancel"
                  >
                    {cancelMutation.isPending ? "…" : t("cancelCta")}
                  </Button>
                )}
              </div>
              {cancelMutation.isError && (
                <p className="text-sm text-red-400">{t("errorCancel")}</p>
              )}
            </div>
          ) : (
            /* ── Free plan ── */
            <div className="space-y-3">
              <p className="text-lg font-semibold text-white">{t("freePlan")}</p>
              <p className="text-sm text-slate-400">{t("freePlanDescription")}</p>
              <Button
                onClick={() => checkoutMutation.mutate()}
                disabled={checkoutMutation.isPending}
                data-testid="buyer-pro-checkout"
              >
                {checkoutMutation.isPending ? t("checkoutRedirect") : t("upgradeCta")}
              </Button>
              {checkoutMutation.isError && (
                <p className="text-sm text-red-400">{t("errorCheckout")}</p>
              )}
            </div>
          )}
        </Card>

        {/* ═══════ INVOICES ═══════════════════════════════════════════ */}
        <Card className="space-y-4">
          <h2 className="text-lg font-semibold text-white">{t("invoicesTitle")}</h2>

          {invoices.isPending ? (
            <div className="space-y-2">
              {[0, 1].map((i) => (
                <div key={i} className="h-8 animate-pulse rounded bg-slate-800" />
              ))}
            </div>
          ) : invoices.isError ? (
            <div className="space-y-2">
              <p className="text-sm text-red-400">{t("errorLoadInvoices")}</p>
              <button
                type="button"
                onClick={() => invoices.refetch()}
                className="text-sm text-orange-400 hover:text-orange-300"
              >
                {t("tryAgain")}
              </button>
            </div>
          ) : !invoices.data || invoices.data.length === 0 ? (
            <p className="text-sm text-slate-500">{t("noInvoices")}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-800 text-left text-xs text-slate-500">
                    <th className="pb-2 pr-4">{t("invoiceNumber")}</th>
                    <th className="pb-2 pr-4">{t("invoiceDate")}</th>
                    <th className="pb-2 pr-4">{t("invoiceAmount")}</th>
                    <th className="pb-2">{t("invoiceStatus")}</th>
                  </tr>
                </thead>
                <tbody className="text-slate-300">
                  {invoices.data.map((inv) => (
                    <tr key={inv.id} className="border-b border-slate-800/50">
                      <td className="py-2 pr-4">{inv.number || "—"}</td>
                      <td className="py-2 pr-4">
                        {inv.created_at
                          ? formatDateTime(inv.created_at, locale, clientTimeZone())
                          : "—"}
                      </td>
                      <td className="py-2 pr-4">
                        {inv.amount_paid != null
                          ? formatMoney(inv.amount_paid / 100, locale, inv.currency || "USD")
                          : "—"}
                      </td>
                      <td className="py-2">
                        <Badge tone={inv.status === "paid" ? "green" : "slate"}>
                          {inv.status || "—"}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </AppShell>
  );
}

/* ================================================================== */
/*  Page boundary                                                      */
/* ================================================================== */

export default function BillingPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <BillingPage />
    </ClientOnly>
  );
}
