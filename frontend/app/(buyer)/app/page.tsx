"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { AppShell } from "@/components/app-shell";
import { QueryStatus } from "@/components/query-status";
import { Badge } from "@/components/ui/card";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api";
import { appRoutes } from "@/lib/routes";
import { formatDateTime } from "@/lib/format";
import { clientTimeZone } from "@/i18n/locales";
import { customerFacingStatus } from "@/lib/status";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";

/* ================================================================== */
/*  Types                                                              */
/* ================================================================== */

type Project = {
  id: string;
  title: string;
  status: string;
  process_code: string;
  created_at: string;
};

type BuyerProStatus = {
  is_active: boolean;
  plan_code: string;
  amount_cents: number;
  currency: string;
  duration_days: number;
  disclosure_allowance: number;
  allowance: {
    is_active: boolean;
    allowance: number;
    consumed: number;
    remaining: number;
    current_period_end?: string | null;
    cancel_at_period_end?: boolean | null;
  };
  subscription?: {
    current_period_end?: string | null;
    cancel_at_period_end?: boolean | null;
  } | null;
};

/* ================================================================== */
/*  Helpers                                                            */
/* ================================================================== */

/** Derive time-of-day greeting */
function greeting(): string {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

/** Map a customer-facing status to the next primary action */
function nextActionForStatus(status: string): { label: string; href: string } | null {
  switch (status) {
    case "under_review":
      return { label: "Review Spec", href: "" }; // href will be project-specific
    case "rfq_ready":
      return { label: "View Analysis", href: "" };
    case "supplier_responses":
    case "quote_comparison":
      return { label: "Review Quotes", href: "" };
    case "recommendation_ready":
      return { label: "View Recommendation", href: "" };
    default:
      return null;
  }
}

/** Statuses that require buyer attention */
const ATTENTION_STATUSES = new Set([
  "under_review",
  "rfq_ready",
  "supplier_responses",
  "quote_comparison",
  "recommendation_ready",
]);

/** Status badge tone based on customer-facing status */
function statusTone(status: string): "slate" | "orange" | "green" | "red" | "amber" {
  switch (status) {
    case "completed":
      return "green";
    case "cancelled":
    case "analysis_failed":
      return "red";
    case "supplier_responses":
    case "quote_comparison":
    case "recommendation_ready":
      return "orange";
    case "under_review":
    case "rfq_ready":
    case "sourcing":
      return "amber";
    default:
      return "slate";
  }
}

/* ================================================================== */
/*  Buyer Pro Card                                                     */
/* ================================================================== */

function BuyerProCard({
  proStatus,
  loading,
  error,
  onRetry,
}: {
  proStatus: BuyerProStatus | undefined;
  loading: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  const t = useTranslations("dashboard");

  if (error) {
    return (
      <Card className="space-y-2">
        <h3 className="text-sm font-semibold tracking-wider text-orange-400 uppercase">
          {t("buyerProTitle")}
        </h3>
        <p className="text-sm text-red-400">{t("errorLoadPro")}</p>
        <button type="button" onClick={onRetry} className="text-sm text-orange-400 hover:text-orange-300">
          {t("tryAgain")}
        </button>
      </Card>
    );
  }

  const isActive = proStatus?.is_active && proStatus?.allowance?.is_active;

  return (
    <Card className="space-y-3">
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-sm font-semibold tracking-wider text-orange-400 uppercase">
          {t("buyerProTitle")}
        </h3>
        {loading ? (
          <span className="text-xs text-slate-500">…</span>
        ) : isActive ? (
          <Badge tone="green">{t("buyerProActive")}</Badge>
        ) : null}
      </div>

      {loading ? (
        <div className="space-y-2">
          <div className="h-4 w-3/4 animate-pulse rounded bg-slate-800" />
          <div className="h-4 w-1/2 animate-pulse rounded bg-slate-800" />
        </div>
      ) : isActive ? (
        <>
          {/* Active Buyer Pro: show real allowance */}
          <div className="space-y-1">
            <p className="text-lg font-semibold text-white">
              {proStatus!.allowance.remaining}{" "}
              <span className="text-sm font-normal text-slate-400">{t("buyerProUnlocksOf")}</span>{" "}
              {proStatus!.allowance.allowance}{" "}
              <span className="text-sm font-normal text-slate-400">{t("buyerProUnlocksLabel")}</span>{" "}
              <span className="text-sm font-normal text-slate-400">{t("buyerProUnlocksRemaining")}</span>
            </p>
            {proStatus!.allowance.remaining === 0 && (
              <div className="mt-1">
                <p className="text-sm text-amber-300">{t("buyerProExhausted")}</p>
                <p className="text-xs text-slate-500">{t("buyerProExhaustedAction")}</p>
              </div>
            )}
          </div>
          <Link href={appRoutes.billing}>
            <Button variant="outline" className="w-full sm:w-auto" data-testid="buyer-pro-manage">
              {t("buyerProManage")}
            </Button>
          </Link>
        </>
      ) : (
        <>
          {/* Non-Pro: show upgrade proposition */}
          <p className="text-sm text-slate-300">{t("buyerProPrice")}</p>
          <p className="text-sm text-slate-400">{t("buyerProProposition")}</p>
          <Link href={appRoutes.billing}>
            <Button className="w-full sm:w-auto" data-testid="buyer-pro-upgrade">{t("buyerProUpgrade")}</Button>
          </Link>
        </>
      )}
    </Card>
  );
}

/* ================================================================== */
/*  Main Dashboard                                                     */
/* ================================================================== */

function BuyerDashboard() {
  const { token, ready } = useAuthToken();
  const t = useTranslations("dashboard");
  const service = useTranslations("service");
  const common = useTranslations("common");
  const locale = useLocale();

  /* ── Data queries ─────────────────────────────────────────────────── */

  const projects = useQuery({
    queryKey: ["projects", token, locale],
    enabled: ready && !!token,
    queryFn: () => apiFetch<Project[]>("/api/v1/projects", { token: token || undefined }),
  });

  const buyerPro = useQuery({
    queryKey: ["buyer-pro", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<BuyerProStatus>("/api/v1/buyer/pro", { token: token || undefined }),
  });

  /* ── Derived data ─────────────────────────────────────────────────── */

  const projectList = projects.data ?? [];
  const attentionProjects = projectList.filter((p) =>
    ATTENTION_STATUSES.has(customerFacingStatus(p.status))
  );

  /* ── Auth guard ───────────────────────────────────────────────────── */

  if (ready && !token) {
    return (
      <AppShell>
        <p className="text-slate-400">{common("signInRequired")}</p>
      </AppShell>
    );
  }

  /* ── Render ───────────────────────────────────────────────────────── */

  return (
    <AppShell>
      <div className="space-y-8">
        {/* ═══════ HERO ═════════════════════════════════════════════════ */}
        <div>
          <div>
            <p className="text-sm text-slate-500">{greeting()}</p>
            <h1 className="mt-1 text-2xl font-semibold text-white">Your projects</h1>
            <p className="mt-1 text-slate-400">Start with the files you already have. You can correct the analysis before anything is sent.</p>
          </div>
        </div>

        <Link
          href={appRoutes.newProject}
          className="group block rounded-2xl border border-orange-700/70 bg-gradient-to-br from-orange-950/70 to-slate-950 p-6 transition hover:border-orange-500 sm:p-8"
          data-testid="upload-rfq-primary"
        >
          <p className="text-xs font-medium uppercase tracking-[0.2em] text-orange-300">New cost analysis</p>
          <div className="mt-3 flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h2 className="text-3xl font-semibold text-white">Upload RFQ</h2>
              <p className="mt-2 max-w-xl text-sm leading-relaxed text-slate-300">
                Add STEP/STP, PDF, Excel, images, email, text, or CSV files. We save them first, then show what we understood.
              </p>
            </div>
            <span className="inline-flex min-h-12 shrink-0 items-center justify-center rounded-md bg-orange-600 px-6 text-sm font-medium text-white group-hover:bg-orange-500">
              Choose files
            </span>
          </div>
        </Link>

        {/* ═══════ ATTENTION / NEXT ACTION ═════════════════════════════ */}
        {projects.isSuccess && attentionProjects.length > 0 && (
          <section>
            <h2 className="mb-3 text-sm font-semibold tracking-wider text-amber-400 uppercase">
              {t("attentionTitle")}
            </h2>
            <div className="space-y-3">
              {attentionProjects.map((p) => {
                const cfs = customerFacingStatus(p.status);
                const action = nextActionForStatus(cfs);
                return (
                  <div
                    key={p.id}
                    className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 rounded-xl border border-amber-900/30 bg-amber-950/10 p-4"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-white">{p.title}</p>
                      <p className="mt-0.5 text-sm text-slate-400">
                        {service(cfs)}
                      </p>
                    </div>
                    {action && (
                      <Link href={appRoutes.project(p.id)}>
                        <Button variant="outline" className="whitespace-nowrap">
                          {action.label}
                        </Button>
                      </Link>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* ═══════ MY PROJECTS ═════════════════════════════════════════ */}
        <section>
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-lg font-semibold text-white">{t("projectsTitle")}</h2>
          </div>

          {projects.isError ? (
            <Card className="space-y-2">
              <p className="text-sm text-red-400">{t("errorLoadProjects")}</p>
              <button
                type="button"
                onClick={() => projects.refetch()}
                className="text-sm text-orange-400 hover:text-orange-300"
              >
                {t("tryAgain")}
              </button>
            </Card>
          ) : projects.isPending ? (
            <QueryStatus
              isError={false}
              error={null}
              onRetry={() => projects.refetch()}
              loadingLabel={common("loading")}
            />
          ) : projectList.length === 0 ? (
            /* ── Empty state ── */
            <Card className="text-center py-8">
              <p className="text-slate-300">{t("projectsEmpty")}</p>
              <p className="mt-1 text-sm text-slate-500">{t("projectsEmptyBody")}</p>
              <div className="mt-4">
                <Link href={appRoutes.newProject}>
                  <Button>{t("createFirstRfq")}</Button>
                </Link>
              </div>
            </Card>
          ) : (
            <div className="space-y-2">
              {projectList.map((p) => {
                const cfs = customerFacingStatus(p.status);
                return (
                  <Link
                    key={p.id}
                    href={appRoutes.project(p.id)}
                    className="block rounded-xl border border-slate-800 p-4 hover:border-orange-700 transition-colors"
                  >
                    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                      <div className="min-w-0">
                        <p className="font-medium text-white">{p.title}</p>
                        <p className="mt-0.5 text-xs text-slate-500">
                          {t("projectLastActivity")}: {formatDateTime(p.created_at, locale, clientTimeZone())}
                        </p>
                      </div>
                      <Badge tone={statusTone(cfs)}>{service(cfs)}</Badge>
                    </div>
                  </Link>
                );
              })}
            </div>
          )}
        </section>

        {/* ═══════ BUYER PRO ═══════════════════════════════════════════ */}
        <section>
          <BuyerProCard
            proStatus={buyerPro.data}
            loading={buyerPro.isPending}
            error={buyerPro.isError ? buyerPro.error : null}
            onRetry={() => buyerPro.refetch()}
          />
        </section>

      </div>
    </AppShell>
  );
}

/* ================================================================== */
/*  Page boundary                                                      */
/* ================================================================== */

export default function BuyerDashboardBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <BuyerDashboard />
    </ClientOnly>
  );
}
