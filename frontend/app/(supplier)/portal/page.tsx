"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { SupplierShell } from "@/components/supplier-shell";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { apiFetch, isAPIError } from "@/lib/api";
import { supplierRoutes } from "@/lib/routes";
import { formatDateTime } from "@/lib/format";
import { clientTimeZone } from "@/i18n/locales";
import { useAuthToken } from "@/lib/use-auth";
import { useQuery, useMutation } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter } from "next/navigation";

/* ================================================================== */
/*  Types                                                              */
/* ================================================================== */

type OpportunityStatus =
  | "assigned"
  | "viewed"
  | "accepted"
  | "quotation_submitted"
  | "quotation_revised"
  | "declined"
  | "expired";

type Opportunity = {
  id: string;
  rfq_id: string;
  rfq_title: string;
  status: OpportunityStatus;
  match_score: number;
  dispatched_at: string;
  category?: string | null;
  key_spec_details?: string | null;
  deadline_at?: string | null;
};

type MembershipStatus = {
  has_active_membership: boolean;
  membership?: {
    id: string;
    status?: string | null;
    started_at?: string | null;
    expires_at?: string | null;
    cancel_at_period_end?: boolean | null;
  } | null;
  opportunity_count?: number | null;
  guarantee_target?: number | null;
  membership_price_cents?: number | null;
  membership_currency?: string | null;
};

type SupplierProfile = {
  id: string;
  verification_level: string;
  capability_score: number | null;
  process_capabilities: unknown[];
  technology_tags: unknown[];
  category_experience: unknown[];
  equipments: unknown[];
  evidence_count: number;
};

/* ================================================================== */
/*  Constants                                                          */
/* ================================================================== */

const BASE = "/api/v1/supplier";

/* ================================================================== */
/*  Helpers                                                            */
/* ================================================================== */

function pipelineLabelKey(
  status: OpportunityStatus,
): "oppNew" | "oppReviewing" | "oppQuoteSubmitted" | "oppDeclined" | "oppExpired" {
  switch (status) {
    case "assigned":
    case "viewed":
      return "oppNew";
    case "accepted":
      return "oppReviewing";
    case "quotation_submitted":
    case "quotation_revised":
      return "oppQuoteSubmitted";
    case "declined":
      return "oppDeclined";
    case "expired":
      return "oppExpired";
    default:
      return "oppNew";
  }
}

function statusBadgeTone(status: OpportunityStatus): "slate" | "orange" | "green" | "red" | "amber" {
  switch (status) {
    case "assigned":
    case "viewed":
      return "amber";
    case "accepted":
      return "orange";
    case "quotation_submitted":
    case "quotation_revised":
      return "green";
    case "declined":
      return "red";
    case "expired":
      return "slate";
    default:
      return "slate";
  }
}

/** Opportunities that require supplier action */
function needsAction(status: OpportunityStatus): boolean {
  return status === "assigned" || status === "viewed" || status === "accepted";
}

/** Profile completeness: simple heuristic based on filled sections */
function profileCompleteness(profile: SupplierProfile): number {
  const sections = [
    profile.process_capabilities.length > 0,
    profile.technology_tags.length > 0,
    profile.category_experience.length > 0,
    profile.equipments.length > 0,
    profile.evidence_count > 0,
  ];
  const filled = sections.filter(Boolean).length;
  return Math.round((filled / sections.length) * 100);
}

/** Days until deadline */
function daysUntil(deadline: string | null | undefined): number | null {
  if (!deadline) return null;
  const diff = new Date(deadline).getTime() - Date.now();
  return Math.ceil(diff / (1000 * 60 * 60 * 24));
}

/* ================================================================== */
/*  KPI Card                                                           */
/* ================================================================== */

function KpiCard({ label, value, loading }: { label: string; value: number | undefined; loading: boolean }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3 text-center">
      <p className="text-2xl font-semibold text-white">
        {loading ? "…" : value ?? "—"}
      </p>
      <p className="mt-0.5 text-xs text-slate-400">{label}</p>
    </div>
  );
}

/* ================================================================== */
/*  Membership Card                                                    */
/* ================================================================== */

