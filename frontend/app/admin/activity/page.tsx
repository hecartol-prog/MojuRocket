"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";


/* eslint-disable @typescript-eslint/no-explicit-any */
import { AppShell } from "@/components/app-shell";
import { QueryStatus } from "@/components/query-status";
import { Badge } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { adminRoutes } from "@/lib/routes";
import { clientTimeZone } from "@/i18n/locales";
import { formatDateTime } from "@/lib/format";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery } from "@tanstack/react-query";
import { useLocale } from "next-intl";
import Link from "next/link";
import { Suspense, useState } from "react";

type ActivityRow = Record<string, any>;

function ActivityInner() {
  const { token, ready } = useAuthToken();
  const locale = useLocale();
  const [entityId, setEntityId] = useState("");
  const [appliedEntity, setAppliedEntity] = useState("");

  const list = useQuery({
    queryKey: ["admin-activity", token, appliedEntity],
    enabled: ready && !!token,
    queryFn: () => {
      const sp = new URLSearchParams({ limit: "100" });
      if (appliedEntity) sp.set("entity_id", appliedEntity);
      return apiFetch<ActivityRow[]>(`/api/v1/admin/activity?${sp}`, { token: token || undefined });
    },
  });

  const when = (value: string | null | undefined) => formatDateTime(value, locale, clientTimeZone());

  return (
    <AppShell staff>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-white">Activity</h1>
          <p className="mt-1 text-sm text-slate-400">Audit trail across RFQs, suppliers, and admin actions.</p>
        </div>
        <div className="flex items-end gap-2">
          <div className="w-72">
            <Label>Filter by entity ID</Label>
            <Input
              value={entityId}
              onChange={(e) => setEntityId(e.target.value)}
              placeholder="RFQ / supplier UUID"
            />
          </div>
          <button
            type="button"
            className="rounded-md bg-orange-600 px-4 py-2 text-sm font-medium text-white hover:bg-orange-500"
            onClick={() => setAppliedEntity(entityId.trim())}
          >
            Apply
          </button>
        </div>
      </div>

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel="Loading activity…"
        />
      ) : null}

      <div className="overflow-x-auto rounded-xl border border-slate-800">
        <table className="min-w-full text-left text-sm">
          <thead className="border-b border-slate-800 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-3 py-2">When</th>
              <th className="px-3 py-2">Action</th>
              <th className="px-3 py-2">Entity</th>
              <th className="px-3 py-2">Actor</th>
            </tr>
          </thead>
          <tbody>
            {(list.data || []).map((row) => (
              <tr key={String(row.id)} className="border-b border-slate-900 align-top hover:bg-slate-900/40">
                <td className="whitespace-nowrap px-3 py-3 text-xs text-slate-500">{when(row.created_at)}</td>
                <td className="px-3 py-3">
                  <p className="text-slate-200">{String(row.action)}</p>
                  {row.metadata && Object.keys(row.metadata).length ? (
                    <pre className="mt-1 max-w-md overflow-auto text-[11px] text-slate-500">
                      {JSON.stringify(row.metadata)}
                    </pre>
                  ) : null}
                </td>
                <td className="px-3 py-3">
                  <Badge tone="slate">{String(row.entity_type || "—")}</Badge>
                  <div className="mt-1">
                    {row.entity_type === "rfq_project" && row.entity_id ? (
                      <Link
                        href={adminRoutes.rfq(row.entity_id)}
                        className="font-mono text-xs text-orange-400 hover:underline"
                      >
                        {String(row.entity_id).slice(0, 8)}
                      </Link>
                    ) : row.entity_type === "supplier" && row.entity_id ? (
                      <Link
                        href={adminRoutes.supplier(row.entity_id)}
                        className="font-mono text-xs text-orange-400 hover:underline"
                      >
                        {String(row.entity_id).slice(0, 8)}
                      </Link>
                    ) : (
                      <span className="font-mono text-xs text-slate-500">
                        {row.entity_id ? String(row.entity_id).slice(0, 8) : "—"}
                      </span>
                    )}
                  </div>
                </td>
                <td className="px-3 py-3 text-xs text-slate-400">
                  {String(row.users?.[0]?.full_name || row.users?.[0]?.email || row.actor_id || "system")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data && list.data.length === 0 ? (
          <p className="px-3 py-6 text-sm text-slate-500">No activity found.</p>
        ) : null}
      </div>
    </AppShell>
  );
}

function AdminActivityPage() {
  return (
    <Suspense fallback={<AppShell staff><p className="text-slate-400">Loading...</p></AppShell>}>
      <ActivityInner />
    </Suspense>
  );
}

export default function AdminActivityPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminActivityPage />
    </ClientOnly>
  );
}

