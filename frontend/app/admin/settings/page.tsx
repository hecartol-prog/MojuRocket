"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { Suspense, useState, useRef } from "react";
import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { QueryStatus } from "@/components/query-status";
import { apiFetch } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

const SETTING_DEFS: { key: string; label: string; type: "text" | "number" | "boolean"; description: string }[] = [
  { key: "ml_model_active", label: "ML Model Active", type: "boolean", description: "Enable ML-augmented cost predictions" },
  { key: "ml_blend_alpha", label: "ML Blend Alpha", type: "number", description: "0 = pure parametric, 1 = full ML correction (default 0)" },
  { key: "auto_retrain_threshold", label: "Auto-Retrain Threshold", type: "number", description: "Minimum new pairs before suggesting retrain (default 10)" },
  { key: "cost_engine_version", label: "Cost Engine Version", type: "text", description: "Active parametric cost engine version" },
];

type SettingValue = { value: unknown; updated_at: string };

function SettingsInner() {
  const { token, ready } = useAuthToken();
  const queryClient = useQueryClient();
  const [saveError, setSaveError] = useState<string | null>(null);
  const inputRefs = useRef<Record<string, HTMLInputElement | null>>({});

  const query = useQuery<Record<string, SettingValue>>({
    queryKey: ["admin-settings", token],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<Record<string, SettingValue>>("/api/v1/admin/settings", { token: token || undefined }),
  });

  const settings = query.data || {};

  const saveMutation = useMutation({
    mutationFn: ({ key, value }: { key: string; value: unknown }) => {
      const parsed =
        typeof value === "string"
          ? value === "true"
            ? true
            : value === "false"
              ? false
              : isNaN(Number(value))
                ? value
                : Number(value)
          : value;
      return apiFetch("/api/v1/admin/settings", {
        method: "PATCH",
        token: token || undefined,
        body: JSON.stringify({ key, value: parsed }),
      });
    },
    onSuccess: () => {
      setSaveError(null);
      queryClient.invalidateQueries({ queryKey: ["admin-settings"] });
    },
    onError: (err) => {
      setSaveError(String(err));
    },
  });

  const handleSave = (key: string, value: unknown) => {
    saveMutation.mutate({ key, value });
  };

  return (
    <AppShell staff>
      <div className="space-y-6">
        <AdminBreadcrumb crumbs={[{ label: "Settings" }]} />
        <h1 className="text-2xl font-bold text-white">Admin Settings</h1>

        {query.isPending ? (
          <QueryStatus loadingLabel="Loading settings..." />
        ) : query.isError ? (
          <QueryStatus error={query.error instanceof Error ? query.error : null} isError onRetry={() => query.refetch()} />
        ) : (
          <div className="space-y-4">
            {saveError && <p className="text-sm text-red-400">{saveError}</p>}
            {SETTING_DEFS.map((def) => {
              const current = settings[def.key];
              const val = current?.value;
              const isSaving = saveMutation.isPending && saveMutation.variables?.key === def.key;
              return (
                <div key={def.key} className="rounded-lg border border-slate-700 bg-slate-800/50 p-4">
                  <div className="flex items-center justify-between">
                    <div>
                      <h3 className="font-medium text-white">{def.label}</h3>
                      <p className="mt-0.5 text-xs text-slate-400">{def.description}</p>
                    </div>
                    {current && (
                      <span className="text-xs text-slate-500">Updated {current.updated_at?.slice(0, 16)}</span>
                    )}
                  </div>
                  <div className="mt-3 flex items-center gap-3">
                    {def.type === "boolean" ? (
                      <button
                        onClick={() => handleSave(def.key, String(!val))}
                        className={`h-6 w-11 rounded-full transition-colors ${val ? "bg-orange-500" : "bg-slate-600"}`}
                      >
                        <div className={`h-5 w-5 rounded-full bg-white shadow transition-transform ${val ? "translate-x-5" : "translate-x-0.5"}`} />
                      </button>
                    ) : (
                      <>
                        <input
                          ref={(el) => { inputRefs.current[def.key] = el; }}
                          type={def.type}
                          defaultValue={val !== undefined ? String(val) : ""}
                          id={`setting-${def.key}`}
                          className="w-48 rounded border border-slate-600 bg-slate-700 px-3 py-1.5 text-sm text-white"
                        />
                        <button
                          onClick={() => {
                            const input = inputRefs.current[def.key];
                            if (input) handleSave(def.key, input.value);
                          }}
                          disabled={isSaving}
                          className="rounded bg-orange-600 px-3 py-1.5 text-xs text-white hover:bg-orange-500 disabled:opacity-50"
                        >
                          {isSaving ? "Saving..." : "Save"}
                        </button>
                      </>
                    )}
                    <span className="text-sm text-slate-300">Current: <strong className="text-white">{String(val ?? "-")}</strong></span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </AppShell>
  );
}

function AdminSettingsPage() {
  return (
    <Suspense fallback={<p className="p-8 text-slate-400">Loading...</p>}>
      <SettingsInner />
    </Suspense>
  );
}

export default function AdminSettingsPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminSettingsPage />
    </ClientOnly>
  );
}

