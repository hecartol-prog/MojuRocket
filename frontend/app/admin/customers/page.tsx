"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";


import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { QueryStatus } from "@/components/query-status";
import { Badge } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { apiFetch, isAPIError } from "@/lib/api";
import { adminRoutes } from "@/lib/routes";
import { clientTimeZone } from "@/i18n/locales";
import { formatDateTime } from "@/lib/format";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocale } from "next-intl";
import { Suspense, useMemo, useState } from "react";

type CompanyRow = { id: string; name: string; industry: string | null; country: string | null; website: string | null; is_active: boolean; sourcing_categories?: string[] | null };

type Customer = {
  id: string;
  email: string;
  full_name: string | null;
  role: string;
  company_id: string | null;
  onboarding_status: string | null;
  suspended_at: string | null;
  suspension_reason: string | null;
  deleted_at: string | null;
  created_at: string;
  companies: CompanyRow[] | null;
};

/** Safely get the first company from a PostgREST join (which returns an array). */
function firstCompany(companies: CompanyRow[] | null | undefined): CompanyRow | null {
  return Array.isArray(companies) && companies.length > 0 ? companies[0] : null;
}

type CustomerListResp = {
  customers: Customer[];
  status_counts: Record<string, number>;
  count: number;
};

const STATUS_LABELS: Record<string, string> = {
  pending_email: "Pending Email",
  email_verified: "Email Verified",
  profile_incomplete: "Profile Incomplete",
  active: "Active",
  suspended: "Suspended",
  deleted: "Deleted",
};

const STATUS_COLORS: Record<string, string> = {
  pending_email: "bg-yellow-900/40 text-yellow-300",
  email_verified: "bg-blue-900/40 text-blue-300",
  profile_incomplete: "bg-orange-900/40 text-orange-300",
  active: "bg-green-900/40 text-green-300",
  suspended: "bg-red-900/40 text-red-300",
  deleted: "bg-slate-700/40 text-slate-400 line-through",
};

