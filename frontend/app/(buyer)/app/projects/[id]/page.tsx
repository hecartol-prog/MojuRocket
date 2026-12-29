"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { AppShell } from "@/components/app-shell";
import { QueryStatus } from "@/components/query-status";
import { TermHint } from "@/components/term-hint";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { apiFetch, safeErrorMessage } from "@/lib/api";
import { buyerFactoryLabel } from "@/lib/display-names";
import { isDisclosureUnlocked } from "@/lib/disclosure";
import { formatMoney } from "@/lib/format";
import {
  attentionVerifyFields,
  groupFieldsByProvenance,
  hasLittleExtractedInformation,
  summaryFoundFields,
  UNDERSTOOD_SUMMARY_FIELDS,
} from "@/lib/rfq-provenance";
import { customerFacingStatus } from "@/lib/status";
import { cn } from "@/lib/utils";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import { useMemo, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";

type ComparisonRow = {
  name: string;
  mold_price?: number | null;
  position: string;
  note: string;
  exclusions?: string[];
  currency?: string;
  original_currency?: string;
  quotation_scenario_id?: string | null;
  not_quoted?: boolean;
};

type QuotationScenario = {
  id: string;
  scenario_code: string;
  name: string;
  overrides: Record<string, unknown>;
  sort_order: number;
  status: string;
};

type CostRow = {
  estimate_type: string;
  low_amount: number;
  target_amount: number;
  high_amount: number;
  confidence: number;
  cost_drivers: string[];
  assumptions: string[];
  missing_information: string[];
  red_flags: string[];
  disclaimer?: string;
  quotation_scenario_id?: string | null;
  scenario_code?: string;
  scenario_name?: string;
};

type EngineeringLedgerRow = {
  component_id: string;
  category: string;
  description: string;
  applicability?: string;
  not_applicable_reason?: string;
  quantity?: string | null;
  unit?: string;
  unit_rate?: string | null;
  extended_amount?: string | null;
  currency?: string;
  input_status?: string;
  amount_status?: string;
  explanation?: string | null;
  status?: string;
};

type EngineeringEstimate = {
  revision: number;
  engine_version: string;
  eligibility: "CALCULABLE" | "PROVISIONAL" | "INSUFFICIENT DATA";
  eligibility_reasons: string[];
  currency: string;
  total_amount: string | null;
  created_at: string;
  calculation_snapshot: {
    ledger: EngineeringLedgerRow[];
    missing_data: string[];
  };
};

type AnalysisError = {
  code?: string;
  stage?: string;
  message_customer?: string;
  message_customer_key?: string;
  at?: string;
  attempt?: number;
  file_name?: string;
  message_internal?: string;
  model?: string;
};

type Bundle = {
  project: { id: string; title: string; status: string; analysis_error?: AnalysisError | null };
  files: Array<{ file_name: string; extraction_status?: string; has_extracted_text?: boolean; cad_status?: string | null }>;
  specification: { spec: Record<string, unknown>; status: string; field_provenance?: Record<string, { extraction_method?: string }> } | null;
  analysis: {
    missing_information?: { missing_fields?: string[]; questions_for_buyer?: string[] };
    complexity?: { label?: string };
    used_mock?: boolean;
    procurement_guidance?: {
      field_conflicts?: Array<{ field: string; extracted: unknown; buyer: unknown; resolution?: string }>;
      completeness?: { level?: string; score?: number; missing_high_impact?: string[]; recommend_before_cost?: boolean };
    };
  } | null;
  analysis_error?: AnalysisError | null;
  cost: CostRow | null;
  costs?: CostRow[];
  quotation_scenarios?: QuotationScenario[];
  matches: Array<{
    id: string;
    supplier_id: string;
    total_score: number;
    identity_revealed: boolean;
    company_name?: string;
    display_name?: string;
    name_kind?: string;
    mask_label: string;
    verification_status: string;
    assessment_label?: string;
    data_provenance?: string;
    price_positioning: string;
    location_city?: string;
    contact_email?: string;
    selected_for_rfq?: boolean;
    match_reasons?: string[];
    unknowns?: string[];
  }>;
  quotes: Array<{
    supplier_id: string;
    supplier_name?: string;
    mold_price?: number | null;
    lead_time_days?: number;
    hot_runner?: string;
    excluded_operations?: string[];
    anomalies: Array<{ message: string }>;
    currency?: string;
    original_currency?: string;
    quotation_scenario_id?: string | null;
  }>;
  comparison: {
    disclaimer: string;
    reference?: { low: number; target: number; high: number };
    rows: ComparisonRow[];
    groups?: Array<{
      quotation_scenario_id?: string;
      scenario_code?: string;
      scenario_name?: string;
      reference?: { low: number; target: number; high: number; currency?: string };
      rows: ComparisonRow[];
    }>;
  } | null;
  recommendation: {
    payload: {
      recommended_name: string;
      recommended_reason: string;
      alternative_name: string;
      alternative_reason?: string;
      lowest_price_name: string;
      lowest_price_risk?: string;
      why_recommended?: string[];
      risk_flags?: Array<{ supplier: string; reason: string }>;
      negotiation_opportunities: string[];
      questions_for_buyer: string[];
      next_action: string;
      tradeoffs?: { notes?: string[] };
      scenario_groups?: Array<{ scenario_name?: string; recommended_name?: string; not_quoted?: boolean }>;
    };
  } | null;
};

const SPEC_FIELDS = [
  "part_name",
  "part_number",
  "plastic_material",
  "color",
  "annual_volume",
  "cavity_count",
  "cavity_requirement",
  "mold_steel",
  "mold_class",
  "mold_life",
  "mold_life_band",
  "mold_life_shots",
  "hot_runner",
  "runner_system",
  "hot_runner_brand",
  "slides",
  "lifters",
  "texture",
  "surface_finish",
  "mold_construction",
  "family_mold",
] as const;

const JOURNEY_STAGES = ["Requirements", "What we understood", "Reference cost", "Qualified manufacturers", "Quotes & decision"] as const;

function isSpecField(field: string): field is (typeof SPEC_FIELDS)[number] {
  return (SPEC_FIELDS as readonly string[]).includes(field);
}

function stepFor(status: string) {
  if (["draft", "uploaded", "extracting"].includes(status)) return 0;
  if (["pending_review", "specs_approved"].includes(status)) return 1;
  if (status === "cost_ready") return 2;
  if (["matching", "discovery_unlocked"].includes(status)) return 3;
  if (["rfq_dispatched", "quotes_received", "normalized", "recommended", "completed"].includes(status)) return 4;
  return 0;
}

function ProjectPage() {
  const params = useParams<{ id: string }>();
  const { token, ready } = useAuthToken();
  const qc = useQueryClient();
  const [edits, setEdits] = useState<Record<string, string>>({});
  const locale = useLocale();
  const t = useTranslations("rfq");
  const specT = useTranslations("specification");
  const wizardT = useTranslations("wizard");
  const wizardOptionsT = useTranslations("wizard.options");
  const costT = useTranslations("cost");
  const suppliersT = useTranslations("suppliers");
  const quotesT = useTranslations("quotes");
  const recT = useTranslations("recommendation");
  const serviceT = useTranslations("service");
  const reportsT = useTranslations("reports");
  const comparisonT = useTranslations("comparison");
  const cadT = useTranslations("cad");
  const disclosureT = useTranslations("disclosure");
  const common = useTranslations("common");
  const money = (value: number | null | undefined, currency = "USD") => formatMoney(value, locale, currency);

  const bundle = useQuery({
    queryKey: ["project", params.id, token, locale],
    enabled: ready && !!token,
    queryFn: () => apiFetch<Bundle>(`/api/v1/projects/${params.id}`, { token: token || undefined }),
    refetchInterval: (query) => (query.state.data?.project.status === "extracting" ? 2000 : false),
  });

  const engineeringEstimateQuery = useQuery({
    queryKey: ["engineering-cost", params.id, token],
    enabled: ready && !!token && !!params.id,
    queryFn: () =>
      apiFetch<{ estimate: EngineeringEstimate | null }>(
        `/api/v1/projects/${params.id}/engineering-cost`,
        { token: token || undefined },
      ),
  });

  const specification = bundle.data?.specification;
  const spec = specification?.spec || {};
  const provenanceGroups = useMemo(
    () => groupFieldsByProvenance(SPEC_FIELDS, specification?.spec || {}, specification?.field_provenance),
    [specification],
  );
  const foundSummary = useMemo(() => {
    const current = specification?.spec || {};
    const preferred = summaryFoundFields(UNDERSTOOD_SUMMARY_FIELDS, current, provenanceGroups);
    return preferred.length ? preferred : summaryFoundFields(SPEC_FIELDS, current, provenanceGroups);
  }, [specification, provenanceGroups]);
  const attentionFields = useMemo(
    () => attentionVerifyFields(provenanceGroups.verify, specification?.spec || {}).filter(isSpecField),
    [provenanceGroups.verify, specification],
  );
  const detailFields = useMemo(
    () => provenanceGroups.verify.filter((field) => !attentionFields.includes(field)),
    [attentionFields, provenanceGroups.verify],
  );
  const littleExtracted = hasLittleExtractedInformation(provenanceGroups);

  const saveScenarios = useMutation({
    mutationFn: (scenarios: Array<{ name: string; overrides: Record<string, unknown>; sort_order: number }>) =>
      apiFetch(`/api/v1/projects/${params.id}/quotation-scenarios`, {
        method: "PUT",
        token: token || undefined,
        body: JSON.stringify({ scenarios }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", params.id] }),
  });

  const approve = useMutation({
    mutationFn: async () => {
      const patch = Object.fromEntries(
        Object.entries(edits)
          .map(([key, value]) => [key, coerceSpecValue(key, value)])
          .filter(([key]) => SPEC_FIELDS.includes(key as (typeof SPEC_FIELDS)[number])),
      );
      if (Object.keys(patch).length) {
        await apiFetch(`/api/v1/projects/${params.id}/specification`, {
          method: "PATCH",
          token: token || undefined,
          body: JSON.stringify({ spec: patch }),
        });
      }
      await apiFetch(`/api/v1/projects/${params.id}/specification/approve`, { method: "POST", token: token || undefined });
      await apiFetch(`/api/v1/projects/${params.id}/cost`, { method: "POST", token: token || undefined });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", params.id] }),
  });

  const [showSourcingPopup, setShowSourcingPopup] = useState(false);

  const match = useMutation({
    mutationFn: () => apiFetch(`/api/v1/projects/${params.id}/matches`, { method: "POST", token: token || undefined }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["project", params.id] });
      setShowSourcingPopup(true);
      setTimeout(() => setShowSourcingPopup(false), 8000);
    },
  });

  // Phase 2: Buyer disclosure checkout (replaces legacy supplier_discovery/competitive_rfq)
  const disclosureQuery = useQuery({
    queryKey: ["disclosure", params.id],
    queryFn: () => apiFetch<{
      is_unlocked: boolean;
      fee_cents: number | null;
      reference_cost_cents: number | null;
      currency?: string;
      disclosure_bps?: number;
      min_applied?: boolean;
      max_applied?: boolean;
    }>(`/api/v1/projects/${params.id}/disclosure`, { token: token || undefined }),
    enabled: !!token && !!params.id,
  });

  const buyerProQuery = useQuery({
    queryKey: ["buyer-pro"],
    queryFn: () =>
      apiFetch<{ is_active: boolean; allowance?: { remaining?: number } }>(
        "/api/v1/buyer/pro",
        { token: token || undefined },
      ),
    enabled: !!token,
  });

  // Disclosure access is server-authoritative. Subscription state alone never reveals identity.
  const isUnlocked = isDisclosureUnlocked(disclosureQuery.data);

  const buyerProUnlock = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/projects/${params.id}/buyer-pro/unlock`, {
        method: "POST",
        token: token || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["project", params.id] });
      qc.invalidateQueries({ queryKey: ["disclosure", params.id] });
      qc.invalidateQueries({ queryKey: ["buyer-pro"] });
    },
  });

  const disclosureCheckout = useMutation({
    mutationFn: async () => {
      // Phase 2: Use disclosure checkout endpoint
      const result = await apiFetch<{ checkout?: { url?: string }; already_unlocked?: boolean }>(
        `/api/v1/projects/${params.id}/disclosure/checkout`,
        {
          method: "POST",
          token: token || undefined,
          body: JSON.stringify({ project_id: params.id, success_path: "/app/projects" }),
        },
      );
      if (result.already_unlocked) {
        qc.invalidateQueries({ queryKey: ["project", params.id] });
        qc.invalidateQueries({ queryKey: ["disclosure", params.id] });
        return;
      }
      if (result.checkout?.url) {
        window.location.assign(result.checkout.url);
      }
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["project", params.id] });
      qc.invalidateQueries({ queryKey: ["disclosure", params.id] });
    },
  });

  // Legacy competitive_rfq is retired in Year-1
  const competitive = useMutation({
    mutationFn: async () => {
      throw new Error("Competitive RFQ is retired. Use disclosure checkout instead.");
    },
  });

  const proceed = useMutation({
    mutationFn: () => apiFetch(`/api/v1/projects/${params.id}/proceed`, { method: "POST", token: token || undefined }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", params.id] }),
  });

  const retryAnalysis = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/projects/${params.id}/analyze`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({}),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", params.id] }),
  });

  async function downloadReport() {
    const blob = await apiFetch<Blob>(`/api/v1/projects/${params.id}/report.pdf`, { token: token || undefined });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = reportsT("downloadName");
    a.click();
  }

  const data = bundle.data;
  if (!data) {
    return (
      <AppShell>
        {ready && !token ? (
          <p className="text-slate-400">{common("signInRequired")}</p>
        ) : (
          <QueryStatus
            isError={bundle.isError}
            error={bundle.error instanceof Error ? bundle.error : null}
            onRetry={() => bundle.refetch()}
            loadingLabel={t("loadingProject")}
          />
        )}
      </AppShell>
    );
  }

  const current = stepFor(data.project.status);
  const analyzing = data.project.status === "extracting";
  const analysisFailed = data.project.status === "analysis_failed";
  const analysisError = data.analysis_error || data.project.analysis_error;

  return (
    <AppShell>
      <div className="mb-6 flex min-w-0 flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-xs uppercase tracking-widest text-orange-400">
            {t("injectionMold")} · <TermHint term="rfq" expand />
          </p>
          <h1 className="min-w-0 break-words text-2xl font-semibold text-white">{data.project.title}</h1>
        </div>
        <Badge>{serviceT(customerFacingStatus(data.project.status))}</Badge>
      </div>

      {analyzing ? <p className="mb-6 text-sm text-orange-300">{t("analyzing")}</p> : null}

      {analysisFailed ? (
        <Card className="mb-6 border-red-900/80">
          <h2 className="text-lg font-medium text-white">{t("analysisFailedTitle")}</h2>
          <p className="mt-2 text-sm text-slate-300">{analysisError?.message_customer || t("analysisFailedBody")}</p>
          {analysisError?.file_name ? (
            <p className="mt-2 text-sm text-slate-400">{t("analysisFailedFile", { filename: analysisError.file_name })}</p>
          ) : null}
          <div className="mt-4 flex flex-wrap gap-2">
            <Button onClick={() => retryAnalysis.mutate()} disabled={retryAnalysis.isPending}>
              {retryAnalysis.isPending ? t("starting") : t("tryAnalysisAgain")}
            </Button>
            <Button type="button" variant="outline" onClick={() => document.getElementById("rfq-review")?.scrollIntoView({ behavior: "smooth" })}>
              {t("reviewRfq")}
            </Button>
            <Button type="button" variant="outline" onClick={() => window.location.assign("/contact")}>
              {t("contactMuju")}
            </Button>
          </div>
          {retryAnalysis.isError ? <p className="mt-3 text-sm text-red-400">{t("analyzeStartFailed")}</p> : null}
        </Card>
      ) : null}

      <div className="mb-6 flex flex-wrap gap-2 text-xs">
        {JOURNEY_STAGES.map((label, i) => (
          <span
            key={label}
            className={
              i <= current
                ? "rounded-full bg-orange-950 px-2.5 py-1 text-orange-200"
                : "rounded-full bg-slate-900 px-2.5 py-1 text-slate-500"
            }
          >
            {i + 1}. {label}
          </span>
        ))}
      </div>

      <div className="grid min-w-0 gap-5">
        <Card id="rfq-review" className="min-w-0 overflow-hidden">
          <h2 className="text-lg font-medium text-white">{specT("understoodTitle")}</h2>
          <p className="mb-4 text-sm text-slate-400">{specT("understoodLead")}</p>
          {data.analysis?.used_mock ? (
            <div className="mb-4 rounded-md border border-amber-900/80 bg-amber-950/40 p-3">
              <p className="text-sm text-amber-300">{specT("mockWarning")}</p>
              <Button className="mt-3" onClick={() => retryAnalysis.mutate()} disabled={retryAnalysis.isPending || analyzing}>
                {retryAnalysis.isPending ? t("starting") : specT("rerunAiAnalysis")}
              </Button>
              {retryAnalysis.isError ? <p className="mt-2 text-sm text-red-400">{t("analyzeStartFailed")}</p> : null}
            </div>
          ) : null}

          {littleExtracted ? (
            <div className="mb-5 rounded-lg border border-slate-700 bg-slate-950/50 p-4">
              <h3 className="text-sm font-medium text-white">{specT("sparseTitle")}</h3>
              <p className="mt-2 text-sm text-slate-400">{specT("sparseBody")}</p>
              <div className="mt-3 flex flex-wrap gap-2">
                <Button onClick={() => retryAnalysis.mutate()} disabled={retryAnalysis.isPending || analyzing || analysisFailed}>
                  {retryAnalysis.isPending ? t("starting") : specT("rerunAiAnalysis")}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() =>
                    document.getElementById(detailFields.length ? "spec-details" : "spec-attention")?.scrollIntoView({ behavior: "smooth" })
                  }
                >
                  {wizardT("addDetails")}
                </Button>
              </div>
              {retryAnalysis.isError ? <p className="mt-2 text-sm text-red-400">{t("analyzeStartFailed")}</p> : null}
            </div>
          ) : foundSummary.length ? (
            <div className="mb-5 min-w-0">
              <h3 className="text-sm font-medium text-white">{specT("foundTitle")}</h3>
              <p className="mb-3 text-xs text-slate-500">{specT("foundHint")}</p>
              <dl className="grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2">
                {foundSummary.map((item) =>
                  isSpecField(item.field) ? (
                    <div
                      key={item.field}
                      className={cn(
                        "min-w-0 rounded-lg border px-3 py-2",
                        item.bucket === "inferred"
                          ? "border-dashed border-sky-800/80 bg-sky-950/20"
                          : "border-slate-700 bg-slate-950/50",
                      )}
                    >
                      <dt className="flex min-w-0 flex-wrap items-center gap-2 text-xs text-slate-500">
                        <span className="min-w-0 break-words">{specFieldLabel(specT, item.field)}</span>
                        <Badge tone={item.bucket === "inferred" ? "slate" : "green"}>{specT(`bucket.${item.bucket}`)}</Badge>
                      </dt>
                      <dd className="mt-1 break-words text-sm text-white">{stringify(spec[item.field], common)}</dd>
                    </div>
                  ) : null,
                )}
              </dl>
            </div>
          ) : null}

          {provenanceGroups.known.length ? (
            <div className="mb-5 min-w-0 rounded-lg border border-slate-700 bg-slate-950/40 p-4">
              <h3 className="text-sm font-medium text-slate-100">{specT("bucket.known")}</h3>
              <p className="mb-3 text-xs text-slate-500">{specT("bucketHint.known")}</p>
              <SpecFieldGrid fields={provenanceGroups.known} spec={spec} specT={specT} common={common} onChange={setEdits} />
            </div>
          ) : null}

          {provenanceGroups.inferred.length ? (
            <div className="mb-5 min-w-0 rounded-lg border border-dashed border-sky-800/80 bg-sky-950/20 p-4">
              <h3 className="text-sm font-medium text-sky-100">{specT("inferredTitle")}</h3>
              <p className="mb-3 text-xs text-slate-500">{specT("bucketHint.inferred")}</p>
              <SpecFieldGrid fields={provenanceGroups.inferred} spec={spec} specT={specT} common={common} onChange={setEdits} />
            </div>
          ) : null}

          {attentionFields.length ? (
            <div id="spec-attention" className="mb-5 min-w-0 rounded-lg border border-amber-700/70 bg-amber-950/30 p-4">
              <h3 className="text-sm font-medium text-amber-100">{specT("attentionTitle")}</h3>
              <p className="mb-3 text-xs text-amber-200/80">{specT("attentionHint")}</p>
              <SpecFieldGrid fields={attentionFields} spec={spec} specT={specT} common={common} onChange={setEdits} />
            </div>
          ) : littleExtracted ? null : (
            <div className="mb-5 rounded-lg border border-emerald-900/50 bg-emerald-950/20 p-4">
              <p className="text-sm text-emerald-200">{specT("noAttentionStatus")}</p>
            </div>
          )}

          {detailFields.length ? (
            <div id="spec-details" className="mb-5 min-w-0">
              <h3 className="text-sm font-medium text-white">{specT("detailsTitle")}</h3>
              <p className="mb-3 text-xs text-slate-500">{specT("body")}</p>
              <SpecFieldGrid fields={detailFields} spec={spec} specT={specT} common={common} onChange={setEdits} />
            </div>
          ) : null}

          <div className="mt-4 min-w-0">
            <Button
              className="w-full sm:w-auto"
              onClick={() => approve.mutate()}
              disabled={approve.isPending || analyzing || analysisFailed || !!data.cost || (data.costs && data.costs.length > 0)}
            >
              {approve.isPending ? t("starting") : !!data.cost || (data.costs && data.costs.length > 0) ? specT("approveCtaDone") : specT("approveCta")}
            </Button>
            <p className="mt-2 text-xs leading-relaxed text-slate-500">{specT("approveHint")}</p>
            {analyzing ? <p className="mt-2 text-xs text-slate-500">{t("analyzing")}</p> : null}
            {approve.isError ? (
              <p className="mt-3 text-sm text-red-400" role="alert">
                {safeErrorMessage(approve.error, specT("approveFailed"))}
              </p>
            ) : null}
          </div>
        </Card>

        {data.files?.length ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{t("documents")}</h2>
            <p className="mb-3 text-sm text-slate-400">{t("documentsBody")}</p>
            {data.files.map((f) => (
              <p key={f.file_name} className="min-w-0 break-words text-sm text-slate-300">
                {f.file_name}
                {f.has_extracted_text ? ` · ${t("contentExtracted")}` : ` · ${t("noTextExtracted")}`}
                {f.cad_status ? ` · ${t("cad")} ${cadLabel(cadT, f.cad_status)}` : ""}
              </p>
            ))}
          </Card>
        ) : null}

        {data.analysis?.procurement_guidance?.field_conflicts?.length ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{wizardT("conflictTitle")}</h2>
            <p className="mb-3 text-sm text-slate-400">{wizardT("conflictBody")}</p>
            {data.analysis.procurement_guidance.field_conflicts.map((conflict) => (
              <p key={conflict.field} className="text-sm text-slate-300">
                {wizardT("conflictField", { field: missingFieldLabel(specT, conflict.field) })} · {wizardT("conflictBuyer")}:{" "}
                {stringify(conflict.buyer, common)} · {wizardT("conflictExtracted")}: {stringify(conflict.extracted, common)}
              </p>
            ))}
          </Card>
        ) : null}

        {data.analysis?.procurement_guidance?.completeness ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{wizardT("completenessTitle")}</h2>
            <p className="text-sm text-slate-300">
              {completenessLevelLabel(wizardT, data.analysis.procurement_guidance.completeness.level)}
            </p>
            {data.analysis.procurement_guidance.completeness.recommend_before_cost ? (
              <p className="mt-2 text-sm text-amber-200">{wizardT("recommendLifeCavities")}</p>
            ) : null}
          </Card>
        ) : null}

        {data.quotation_scenarios?.length ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{wizardOptionsT("reviewTitle")}</h2>
            <p className="mb-3 text-sm text-slate-400">{wizardOptionsT("reviewHelp")}</p>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm text-slate-200">
                <thead className="text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="py-2 pr-3">{wizardOptionsT("colOption")}</th>
                    <th className="py-2 pr-3">{wizardOptionsT("colCavities")}</th>
                    <th className="py-2 pr-3">{wizardOptionsT("colRunner")}</th>
                    <th className="py-2 pr-3">{wizardOptionsT("colSteel")}</th>
                    <th className="py-2 pr-3">{wizardOptionsT("colLife")}</th>
                    {data.specification?.status !== "approved" ? <th className="py-2">{wizardOptionsT("remove")}</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {data.quotation_scenarios.map((scenario) => (
                    <tr key={scenario.id} className="border-t border-slate-800">
                      <td className="py-2 pr-3">{scenario.name}</td>
                      <td className="py-2 pr-3">{String(scenario.overrides.cavity_count ?? common("emDash"))}</td>
                      <td className="py-2 pr-3">{String(scenario.overrides.runner_system ?? common("emDash"))}</td>
                      <td className="py-2 pr-3">{String(scenario.overrides.mold_steel ?? scenario.overrides.steel_preference ?? common("emDash"))}</td>
                      <td className="py-2 pr-3">{String(scenario.overrides.mold_life_shots ?? scenario.overrides.mold_life ?? common("emDash"))}</td>
                      {data.specification?.status !== "approved" ? (
                        <td className="py-2">
                          <Button
                            variant="ghost"
                            onClick={() =>
                              saveScenarios.mutate(
                                data.quotation_scenarios!
                                  .filter((item) => item.id !== scenario.id)
                                  .map((item, index) => ({ name: item.name, overrides: item.overrides, sort_order: index })),
                              )
                            }
                          >
                            {wizardOptionsT("remove")}
                          </Button>
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ) : null}

        {data.analysis?.missing_information ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{specT("missingTitle")}</h2>
            <p className="text-sm text-slate-400">
              {(data.analysis.missing_information.missing_fields || []).map((field) => missingFieldLabel(specT, field)).join(", ") || common("noneFlagged")}
            </p>
          </Card>
        ) : null}

        {data.costs && data.costs.length > 1 ? (
          <Card>
            <Badge tone="orange">{costT("notFactoryQuote", { type: estimateLabel(costT, data.costs?.[0]?.estimate_type) })}</Badge>
            <h2 className="mt-3 text-lg font-medium text-white">
              <TermHint term="referenceCost">{costT("byConfiguration")}</TermHint>
            </h2>
            <p className="mt-2 text-sm text-orange-200">{costT("configDisclaimer")}</p>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-sm text-slate-200">
                <thead className="text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="py-2 pr-3">{costT("colConfig")}</th>
                    <th className="py-2 pr-3">{costT("colLow")}</th>
                    <th className="py-2 pr-3">{costT("colTarget")}</th>
                    <th className="py-2 pr-3">{costT("colHigh")}</th>
                    <th className="py-2 pr-3">{costT("colConfidence")}</th>
                  </tr>
                </thead>
                <tbody>
                  {(data.costs || []).map((row) => (
                    <tr key={row.quotation_scenario_id || row.scenario_code} className="border-t border-slate-800">
                      <td className="py-2 pr-3">{row.scenario_name || row.scenario_code}</td>
                      <td className="py-2 pr-3">{money(row.low_amount)}</td>
                      <td className="py-2 pr-3">{money(row.target_amount)}</td>
                      <td className="py-2 pr-3">{money(row.high_amount)}</td>
                      <td className="py-2 pr-3">{confidenceLabel(costT, row.confidence)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-4 flex gap-2">
              <Button onClick={() => match.mutate()} disabled={match.isPending}>
                Find qualified manufacturers
              </Button>
            </div>
          </Card>
        ) : null}

        {showSourcingPopup && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={() => setShowSourcingPopup(false)}>
            <div className="mx-4 max-w-md rounded-2xl border border-emerald-500/30 bg-gradient-to-b from-slate-800 to-slate-900 p-8 shadow-2xl shadow-emerald-500/10" onClick={(e) => e.stopPropagation()}>
              <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-emerald-500/10">
                <svg className="h-7 w-7 text-emerald-400" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75 11.25 15 15 9.75M21 12c0 1.268-.63 2.39-1.593 3.068a3.745 3.745 0 0 1-1.043 3.296 3.745 3.745 0 0 1-3.296 1.043A3.745 3.745 0 0 1 12 21c-1.268 0-2.39-.63-3.068-1.593a3.746 3.746 0 0 1-3.296-1.043 3.745 3.745 0 0 1-1.043-3.296A3.745 3.745 0 0 1 3 12c0-1.268.63-2.39 1.593-3.068a3.745 3.745 0 0 1 1.043-3.296 3.746 3.746 0 0 1 3.296-1.043A3.746 3.746 0 0 1 12 3c1.268 0 2.39.63 3.068 1.593a3.746 3.746 0 0 1 3.296 1.043 3.746 3.746 0 0 1 1.043 3.296A3.745 3.745 0 0 1 21 12Z" />
                </svg>
              </div>
              <h3 className="text-xl font-semibold text-white">{costT("sourcingStartedTitle")}</h3>
              <p className="mt-3 text-sm leading-relaxed text-slate-300">{costT("sourcingStartedBody")}</p>
              <div className="mt-6 flex items-center justify-between">
                <p className="text-xs text-slate-500">{costT("sourcingStartedNote")}</p>
                <button onClick={() => setShowSourcingPopup(false)} className="rounded-lg bg-emerald-600 px-5 py-2 text-sm font-medium text-white transition hover:bg-emerald-500">
                  {costT("sourcingStartedBtn")}
                </button>
              </div>
            </div>
          </div>
        )}

        {data.cost ? (
          <Card>
            <Badge tone="orange">{costT("notFactoryQuote", { type: estimateLabel(costT, data.cost.estimate_type) })}</Badge>
            <h2 className="mt-3 text-lg font-medium text-white">
              <TermHint term="referenceCost">{costT("title")}</TermHint>
            </h2>
            <p className="mt-2 text-3xl font-semibold text-white">
              {money(data.cost.low_amount)}–{money(data.cost.high_amount)}
            </p>
            <p className="text-slate-300">
              {costT("target", {
                amount: money(data.cost.target_amount),
                confidence: confidenceLabel(costT, data.cost.confidence),
              })}
            </p>
            <p className="mt-3 text-sm text-orange-200">{data.cost.disclaimer || costT("defaultDisclaimer")}</p>
            <p className="mt-2 text-xs text-slate-500">{costT("calculationCurrencyNote")}</p>
            <p className="mt-3 text-sm text-slate-400">{costT("drivers", { list: data.cost.cost_drivers.join(" · ") })}</p>
            {data.cost.assumptions?.length ? (
              <p className="mt-2 text-xs text-slate-500">{costT("assumptions", { list: data.cost.assumptions.join(" · ") })}</p>
            ) : null}
            <p className="mt-2 text-xs text-slate-500">
              Fallbacks: {data.cost.missing_information?.length
                ? `standard costing defaults used for ${data.cost.missing_information.join(" · ")}`
                : "none required from the available specification"}
            </p>
            {data.cost.red_flags?.length ? <p className="mt-2 text-sm text-amber-300">{data.cost.red_flags.join(" ")}</p> : null}
            <div className="mt-4 flex gap-2">
              <Button onClick={() => match.mutate()} disabled={match.isPending}>
                Find qualified manufacturers
              </Button>
            </div>
          </Card>
        ) : null}

        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-medium text-white">Engineering should-cost estimate</h2>
              <p className="mt-1 text-xs text-slate-400">
                Separate from the legacy reference-cost estimate, supplier quotations, and customer selling prices. This ledger is not a confirmed factory cost.
              </p>
            </div>
            {engineeringEstimateQuery.data?.estimate ? (
              <Badge
                tone={
                  engineeringEstimateQuery.data.estimate.eligibility === "CALCULABLE"
                    ? "green"
                    : engineeringEstimateQuery.data.estimate.eligibility === "PROVISIONAL"
                      ? "amber"
                      : "red"
                }
              >
                {engineeringEstimateQuery.data.estimate.eligibility}
              </Badge>
            ) : null}
          </div>
          {engineeringEstimateQuery.data?.estimate ? (
            <p className="mt-3 rounded-lg border border-amber-500/30 bg-amber-950/20 px-3 py-2 text-sm text-amber-100">
              {engineeringEstimateQuery.data.estimate.eligibility === "CALCULABLE"
                ? "Inputs and configured rates meet calculation rules; this is still an engineering estimate, not a factory-confirmed cost or supplier quotation."
                : engineeringEstimateQuery.data.estimate.eligibility === "PROVISIONAL"
                  ? "Provisional only: one or more inputs or rates are not fully confirmed. Do not treat this total as a confirmed factory cost."
                  : "Insufficient data: no defensible total is available. Missing inputs or rates must be resolved before review."}
            </p>
          ) : null}
          {engineeringEstimateQuery.isLoading ? (
            <p className="mt-3 text-sm text-slate-400">Loading engineering estimate...</p>
          ) : engineeringEstimateQuery.isError ? (
            <p className="mt-3 text-sm text-red-300">Engineering estimate could not be loaded.</p>
          ) : engineeringEstimateQuery.data?.estimate ? (
            <>
              <div className="mt-3 flex flex-wrap items-baseline justify-between gap-3">
                <p className="text-sm text-slate-400">
                  {engineeringEstimateQuery.data.estimate.engine_version} · Revision {engineeringEstimateQuery.data.estimate.revision}
                </p>
                <p className="text-xl font-semibold text-white">
                  {engineeringEstimateQuery.data.estimate.total_amount == null
                    ? "No defensible total"
                    : money(Number(engineeringEstimateQuery.data.estimate.total_amount), engineeringEstimateQuery.data.estimate.currency)}
                </p>
              </div>
              {engineeringEstimateQuery.data.estimate.eligibility_reasons.length ? (
                <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-amber-200">
                  {engineeringEstimateQuery.data.estimate.eligibility_reasons.map((reason) => <li key={reason}>{reason}</li>)}
                </ul>
              ) : null}
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-sm text-slate-200">
                  <thead className="text-xs uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="py-2 pr-3">Component</th>
                      <th className="py-2 pr-3">Quantity</th>
                      <th className="py-2 pr-3">Unit rate</th>
                      <th className="py-2 pr-3">Extended</th>
                      <th className="py-2 pr-3">Evidence</th>
                    </tr>
                  </thead>
                  <tbody>
                    {engineeringEstimateQuery.data.estimate.calculation_snapshot.ledger.map((row) => (
                      <tr key={row.component_id} className="border-t border-slate-800">
                        <td className="py-2 pr-3">
                          <span className="block">{row.description}</span>
                          <span className="text-xs text-slate-500">{row.category}</span>
                        </td>
                        <td className="py-2 pr-3">
                          {row.applicability === "not_applicable" ? "N/A" : `${row.quantity ?? "Unknown"} ${row.unit ?? ""}`}
                        </td>
                        <td className="py-2 pr-3">
                          {row.unit_rate == null ? "Unavailable" : money(Number(row.unit_rate), row.currency || "USD")}
                        </td>
                        <td className="py-2 pr-3">
                          {row.extended_amount == null ? "Unavailable" : money(Number(row.extended_amount), row.currency || "USD")}
                        </td>
                        <td className="py-2 pr-3">{row.amount_status ?? row.status ?? "Unknown"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <p className="mt-3 text-sm text-slate-400">
              No engineering ledger revision exists yet. The legacy reference-cost estimate remains separate and unchanged.
            </p>
          )}
        </Card>

        {data.matches.length ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{suppliersT("candidateTitle")}</h2>
            <p className="mb-3 text-sm text-slate-400">{suppliersT("candidateBody")}</p>

            {/* ── Disclosure status & pricing summary ── */}
            {disclosureQuery.isLoading ? (
              <p className="mb-3 text-sm text-slate-400">{disclosureT("checkingStatus")}</p>
            ) : disclosureQuery.isError ? (
              <p className="mb-3 text-sm text-red-400">{disclosureT("statusError")}</p>
            ) : (
              <div className="mb-4 rounded-lg border border-slate-800 bg-slate-950/40 p-4">
                {/* Reference Cost – always FREE */}
                <div className="flex items-baseline justify-between gap-3">
                  <span className="text-sm font-medium text-slate-300">{disclosureT("referenceCostLabel")}</span>
                  <span className="text-lg font-bold text-emerald-400">{disclosureT("referenceCostFree")}</span>
                </div>
                <p className="mt-1 text-xs text-slate-500">{disclosureT("referenceCostNote")}</p>

                {/* Matched supplier count */}
                <div className="mt-3 flex items-baseline justify-between gap-3">
                  <span className="text-sm text-slate-400">{suppliersT("matchedCount", { count: data.matches.length })}</span>
                  {!isUnlocked ? (
                    <span className="flex items-center gap-1 text-xs text-slate-500">
                      <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M16.5 10.5V6.75a4.5 4.5 0 1 0-9 0v3.75m-.75 11.25h10.5a2.25 2.25 0 0 0 2.25-2.25v-6.75a2.25 2.25 0 0 0-2.25-2.25H6.75a2.25 2.25 0 0 0-2.25 2.25v6.75a2.25 2.25 0 0 0 2.25 2.25Z" />
                      </svg>
                      {suppliersT("candidate")}
                    </span>
                  ) : null}
                </div>

                {/* Disclosure fee (only shown when not yet unlocked via either path) */}
                {!isUnlocked && disclosureQuery.data?.fee_cents != null ? (
                  <div className="mt-3 border-t border-slate-800 pt-3">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="text-sm font-medium text-slate-300">{disclosureT("feeLabel")}</span>
                      <span className="text-sm font-semibold text-orange-300">
                        {disclosureT("feeDescription", {
                          fee: money(disclosureQuery.data.fee_cents / 100, disclosureQuery.data.currency || "USD"),
                        })}
                      </span>
                    </div>
                    {disclosureQuery.data.min_applied ? (
                      <p className="mt-1 text-xs text-slate-500">{disclosureT("feeMinNote")}</p>
                    ) : null}
                    {disclosureQuery.data.max_applied ? (
                      <p className="mt-1 text-xs text-slate-500">{disclosureT("feeMaxNote")}</p>
                    ) : null}
                  </div>
                ) : null}
              </div>
            )}

            {/* ── Supplier list ── */}
            <div className="space-y-3">
              {data.matches.map((m, i) => {
                const supplierUnlocked = isUnlocked || m.identity_revealed;
                return (
                  <div key={m.id} className="rounded-lg border border-slate-800 px-3 py-3">
                    <div className="flex items-center justify-between gap-3">
                      <div>
                        <p className="text-white">
                          {supplierUnlocked
                            ? (m.display_name || m.company_name || buyerFactoryLabel(m.company_name, true, i + 1, t))
                            : buyerFactoryLabel(null, false, i + 1, t)}
                        </p>
                        <p className="text-xs text-slate-500">
                          {suppliersT("fitScore", {
                            score: Math.round(m.total_score),
                            label: m.assessment_label || suppliersT("preliminary"),
                          })}
                          {supplierUnlocked && m.contact_email ? ` · ${m.contact_email}` : ""}
                          {supplierUnlocked && m.location_city ? ` · ${m.location_city}` : ""}
                        </p>
                      </div>
                      {m.selected_for_rfq ? <Badge tone="green">{suppliersT("selectedForRfq")}</Badge> : !supplierUnlocked ? <Badge>{suppliersT("candidate")}</Badge> : null}
                    </div>
                    {m.match_reasons?.length ? (
                      <p className="mt-2 text-xs text-emerald-300">{suppliersT("why", { list: m.match_reasons.join(" · ") })}</p>
                    ) : null}
                    {m.unknowns?.length ? (
                      <p className="mt-1 text-xs text-amber-300">{suppliersT("unknown", { list: m.unknowns.slice(0, 4).join(" · ") })}</p>
                    ) : null}
                  </div>
                );
              })}
            </div>

            {/* ── Unlock / Unlocked action area ── */}
            {disclosureQuery.isLoading || !disclosureQuery.data ? (
              <p className="mt-4 text-sm text-slate-400">{disclosureT("checkingStatus")}</p>
            ) : isUnlocked ? (
              <div className="mt-4 rounded-lg border border-emerald-900/40 bg-emerald-950/30 p-3">
                <p className="text-sm font-medium text-emerald-300">{disclosureT("unlockedTitle")}</p>
                <p className="mt-1 text-xs text-slate-400">
                  {disclosureT("unlockedBody")}
                </p>
              </div>
            ) : (
              <div className="mt-4">
                <div className="mb-3 rounded-lg border border-orange-900/40 bg-orange-950/30 p-3">
                  <p className="text-sm font-medium text-orange-200">{disclosureT("unlockTitle")}</p>
                  <p className="mt-1 text-xs text-slate-400">{disclosureT("unlockBody")}</p>
                </div>

                <div className="flex flex-col gap-2 sm:flex-row">
                  {buyerProQuery.data?.is_active ? (
                    <Button
                      onClick={() => buyerProUnlock.mutate()}
                      disabled={buyerProUnlock.isPending}
                    >
                      {buyerProUnlock.isPending
                        ? suppliersT("unlocking")
                        : `Use 1 Buyer Pro unlock (${buyerProQuery.data.allowance?.remaining ?? 0} remaining)`}
                    </Button>
                  ) : null}
                  <Button
                    variant={buyerProQuery.data?.is_active ? "outline" : "primary"}
                    onClick={() => disclosureCheckout.mutate()}
                    disabled={disclosureCheckout.isPending}
                  >
                    {disclosureCheckout.isPending ? suppliersT("unlocking") : suppliersT("unlockDetails")}
                  </Button>
                </div>
                {buyerProUnlock.isError ? (
                  <p className="mt-2 text-sm text-red-400" role="alert">
                    {safeErrorMessage(buyerProUnlock.error, suppliersT("unlockFailed"))}
                  </p>
                ) : null}
                {disclosureCheckout.isError ? (
                  <p className="mt-2 text-sm text-red-400" role="alert">
                    {safeErrorMessage(disclosureCheckout.error, suppliersT("unlockFailed"))}
                  </p>
                ) : null}
              </div>
            )}
          </Card>
        ) : null}

        {data.quotes.length ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{quotesT("title")}</h2>
            <p className="mb-3 text-xs text-orange-300">{quotesT("notShouldCost")}</p>
            {data.quotes.map((q) => (
              <div key={q.supplier_id} className="mb-2 border-b border-slate-800 py-2 text-sm">
                <div className="flex justify-between">
                  <span>{q.supplier_name}</span>
                  <span>
                    {money(q.mold_price, q.original_currency || q.currency || "USD")} · {q.lead_time_days ? quotesT("days", { days: q.lead_time_days }) : common("emDash")}
                  </span>
                </div>
                {q.excluded_operations?.length ? (
                  <p className="text-xs text-amber-300">
                    <TermHint term="quoteExclusions">{quotesT("excludes", { list: q.excluded_operations.join(", ") })}</TermHint>
                  </p>
                ) : null}
              </div>
            ))}
          </Card>
        ) : null}

        {data.comparison?.groups?.length ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{quotesT("byScenario")}</h2>
            <p className="mb-3 text-xs text-orange-200">{data.comparison.disclaimer}</p>
            {data.comparison.groups.map((group) => (
              <div key={group.quotation_scenario_id || group.scenario_code} className="mb-4 rounded-lg border border-slate-800 p-3">
                <p className="font-medium text-white">{group.scenario_name || group.scenario_code}</p>
                {group.reference ? (
                  <p className="mb-2 text-xs text-slate-400">
                    {quotesT("referenceRange", {
                      low: money(group.reference.low),
                      high: money(group.reference.high),
                      target: money(group.reference.target),
                    })}
                  </p>
                ) : null}
                {group.rows.map((row) => (
                  <div key={`${group.quotation_scenario_id}-${row.name}`} className="mt-2 border-t border-slate-800 pt-2">
                    <div className="flex items-center justify-between">
                      <p className="text-white">{row.name}</p>
                      <Badge tone={row.position === "within_range" ? "green" : row.position === "not_quoted" ? "slate" : row.position === "below_range" ? "amber" : "orange"}>
                        {positionLabel(comparisonT, row.position)}
                      </Badge>
                    </div>
                    <p className="mt-1 text-sm text-slate-300">
                      {row.position === "not_quoted" ? quotesT("notQuoted") : money(row.mold_price, row.original_currency || row.currency || "USD")}
                    </p>
                    <p className="mt-1 text-xs text-slate-400">{row.note}</p>
                  </div>
                ))}
              </div>
            ))}
          </Card>
        ) : data.comparison?.rows?.length ? (
          <Card>
            <h2 className="text-lg font-medium text-white">{quotesT("compareTitle")}</h2>
            <p className="mb-3 text-xs text-orange-200">{data.comparison.disclaimer}</p>
            {data.comparison.reference ? (
              <p className="mb-3 text-sm text-slate-300">
                {quotesT("referenceRange", {
                  low: money(data.comparison.reference.low),
                  high: money(data.comparison.reference.high),
                  target: money(data.comparison.reference.target),
                })}
              </p>
            ) : null}
            {data.comparison.rows.map((row) => (
              <div key={row.name} className="mb-3 rounded-lg border border-slate-800 p-3">
                <div className="flex items-center justify-between">
                  <p className="text-white">{row.name}</p>
                  <Badge tone={row.position === "within_range" ? "green" : row.position === "below_range" ? "amber" : "orange"}>
                    {positionLabel(comparisonT, row.position)}
                  </Badge>
                </div>
                <p className="mt-1 text-sm text-slate-300">{money(row.mold_price, row.original_currency || row.currency || "USD")}</p>
                <p className="mt-1 text-xs text-slate-400">{row.note}</p>
              </div>
            ))}
          </Card>
        ) : null}

        {data.recommendation ? (
          <Card>
            <Badge tone="green">{recT("badge")}</Badge>
            <h2 className="mt-3 text-lg font-medium text-white">{recT("recommended", { name: data.recommendation.payload.recommended_name })}</h2>
            <p className="mt-2 text-slate-300">{data.recommendation.payload.recommended_reason}</p>
            {data.recommendation.payload.scenario_groups?.length ? (
              <div className="mt-3 space-y-1 text-sm text-slate-300">
                {data.recommendation.payload.scenario_groups.map((group) => (
                  <p key={group.scenario_name}>
                    {group.scenario_name}: {group.not_quoted ? quotesT("notQuoted") : group.recommended_name}
                  </p>
                ))}
              </div>
            ) : null}
            {data.recommendation.payload.tradeoffs?.notes?.length ? (
              <div className="mt-3">
                <p className="text-sm font-medium text-orange-200">{recT("tradeoffs")}</p>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-400">
                  {data.recommendation.payload.tradeoffs.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </div>
            ) : data.recommendation.payload.why_recommended?.length ? (
              <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-slate-400">
                {data.recommendation.payload.why_recommended.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            ) : null}
            <p className="mt-3 text-sm text-slate-300">
              {recT("alternative", {
                name: data.recommendation.payload.alternative_name,
                reason: data.recommendation.payload.alternative_reason || "",
              })}
            </p>
            {data.recommendation.payload.lowest_price_risk ? (
              <p className="mt-3 text-sm text-amber-300">
                {recT("lowestPrice", {
                  name: data.recommendation.payload.lowest_price_name,
                  risk: data.recommendation.payload.lowest_price_risk,
                })}
              </p>
            ) : null}
            {data.recommendation.payload.risk_flags?.length ? (
              <div className="mt-3 space-y-1">
                {data.recommendation.payload.risk_flags.map((flag, i) => (
                  <p key={`${flag.supplier}-${i}`} className="text-sm text-amber-300">
                    {recT("riskFlag", { supplier: flag.supplier, reason: flag.reason })}
                  </p>
                ))}
              </div>
            ) : null}
            <p className="mt-3 text-sm text-slate-400">{recT("next", { action: data.recommendation.payload.next_action })}</p>
            <div className="mt-4 flex gap-2">
              <Button onClick={downloadReport} variant="outline">
                {recT("downloadReport")}
              </Button>
              <Button onClick={() => proceed.mutate()}>{recT("proceed")}</Button>
            </div>
          </Card>
        ) : null}
      </div>
    </AppShell>
  );
}

function SpecFieldGrid({
  fields,
  spec,
  specT,
  common,
  onChange,
}: {
  fields: Array<(typeof SPEC_FIELDS)[number]>;
  spec: Record<string, unknown>;
  specT: ReturnType<typeof useTranslations>;
  common: ReturnType<typeof useTranslations>;
  onChange: Dispatch<SetStateAction<Record<string, string>>>;
}) {
  return (
    <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2">
      {fields.map((field) => (
        <SpecReviewField
          key={field}
          field={field}
          value={spec[field]}
          specT={specT}
          common={common}
          onChange={(next) => onChange((current) => ({ ...current, [field]: next }))}
        />
      ))}
    </div>
  );
}

function SpecReviewField({
  field,
  value,
  specT,
  common,
  onChange,
}: {
  field: (typeof SPEC_FIELDS)[number];
  value: unknown;
  specT: ReturnType<typeof useTranslations>;
  common: ReturnType<typeof useTranslations>;
  onChange: (value: string) => void;
}) {
  return (
    <div className="min-w-0">
      <Label className="break-words">{specFieldLabel(specT, field)}</Label>
      {field === "mold_life" ? (
        <select
          className="w-full min-w-0 max-w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
          defaultValue={stringify(value)}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">{common("unknown")}</option>
          <option value="100000">{specT("shots100k")}</option>
          <option value="500000">{specT("shots500k")}</option>
          <option value="1000000">{specT("shots1m")}</option>
          <option value="2000000">{specT("shots2m")}</option>
        </select>
      ) : (
        <Input className="min-w-0 max-w-full" defaultValue={stringify(value, common)} onChange={(e) => onChange(e.target.value)} />
      )}
    </div>
  );
}

function specFieldLabel(specT: ReturnType<typeof useTranslations>, field: (typeof SPEC_FIELDS)[number]) {
  const map: Record<(typeof SPEC_FIELDS)[number], ReactNode> = {
    part_name: specT("partName"),
    part_number: specT("partNumber"),
    plastic_material: specT("plasticMaterial"),
    color: specT("color"),
    annual_volume: specT("annualVolume"),
    cavity_count: <TermHint term="cavity">{specT("cavityCount")}</TermHint>,
    mold_steel: <TermHint term="steelGrade">{specT("moldSteel")}</TermHint>,
    mold_class: specT("moldClass"),
    mold_life: <TermHint term="moldLife">{specT("moldLife")}</TermHint>,
    hot_runner: <TermHint term="hotRunner">{specT("hotRunner")}</TermHint>,
    hot_runner_brand: specT("hotRunnerBrand"),
    slides: specT("slides"),
    lifters: specT("lifters"),
    texture: specT("texture"),
    surface_finish: specT("surfaceFinish"),
    cavity_requirement: specT("cavityRequirement"),
    mold_life_band: specT("moldLifeBand"),
    mold_life_shots: specT("moldLifeShots"),
    runner_system: specT("runnerSystem"),
    mold_construction: specT("moldConstruction"),
    family_mold: specT("familyMold"),
  };
  return map[field];
}

function missingFieldLabel(specT: ReturnType<typeof useTranslations>, field: string) {
  const map: Record<string, string> = {
    part_name: specT("fieldPartName"),
    part_number: specT("fieldPartNumber"),
    plastic_material: specT("fieldPlasticMaterial"),
    color: specT("fieldColor"),
    annual_volume: specT("fieldAnnualVolume"),
    cavity_count: specT("fieldCavityCount"),
    mold_steel: specT("fieldMoldSteel"),
    mold_class: specT("fieldMoldClass"),
    mold_life: specT("fieldMoldLife"),
    hot_runner: specT("fieldHotRunner"),
    hot_runner_brand: specT("fieldHotRunnerBrand"),
    slides: specT("fieldSlides"),
    lifters: specT("fieldLifters"),
    texture: specT("fieldTexture"),
    surface_finish: specT("fieldSurfaceFinish"),
    part_dimensions: specT("fieldPartDimensions"),
    estimated_part_weight_g: specT("fieldPartWeight"),
    cavity_requirement: specT("fieldCavityRequirement"),
    mold_life_band: specT("fieldMoldLifeBand"),
    mold_life_shots: specT("fieldMoldLifeShots"),
    runner_system: specT("fieldRunnerSystem"),
    mold_construction: specT("fieldMoldConstruction"),
    family_mold: specT("fieldFamilyMold"),
  };
  if (map[field]) return map[field];
  if (/^[a-z0-9_]+$/.test(field) && field.includes("_")) return specT("fieldUnknown", { field });
  return field;
}

function stringify(value: unknown, common?: ReturnType<typeof useTranslations>) {
  if (value == null) return "";
  if (typeof value === "boolean") return value ? common?.("yesValue") || "true" : common?.("noValue") || "false";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

const NUMERIC_SPEC_FIELDS = new Set([
  "annual_volume",
  "cavity_count",
  "mold_life_shots",
  "hot_runner_drop_count",
  "slides",
  "lifters",
  "inserts",
]);

const BOOLEAN_SPEC_FIELDS = new Set([
  "hot_runner",
  "family_mold",
  "filled",
  "flame_retardant",
  "corrosive_material",
  "abrasive_material",
  "cosmetic_part",
  "visible_surface",
  "class_a_surface",
  "optical_requirements",
  "tight_tolerances",
  "undercuts",
  "threads",
  "unscrewing",
  "side_actions",
]);

function coerceSpecValue(field: string, value: string) {
  const trimmed = value.trim();
  if (trimmed === "") return null;
  const lowered = trimmed.toLowerCase();
  if (BOOLEAN_SPEC_FIELDS.has(field) || lowered === "true" || lowered === "false") {
    if (["true", "yes", "si", "sí", "oui", "sim", "ja", "да"].includes(lowered)) return true;
    if (["false", "no", "non", "não", "nein", "нет"].includes(lowered)) return false;
  }
  if (NUMERIC_SPEC_FIELDS.has(field) && !Number.isNaN(Number(trimmed))) return Number(trimmed);
  return value;
}

function confidenceLabel(costT: ReturnType<typeof useTranslations>, value: number) {
  if (value >= 75) return costT("high", { value });
  if (value >= 55) return costT("medium", { value });
  return costT("low", { value });
}

function estimateLabel(costT: ReturnType<typeof useTranslations>, value: string | undefined) {
  if (value === "REFERENCE_SHOULD_COST") return costT("estimateReference");
  return value || costT("estimateReference");
}

function positionLabel(comparisonT: ReturnType<typeof useTranslations>, position: string) {
  if (position === "within_range" || position === "below_range" || position === "above_range" || position === "unknown" || position === "not_quoted") {
    return comparisonT(position);
  }
  return comparisonT("unknown");
}

function completenessLevelLabel(wizardT: ReturnType<typeof useTranslations>, level: string | undefined) {
  if (level === "basic" || level === "preliminary" || level === "sourcing" || level === "detailed") {
    return wizardT(`level.${level}`);
  }
  return wizardT("level.basic");
}

function cadLabel(cadT: ReturnType<typeof useTranslations>, status: string) {
  if (
    status === "stored_only" ||
    status === "not_invented" ||
    status === "analyzed" ||
    status === "pending" ||
    status === "not_supported" ||
    status === "cad_pending"
  ) {
    return cadT(status);
  }
  return cadT("pending");
}

export default function ProjectPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <ProjectPage />
    </ClientOnly>
  );
}