function MembershipCard({
  membership,
  loading,
  error,
  onRetry,
}: {
  membership: MembershipStatus | undefined;
  loading: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  const t = useTranslations("supplierDashboard");
  const { token } = useAuthToken();
  const router = useRouter();

  const checkoutMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ checkout_url: string }>("/api/v1/supplier/membership/checkout", {
        method: "POST",
        token: token || "",
      }),
    onSuccess: (data) => {
      if (data.checkout_url) {
        window.location.href = data.checkout_url;
      }
    },
  });

  if (error) {
    return (
      <Card className="space-y-2">
        <h3 className="text-sm font-semibold tracking-wider text-orange-400 uppercase">
          {t("membershipTitle")}
        </h3>
        <p className="text-sm text-red-400">{t("errorLoadMembership")}</p>
        <button type="button" onClick={onRetry} className="text-sm text-orange-400 hover:text-orange-300">
          {t("tryAgain")}
        </button>
      </Card>
    );
  }

  const isActive = membership?.has_active_membership;

  return (
    <Card className="space-y-3">
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-sm font-semibold tracking-wider text-orange-400 uppercase">
          {t("membershipTitle")}
        </h3>
        {loading ? (
          <span className="text-xs text-slate-500">…</span>
        ) : isActive ? (
          <Badge tone="green">{t("membershipActive")}</Badge>
        ) : null}
      </div>

      {loading ? (
        <div className="space-y-2">
          <div className="h-4 w-3/4 animate-pulse rounded bg-slate-800" />
          <div className="h-4 w-1/2 animate-pulse rounded bg-slate-800" />
        </div>
      ) : isActive ? (
        <>
          <p className="text-sm text-slate-300">{t("membershipGuarantee")}</p>
          {membership!.opportunity_count != null && membership!.guarantee_target != null && (
            <p className="text-sm text-slate-400">
              {membership!.opportunity_count} / {membership!.guarantee_target} {t("membershipGuarantee").toLowerCase()}
            </p>
          )}
          <Link href={supplierRoutes.membership}>
            <Button variant="outline" className="w-full sm:w-auto">
              {t("membershipManage")}
            </Button>
          </Link>
        </>
      ) : (
        <>
          <p className="text-sm text-slate-300">{t("membershipPrice")}</p>
          <p className="text-sm text-slate-400">{t("membershipProposition")}</p>
          <Button
            onClick={() => checkoutMutation.mutate()}
            disabled={checkoutMutation.isPending}
            className="w-full sm:w-auto"
            data-testid="supplier-membership-checkout"
          >
            {checkoutMutation.isPending ? "…" : t("membershipCta")}
          </Button>
          {checkoutMutation.isError && (
            <p className="text-sm text-red-400">
              {isAPIError(checkoutMutation.error) ? checkoutMutation.error.message : t("checkoutFailed")}
            </p>
          )}
        </>
      )}
    </Card>
  );
}

/* ================================================================== */
/*  Main Dashboard                                                     */
/* ================================================================== */

