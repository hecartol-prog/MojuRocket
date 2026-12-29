"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { Suspense, useState } from "react";
import { SupplierShell } from "@/components/supplier-shell";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Card } from "@/components/ui/card";
import { apiFetch, isAPIError } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";

/* ================================================================== */
/*  Types                                                              */
/* ================================================================== */

type OpportunityStatus =
  | "assigned"
  | "viewed"
  | "accepted"
  | "quotation_submitted"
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
};

/* ================================================================== */
/*  Constants                                                          */
/* ================================================================== */

const BASE = "/api/v1/supplier";

const OPP_STATUS_COLORS: Record<OpportunityStatus, string> = {
  assigned: "bg-blue-900/60 text-blue-300",
  viewed: "bg-purple-900/60 text-purple-300",
  accepted: "bg-green-900/60 text-green-300",
  quotation_submitted: "bg-emerald-900/60 text-emerald-300",
  declined: "bg-red-900/60 text-red-300",
  expired: "bg-slate-700 text-slate-400",
};

function opportunityStatusKey(status: OpportunityStatus): "statusAssigned" | "statusViewed" | "statusAccepted" | "statusQuotationSubmitted" | "statusDeclined" | "statusExpired" {
  switch (status) {
    case "assigned":
      return "statusAssigned";
    case "viewed":
      return "statusViewed";
    case "accepted":
      return "statusAccepted";
    case "quotation_submitted":
      return "statusQuotationSubmitted";
    case "declined":
      return "statusDeclined";
    case "expired":
      return "statusExpired";
    default:
      return "statusAssigned";
  }
}

/* ================================================================== */
/*  Helpers                                                            */
/* ================================================================== */

