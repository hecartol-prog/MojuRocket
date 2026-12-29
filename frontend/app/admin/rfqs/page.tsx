"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";


import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { QueryStatus } from "@/components/query-status";
import { Badge } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { adminRoutes } from "@/lib/routes";
import { formatDateTime } from "@/lib/format";
import { clientTimeZone } from "@/i18n/locales";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";

type RfqRow = {
  id: string;
  title: string;
  status: string;
  process_code: string;
  created_at: string;
  customer_name?: string;
  customer_facing_status?: string;
  owner_id?: string | null;
  needs_human_review?: boolean;
  qa_required?: boolean;
  blocked_reason?: string | null;
  sla_status?: string;
  aging_hours?: number;
  payment_status?: string;
  next_action?: string;
  priority?: string;
};

type CustomerCompany = { id: string; name: string; users?: Array<{ id: string; email: string }> };

function RfqsInner() {
  const { token, ready } = useAuthToken();
  const locale = useLocale();
  const t = useTranslations("admin");
  const service = useTranslations("service");
  const statusT = useTranslations("status");
  const params = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();

  const [q, setQ] = useState(params.get("q") || "");
  const [status, setStatus] = useState(params.get("status") || "");
  const [sla, setSla] = useState(params.get("sla") || "");
  const [payment, setPayment] = useState(params.get("payment") || "");
  const [priority, setPriority] = useState(params.get("priority") || "");
  const [companyId, setCompanyId] = useState(params.get("company_id") || "");
  const [showCreate, setShowCreate] = useState(false);
  const [createTitle, setCreateTitle] = useState("");
  const [createCompany, setCreateCompany] = useState("");
  const [createNotes, setCreateNotes] = useState("");

  const queryString = useMemo(() => {
    const sp = new URLSearchParams();
    if (q) sp.set("q", q);
    if (status) sp.set("status", status);
    if (sla) sp.set("sla", sla);
    if (payment) sp.set("payment_status", payment);
    if (priority) sp.set("priority", priority);
    if (companyId) sp.set("company_id", companyId);
    sp.set("limit", "100");
    return sp.toString();
  }, [q, status, sla, payment, priority, companyId]);

  const list = useQuery({
    queryKey: ["admin-rfqs", token, queryString, locale],
    enabled: ready && !!token,
    queryFn: () => apiFetch<{ items: RfqRow[] }>(`/api/v1/admin/rfqs?${queryString}`, { token: token || undefined }),
  });

  const customers = useQuery({
    queryKey: ["admin-customers-list", token],
    enabled: ready && !!token,
    queryFn: async () => {
      const resp = await apiFetch<{ customers: CustomerCompany[] }>("/api/v1/admin/customers", { token: token || undefined });
      return resp.customers || [];
    },
  });

  const create = useMutation({
    mutationFn: () =>
      apiFetch<RfqRow>("/api/v1/admin/rfqs", {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({
          company_id: createCompany,
          title: createTitle,
          admin_notes: createNotes || undefined,
        }),
      }),
    onSuccess: (row) => {
      qc.invalidateQueries({ queryKey: ["admin-rfqs"] });
      router.push(adminRoutes.rfq(row.id));
    },
  });

  return (
    <AppShell staff>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <AdminBreadcrumb crumbs={[{ label: "RFQs", href: adminRoutes.rfqs }]} />
          <h1 className="text-2xl font-semibold text-white">RFQs</h1>
          <p className="mt-1 text-sm text-slate-400">Full lifecycle list with operational filters.</p>
        </div>
        <Button onClick={() => setShowCreate((v) => !v)}>{showCreate ? "Cancel" : "Create RFQ"}</Button>
      </div>

      {showCreate ? (
        <div className="mb-6 space-y-3 rounded-xl border border-slate-800 p-4">
          <p className="text-sm text-slate-400">Create on behalf of a customer (email / WhatsApp / referral intake).</p>
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <Label>Customer company</Label>
              <select
                className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                value={createCompany}
                onChange={(e) => setCreateCompany(e.target.value)}
              >
                <option value="">Select company</option>
                {(customers.data || []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <Label>Project title</Label>
              <Input value={createTitle} onChange={(e) => setCreateTitle(e.target.value)} />
            </div>
          </div>
          <div>
            <Label>Internal notes</Label>
            <Input value={createNotes} onChange={(e) => setCreateNotes(e.target.value)} />
          </div>
          <Button
            disabled={!createCompany || !createTitle || create.isPending}
            onClick={() => create.mutate()}
          >
            Create RFQ
          </Button>
          {create.isError ? <p className="text-sm text-red-400">{(create.error as Error).message}</p> : null}
        </div>
      ) : null}

      <div className="mb-4 grid gap-3 md:grid-cols-3 lg:grid-cols-6">
        <div>
          <Label>Search</Label>
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Title, ID, customer" />
        </div>
        <div>
          <Label>Status</Label>
          <select className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {["draft","uploaded","extracting","pending_review","analysis_failed","specs_approved","cost_ready","matching","discovery_unlocked","rfq_dispatched","quotes_received","normalized","recommended","completed","cancelled"].map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </div>
        <div>
          <Label>SLA / urgency</Label>
          <select className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" value={sla} onChange={(e) => setSla(e.target.value)}>
            <option value="">All</option>
            <option value="overdue">Overdue</option>
            <option value="blocked">Blocked</option>
          </select>
        </div>
        <div>
          <Label>Payment</Label>
          <select className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" value={payment} onChange={(e) => setPayment(e.target.value)}>
            <option value="">All</option>
            <option value="paid">Paid</option>
            <option value="pending">Pending</option>
            <option value="none">None</option>
          </select>
        </div>
        <div>
          <Label>Priority</Label>
          <select className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" value={priority} onChange={(e) => setPriority(e.target.value)}>
            <option value="">All</option>
            {["low","normal","high","urgent"].map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </div>
        <div>
          <Label>Customer</Label>
          <select className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" value={companyId} onChange={(e) => setCompanyId(e.target.value)}>
            <option value="">All</option>
            {(customers.data || []).map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </div>
      </div>

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel={t("loadingQueue")}
        />
      ) : null}

      <div className="overflow-x-auto rounded-xl border border-slate-800">
        <table className="min-w-full text-left text-sm">
          <thead className="border-b border-slate-800 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-3 py-2">RFQ</th>
              <th className="px-3 py-2">Customer</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Customer status</th>
              <th className="px-3 py-2">Flags</th>
              <th className="px-3 py-2">Next action</th>
              <th className="px-3 py-2">Created</th>
            </tr>
          </thead>
          <tbody>
            {(list.data?.items || []).map((row) => (
              <tr key={row.id} className="border-b border-slate-900 hover:bg-slate-900/40">
                <td className="px-3 py-3">
                  <Link href={adminRoutes.rfq(row.id)} className="font-medium text-orange-400 hover:underline">
                    {row.title}
                  </Link>
                  <p className="text-xs text-slate-500">{(row.id || "").slice(0, 8)} · {row.process_code}</p>
                </td>
                <td className="px-3 py-3 text-slate-300">{row.customer_name || "—"}</td>
                <td className="px-3 py-3"><Badge tone="slate">{statusT(row.status as "draft")}</Badge></td>
                <td className="px-3 py-3"><Badge>{service((row.customer_facing_status || "submitted") as "submitted")}</Badge></td>
                <td className="px-3 py-3">
                  <div className="flex flex-wrap gap-1">
                    {row.priority && row.priority !== "normal" ? <Badge tone="orange">{row.priority}</Badge> : null}
                    {row.needs_human_review ? <Badge tone="amber">Review</Badge> : null}
                    {row.qa_required ? <Badge tone="amber">QA</Badge> : null}
                    {row.blocked_reason ? <Badge tone="amber">Blocked</Badge> : null}
                    {row.sla_status === "overdue" ? <Badge tone="orange">Overdue</Badge> : null}
                    {row.payment_status && row.payment_status !== "none" ? <Badge>{row.payment_status}</Badge> : null}
                  </div>
                </td>
                <td className="max-w-[220px] px-3 py-3 text-xs text-slate-400">{row.next_action}</td>
                <td className="px-3 py-3 text-xs text-slate-500">
                  {formatDateTime(row.created_at, locale, clientTimeZone())}
                  {row.aging_hours != null ? ` · ${row.aging_hours}h` : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </AppShell>
  );
}

function AdminRfqsPage() {
  return (
    <Suspense fallback={<AppShell staff><p className="text-slate-400">Loading…</p></AppShell>}>
      <RfqsInner />
    </Suspense>
  );
}

export default function AdminRfqsPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminRfqsPage />
    </ClientOnly>
  );
}