function SupplierDashboard() {
  const { token, ready } = useAuthToken();
  const t = useTranslations("supplierDashboard");
  const common = useTranslations("common");
  const locale = useLocale();
  const router = useRouter();

  /* ── Data queries ─────────────────────────────────────────────────── */

  const opportunities = useQuery({
    queryKey: ["supplier-opportunities", "list"],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<{ data: Opportunity[] }>(`${BASE}/opportunities`, { token: token || "" }).then(
        (r) => r.data,
      ),
  });

  const opportunityCount = useQuery({
    queryKey: ["supplier-opportunities", "count"],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<{ data: { total: number; guarantee_target?: number } }>(`${BASE}/opportunities/count`, { token: token || "" }).then(
        (r) => r.data?.total ?? 0,
      ),
  });

  const membership = useQuery({
    queryKey: ["supplier-membership", token],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<MembershipStatus>("/api/v1/supplier/membership", { token: token || undefined }),
  });

  const profile = useQuery({
    queryKey: ["supplier-profile", token],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<SupplierProfile>(`${BASE}/profile`, { token: token || undefined }),
  });

  /* ── Derived data ─────────────────────────────────────────────────── */

  const oppList = opportunities.data ?? [];
  const attentionOpps = oppList.filter((o) => needsAction(o.status));
  const newOpps = oppList.filter((o) => o.status === "assigned" || o.status === "viewed").length;
  const activeOpps = oppList.filter((o) =>
    ["assigned", "viewed", "accepted", "quotation_submitted", "quotation_revised"].includes(o.status)
  ).length;
  const quotesSubmitted = oppList.filter(
    (o) => o.status === "quotation_submitted" || o.status === "quotation_revised"
  ).length;

  /* ── Auth guard ───────────────────────────────────────────────────── */

  if (ready && !token) {
    return (
      <SupplierShell>
        <p className="text-slate-400">{common("signInRequired")}</p>
      </SupplierShell>
    );
  }

  return (
    <SupplierShell>
      <div className="space-y-8">
        {/* ═══════ HERO ═════════════════════════════════════════════════ */}
        <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-white">
              {t("heroGreeting")}
            </h1>
            <p className="mt-1 text-slate-400">{t("heroSubtitle")}</p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Link href={supplierRoutes.opportunities}>
              <Button className="text-base px-6 py-3">{t("viewOpportunities")}</Button>
            </Link>
            {profile.data && profileCompleteness(profile.data) < 80 && (
              <Link href={supplierRoutes.home + "/profile"}>
                <Button variant="outline">{t("completeProfile")}</Button>
              </Link>
            )}
          </div>
        </div>

        {/* ═══════ ATTENTION / OPPORTUNITIES REQUIRING ACTION ═════════ */}
        {opportunities.isSuccess && attentionOpps.length > 0 && (
          <section>
            <h2 className="mb-3 text-sm font-semibold tracking-wider text-amber-400 uppercase">
              {t("attentionTitle")}
            </h2>
            <div className="space-y-3">
              {attentionOpps.map((opp) => {
                const days = daysUntil(opp.deadline_at);
                return (
                  <div
                    key={opp.id}
                    className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 rounded-xl border border-amber-900/30 bg-amber-950/10 p-4"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-white">{opp.rfq_title}</p>
                      <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-400">
                        {opp.category && <span>{opp.category}</span>}
                        {days !== null && days > 0 && (
                          <span className="text-amber-300">
                            {t("deadlineLabel")}: {days} {t("daysLabel")}
                          </span>
                        )}
                      </div>
                    </div>
                    <Link href={supplierRoutes.opportunity(opp.id)}>
                      <Button variant="outline" className="whitespace-nowrap">
                        {t("reviewOpportunity")}
                      </Button>
                    </Link>
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* ═══════ KPI STRIP ═══════════════════════════════════════════ */}
        <section>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            <KpiCard label={t("kpiNewOpportunities")} value={newOpps} loading={opportunities.isPending} />
            <KpiCard label={t("kpiActiveOpportunities")} value={activeOpps} loading={opportunities.isPending} />
            <KpiCard label={t("kpiQuotesSubmitted")} value={quotesSubmitted} loading={opportunities.isPending} />
          </div>
        </section>

        {/* ═══════ MEMBERSHIP CARD ═════════════════════════════════════ */}
        <section>
          <MembershipCard
            membership={membership.data}
            loading={membership.isPending}
            error={membership.isError ? membership.error : null}
            onRetry={() => membership.refetch()}
          />
        </section>

        {/* ═══════ OPPORTUNITY PIPELINE ════════════════════════════════ */}
        <section>
          <h2 className="mb-3 text-lg font-semibold text-white">{t("pipelineTitle")}</h2>

          {opportunities.isError ? (
            <Card className="space-y-2">
              <p className="text-sm text-red-400">{t("errorLoadOpportunities")}</p>
              <button
                type="button"
                onClick={() => opportunities.refetch()}
                className="text-sm text-orange-400 hover:text-orange-300"
              >
                {t("tryAgain")}
              </button>
            </Card>
          ) : opportunities.isPending ? (
            <div className="space-y-2">
              {[0, 1, 2].map((i) => (
                <div key={i} className="h-16 animate-pulse rounded-xl bg-slate-800" />
              ))}
            </div>
          ) : oppList.length === 0 ? (
            <Card className="text-center py-8">
              <p className="text-slate-300">{t("pipelineEmpty")}</p>
              <p className="mt-1 text-sm text-slate-500">{t("pipelineEmptyBody")}</p>
              {(!membership.data?.has_active_membership) && (
                <div className="mt-4">
                  <p className="text-xs text-slate-500">
                    {t("membershipRequired")}
                  </p>
                </div>
              )}
            </Card>
          ) : (
            <div className="space-y-2">
              {oppList.map((opp) => (
                <Link
                  key={opp.id}
                  href={supplierRoutes.opportunity(opp.id)}
                  className="block rounded-xl border border-slate-800 p-4 hover:border-orange-700 transition-colors"
                >
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                    <div className="min-w-0">
                      <p className="font-medium text-white">{opp.rfq_title}</p>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {opp.category && `${opp.category} · `}
                      {t(pipelineLabelKey(opp.status))}
                      </p>
                    </div>
                    <Badge tone={statusBadgeTone(opp.status)}>
                      {t(pipelineLabelKey(opp.status))}
                    </Badge>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </section>

        {/* ═══════ FACTORY PROFILE COMPLETENESS ═══════════════════════ */}
        {profile.data && (
          <section>
            <Card className="space-y-3">
              <h3 className="text-sm font-semibold tracking-wider text-slate-500 uppercase">
                {t("profileTitle")}
              </h3>
              <div className="flex items-center gap-3">
                <div className="flex-1 h-2 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-orange-500 transition-all"
                    style={{ width: `${profileCompleteness(profile.data)}%` }}
                  />
                </div>
                <span className="text-sm text-slate-300">
                  {profileCompleteness(profile.data)}% {t("profileComplete")}
                </span>
              </div>
              {profileCompleteness(profile.data) < 100 && (
                <>
                  <p className="text-sm text-slate-400">{t("profileIncompleteBody")}</p>
                  <Link href={supplierRoutes.home + "/profile"}>
                    <Button variant="outline">{t("profileCompleteCta")}</Button>
                  </Link>
                </>
              )}
            </Card>
          </section>
        )}
      </div>
    </SupplierShell>
  );
}

/* ================================================================== */
/*  Page boundary                                                      */
/* ================================================================== */

export default function SupplierDashboardBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <SupplierDashboard />
    </ClientOnly>
  );
}
