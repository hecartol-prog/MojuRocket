"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { AppShell } from "@/components/app-shell";
import { QueryStatus } from "@/components/query-status";
import { apiFetch } from "@/lib/api";
import { frontendBuildTime, frontendCommit, frontendDeploymentTarget } from "@/lib/deployment";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery } from "@tanstack/react-query";

type VersionInfo = {
  app?: string;
  environment?: string;
  commit?: string;
  short_commit?: string;
  build_time?: string;
  deployment_target?: string;
  openrouter_configured?: boolean;
};

function DeploymentPage() {
  const { token, ready } = useAuthToken();
  const apiVersion = useQuery({
    queryKey: ["api-version", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<VersionInfo>("/api/version", { token: token || undefined }),
  });

  return (
    <AppShell staff>
      <h1 className="text-2xl font-semibold text-white">Deployment</h1>
      <p className="mt-2 text-sm text-slate-400">
        Public identity for proving GitHub, VPS, and the live website are the same commit. No secrets.
      </p>
      {apiVersion.isError || apiVersion.isPending ? (
        <div className="mt-6">
          <QueryStatus
            isError={apiVersion.isError}
            error={apiVersion.error instanceof Error ? apiVersion.error : null}
            onRetry={() => apiVersion.refetch()}
            loadingLabel="Loading API version…"
          />
        </div>
      ) : (
        <dl className="mt-6 grid gap-3 text-sm text-slate-300 sm:grid-cols-2">
          <Row label="API app" value={apiVersion.data?.app} />
          <Row label="API environment" value={apiVersion.data?.environment} />
          <Row label="API commit" value={apiVersion.data?.commit} mono />
          <Row label="API short commit" value={apiVersion.data?.short_commit} mono />
          <Row label="API build time" value={apiVersion.data?.build_time} />
          <Row label="API deployment target" value={apiVersion.data?.deployment_target} />
          <Row
            label="OpenRouter key"
            value={apiVersion.data?.openrouter_configured ? "PRESENT" : "MISSING"}
          />
          <Row label="Frontend commit" value={frontendCommit() || "not baked"} mono />
          <Row label="Frontend build time" value={frontendBuildTime() || "not baked"} />
          <Row label="Frontend deployment target" value={frontendDeploymentTarget() || "not baked"} />
        </dl>
      )}
    </AppShell>
  );
}

function Row({ label, value, mono }: { label: string; value?: string; mono?: boolean }) {
  return (
    <div className="rounded-lg border border-slate-800 p-3">
      <dt className="text-xs uppercase tracking-widest text-slate-500">{label}</dt>
      <dd className={`mt-1 break-all text-white ${mono ? "font-mono text-xs" : ""}`}>{value || "—"}</dd>
    </div>
  );
}

export default function DeploymentPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <DeploymentPage />
    </ClientOnly>
  );
}