function OpportunityStatusBadge({ status }: { status: OpportunityStatus }) {
  const t = useTranslations("supplier");
  const cls = OPP_STATUS_COLORS[status] || "bg-slate-700 text-slate-400";
  return (
    <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${cls}`}>
      {t(opportunityStatusKey(status))}
    </span>
  );
}

function MatchScoreBar({ score }: { score: number }) {
  const pct = Math.round(score * 100);
  const barColor = pct >= 80 ? "bg-green-500" : pct >= 60 ? "bg-amber-500" : "bg-slate-500";
  return (
    <div className="flex items-center gap-2">
      <div className="h-2 w-20 overflow-hidden rounded-full bg-slate-800">
        <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-slate-400">{pct}%</span>
    </div>
  );
}

function MutationError({ error }: { error: unknown }) {
  const msg = isAPIError(error) ? error.message : String(error);
  return <p className="mt-2 text-sm text-red-400">{msg}</p>;
}

/* ================================================================== */
/*  Decline inline form                                                */
/* ================================================================== */

function DeclineInlineForm({
  opportunityId,
  token,
  onCancel,
  onSuccess,
}: {
  opportunityId: string;
  token: string;
  onCancel: () => void;
  onSuccess: () => void;
}) {
  const t = useTranslations("supplier");
  const common = useTranslations("common");
  const qc = useQueryClient();
  const [reason, setReason] = useState("");

  const declineMutation = useMutation({
    mutationFn: (body: { reason?: string }) =>
      apiFetch(`${BASE}/opportunities/${opportunityId}/decline`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "list"] });
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "count"] });
      onSuccess();
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    declineMutation.mutate(reason ? { reason } : {});
  }

  return (
    <form onSubmit={handleSubmit} className="mt-3 space-y-3 rounded-lg border border-red-900/40 bg-red-950/10 p-3">
      <p className="text-sm text-slate-300">{t("declineReasonPrompt")}</p>
      <Textarea
        rows={2}
        placeholder={t("declineReasonPlaceholder")}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
      />
      {declineMutation.isError && <MutationError error={declineMutation.error} />}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="danger" disabled={declineMutation.isPending}>
          {declineMutation.isPending ? t("declining") : t("confirmDecline")}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          {common("cancel")}
        </Button>
      </div>
    </form>
  );
}

/* ================================================================== */
/*  Opportunity card                                                   */
/* ================================================================== */

function OpportunityCard({
  opp,
  token,
}: {
  opp: Opportunity;
  token: string;
}) {
  const router = useRouter();
  const t = useTranslations("supplier");
  const qc = useQueryClient();
  const [showDecline, setShowDecline] = useState(false);

  const acceptMutation = useMutation({
    mutationFn: () =>
      apiFetch(`${BASE}/opportunities/${opp.id}/accept`, {
        method: "POST",
        token,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "list"] });
    },
  });

  const canAccept = opp.status === "assigned" || opp.status === "viewed";
  const canDecline = opp.status === "assigned" || opp.status === "viewed";

  return (
    <Card className="space-y-3">
      {/* Header row */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-base font-semibold text-white">{opp.rfq_title}</h3>
          {opp.category && (
            <p className="mt-0.5 text-xs text-slate-500">{opp.category}</p>
          )}
        </div>
        <OpportunityStatusBadge status={opp.status} />
      </div>

      {/* Match score */}
      <div className="flex items-center gap-3">
        <span className="text-xs text-slate-500">{t("matchLabel")}:</span>
        <MatchScoreBar score={opp.match_score} />
      </div>

      {/* Key specs snippet */}
      {opp.key_spec_details && (
        <p className="line-clamp-2 text-sm text-slate-400">{opp.key_spec_details}</p>
      )}

      {/* Dispatched date */}
      <p className="text-xs text-slate-500">
        {t("dispatched", { date: opp.dispatched_at ? new Date(opp.dispatched_at).toLocaleDateString() : "—" })}
      </p>

      {/* Action buttons */}
      {!showDecline && (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => router.push(`/opportunities/${opp.id}`)}>
            {t("viewRfq")}
          </Button>
          {canAccept && (
            <Button
              onClick={() => acceptMutation.mutate()}
              disabled={acceptMutation.isPending}
            >
              {acceptMutation.isPending ? t("accepting") : t("accept")}
            </Button>
          )}
          {canDecline && (
            <Button variant="danger" onClick={() => setShowDecline(true)}>
              {t("decline")}
            </Button>
          )}
          {acceptMutation.isError && <MutationError error={acceptMutation.error} />}
        </div>
      )}

      {/* Decline form */}
      {showDecline && (
        <DeclineInlineForm
          opportunityId={opp.id}
          token={token}
          onCancel={() => setShowDecline(false)}
          onSuccess={() => setShowDecline(false)}
        />
      )}
    </Card>
  );
}

/* ================================================================== */
/*  Main page inner component                                          */
/* ================================================================== */

function OpportunitiesListInner() {
  const { token, ready } = useAuthToken();
  const t = useTranslations("supplier");
  const common = useTranslations("common");
  const quotesOnly = useSearchParams().get("view") === "quotes";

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
      apiFetch<{ data: { total: number } }>(`${BASE}/opportunities/count`, { token: token || "" }).then(
        (r) => r.data?.total ?? 0,
      ),
  });

  if (!ready || !token) {
    return (
      <SupplierShell>
        <p className="text-slate-400">{common("loading")}</p>
      </SupplierShell>
    );
  }
  const visibleOpportunities = (opportunities.data || []).filter(
    (opportunity) => !quotesOnly || opportunity.status === "quotation_submitted",
  );

  return (
    <SupplierShell>
      <div className="space-y-6">
        {/* Page heading */}
        <div>
          <h1 className="text-2xl font-semibold text-white">{quotesOnly ? t("myQuotesTitle") : t("opportunitiesTitle")}</h1>
          <p className="mt-1 text-sm text-slate-400">
            {quotesOnly ? t("myQuotesSubtitle") : t("opportunitiesSubtitle")}
          </p>
        </div>

        {/* Membership info */}
        <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/70 px-4 py-3">
          <span className="text-sm font-medium text-slate-200">
            {t("qualifiedCount", { count: opportunityCount.isLoading ? "…" : opportunityCount.data ?? 0, target: 10 })}
          </span>
        </div>

        {/* Loading state */}
        {opportunities.isLoading && (
          <div className="py-12 text-center text-sm text-slate-400">
            {t("loadingOpportunities")}
          </div>
        )}

        {/* Error state */}
        {opportunities.isError && (
          <div className="rounded-lg border border-red-900/50 bg-red-950/20 p-4">
            <p className="text-sm text-red-400">
              {isAPIError(opportunities.error)
                ? opportunities.error.message
                : t("loadOpportunitiesFailed")}
            </p>
          </div>
        )}

        {/* Empty state */}
        {opportunities.data && visibleOpportunities.length === 0 && (
          <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-8 text-center">
            <p className="text-sm text-slate-400">{quotesOnly ? t("emptyQuotes") : t("emptyOpportunities")}</p>
            <p className="mt-1 text-xs text-slate-500">
              {t("emptyHint")}
            </p>
          </div>
        )}

        {/* Card list */}
        {visibleOpportunities.length > 0 && (
          <div className="grid gap-4 lg:grid-cols-2">
            {visibleOpportunities.map((opp) => (
              <OpportunityCard key={opp.id} opp={opp} token={token} />
            ))}
          </div>
        )}
      </div>
    </SupplierShell>
  );
}

/* ================================================================== */
/*  Page boundary (SSR-safe wrapper)                                   */
/* ================================================================== */

function OpportunitiesListPage() {
  const common = useTranslations("common");
  return (
    <Suspense
      fallback={
        <SupplierShell>
          <p className="text-slate-400">{common("loading")}</p>
        </SupplierShell>
      }
    >
      <OpportunitiesListInner />
    </Suspense>
  );
}

export default function OpportunitiesListPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <OpportunitiesListPage />
    </ClientOnly>
  );
}
