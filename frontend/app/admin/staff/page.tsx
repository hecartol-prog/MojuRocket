"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { QueryStatus } from "@/components/query-status";
import { apiFetch } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, useState } from "react";

interface StaffUser {
  id: string;
  email: string;
  full_name: string | null;
  role: string;
  company_id: string | null;
  companies?: { name: string } | null;
  created_at: string;
}

const ROLES = ["muju_admin", "muju_operator", "buyer"] as const;
const ROLE_LABELS: Record<string, string> = {
  muju_admin: "Admin",
  muju_operator: "Operator",
  buyer: "Buyer",
};

function StaffInner() {
  const { token, ready } = useAuthToken();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<string | null>(null);
  const [roleError, setRoleError] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ["admin-staff", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<StaffUser[]>("/api/v1/admin/staff", { token: token || undefined }),
  });

  const mutation = useMutation({
    mutationFn: (params: { userId: string; newRole: string }) =>
      apiFetch("/api/v1/admin/staff/role", {
        method: "PATCH",
        token: token || undefined,
        body: JSON.stringify({ user_id: params.userId, new_role: params.newRole }),
      }),
    onSuccess: () => {
      setEditing(null);
      setRoleError(null);
      queryClient.invalidateQueries({ queryKey: ["admin-staff"] });
    },
    onError: (err) => {
      setRoleError(err instanceof Error ? err.message : String(err));
    },
  });

  const handleRoleChange = (userId: string, newRole: string) => {
    if (!confirm(`Change role to ${ROLE_LABELS[newRole] || newRole}?`)) return;
    setRoleError(null);
    mutation.mutate({ userId, newRole });
  };

  return (
    <AppShell staff>
      <div className="space-y-6">
        <AdminBreadcrumb crumbs={[{ label: "Staff" }]} />
        <h1 className="text-2xl font-bold text-white">Staff Management</h1>

        {list.isError || (!list.data && list.isPending) ? (
          <QueryStatus
            isError={list.isError}
            error={list.error instanceof Error ? list.error : null}
            onRetry={() => list.refetch()}
            loadingLabel="Loading staff…"
          />
        ) : (
          <>
            {roleError && (
              <p className="text-sm text-red-400">Failed: {roleError}</p>
            )}
            <div className="overflow-x-auto rounded border border-slate-700">
              <table className="w-full text-sm">
                <thead className="bg-slate-800 text-xs text-slate-400">
                  <tr>
                    <th className="px-3 py-2 text-left">Email</th>
                    <th className="px-3 py-2 text-left">Name</th>
                    <th className="px-3 py-2 text-left">Role</th>
                    <th className="px-3 py-2 text-left">Company</th>
                    <th className="px-3 py-2 text-left">Created</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody>
                  {(list.data || []).map((user) => (
                    <tr key={user.id} className="border-t border-slate-700/50">
                      <td className="px-3 py-2 text-white">{user.email}</td>
                      <td className="px-3 py-2 text-slate-300">{user.full_name || "-"}</td>
                      <td className="px-3 py-2">
                        {editing === user.id ? (
                          <div className="flex gap-1">
                            <select
                              defaultValue={user.role}
                              onChange={(e) => handleRoleChange(user.id, e.target.value)}
                              className="rounded border border-slate-600 bg-slate-700 px-2 py-1 text-xs text-white"
                            >
                              {ROLES.map((r) => (
                                <option key={r} value={r}>{ROLE_LABELS[r]}</option>
                              ))}
                            </select>
                            <button onClick={() => setEditing(null)} className="text-xs text-slate-400 hover:text-white">Cancel</button>
                          </div>
                        ) : (
                          <span className={`rounded px-1.5 py-0.5 text-xs ${
                            user.role === "muju_admin" ? "bg-orange-900/50 text-orange-300" :
                            user.role === "muju_operator" ? "bg-blue-900/50 text-blue-300" :
                            "bg-slate-700 text-slate-300"
                          }`}>
                            {ROLE_LABELS[user.role] || user.role}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-slate-300">{user.companies?.name || "-"}</td>
                      <td className="px-3 py-2 text-slate-400">{user.created_at?.slice(0, 10)}</td>
                      <td className="px-3 py-2">
                        <button onClick={() => setEditing(user.id)} className="text-xs text-orange-400 hover:text-orange-300">
                          Edit Role
                        </button>
                      </td>
                    </tr>
                  ))}
                  {list.data && list.data.length === 0 && (
                    <tr><td colSpan={6} className="px-3 py-8 text-center text-slate-500">No staff users found.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </AppShell>
  );
}

function AdminStaffPage() {
  return (
    <Suspense fallback={<p className="p-8 text-slate-400">Loading...</p>}>
      <StaffInner />
    </Suspense>
  );
}

export default function AdminStaffPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminStaffPage />
    </ClientOnly>
  );
}

