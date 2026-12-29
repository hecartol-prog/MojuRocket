"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";


import { AppShell } from "@/components/app-shell";
import { QueryStatus } from "@/components/query-status";
import { Badge } from "@/components/ui/card";
import { apiFetch } from "@/lib/api";
import { adminRoutes } from "@/lib/routes";
import { formatDateTime, formatMoney } from "@/lib/format";
import { clientTimeZone } from "@/i18n/locales";
import { customerFacingStatus } from "@/lib/status";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { Suspense } from "react";

type Dash = {
  counts: Record<string, number>;
  buckets: Record<string, Array<Record<string, unknown>>>;
  attention: Array<Record<string, unknown>>;
  recent_payments: Array<Record<string, unknown>>;
  revenue: { paid_count: number; paid_amount_cents: number; currency: string };
};

const CARDS: Array<{ key: string; label: string; href: string; tone?: string }> = [
  { key: "overdue", label: "Overdue / SLA risk", href: `${adminRoutes.rfqs}?sla=overdue`, tone: "orange" },
  { key: "blocked", label: "Blocked RFQs", href: `${adminRoutes.rfqs}?sla=blocked`, tone: "amber" },
  { key: "new_rfqs", label: "New RFQs", href: `${adminRoutes.rfqs}?status=draft` },
  { key: "awaiting_human_review", label: "Awaiting human review", href: `${adminRoutes.rfqs}?status=pending_review` },
  { key: "in_analysis", label: "In analysis", href: `${adminRoutes.rfqs}?status=extracting` },
  { key: "awaiting_supplier_outreach", label: "Awaiting supplier outreach", href: `${adminRoutes.rfqs}?status=cost_ready` },
  { key: "awaiting_supplier_quotes", label: "Awaiting supplier quotes", href: `${adminRoutes.rfqs}?status=rfq_dispatched` },
  { key: "quotes_received", label: "Quotes received", href: `${adminRoutes.rfqs}?status=quotes_received` },
  { key: "awaiting_recommendation", label: "Awaiting recommendation", href: `${adminRoutes.rfqs}?status=normalized` },
  { key: "awaiting_customer_decision", label: "Awaiting customer decision", href: `${adminRoutes.rfqs}?status=recommended` },
  { key: "active_managed", label: "Active managed projects", href: adminRoutes.rfqs },
  { key: "completed", label: "Completed RFQs", href: `${adminRoutes.rfqs}?status=completed` },
];

function AdminHomeInner() {
  const { token, ready } = useAuthToken();
  const locale = useLocale();
  const t = useTranslations("admin");
  const service = useTranslations("service");
  const statusT = useTranslations("status");
  const paymentsT = useTranslations("payments");

  const dash = useQuery({
    queryKey: ["admin-dashboard", token, locale],
    enabled: ready && !!token,
    queryFn: () => apiFetch<Dash>("/api/v1/admin/dashboard", { token: token || undefined }),
  });

  return (
    <AppShell staff>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-white">{t("queueTitle")}</h1>
          <p className="mt-1 text-sm text-slate-400">{t("queueBody")}</p>
        </div>
        <Link href={adminRoutes.rfqs} className="text-sm text-orange-400 hover:underline">
          Open RFQ list →
        </Link>
      </div>

      {dash.isError || (!dash.data && dash.isPending) ? (
        <QueryStatus
          isError={dash.isError}
          error={dash.error instanceof Error ? dash.error : null}
          onRetry={() => dash.refetch()}
          loadingLabel={t("loadingQueue")}
        />
      ) : null}

      {dash.data ? (
        <>
          <div className="mb-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {CARDS.map((card) => {
              const count = dash.data.counts[card.key] ?? 0;
              return (
                <Link
                  key={card.key}
                  href={card.href}
                  className="rounded-xl border border-slate-800 bg-slate-950/40 p-4 transition hover:border-slate-600"
                >
                  <p className="text-xs uppercase tracking-wide text-slate-500">{card.label}</p>
                  <p className={`mt-2 text-3xl font-semibold ${count && card.tone === "orange" ? "text-orange-400" : count && card.tone === "amber" ? "text-amber-300" : "text-white"}`}>
                    {count}
                  </p>
                </Link>
              );
            })}
            <div className="rounded-xl border border-slate-800 bg-slate-950/40 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-500">Paid revenue (listed)</p>
              <p className="mt-2 text-2xl font-semibold text-white">
                {formatMoney(dash.data.revenue.paid_amount_cents || 0, locale, dash.data.revenue.currency || "USD")}
              </p>
              <p className="mt-1 text-xs text-slate-500">{dash.data.revenue.paid_count} paid payments</p>
            </div>
          </div>

          <h2 className="mb-3 text-lg font-medium text-white">Needs attention now</h2>
          <div className="mb-10 space-y-2">
            {(dash.data.attention || []).length === 0 ? (
              <p className="text-sm text-slate-500">No urgent items in the current queue window.</p>
            ) : (
              dash.data.attention.map((p) => (
                <Link
                  key={String(p.id)}
                  href={adminRoutes.rfq(String(p.id))}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 p-4 hover:border-slate-600"
                >
                  <div>
                    <p className="text-white">{String(p.title)}</p>
                    <p className="text-xs text-slate-500">
                      {formatDateTime(String(p.created_at), locale, clientTimeZone())}
                      {p.aging_hours != null ? ` · ${t("aging")} ${t("agingHours", { hours: Number(p.aging_hours) })}` : ""}
                      {p.next_action ? ` · ${String(p.next_action)}` : ""}
                    </p>
                  </div>
                  <div className="flex flex-wrap justify-end gap-2">
                    {p.attention_reason ? <Badge tone="amber">{String(p.attention_reason).replaceAll("_", " ")}</Badge> : null}
                    {p.needs_human_review ? <Badge tone="amber">Review</Badge> : null}
                    {p.qa_required ? <Badge tone="amber">{t("qaRequired")}</Badge> : null}
                    {p.sla_status === "overdue" ? <Badge tone="orange">{t("overdue")}</Badge> : null}
                    <Badge>{service((String(p.customer_facing_status || p.customer_status || customerFacingStatus(String(p.status)))) as "submitted")}</Badge>
                    <Badge tone="slate">{statusT(String(p.status) as "draft")}</Badge>
                  </div>
                </Link>
              ))
            )}
          </div>

          <h2 className="mb-3 text-lg font-medium text-white">{t("payments")}</h2>
          <div className="space-y-2">
            {(dash.data.recent_payments || []).map((pay) => (
              <div key={String(pay.id)} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 px-4 py-3 text-sm">
                <div>
                  <p className="text-slate-200">
                    {String((pay.rfq_projects as Array<{ title?: string }>)?.[0]?.title || pay.rfq_project_id || "—")}
                  </p>
                  <p className="text-xs text-slate-500">
                    {String((pay.companies as Array<{ name?: string }>)?.[0]?.name || "—")} · {String(pay.id).slice(0, 8)}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <Badge tone={pay.status === "paid" ? "orange" : "slate"}>{paymentsT(String(pay.status) as "paid")}</Badge>
                  <span className="text-slate-300">
                    {formatMoney(Number(pay.amount_cents || 0), locale, String(pay.currency || "USD"))}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </>
      ) : null}
    </AppShell>
  );
}

function AdminHome() {
  return (
    <Suspense fallback={<AppShell staff><p className="text-slate-400">Loading...</p></AppShell>}>
      <AdminHomeInner />
    </Suspense>
  );
}

export default function AdminHomeBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminHome />
    </ClientOnly>
  );
}

