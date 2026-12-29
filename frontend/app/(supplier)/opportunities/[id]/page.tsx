"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { Fragment, Suspense, useState } from "react";
import { SupplierShell } from "@/components/supplier-shell";
import { Button } from "@/components/ui/button";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Card } from "@/components/ui/card";
import { apiFetch, isAPIError } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams, useRouter } from "next/navigation";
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

type OpportunityDetail = {
  id: string;
  rfq_id: string;
  rfq_title: string;
  status: OpportunityStatus;
  match_score: number;
  dispatched_at: string;
  category?: string | null;
  key_spec_details?: string | null;
  match_reasons: string[];
  rfq_category?: string | null;
  rfq_key_specs?: Record<string, unknown> | null;
  quotations: OpportunityQuotation[];
};

type OpportunityQuotation = {
  id: string;
  amount: number;
  currency: string;
  lead_time_days?: number | null;
  validity_days?: number | null;
  notes?: string | null;
  commercial_terms?: string | null;
  quotation_date?: string | null;
  created_at: string;
  version?: number | null;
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
/*  Quotation submission form                                          */
/* ================================================================== */

type QuotationFormState = {
  amount: string;
  currency: string;
  lead_time_days: string;
  moq: string;
  notes: string;
};

const EMPTY_QUOTATION_FORM: QuotationFormState = {
  amount: "",
  currency: "USD",
  lead_time_days: "",
  moq: "",
  notes: "",
};

const selectClass =
  "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

function QuotationSubmissionForm({
  opportunityId,
  token,
  onSuccess,
}: {
  opportunityId: string;
  token: string;
  onSuccess: () => void;
}) {
  const qc = useQueryClient();
  const t = useTranslations("supplier");
  const [form, setForm] = useState<QuotationFormState>(EMPTY_QUOTATION_FORM);
  const [validationError, setValidationError] = useState<string | null>(null);

  const submitMutation = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch(`${BASE}/opportunities/${opportunityId}/quotation`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "detail", opportunityId] });
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "list"] });
      setForm(EMPTY_QUOTATION_FORM);
      onSuccess();
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setValidationError(null);

    const amountNum = parseFloat(form.amount);
    if (!form.amount || isNaN(amountNum) || amountNum <= 0) {
      setValidationError(t("amountValidation"));
      return;
    }

    const body: Record<string, unknown> = {
      amount: amountNum,
      currency: form.currency || "USD",
      quotation_date: new Date().toISOString().split("T")[0],
    };
    if (form.lead_time_days) body.lead_time_days = parseInt(form.lead_time_days, 10);
    const noteParts = [
      form.moq.trim() ? `MOQ: ${form.moq.trim()}` : "",
      form.notes.trim(),
    ].filter(Boolean);
    if (noteParts.length) body.notes = noteParts.join("\n");

    submitMutation.mutate(body);
  }

  function setField(key: keyof QuotationFormState, value: string) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div>
        <h4 className="text-lg font-semibold text-white">{t("quoteThisDispatch")}</h4>
        <p className="mt-1 text-sm text-slate-400">{t("quoteThisDispatchBody")}</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <Label>{t("amountRequired")}</Label>
          <Input
            type="number"
            step="0.01"
            min="0.01"
            placeholder="0.00"
            value={form.amount}
            onChange={(e) => setField("amount", e.target.value)}
          />
        </div>
        <div>
          <Label>{t("currency")}</Label>
          <select
            value={form.currency}
            onChange={(e) => setField("currency", e.target.value)}
            className={selectClass}
          >
            <option value="USD">USD</option>
            <option value="EUR">EUR</option>
            <option value="CNY">CNY</option>
            <option value="JPY">JPY</option>
            <option value="GBP">GBP</option>
          </select>
        </div>
        <div>
          <Label>{t("leadTimeDays")}</Label>
          <Input
            type="number"
            min="1"
            placeholder={t("leadTimePlaceholder")}
            value={form.lead_time_days}
            onChange={(e) => setField("lead_time_days", e.target.value)}
          />
        </div>
        <div>
          <Label>{t("moq")}</Label>
          <Input
            type="number"
            min="1"
            placeholder="MOQ"
            value={form.moq}
            onChange={(e) => setField("moq", e.target.value)}
          />
        </div>
      </div>

      <div>
        <Label>{t("notes")}</Label>
        <Textarea
          rows={3}
          placeholder={t("notesPlaceholder")}
          value={form.notes}
          onChange={(e) => setField("notes", e.target.value)}
        />
      </div>

      {validationError && <p className="text-sm text-red-400">{validationError}</p>}
      {submitMutation.isError && <MutationError error={submitMutation.error} />}

      <Button type="submit" disabled={submitMutation.isPending}>
        {submitMutation.isPending ? t("submitting") : t("submitQuote")}
      </Button>
    </form>
  );
}

