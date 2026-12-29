"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { Suspense, useState, useEffect } from "react";
import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { QueryStatus } from "@/components/query-status";
import { apiFetch } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery, useQueryClient } from "@tanstack/react-query";

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */

interface Pair {
  id: string;
  project_id: string | null;
  predicted_target: number | null;
  actual_mold_price: number | null;
  error_ratio: number | null;
  abs_error_ratio: number | null;
  is_valid: boolean;
  supplier_name: string | null;
  created_at: string;
  geometry_features: Record<string, unknown>;
}

interface ModelInfo {
  version: string;
  algorithm: string;
  metrics: { mae: number; mape: number; rmse: number; r2: number; train_size: number; test_size: number };
  trained_at: string;
  is_active: boolean;
}

interface Stats {
  valid_count: number | null;
  invalid_count: number | null;
  total_count: number | null;
  mape: number | null;
  median_ape: number | null;
  with_geometry: number | null;
}

/* ------------------------------------------------------------------ */
/*  Page                                                               */
/* ------------------------------------------------------------------ */

function TrainingInner() {
  const { token, ready } = useAuthToken();
  const qc = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const [mlActive, setMlActive] = useState(false);
  const [blendAlpha, setBlendAlpha] = useState(0);
  const [filter, setFilter] = useState<"all" | "valid" | "invalid">("all");

  /* ---- mutation error states ---- */
  const [retrainError, setRetrainError] = useState<string | null>(null);
  const [toggleError, setToggleError] = useState<string | null>(null);
  const [alphaError, setAlphaError] = useState<string | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const [invalidateError, setInvalidateError] = useState<string | null>(null);

  /* ---- queries ---- */
  const pairsQuery = useQuery({
    queryKey: ["admin-training-pairs", token],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<{ pairs: Pair[]; stats: Stats }>("/api/v1/admin/training/pairs?limit=100", {
        token: token || undefined,
      }),
  });

  const statusQuery = useQuery({
    queryKey: ["admin-training-model-status", token],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<{
        pair_stats: Stats;
        active_model: ModelInfo;
        all_models: ModelInfo[];
        settings: Record<string, unknown>;
      }>("/api/v1/admin/training/model-status", { token: token || undefined }),
  });

  /* ---- derived state ---- */
  const pairs = pairsQuery.data?.pairs || [];
  const stats = pairsQuery.data?.stats || null;
  const activeModel = statusQuery.data?.active_model || null;
  const allModels = statusQuery.data?.all_models || [];
  const settings = statusQuery.data?.settings || {};

  const isLoading = pairsQuery.isPending || statusQuery.isPending;
  const isError = pairsQuery.isError || statusQuery.isError;
  const loadError = pairsQuery.error || statusQuery.error;

  /* Sync ML settings from query data */
  const mlSetting = settings?.ml_model_active;
  const resolvedMlActive = !!mlSetting && mlSetting !== false && mlSetting !== "false";
  const resolvedAlpha = Number(settings?.ml_blend_alpha) || 0;

  // Keep local state in sync when query data arrives (only when it differs)
  useEffect(() => {
    if (statusQuery.data) {
      if (resolvedMlActive !== mlActive) setMlActive(resolvedMlActive);
      if (resolvedAlpha !== blendAlpha) setBlendAlpha(resolvedAlpha);
    }
  }, [statusQuery.data, resolvedMlActive, resolvedAlpha, mlActive, blendAlpha]);

  /* ---- handlers ---- */
  const handleRetrain = async () => {
    setRetrainError(null);
    try {
      const res = await apiFetch<Record<string, unknown>>("/api/v1/admin/training/retrain", {
        method: "POST",
        token: token || undefined,
      });
      if (res.status === "trained") {
        qc.invalidateQueries({ queryKey: ["admin-training-pairs"] });
        qc.invalidateQueries({ queryKey: ["admin-training-model-status"] });
      } else {
        setRetrainError(JSON.stringify(res, null, 2));
      }
    } catch (err) {
      setRetrainError("Retrain failed: " + String(err));
    }
  };

  const handleToggleML = async (active: boolean) => {
    setToggleError(null);
    try {
      await apiFetch("/api/v1/admin/training/settings", {
        method: "PATCH",
        body: JSON.stringify({ ml_model_active: active }),
        token: token || undefined,
      });
      setMlActive(active);
    } catch (err) {
      setToggleError("Failed to update: " + String(err));
    }
  };

  const handleUpdateAlpha = async () => {
    setAlphaError(null);
    try {
      await apiFetch("/api/v1/admin/training/settings", {
        method: "PATCH",
        body: JSON.stringify({ ml_blend_alpha: blendAlpha }),
        token: token || undefined,
      });
      qc.invalidateQueries({ queryKey: ["admin-training-model-status"] });
    } catch (err) {
      setAlphaError("Failed: " + String(err));
    }
  };

  const handleCreatePair = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setCreateError(null);
    const form = e.currentTarget;
    const body = {
      predicted_target: Number(form.predicted.value),
      actual_mold_price: Number(form.actual.value),
      supplier_name: form.supplier.value || null,
      notes: form.notes.value ? form.notes.value.split("\n") : [],
    };
    try {
      await apiFetch("/api/v1/admin/training/pairs", {
        method: "POST",
        body: JSON.stringify(body),
        token: token || undefined,
      });
      setShowCreate(false);
      qc.invalidateQueries({ queryKey: ["admin-training-pairs"] });
    } catch (err) {
      setCreateError("Failed: " + String(err));
    }
  };

  const handleInvalidate = async (id: string) => {
    if (!confirm("Mark this pair as invalid?")) return;
    setInvalidateError(null);
    try {
      await apiFetch(`/api/v1/admin/training/pairs/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_valid: false }),
        token: token || undefined,
      });
      qc.invalidateQueries({ queryKey: ["admin-training-pairs"] });
    } catch (err) {
      setInvalidateError("Failed: " + String(err));
    }
  };

  const filtered =
    filter === "all"
      ? pairs
      : filter === "valid"
        ? pairs.filter((p) => p.is_valid)
        : pairs.filter((p) => !p.is_valid);

  const anyRetraining = false; // no separate loading state needed — queries refetch automatically

  /* ---- render ---- */
  return (
    <AppShell staff>
      <div className="space-y-6">
        <AdminBreadcrumb crumbs={[{ label: "AI Training" }]} />

        {/* Loading / error state for initial data */}
        {isLoading || isError ? (
          <QueryStatus
            isError={isError}
            error={loadError instanceof Error ? loadError : null}
            onRetry={() => {
              pairsQuery.refetch();
              statusQuery.refetch();
            }}
            loadingLabel="Loading training data..."
          />
        ) : null}

        {!isLoading && !isError && (
          <>
            <div className="flex items-center justify-between">
              <h1 className="text-2xl font-bold text-white">AI Training Model</h1>
              <div className="flex gap-2">
                <button
                  onClick={() => {
                    setShowCreate(!showCreate);
                    setCreateError(null);
                  }}
                  className="rounded bg-slate-700 px-3 py-1.5 text-sm text-white hover:bg-slate-600"
                >
                  + Add Pair
                </button>
                <button
                  onClick={handleRetrain}
                  disabled={anyRetraining}
                  className="rounded bg-orange-600 px-3 py-1.5 text-sm text-white hover:bg-orange-500 disabled:opacity-50"
                >
                  Retrain Model
                </button>
              </div>
            </div>

            {retrainError && <p className="text-sm text-red-400">{retrainError}</p>}

            {/* Stats Cards */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
              <StatCard label="Valid Pairs" value={stats?.valid_count ?? "-"} />
              <StatCard label="Invalid Pairs" value={stats?.invalid_count ?? "-"} />
              <StatCard label="With Geometry" value={stats?.with_geometry ?? "-"} />
              <StatCard label="MAPE" value={stats?.mape ? `${stats.mape.toFixed(1)}%` : "-"} />
              <StatCard
                label="Median APE"
                value={stats?.median_ape ? `${stats.median_ape.toFixed(1)}%` : "-"}
              />
              <StatCard label="Model Status" value={activeModel ? `v${activeModel.version}` : "None"} />
            </div>

            {/* Active Model Info */}
            {activeModel && (
              <div className="rounded-lg border border-slate-700 bg-slate-800/50 p-4">
                <h3 className="mb-2 font-medium text-white">Active Model: v{activeModel.version}</h3>
                <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-5">
                  <div>
                    <span className="text-slate-400">Algorithm:</span> {activeModel.algorithm}
                  </div>
                  <div>
                    <span className="text-slate-400">MAE:</span>{" "}
                    {activeModel.metrics?.mae?.toFixed(2) ?? "-"}
                  </div>
                  <div>
                    <span className="text-slate-400">MAPE:</span> {activeModel.metrics?.mape?.toFixed(1)}%
                  </div>
                  <div>
                    <span className="text-slate-400">R²:</span>{" "}
                    {activeModel.metrics?.r2?.toFixed(3) ?? "-"}
                  </div>
                  <div>
                    <span className="text-slate-400">Samples:</span> {activeModel.metrics?.train_size ?? "-"}
                  </div>
                </div>
              </div>
            )}

            {/* ML Controls */}
            <div className="flex flex-wrap items-center gap-4 rounded-lg border border-slate-700 bg-slate-800/50 p-4">
              <div className="flex items-center gap-2">
                <span className="text-sm text-slate-300">ML Active:</span>
                <button
                  onClick={() => handleToggleML(!mlActive)}
                  className={`h-6 w-11 rounded-full transition-colors ${mlActive ? "bg-orange-500" : "bg-slate-600"}`}
                >
                  <div
                    className={`h-5 w-5 rounded-full bg-white shadow transition-transform ${mlActive ? "translate-x-5" : "translate-x-0.5"}`}
                  />
                </button>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-sm text-slate-300">Blend Alpha:</span>
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  max="1"
                  value={blendAlpha}
                  onChange={(e) => setBlendAlpha(Number(e.target.value))}
                  className="w-20 rounded border border-slate-600 bg-slate-700 px-2 py-1 text-sm text-white"
                />
                <button
                  onClick={handleUpdateAlpha}
                  className="rounded bg-slate-600 px-2 py-1 text-xs text-white hover:bg-slate-500"
                >
                  Set
                </button>
              </div>
              <div className="text-xs text-slate-500">
                Alpha=0: pure parametric. Alpha=1: full ML correction. Start low and increase with
                confidence.
              </div>
            </div>
            {toggleError && <p className="text-sm text-red-400">{toggleError}</p>}
            {alphaError && <p className="text-sm text-red-400">{alphaError}</p>}

            {/* Create Pair Form */}
            {showCreate && (
              <form
                onSubmit={handleCreatePair}
                className="rounded-lg border border-slate-700 bg-slate-800/50 p-4"
              >
                <h3 className="mb-3 font-medium text-white">Add Training Pair</h3>
                {createError && <p className="mb-3 text-sm text-red-400">{createError}</p>}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs text-slate-400">Predicted Target ($)</label>
                    <input
                      name="predicted"
                      type="number"
                      step="0.01"
                      required
                      className="w-full rounded border border-slate-600 bg-slate-700 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-slate-400">Actual Factory Price ($)</label>
                    <input
                      name="actual"
                      type="number"
                      step="0.01"
                      required
                      className="w-full rounded border border-slate-600 bg-slate-700 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-slate-400">Supplier Name</label>
                    <input
                      name="supplier"
                      type="text"
                      className="w-full rounded border border-slate-600 bg-slate-700 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-slate-400">Notes (one per line)</label>
                    <textarea
                      name="notes"
                      rows={2}
                      className="w-full rounded border border-slate-600 bg-slate-700 px-3 py-2 text-sm text-white"
                    />
                  </div>
                </div>
                <div className="mt-3 flex gap-2">
                  <button
                    type="submit"
                    className="rounded bg-orange-600 px-4 py-2 text-sm text-white hover:bg-orange-500"
                  >
                    Save Pair
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setShowCreate(false);
                      setCreateError(null);
                    }}
                    className="rounded bg-slate-700 px-4 py-2 text-sm text-white hover:bg-slate-600"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {/* Model History */}
            {allModels.length > 0 && (
              <div>
                <h3 className="mb-2 text-sm font-medium text-slate-300">Model Versions</h3>
                <div className="max-h-40 overflow-y-auto rounded border border-slate-700">
                  <table className="w-full text-xs">
                    <thead className="bg-slate-800 text-slate-400">
                      <tr>
                        <th className="px-3 py-2 text-left">Version</th>
                        <th className="px-3 py-2 text-left">Algorithm</th>
                        <th className="px-3 py-2 text-left">MAPE</th>
                        <th className="px-3 py-2 text-left">R²</th>
                        <th className="px-3 py-2 text-left">Trained</th>
                        <th className="px-3 py-2 text-left">Active</th>
                      </tr>
                    </thead>
                    <tbody>
                      {allModels.map((m) => (
                        <tr key={m.version} className="border-t border-slate-700/50">
                          <td className="px-3 py-1.5 text-white">v{m.version}</td>
                          <td className="px-3 py-1.5 text-slate-300">{m.algorithm}</td>
                          <td className="px-3 py-1.5 text-slate-300">{m.metrics?.mape?.toFixed(1)}%</td>
                          <td className="px-3 py-1.5 text-slate-300">{m.metrics?.r2?.toFixed(3)}</td>
                          <td className="px-3 py-1.5 text-slate-400">{m.trained_at?.slice(0, 16)}</td>
                          <td className="px-3 py-1.5">
                            {m.is_active ? <span className="text-orange-400">Active</span> : "-"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {invalidateError && <p className="text-sm text-red-400">{invalidateError}</p>}

            {/* Filter */}
            <div className="flex gap-2">
              {(["all", "valid", "invalid"] as const).map((f) => (
                <button
                  key={f}
                  onClick={() => setFilter(f)}
                  className={`rounded px-3 py-1 text-xs ${filter === f ? "bg-orange-600 text-white" : "bg-slate-700 text-slate-300"}`}
                >
                  {f === "all"
                    ? `All (${pairs.length})`
                    : f === "valid"
                      ? `Valid (${pairs.filter((p) => p.is_valid).length})`
                      : `Invalid (${pairs.filter((p) => !p.is_valid).length})`}
                </button>
              ))}
            </div>

            {/* Pairs Table */}
            <div className="overflow-x-auto rounded border border-slate-700">
              <table className="w-full text-sm">
                <thead className="bg-slate-800 text-xs text-slate-400">
                  <tr>
                    <th className="px-3 py-2 text-left">Created</th>
                    <th className="px-3 py-2 text-right">Predicted</th>
                    <th className="px-3 py-2 text-right">Actual</th>
                    <th className="px-3 py-2 text-right">Error</th>
                    <th className="px-3 py-2 text-left">Supplier</th>
                    <th className="px-3 py-2 text-center">Geometry</th>
                    <th className="px-3 py-2 text-center">Valid</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((pair) => (
                    <tr key={pair.id} className="border-t border-slate-700/50">
                      <td className="px-3 py-2 text-slate-300">{pair.created_at?.slice(0, 10)}</td>
                      <td className="px-3 py-2 text-right text-white">
                        {pair.predicted_target ? `$${pair.predicted_target.toLocaleString()}` : "-"}
                      </td>
                      <td className="px-3 py-2 text-right text-white">
                        {pair.actual_mold_price
                          ? `$${pair.actual_mold_price.toLocaleString()}`
                          : "-"}
                      </td>
                      <td
                        className={`px-3 py-2 text-right ${
                          pair.error_ratio !== null && pair.error_ratio !== undefined
                            ? Math.abs(pair.error_ratio) > 0.3
                              ? "text-red-400"
                              : Math.abs(pair.error_ratio) > 0.15
                                ? "text-yellow-400"
                                : "text-green-400"
                            : ""
                        }`}
                      >
                        {pair.error_ratio !== null && pair.error_ratio !== undefined
                          ? `${(pair.error_ratio * 100).toFixed(1)}%`
                          : "-"}
                      </td>
                      <td className="px-3 py-2 text-slate-300">{pair.supplier_name || "-"}</td>
                      <td className="px-3 py-2 text-center">
                        {pair.geometry_features && Object.keys(pair.geometry_features).length > 0
                          ? pair.geometry_features.volume_mm3
                            ? "Yes"
                            : "Partial"
                          : "No"}
                      </td>
                      <td className="px-3 py-2 text-center">
                        <span className={pair.is_valid ? "text-green-400" : "text-red-400"}>
                          {pair.is_valid ? "Valid" : "Invalid"}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        {pair.is_valid && (
                          <button
                            onClick={() => handleInvalidate(pair.id)}
                            className="text-xs text-red-400 hover:text-red-300"
                          >
                            Invalidate
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {filtered.length === 0 && (
                    <tr>
                      <td
                        colSpan={8}
                        className="px-3 py-8 text-center text-slate-500"
                      >
                        No training pairs yet. Add pairs manually or they will be auto-created when
                        factory quotes are normalized.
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

function AdminTrainingPage() {
  return (
    <Suspense fallback={<p className="p-8 text-slate-400">Loading...</p>}>
      <TrainingInner />
    </Suspense>
  );
}

/* ------------------------------------------------------------------ */
/*  StatCard                                                           */
/* ------------------------------------------------------------------ */

function StatCard({ label, value }: { label: string; value: string | number | null }) {
  return (
    <div className="rounded-lg border border-slate-700 bg-slate-800/50 p-3">
      <div className="text-xs text-slate-400">{label}</div>
      <div className="mt-1 text-lg font-bold text-white">{value ?? "-"}</div>
    </div>
  );
}

export default function AdminTrainingPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminTrainingPage />
    </ClientOnly>
  );
}

