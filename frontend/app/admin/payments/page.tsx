"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";


/* eslint-disable @typescript-eslint/no-explicit-any */
import { AppShell } from "@/components/app-shell";
import { QueryStatus } from "@/components/query-status";
import { Badge } from "@/components/ui/card";
import { Label } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { adminRoutes } from "@/lib/routes";
import { clientTimeZone } from "@/i18n/locales";
import { formatDateTime, formatMoney } from "@/lib/format";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { Suspense, useState } from "react";

type PaymentRow = Record<string, any>;

const selectClass =
  "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

function PaymentsInner() {
  const { token, ready } = useAuthToken();
  const locale = useLocale();
  const paymentsT = useTranslations("payments");
  const [status, setStatus] = useState("");

  const list = useQuery({
    queryKey: ["admin-payments", token, status],
    enabled: ready && !!token,
    queryFn: () => {
      const qs = status ? `?status=${encodeURIComponent(status)}` : "";
      return apiFetch<PaymentRow[]>(`/api/v1/admin/payments${qs}`, { token: token || undefined });
    },
  });

  const when = (value: string | null | undefined) => formatDateTime(value, locale, clientTimeZone());
  const money = (cents: number | null | undefined, currency = "USD") =>
    formatMoney(cents == null ? null : cents / 100, locale, currency);

  return (
    <AppShell staff>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-white">Payments</h1>
          <p className="mt-1 text-sm text-slate-400">All checkout and plan payments across RFQs.</p>
        </div>
        <div className="w-48">
          <Label>Status</Label>
          <select className={selectClass} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {["pending", "paid", "failed", "refunded", "cancelled"].map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
      </div>

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel="Loading payments…"
        />
      ) : null}

      <div className="overflow-x-auto rounded-xl border border-slate-800">
        <table className="min-w-full text-left text-sm">
          <thead className="border-b border-slate-800 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-3 py-2">RFQ / plan</th>
              <th className="px-3 py-2">Customer</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Amount</th>
              <th className="px-3 py-2">Created</th>
            </tr>
          </thead>
          <tbody>
            {(list.data || []).map((pay) => (
              <tr key={String(pay.id)} className="border-b border-slate-900 hover:bg-slate-900/40">
                <td className="px-3 py-3">
                  {pay.rfq_project_id ? (
                    <Link
                      href={adminRoutes.rfq(pay.rfq_project_id)}
                      className="font-medium text-orange-400 hover:underline"
                    >
                      {String(pay.rfq_projects?.[0]?.title || pay.rfq_project_id.slice(0, 8))}
                    </Link>
                  ) : (
                    <span className="text-slate-300">—</span>
                  )}
                  <p className="text-xs text-slate-500">
                    {String(pay.pricing_plans?.[0]?.name || pay.pricing_plans?.[0]?.code || pay.id?.slice?.(0, 8) || "—")}
                  </p>
                </td>
                <td className="px-3 py-3 text-slate-300">{String(pay.companies?.[0]?.name || "—")}</td>
                <td className="px-3 py-3">
                  <Badge tone={pay.status === "paid" ? "orange" : "slate"}>
                    {paymentsT(String(pay.status || "pending") as "paid")}
                  </Badge>
                </td>
                <td className="px-3 py-3 text-slate-200">
                  {money(Number(pay.amount_cents || 0), String(pay.currency || "USD"))}
                </td>
                <td className="px-3 py-3 text-xs text-slate-500">{when(pay.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data && list.data.length === 0 ? (
          <p className="px-3 py-6 text-sm text-slate-500">No payments found.</p>
        ) : null}
      </div>
    </AppShell>
  );
}

function AdminPaymentsPage() {
  return (
    <Suspense fallback={<AppShell staff><p className="text-slate-400">Loading...</p></AppShell>}>
      <PaymentsInner />
    </Suspense>
  );
}

export default function AdminPaymentsPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminPaymentsPage />
    </ClientOnly>
  );
}

