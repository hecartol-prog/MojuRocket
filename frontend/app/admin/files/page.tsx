"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { QueryStatus } from "@/components/query-status";
import { apiFetch } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, useState } from "react";

interface FileRow {
  id: string;
  filename: string;
  file_kind: string;
  byte_size: number | null;
  extraction_status: string | null;
  geometry_features: { [key: string]: string | number | boolean | null } | null;
  rfq_project_id: string | null;
  rfq_projects?: { title: string } | null;
  created_at: string;
}

function FilesInner() {
  const { token, ready } = useAuthToken();
  const queryClient = useQueryClient();
  const [kindFilter, setKindFilter] = useState("");
  const [reextracting, setReextracting] = useState<string | null>(null);
  const [reextractError, setReextractError] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ["admin-files", token, kindFilter],
    enabled: ready && !!token,
    queryFn: () => {
      const params = new URLSearchParams({ limit: "100" });
      if (kindFilter) params.set("file_kind", kindFilter);
      return apiFetch<{ files: FileRow[] }>(`/api/v1/admin/files?${params}`, { token: token || undefined });
    },
  });

  const files = list.data?.files || [];
  const kinds = [...new Set(files.map((f) => f.file_kind))].sort();

  const handleReextract = async (fileId: string) => {
    if (!confirm("Re-extract this file? Useful after installing pythonOCC for STEP files.")) return;
    setReextracting(fileId);
    setReextractError(null);
    try {
      await apiFetch(`/api/v1/admin/files/${fileId}/reextract`, {
        method: "POST",
        token: token || undefined,
      });
      await queryClient.invalidateQueries({ queryKey: ["admin-files"] });
    } catch (err) {
      setReextractError(String(err));
    } finally {
      setReextracting(null);
    }
  };

  const formatSize = (bytes: number | null) => {
    if (!bytes) return "-";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  return (
    <AppShell staff>
      <AdminBreadcrumb crumbs={[{ label: "Files" }]} />

      <div className="space-y-6">
        <h1 className="text-2xl font-bold text-white">File Management</h1>

        {list.isError || (!list.data && list.isPending) ? (
          <QueryStatus
            isError={list.isError}
            error={list.error instanceof Error ? list.error : null}
            onRetry={() => list.refetch()}
            loadingLabel="Loading files…"
          />
        ) : (
          <>
            {reextractError && <p className="text-sm text-red-400">{reextractError}</p>}

            <div className="flex flex-wrap gap-2">
              <button
                onClick={() => setKindFilter("")}
                className={`rounded px-3 py-1 text-xs ${!kindFilter ? "bg-orange-600 text-white" : "bg-slate-700 text-slate-300"}`}
              >
                All ({files.length})
              </button>
              {kinds.map((k) => (
                <button
                  key={k}
                  onClick={() => setKindFilter(k)}
                  className={`rounded px-3 py-1 text-xs ${kindFilter === k ? "bg-orange-600 text-white" : "bg-slate-700 text-slate-300"}`}
                >
                  {k} ({files.filter((f) => f.file_kind === k).length})
                </button>
              ))}
            </div>

            <div className="overflow-x-auto rounded border border-slate-700">
              <table className="w-full text-sm">
                <thead className="bg-slate-800 text-xs text-slate-400">
                  <tr>
                    <th className="px-3 py-2 text-left">Filename</th>
                    <th className="px-3 py-2 text-left">Kind</th>
                    <th className="px-3 py-2 text-right">Size</th>
                    <th className="px-3 py-2 text-left">Status</th>
                    <th className="px-3 py-2 text-center">Geometry</th>
                    <th className="px-3 py-2 text-left">Project</th>
                    <th className="px-3 py-2 text-left">Created</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody>
                  {files.map((file) => {
                    const g = file.geometry_features;
                    const hasGeom = g != null && Object.keys(g).length > 0 && g.extraction_method === "occ";
                    const geomLabel = g ? String(g.extraction_method) : null;
                    const geomTitle = g
                      ? [g.volume_mm3 ? `V: ${g.volume_mm3}` : null, g.surface_area_mm2 ? `SA: ${g.surface_area_mm2}` : null, g.extraction_error]
                          .filter(Boolean)
                          .join(", ")
                      : "";
                    return (
                      <tr key={file.id} className="border-t border-slate-700/50">
                        <td className="max-w-[200px] truncate px-3 py-2 text-white">{file.filename}</td>
                        <td className="px-3 py-2">
                          <span className={`rounded px-1.5 py-0.5 text-xs ${file.file_kind === "cad" ? "bg-purple-900/50 text-purple-300" : "bg-slate-700 text-slate-300"}`}>
                            {file.file_kind}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right text-slate-300">{formatSize(file.byte_size)}</td>
                        <td className="px-3 py-2">
                          <span className={`text-xs ${file.extraction_status === "done" ? "text-green-400" : file.extraction_status === "failed" ? "text-red-400" : "text-slate-400"}`}>
                            {file.extraction_status || "pending"}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-center">
                          {hasGeom ? (
                            <span className="text-green-400" title={geomTitle}>{geomLabel}</span>
                          ) : geomLabel ? (
                            <span className="text-yellow-400" title={String(g?.extraction_error ?? "")}>{geomLabel}</span>
                          ) : (
                            <span className="text-slate-500">-</span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-slate-300">
                          {file.rfq_projects?.title || file.rfq_project_id?.slice(0, 8) || "-"}
                        </td>
                        <td className="px-3 py-2 text-slate-400">{file.created_at?.slice(0, 10)}</td>
                        <td className="px-3 py-2">
                          {file.file_kind === "cad" && (
                            <button
                              onClick={() => handleReextract(file.id)}
                              disabled={reextracting === file.id}
                              className="text-xs text-orange-400 hover:text-orange-300 disabled:opacity-50"
                            >
                              {reextracting === file.id ? "..." : "Re-extract"}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {files.length === 0 && (
                    <tr>
                      <td colSpan={8} className="px-3 py-8 text-center text-slate-500">
                        No files found.
                      </td>
                    </tr>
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

function AdminFilesPage() {
  return (
    <Suspense fallback={<p className="p-8 text-slate-400">Loading...</p>}>
      <FilesInner />
    </Suspense>
  );
}

export default function AdminFilesPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminFilesPage />
    </ClientOnly>
  );
}