function CustomersInner() {
  const { token, ready } = useAuthToken();
  const locale = useLocale();
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [editing, setEditing] = useState<Customer | null>(null);
  const [editName, setEditName] = useState("");
  const [editCompany, setEditCompany] = useState("");
  const [editCountry, setEditCountry] = useState("");
  const [editIndustry, setEditIndustry] = useState("");
  const [editWebsite, setEditWebsite] = useState("");
  const [editSourcingCategories, setEditSourcingCategories] = useState("");
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  // P2: Delete confirmation state (replaces window.prompt)
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null);
  const [deleteConfirmEmail, setDeleteConfirmEmail] = useState("");

  const list = useQuery({
    queryKey: ["admin-customers", token, statusFilter],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<CustomerListResp>("/api/v1/admin/customers" + (statusFilter ? `?status=${statusFilter}` : ""), {
        token: token || undefined,
      }),
  });

  const actionMutation = useMutation({
    mutationFn: async ({ method, path, body }: { method: string; path: string; body?: unknown }) => {
      return apiFetch(path, { method, token: token || undefined, body: body ? JSON.stringify(body) : undefined });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin-customers"] });
      setActionLoading(null);
      setActionError(null);
      setEditing(null);
    },
    onError: (err) => {
      setActionLoading(null);
      setActionError(isAPIError(err) ? err.message : String(err));
    },
  });

  const filtered = useMemo(() => {
    const rows = list.data?.customers || [];
    const needle = q.trim().toLowerCase();
    if (!needle) return rows;
    return rows.filter(
      (c) =>
        c.full_name?.toLowerCase().includes(needle) ||
        c.email?.toLowerCase().includes(needle) ||
        firstCompany(c.companies)?.name?.toLowerCase().includes(needle) ||
        false,
    );
  }, [list.data, q]);

  const counts = list.data?.status_counts || {};
  const when = (v: string | null | undefined) => formatDateTime(v, locale, clientTimeZone());

  function handleEdit(customer: Customer) {
    setEditing(customer);
    setEditName(customer.full_name || "");
    setEditCompany(firstCompany(customer.companies)?.name || "");
    setEditCountry(firstCompany(customer.companies)?.country || "");
    setEditIndustry(firstCompany(customer.companies)?.industry || "");
    setEditWebsite(firstCompany(customer.companies)?.website || "");
    // P2: sourcing_categories from company
    const cats = firstCompany(customer.companies)?.sourcing_categories;
    setEditSourcingCategories(Array.isArray(cats) ? cats.join(", ") : "");
  }

  function handleSaveEdit() {
    if (!editing) return;
    setActionLoading(editing.id);
    setActionError(null);
    // P2: Include sourcing_categories in edit
    const sourcingCats = editSourcingCategories
      ? editSourcingCategories.split(",").map((s) => s.trim()).filter(Boolean)
      : undefined;
    actionMutation.mutate({
      method: "PATCH",
      path: `/api/v1/admin/customers/${editing.id}`,
      body: {
        full_name: editName,
        company_name: editCompany || undefined,
        country: editCountry || undefined,
        industry: editIndustry || undefined,
        website: editWebsite || undefined,
        sourcing_categories: sourcingCats,
      },
    });
  }

  function handleSuspend(customer: Customer) {
    if (!confirm(`Suspend ${customer.email}?`)) return;
    setActionLoading(customer.id);
    actionMutation.mutate({ method: "PATCH", path: `/api/v1/admin/customers/${customer.id}`, body: { suspend: true, suspension_reason: "Suspended by admin" } });
  }

  function handleReactivate(customer: Customer) {
    setActionLoading(customer.id);
    actionMutation.mutate({ method: "PATCH", path: `/api/v1/admin/customers/${customer.id}`, body: { suspend: false } });
  }

  // P2 FIX: Delete uses proper confirmation dialog instead of window.prompt()
  function handleDeleteInit(customer: Customer) {
    setDeleteConfirmId(customer.id);
    setDeleteConfirmEmail("");
  }

  function handleDeleteConfirm(customer: Customer) {
    if (deleteConfirmEmail.trim().toLowerCase() !== customer.email.toLowerCase()) {
      setActionError("Email does not match. Deletion cancelled.");
      setDeleteConfirmId(null);
      return;
    }
    setActionLoading(customer.id);
    setDeleteConfirmId(null);
    actionMutation.mutate({ method: "DELETE", path: `/api/v1/admin/customers/${customer.id}`, body: { confirm_email: deleteConfirmEmail.trim() } });
  }

  function handleDeleteCancel() {
    setDeleteConfirmId(null);
    setDeleteConfirmEmail("");
  }

  return (
    <AppShell staff>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <AdminBreadcrumb crumbs={[{ label: "Customers", href: adminRoutes.customers }]} />
          <h1 className="text-2xl font-semibold text-white">Customers</h1>
          <p className="mt-1 text-sm text-slate-400">Buyer accounts and company profiles.</p>
        </div>
        <div className="w-64">
          <Label>Search</Label>
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, email, or company" />
        </div>
      </div>

      {/* Status filter tabs */}
      <div className="mb-4 flex flex-wrap gap-2">
        <button
          onClick={() => setStatusFilter("")}
          className={`rounded-full px-3 py-1 text-xs font-medium ${!statusFilter ? "bg-orange-600 text-white" : "bg-slate-700 text-slate-300 hover:bg-slate-600"}`}
        >
          All
        </button>
        {Object.entries(STATUS_LABELS).map(([key, label]) => (
          <button
            key={key}
            onClick={() => setStatusFilter(statusFilter === key ? "" : key)}
            className={`rounded-full px-3 py-1 text-xs font-medium ${statusFilter === key ? "bg-orange-600 text-white" : "bg-slate-700 text-slate-300 hover:bg-slate-600"}`}
          >
            {label} ({counts[key] || 0})
          </button>
        ))}
      </div>

      {actionError && <p className="mb-4 text-sm text-red-400">Action failed: {actionError}</p>}

      {editing ? (
        <div className="mb-4 space-y-3 rounded-xl border border-slate-800 p-4">
          <p className="text-sm text-slate-300">Edit {editing.email}</p>
          <div className="grid gap-3 md:grid-cols-3">
            <div>
              <Label>Full name</Label>
              <Input value={editName} onChange={(e) => setEditName(e.target.value)} />
            </div>
            <div>
              <Label>Company</Label>
              <Input value={editCompany} onChange={(e) => setEditCompany(e.target.value)} />
            </div>
            <div>
              <Label>Industry</Label>
              <Input value={editIndustry} onChange={(e) => setEditIndustry(e.target.value)} />
            </div>
            <div>
              <Label>Website</Label>
              <Input value={editWebsite} onChange={(e) => setEditWebsite(e.target.value)} />
            </div>
            <div>
              <Label>Country</Label>
              <Input value={editCountry} onChange={(e) => setEditCountry(e.target.value)} />
            </div>
            <div className="md:col-span-2">
              <Label>Sourcing Categories (comma-separated)</Label>
              <Input value={editSourcingCategories} onChange={(e) => setEditSourcingCategories(e.target.value)} placeholder="e.g. Injection Molding, CNC Machining" />
            </div>
          </div>
          {actionError && <p className="text-sm text-red-400">{actionError}</p>}
          <div className="flex gap-2">
            <Button onClick={handleSaveEdit} disabled={actionLoading === editing.id}>Save</Button>
            <Button variant="outline" onClick={() => setEditing(null)}>Cancel</Button>
          </div>
        </div>
      ) : null}

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus isError={list.isError} error={list.error instanceof Error ? list.error : null} onRetry={() => list.refetch()} loadingLabel="Loading customers…" />
      ) : null}

      {/* Table */}
      <div className="overflow-x-auto rounded-xl border border-slate-800">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-700 text-xs text-slate-400">
            <tr>
              <th className="px-3 py-2">Customer</th>
              <th className="px-3 py-2">Company</th>
              <th className="px-3 py-2">Email</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Created</th>
              <th className="px-3 py-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((c) => {
              const status = c.onboarding_status || (c.suspended_at ? "suspended" : "active");
              const isSuspended = !!c.suspended_at;
              return (
                <tr key={c.id} className="border-b border-slate-800/50 hover:bg-slate-800/30">
                  <td className="px-3 py-2">
                    <p className="font-medium text-white">{c.full_name || "—"}</p>
                  </td>
                  <td className="px-3 py-2">
                    <p className="text-slate-300">{firstCompany(c.companies)?.name || "—"}</p>
                  </td>
                  <td className="px-3 py-2">
                    <p className="text-slate-400">{c.email}</p>
                  </td>
                  <td className="px-3 py-2">
                    <span className={`inline-block rounded-full px-2 py-0.5 text-xs ${STATUS_COLORS[status] || STATUS_COLORS.active}`}>{
                      STATUS_LABELS[status] || status
                    }</span>
                  </td>
                  <td className="px-3 py-2 text-xs text-slate-500">{when(c.created_at)}</td>
                  <td className="px-3 py-2">
                    <div className="flex gap-1">
                      <button
                        className="rounded px-2 py-0.5 text-xs bg-slate-700 text-slate-300 hover:bg-slate-600"
                        onClick={() => handleEdit(c)}
                        disabled={actionLoading === c.id}
                      >
                        Edit
                      </button>
                      {isSuspended ? (
                        <button
                          className="rounded px-2 py-0.5 text-xs bg-green-900/40 text-green-300 hover:bg-green-900/60"
                          onClick={() => handleReactivate(c)}
                          disabled={actionLoading === c.id}
                        >
                          Reactivate
                        </button>
                      ) : (
                        <button
                          className="rounded px-2 py-0.5 text-xs bg-red-900/40 text-red-300 hover:bg-red-900/60"
                          onClick={() => handleSuspend(c)}
                          disabled={actionLoading === c.id}
                        >
                          Suspend
                        </button>
                      )}
                      <button
                        className="rounded px-2 py-0.5 text-xs bg-red-900/40 text-red-300 hover:bg-red-900/60"
                        onClick={() => handleDeleteInit(c)}
                        disabled={actionLoading === c.id}
                      >
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {filtered.length === 0 && list.data && (
          <p className="p-4 text-center text-sm text-slate-500">No customers found.</p>
        )}
      </div>

      {/* P2 FIX: Delete confirmation modal (replaces window.prompt) */}
      {deleteConfirmId && (() => {
        const customer = filtered.find((c) => c.id === deleteConfirmId);
        if (!customer) return null;
        return (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60">
            <div className="mx-4 w-full max-w-md rounded-xl border border-slate-700 bg-slate-900 p-6">
              <h3 className="text-lg font-semibold text-red-400">Delete Customer</h3>
              <p className="mt-2 text-sm text-slate-300">
                This will permanently delete <strong className="text-white">{customer.email}</strong>.
                All historical data will be preserved but anonymized.
              </p>
              <p className="mt-3 text-sm text-slate-400">
                Type <strong className="text-white">{customer.email}</strong> to confirm:
              </p>
              <Input
                value={deleteConfirmEmail}
                onChange={(e) => setDeleteConfirmEmail(e.target.value)}
                className="mt-2"
                placeholder="Enter email to confirm"
              />
              <div className="mt-4 flex justify-end gap-2">
                <Button variant="outline" onClick={handleDeleteCancel}>Cancel</Button>
                <Button
                  onClick={() => handleDeleteConfirm(customer)}
                  disabled={deleteConfirmEmail.trim().toLowerCase() !== customer.email.toLowerCase()}
                  className="bg-red-600 hover:bg-red-500 disabled:opacity-50"
                >
                  Delete Permanently
                </Button>
              </div>
            </div>
          </div>
        );
      })()}
    </AppShell>
  );
}

function AdminCustomersPage() {
  return (
    <Suspense fallback={<AppShell staff><p className="text-slate-400">Loading...</p></AppShell>}>
      <CustomersInner />
    </Suspense>
  );
}

export default function AdminCustomersPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminCustomersPage />
    </ClientOnly>
  );
}

