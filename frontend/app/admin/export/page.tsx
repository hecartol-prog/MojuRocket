"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { Suspense, useState, useCallback } from "react";
import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { apiFetch } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";

const ENTITIES = [
  { key: "rfq_projects", label: "RFQ Projects" },
  { key: "suppliers", label: "Suppliers" },
  { key: "training_pairs", label: "Training Pairs" },
  { key: "cost_benchmarks", label: "Cost Benchmarks" },
  { key: "normalized_quotes", label: "Normalized Quotes" },
  { key: "users", label: "Users" },
];

function ExportInner() {
  const { token } = useAuthToken();
  const [exporting, setExporting] = useState<string | null>(null);
  const [result, setResult] = useState<{
    entity_type: string;
    format: string;
    record_count: number;
    data?: string;
    csv?: string;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleExport = useCallback(
    async (entityType: string, format: string) => {
      setExporting(`${entityType}-${format}`);
      setResult(null);
      setError(null);
      try {
        const res = await apiFetch<{
          entity_type: string;
          format: string;
          record_count: number;
          data?: string;
          csv?: string;
        }>(`/api/v1/admin/export/${entityType}?format=${format}`, {
          token: token || undefined,
        });
        setResult(res);
        if (format === "json" && res.data) {
          const blob = new Blob([res.data], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `${entityType}_export.json`;
          a.click();
          URL.revokeObjectURL(url);
        } else if (format === "csv" && res.csv) {
          const blob = new Blob([res.csv], { type: "text/csv" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `${entityType}_export.csv`;
          a.click();
          URL.revokeObjectURL(url);
        }
      } catch (err) {
        setError("Export failed: " + String(err));
      } finally {
        setExporting(null);
      }
    },
    [token],
  );

  return (
    <AppShell staff>
      <AdminBreadcrumb crumbs={[{ label: "Data Export" }]} />
      <div className="space-y-6">
        <h1 className="text-2xl font-bold text-white">Data Export</h1>
        <p className="text-sm text-slate-400">
          Export system data as JSON or CSV. Exports are logged for audit purposes.
        </p>

        {error && (
          <p className="text-sm text-red-400">{error}</p>
        )}

        <div className="overflow-x-auto rounded border border-slate-700">
          <table className="w-full text-sm">
            <thead className="bg-slate-800 text-xs text-slate-400">
              <tr>
                <th className="px-4 py-2 text-left">Entity</th>
                <th className="px-4 py-2 text-center">Export JSON</th>
                <th className="px-4 py-2 text-center">Export CSV</th>
              </tr>
            </thead>
            <tbody>
              {ENTITIES.map((ent) => (
                <tr key={ent.key} className="border-t border-slate-700/50">
                  <td className="px-4 py-3 text-white">{ent.label}</td>
                  <td className="px-4 py-3 text-center">
                    <button
                      onClick={() => handleExport(ent.key, "json")}
                      disabled={exporting === `${ent.key}-json`}
                      className="rounded bg-slate-700 px-3 py-1.5 text-xs text-white hover:bg-slate-600 disabled:opacity-50"
                    >
                      {exporting === `${ent.key}-json` ? "..." : "JSON"}
                    </button>
                  </td>
                  <td className="px-4 py-3 text-center">
                    <button
                      onClick={() => handleExport(ent.key, "csv")}
                      disabled={exporting === `${ent.key}-csv`}
                      className="rounded bg-slate-700 px-3 py-1.5 text-xs text-white hover:bg-slate-600 disabled:opacity-50"
                    >
                      {exporting === `${ent.key}-csv` ? "..." : "CSV"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {result && (
          <div className="rounded-lg border border-slate-700 bg-slate-800/50 p-4">
            <p className="text-sm text-green-400">
              Exported {result.record_count} {result.entity_type} records as{" "}
              {result.format.toUpperCase()}. File download started.
            </p>
          </div>
        )}
      </div>
    </AppShell>
  );
}

function AdminExportPage() {
  return (
    <Suspense fallback={<p className="p-8 text-slate-400">Loading...</p>}>
      <ExportInner />
    </Suspense>
  );
}

export default function AdminExportPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminExportPage />
    </ClientOnly>
  );
}