/* ================================================================== */
/*  Decline form                                                       */
/* ================================================================== */

function DeclineForm({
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
  const qc = useQueryClient();
  const t = useTranslations("supplier");
  const common = useTranslations("common");
  const [reason, setReason] = useState("");

  const declineMutation = useMutation({
    mutationFn: (body: { reason?: string }) =>
      apiFetch(`${BASE}/opportunities/${opportunityId}/decline`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "detail", opportunityId] });
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "list"] });
      onSuccess();
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    declineMutation.mutate(reason ? { reason } : {});
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <p className="text-sm text-slate-300">{t("declineReasonPrompt")}</p>
      <Textarea
        rows={3}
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
/*  Main detail page inner component                                   */
/* ================================================================== */

function OpportunityDetailInner() {
  const { token, ready } = useAuthToken();
  const t = useTranslations("supplier");
  const common = useTranslations("common");
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const opportunityId = params.id;

  const qc = useQueryClient();
  const [showDeclineForm, setShowDeclineForm] = useState(false);
  const [quotationSuccess, setQuotationSuccess] = useState(false);

  const detail = useQuery({
    queryKey: ["supplier-opportunities", "detail", opportunityId],
    enabled: ready && !!token && !!opportunityId,
    queryFn: () =>
      apiFetch<{ data: OpportunityDetail }>(`${BASE}/opportunities/${opportunityId}`, {
        token: token || "",
      }).then((r) => r.data),
  });

  const acceptMutation = useMutation({
    mutationFn: () =>
      apiFetch(`${BASE}/opportunities/${opportunityId}/accept`, {
        method: "POST",
        token: token || "",
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "detail", opportunityId] });
      qc.invalidateQueries({ queryKey: ["supplier-opportunities", "list"] });
    },
  });

  if (!ready || !token) {
    return (
      <SupplierShell>
        <p className="text-slate-400">{common("loading")}</p>
      </SupplierShell>
    );
  }

  if (detail.isLoading) {
    return (
      <SupplierShell>
        <div className="py-12 text-center text-sm text-slate-400">
          {t("loadingDetails")}
        </div>
      </SupplierShell>
    );
  }

  if (detail.isError || !detail.data) {
    return (
      <SupplierShell>
        <div className="space-y-4">
          <Button variant="ghost" onClick={() => router.push("/opportunities")}>
            ← {t("backToOpportunities")}
          </Button>
          <div className="rounded-lg border border-red-900/50 bg-red-950/20 p-4">
            <p className="text-sm text-red-400">
              {isAPIError(detail.error)
                ? detail.error.message
                : t("loadDetailsFailed")}
            </p>
          </div>
        </div>
      </SupplierShell>
    );
  }

  const opp = detail.data;
  const canAcceptDecline = opp.status === "assigned" || opp.status === "viewed";
  const canSubmitQuotation = opp.status === "accepted" || opp.status === "quotation_submitted";

  return (
    <SupplierShell>
      <div className="space-y-6">
        {/* Back button */}
        <Button variant="ghost" onClick={() => router.push("/opportunities")}>
            ← {t("backToOpportunities")}
        </Button>

        {/* Header */}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-white">{opp.rfq_title}</h1>
            <div className="mt-2 flex flex-wrap items-center gap-3">
              <OpportunityStatusBadge status={opp.status} />
              <MatchScoreBar score={opp.match_score} />
            </div>
          </div>
          <span className="text-sm text-slate-500">
            {t("dispatched", { date: opp.dispatched_at ? new Date(opp.dispatched_at).toLocaleDateString() : "—" })}
          </span>
        </div>

        {/* RFQ details section */}
        <Card>
          <h3 className="mb-3 text-sm font-semibold text-slate-200">{t("rfqInformation")}</h3>
          <dl className="grid gap-2 sm:grid-cols-2">
            {opp.rfq_category && (
              <>
                <dt className="text-xs text-slate-500">{t("category")}</dt>
                <dd className="text-sm text-slate-200">{opp.rfq_category}</dd>
              </>
            )}
            {opp.key_spec_details && (
              <>
                <dt className="text-xs text-slate-500">{t("keySpecifications")}</dt>
                <dd className="text-sm text-slate-200">{opp.key_spec_details}</dd>
              </>
            )}
            {opp.rfq_key_specs &&
              Object.entries(opp.rfq_key_specs).map(([key, value]) => (
                <Fragment key={key}>
                  <dt className="text-xs text-slate-500">{key.replace(/_/g, " ")}</dt>
                  <dd className="text-sm text-slate-200">{String(value)}</dd>
                </Fragment>
              ))}
          </dl>
        </Card>

        {/* Match reasons */}
        {opp.match_reasons && opp.match_reasons.length > 0 && (
          <Card>
            <h3 className="mb-3 text-sm font-semibold text-slate-200">{t("matchReasons")}</h3>
            <ul className="space-y-1.5">
              {opp.match_reasons.map((reason, i) => (
                <li key={i} className="flex items-start gap-2 text-sm text-slate-300">
                  <span className="mt-0.5 text-orange-500">&bull;</span>
                  {reason}
                </li>
              ))}
            </ul>
          </Card>
        )}

        {/* Accept / Decline actions */}
        {canAcceptDecline && !showDeclineForm && (
          <div className="flex gap-3">
            <Button
              onClick={() => acceptMutation.mutate()}
              disabled={acceptMutation.isPending}
            >
              {acceptMutation.isPending ? t("accepting") : t("acceptOpportunity")}
            </Button>
            <Button variant="danger" onClick={() => setShowDeclineForm(true)}>
              {t("decline")}
            </Button>
            {acceptMutation.isError && <MutationError error={acceptMutation.error} />}
          </div>
        )}

        {/* Decline form */}
        {showDeclineForm && (
          <Card>
            <DeclineForm
              opportunityId={opportunityId}
              token={token}
              onCancel={() => setShowDeclineForm(false)}
              onSuccess={() => setShowDeclineForm(false)}
            />
          </Card>
        )}

        {/* Quotation success message */}
        {quotationSuccess && (
          <div className="rounded-lg border border-emerald-900/50 bg-emerald-950/20 p-4">
            <p className="text-sm text-emerald-300">
              {t("quoteSubmittedSuccess")}{" "}
              <button
                onClick={() => router.push("/opportunities")}
                className="text-orange-400 underline hover:text-orange-300"
              >
                {t("returnToList")}
              </button>
            </p>
          </div>
        )}

        {/* Quotation history */}
        {opp.quotations && opp.quotations.length > 0 && (
          <Card>
            <h3 className="mb-3 text-sm font-semibold text-slate-200">
              {t("quotationHistory", { count: opp.quotations.length })}
            </h3>
            <div className="overflow-x-auto rounded-lg border border-slate-800">
              <table className="w-full min-w-[480px] text-left text-sm">
                <thead className="border-b border-slate-800 bg-slate-900/60">
                  <tr>
                    <th className="whitespace-nowrap px-4 py-3 font-medium text-slate-400">{t("colVersion")}</th>
                    <th className="whitespace-nowrap px-4 py-3 font-medium text-slate-400">{t("colAmount")}</th>
                    <th className="whitespace-nowrap px-4 py-3 font-medium text-slate-400">{t("colLeadTime")}</th>
                    <th className="whitespace-nowrap px-4 py-3 font-medium text-slate-400">{t("colValidity")}</th>
                    <th className="whitespace-nowrap px-4 py-3 font-medium text-slate-400">{t("colDate")}</th>
                  </tr>
                </thead>
                <tbody>
                  {opp.quotations.map((q, i) => (
                    <tr key={q.id} className="border-b border-slate-800">
                      <td className="px-4 py-3 text-slate-300">
                        {q.version ?? opp.quotations.length - i}
                      </td>
                      <td className="px-4 py-3 text-slate-200">
                        {q.currency} {q.amount.toLocaleString()}
                      </td>
                      <td className="px-4 py-3 text-slate-300">
                        {q.lead_time_days ? t("daysShort", { days: q.lead_time_days }) : "—"}
                      </td>
                      <td className="px-4 py-3 text-slate-300">
                        {q.validity_days ? t("daysShort", { days: q.validity_days }) : "—"}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-slate-400">
                        {q.quotation_date
                          ? new Date(q.quotation_date).toLocaleDateString()
                          : q.created_at
                            ? new Date(q.created_at).toLocaleDateString()
                            : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}

        {/* Quotation submission form */}
        {canSubmitQuotation && !quotationSuccess && (
          <Card>
            <QuotationSubmissionForm
              opportunityId={opportunityId}
              token={token}
              onSuccess={() => setQuotationSuccess(true)}
            />
          </Card>
        )}
      </div>
    </SupplierShell>
  );
}

/* ================================================================== */
/*  Page boundary (SSR-safe wrapper)                                   */
/* ================================================================== */

function OpportunityDetailPage() {
  const common = useTranslations("common");
  return (
    <Suspense
      fallback={
        <SupplierShell>
          <p className="text-slate-400">{common("loading")}</p>
        </SupplierShell>
      }
    >
      <OpportunityDetailInner />
    </Suspense>
  );
}

export default function OpportunityDetailPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <OpportunityDetailPage />
    </ClientOnly>
  );
}
