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
import { useTranslations } from "next-intl";

/* ================================================================== */
/*  Types                                                              */
/* ================================================================== */

type SupplierProfile = {
  id: string;
  verification_level: string;
  capability_score: number | null;
  process_capabilities: ProcessCapability[];
  technology_tags: TechTag[];
  category_experience: CategoryExperience[];
  equipments: Equipment[];
  evidence_count: number;
};

type ProcessCapability = {
  id: string;
  mold_process_id: string;
  max_mold_length_mm?: number | null;
  max_mold_width_mm?: number | null;
  max_mold_height_mm?: number | null;
  max_part_length_mm?: number | null;
  max_part_width_mm?: number | null;
  max_part_height_mm?: number | null;
  max_tonnage?: number | null;
  min_tonnage?: number | null;
  max_cavities?: number | null;
  year_started?: number | null;
  verification_level?: string | null;
  notes?: string | null;
  mold_processes?: { name: string } | null;
};

type TechTag = {
  id: string;
  capability_tag_id: string;
  notes?: string | null;
  capability_tags?: { name: string; group_code: string; code: string } | null;
};

type CategoryExperience = {
  id: string;
  application_category_id: string;
  product_family_id?: string | null;
  mold_process_id?: string | null;
  num_molds_completed?: number | null;
  highest_cavity_count?: number | null;
  max_mold_weight_kg?: number | null;
  has_export_experience?: boolean | null;
  export_markets?: string | null;
  verification_level?: string | null;
  application_categories?: { name: string } | null;
  product_families?: { name: string } | null;
  mold_processes?: { name: string } | null;
};

type Equipment = {
  id: string;
  equipment_type_id: string;
  machine_count?: number | null;
  brand?: string | null;
  model?: string | null;
  year_manufactured?: number | null;
  condition?: string | null;
  attributes?: Record<string, unknown> | null;
  notes?: string | null;
  equipment_types?: { name: string; category: string } | null;
};

type Evidence = {
  id: string;
  evidence_type: string;
  capability_scope?: string | null;
  scope_ref_id?: string | null;
  title: string;
  description?: string | null;
  evidence_date?: string | null;
  confidential?: boolean | null;
  verification_level?: string | null;
};

type Quotation = {
  id: string;
  application_category_id?: string | null;
  product_family_id?: string | null;
  mold_process_id?: string | null;
  mold_length_mm?: number | null;
  mold_width_mm?: number | null;
  mold_height_mm?: number | null;
  cavities?: number | null;
  material?: string | null;
  quoted_price?: number | null;
  currency?: string | null;
  quotation_date?: string | null;
  internal_notes?: string | null;
  outcome?: string | null;
  application_categories?: { name: string } | null;
  product_families?: { name: string } | null;
  mold_processes?: { name: string } | null;
};

type RefMoldProcess = { id: string; code: string; name: string };
type RefCategory = { id: string; parent_id?: string | null; name: string; slug: string };
type RefProductFamily = { id: string; name: string; slug: string };
type RefCapabilityTag = { id: string; group_code: string; code: string; name: string };
type RefEquipmentType = {
  id: string;
  category: string;
  code: string;
  name: string;
  attribute_schema?: Record<string, unknown> | null;
};

/* ================================================================== */
/*  Opportunity Types                                                  */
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

type OpportunityDetail = Opportunity & {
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

const OPP_STATUS_COLORS: Record<OpportunityStatus, string> = {
  assigned: "bg-amber-900/60 text-amber-300",
  viewed: "bg-blue-900/60 text-blue-300",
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
/*  Constants                                                          */
/* ================================================================== */

const BASE = "/api/v1/supplier";

const TABS = ["membership", "processes", "technologies", "experience", "equipment", "data", "opportunities"] as const;
type TabKey = (typeof TABS)[number];
const TAB_I18N: Record<TabKey, "tabMembership" | "tabProcesses" | "tabTechnologies" | "tabExperience" | "tabEquipment" | "tabData" | "tabOpportunities"> = {
  membership: "tabMembership",
  processes: "tabProcesses",
  technologies: "tabTechnologies",
  experience: "tabExperience",
  equipment: "tabEquipment",
  data: "tabData",
  opportunities: "tabOpportunities",
};

const VERIFICATION_COLORS: Record<string, string> = {
  self_declared: "bg-slate-600 text-slate-100",
  documentary: "bg-blue-700 text-blue-100",
  visual: "bg-purple-700 text-purple-100",
  muju_verified: "bg-orange-600 text-orange-100",
  transaction_verified: "bg-green-700 text-green-100",
  production_verified: "bg-emerald-700 text-emerald-100",
  performance_verified: "bg-cyan-700 text-cyan-100",
};

const selectClass =
  "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

const numInputClass =
  "w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

/* ================================================================== */
/*  Helpers                                                            */
/* ================================================================== */

function VerificationBadge({ level }: { level?: string | null }) {
  if (!level) return <span className="text-xs text-slate-500">—</span>;
  const cls = VERIFICATION_COLORS[level] || "bg-slate-700 text-slate-200";
  return (
    <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${cls}`}>
      {level.replace(/_/g, " ")}
    </span>
  );
}

function MutationError({ error }: { error: unknown }) {
  const msg = isAPIError(error) ? error.message : String(error);
  return <p className="mt-2 text-sm text-red-400">{msg}</p>;
}

function fmt(v: unknown) {
  if (v == null) return "—";
  return String(v);
}

function fmtSize(l?: number | null, w?: number | null, h?: number | null) {
  if (!l && !w && !h) return "—";
  return [l, w, h].filter(Boolean).map(String).join(" × ") + " mm";
}

/* ================================================================== */
/*  Generic table wrappers                                             */
/* ================================================================== */

function TableWrap({ children }: { children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-800">
      <table className="w-full min-w-[640px] text-left text-sm">{children}</table>
    </div>
  );
}

function THead({ cols }: { cols: string[] }) {
  return (
    <thead className="border-b border-slate-800 bg-slate-900/60">
      <tr>
        {cols.map((c) => (
          <th key={c} className="whitespace-nowrap px-4 py-3 font-medium text-slate-400">
            {c}
          </th>
        ))}
      </tr>
    </thead>
  );
}

function EmptyRow({ colSpan }: { colSpan: number }) {
  const t = useTranslations("supplier");
  return (
    <tbody>
      <tr>
        <td colSpan={colSpan} className="px-4 py-8 text-center text-sm text-slate-500">
          {t("emptyTable")}
        </td>
      </tr>
    </tbody>
  );
}

function LoadingRow({ colSpan }: { colSpan: number }) {
  const common = useTranslations("common");
  return (
    <tbody>
      <tr>
        <td colSpan={colSpan} className="px-4 py-8 text-center text-sm text-slate-400">
          {common("loading")}
        </td>
      </tr>
    </tbody>
  );
}

/* ================================================================== */
/*  Progressive onboarding steps                                       */
/* ================================================================== */

function OnboardingSteps({ profile }: { profile: SupplierProfile }) {
  const t = useTranslations("supplier");
  const STEPS = [
    { key: "processes", label: t("stepProcesses"), check: profile.process_capabilities?.length > 0 },
    { key: "technologies", label: t("stepTechnologies"), check: profile.technology_tags?.length > 0 },
    { key: "experience", label: t("stepExperience"), check: profile.category_experience?.length > 0 },
    { key: "equipment", label: t("stepEquipment"), check: profile.equipments?.length > 0 },
    { key: "data", label: t("stepData"), check: profile.evidence_count > 0 },
  ];
  const done = STEPS.filter((s) => s.check).length;

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-4">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-medium text-white">{t("onboardingProgress")}</h3>
        <span className="text-xs text-slate-400">
          {t("onboardingComplete", { done, total: STEPS.length })}
        </span>
      </div>
      <div className="flex gap-1">
        {STEPS.map((s) => {
          const completed = s.check;
          return (
            <div
              key={s.key}
              className="flex flex-1 flex-col items-center gap-1.5"
              title={s.label}
            >
              <div
                className={`flex h-8 w-8 items-center justify-center rounded-full border-2 ${
                  completed
                    ? "border-emerald-500 bg-emerald-500/20 text-emerald-400"
                    : "border-slate-700 bg-slate-950 text-slate-500"
                }`}
              >
                {completed ? (
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                  </svg>
                ) : (
                  <span className="h-2 w-2 rounded-full bg-orange-500" />
                )}
              </div>
              <span className="text-[10px] leading-tight text-center text-slate-500">{s.label}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/* ================================================================== */
/*  Profile summary card                                               */
/* ================================================================== */

function ProfileCard({ profile }: { profile: SupplierProfile }) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <VerificationBadge level={profile.verification_level} />
        {profile.capability_score != null && (
          <span className="text-sm text-slate-300">
            Capability score: <span className="font-semibold text-white">{profile.capability_score}</span>
          </span>
        )}
      </div>
      <div className="mt-3 flex flex-wrap gap-4 text-sm">
        <span className="text-slate-400">
          <span className="font-medium text-slate-200">{profile.process_capabilities?.length ?? 0}</span> processes
        </span>
        <span className="text-slate-400">
          <span className="font-medium text-slate-200">{profile.technology_tags?.length ?? 0}</span> tags
        </span>
        <span className="text-slate-400">
          <span className="font-medium text-slate-200">{profile.category_experience?.length ?? 0}</span> categories
        </span>
        <span className="text-slate-400">
          <span className="font-medium text-slate-200">{profile.equipments?.length ?? 0}</span> equipment
        </span>
        <span className="text-slate-400">
          <span className="font-medium text-slate-200">{profile.evidence_count ?? 0}</span> evidence
        </span>
      </div>
    </div>
  );
}

/* ================================================================== */
/*  Tab bar                                                            */
/* ================================================================== */

function TabBar({ active, onChange, opportunityCount }: { active: TabKey; onChange: (t: TabKey) => void; opportunityCount?: number }) {
  const t = useTranslations("supplier");
  return (
    <div className="flex gap-1 overflow-x-auto border-b border-slate-800 pb-px">
      {TABS.map((tab) => (
        <button
          key={tab}
          onClick={() => onChange(tab)}
          className={`shrink-0 whitespace-nowrap rounded-t-md px-4 py-2 text-sm font-medium transition-colors ${
            active === tab
              ? "border-b-2 border-orange-500 text-white"
              : "text-slate-400 hover:text-slate-200"
          }`}
        >
          {t(TAB_I18N[tab])}
          {tab === "opportunities" && opportunityCount !== undefined && opportunityCount > 0 && (
            <span className="ml-1.5 inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-orange-600 px-1.5 text-[11px] font-semibold text-white">
              {opportunityCount}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

/* ================================================================== */
/*  1. Processes Tab                                                   */
/* ================================================================== */

type ProcessForm = {
  mold_process_id: string;
  max_mold_length_mm: string;
  max_mold_width_mm: string;
  max_mold_height_mm: string;
  max_part_length_mm: string;
  max_part_width_mm: string;
  max_part_height_mm: string;
  max_tonnage: string;
  min_tonnage: string;
  max_cavities: string;
  year_started: string;
  notes: string;
};

const EMPTY_PROCESS_FORM: ProcessForm = {
  mold_process_id: "",
  max_mold_length_mm: "",
  max_mold_width_mm: "",
  max_mold_height_mm: "",
  max_part_length_mm: "",
  max_part_width_mm: "",
  max_part_height_mm: "",
  max_tonnage: "",
  min_tonnage: "",
  max_cavities: "",
  year_started: "",
  notes: "",
};

/* ================================================================== */
/*  Membership Tab — Phase 2 Commercial Model                          */
/* ================================================================== */

function MembershipTab({ token }: { token: string }) {
  const t = useTranslations("supplierDashboard");
  const s = useTranslations("supplier");
  const billing = useTranslations("billing");
  const common = useTranslations("common");
  const membershipQuery = useQuery({
    queryKey: ["supplier-membership"],
    queryFn: () =>
      apiFetch<{
        has_active_membership: boolean;
        membership: Record<string, unknown> | null;
        opportunity_count: number;
        guarantee_target: number;
        membership_price_cents: number;
        membership_currency: string;
      }>("/api/v1/supplier/membership", { token }),
    enabled: !!token,
  });

  const checkout = useMutation({
    mutationFn: async () => {
      const result = await apiFetch<{ checkout?: { url?: string } }>(
        "/api/v1/supplier/membership/checkout",
        {
          method: "POST",
          token,
          body: JSON.stringify({ success_path: "/portal" }),
        },
      );
      if (result.checkout?.url) {
        window.location.assign(result.checkout.url);
      }
    },
  });

  const cancelMembership = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/supplier/membership/cancel", { method: "POST", token }),
    onSuccess: () => membershipQuery.refetch(),
  });

  const data = membershipQuery.data;
  const membership = data?.membership as Record<string, string | number | boolean | null> | null;

  return (
    <div className="space-y-6">
      {/* Membership Status Card */}
      <div className="rounded-lg border border-slate-700 bg-slate-900 p-6">
        <h3 className="text-lg font-medium text-white">{t("membershipTitle")}</h3>
        <p className="mt-2 text-sm text-slate-400">
          {t("membershipPrice")} — {t("membershipProposition")}
        </p>

        {data?.has_active_membership ? (
          <div className="mt-4 space-y-3">
            <div className="flex items-center gap-2">
              <span className="inline-block rounded-full bg-green-500/20 px-3 py-1 text-xs font-medium text-green-400">
                {t("membershipActive")}
              </span>
              <span className="text-sm text-slate-300">
                {billing("memberSince")} {membership?.started_at ? new Date(membership.started_at as string).toLocaleDateString() : "—"}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <div>
                <p className="text-xs text-slate-500">{s("price")}</p>
                <p className="text-sm font-medium text-white">{t("membershipPrice")}</p>
              </div>
              <div>
                <p className="text-xs text-slate-500">{billing("expiresAt")}</p>
                <p className="text-sm font-medium text-white">
                  {membership?.expires_at ? new Date(membership.expires_at as string).toLocaleDateString() : "—"}
                </p>
              </div>
              <div>
                <p className="text-xs text-slate-500">{billing("opportunityCount")}</p>
                <p className="text-sm font-medium text-white">
                  {data.opportunity_count} / {data.guarantee_target}
                </p>
              </div>
              <div>
                <p className="text-xs text-slate-500">{t("membershipGuarantee")}</p>
                <p className="text-sm font-medium text-white">
                  {membership?.extension_active ? common("yes") : common("no")}
                </p>
              </div>
            </div>

            {/* Progress bar toward 10 opportunities */}
            <div>
              <p className="text-xs text-slate-500 mb-1">
                Progress toward {data.guarantee_target}-opportunity guarantee
              </p>
              <div className="h-2 rounded-full bg-slate-700">
                <div
                  className="h-2 rounded-full bg-orange-400"
                  style={{ width: `${Math.min(100, (data.opportunity_count / data.guarantee_target) * 100)}%` }}
                />
              </div>
              <p className="mt-1 text-xs text-slate-400">
                {data.opportunity_count >= data.guarantee_target
                  ? s("guaranteeFulfilled")
                  : `${data.guarantee_target - data.opportunity_count} ${t("opportunitiesWord")}`}
              </p>
            </div>

            <div className="pt-2">
              <Button
                variant="outline"
                className="text-red-400 border-red-400/30 hover:bg-red-400/10"
                onClick={() => {
                  if (confirm(s("cancelMembershipConfirm"))) {
                    cancelMembership.mutate();
                  }
                }}
                disabled={cancelMembership.isPending}
              >
                {billing("cancelCta")}
              </Button>
            </div>
          </div>
        ) : (
          <div className="mt-4 space-y-3">
            <div className="flex items-center gap-2">
              <span className="inline-block rounded-full bg-slate-600/30 px-3 py-1 text-xs font-medium text-slate-400">
                {membership?.status === "checkout_pending" ? s("checkoutPending") :
                 membership?.status === "payment_failed" ? s("paymentFailed") :
                 membership?.status === "expired" ? s("statusExpired") : s("inactive")}
              </span>
            </div>
            <p className="text-sm text-slate-300">
              {t("membershipRequired")}
            </p>
            <div className="rounded-lg border border-slate-700 p-4 bg-slate-800/50">
              <div className="flex items-baseline justify-between">
                <div>
                  <p className="text-2xl font-semibold text-white">$299</p>
                  <p className="text-xs text-slate-400">per year · USD</p>
                </div>
                <div className="text-right">
                  <p className="text-sm text-orange-300">{t("membershipGuarantee")}</p>
                  <p className="text-xs text-slate-400">Membership extends until 10 qualified opportunities</p>
                </div>
              </div>
            </div>
            <Button
              className="bg-orange-500 hover:bg-orange-600 text-white"
              onClick={() => checkout.mutate()}
              disabled={checkout.isPending}
            >
              {checkout.isPending ? s("processing") : s("purchaseMembership")}
            </Button>
          </div>
        )}
      </div>

      {/* Guarantee Explanation */}
      <div className="rounded-lg border border-slate-700 bg-slate-900 p-6">
        <h3 className="text-lg font-medium text-white">{t("membershipGuarantee")}</h3>
        <p className="mt-2 text-sm text-slate-400">
          {s("guaranteeBody", { target: data?.guarantee_target ?? 10 })}
        </p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div className="rounded border border-slate-700 p-3">
            <p className="text-xs font-medium text-orange-300">{s("featureAccess")}</p>
          </div>
          <div className="rounded border border-slate-700 p-3">
            <p className="text-xs font-medium text-orange-300">{t("includes")}</p>
            <p className="mt-1 text-xs text-slate-400">{s("featureSubmit")}</p>
          </div>
        </div>
      </div>
    </div>
  );
}

function ProcessesTab({ token }: { token: string }) {
  const t = useTranslations("supplier");
  const qc = useQueryClient();
  const [editing, setEditing] = useState<ProcessCapability | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);
  const [form, setForm] = useState<ProcessForm>(EMPTY_PROCESS_FORM);

  const qk = ["supplier-portal", "processes", token];

  const list = useQuery({
    queryKey: qk,
    queryFn: () => apiFetch<{ data: ProcessCapability[] }>(`${BASE}/capabilities/processes`, { token }).then((r) => r.data),
  });

  const refProcesses = useQuery({
    queryKey: ["supplier-portal", "ref-mold-processes", token],
    queryFn: () => apiFetch<{ data: RefMoldProcess[] }>(`${BASE}/reference/mold-processes`, { token }).then((r) => r.data),
  });

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (editing && !isNew) {
        return apiFetch(`${BASE}/capabilities/processes/${editing.id}`, { method: "PATCH", token, body: JSON.stringify(body) });
      }
      return apiFetch(`${BASE}/capabilities/processes`, { method: "POST", token, body: JSON.stringify(body) });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      cancelForm();
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => apiFetch(`${BASE}/capabilities/processes/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      setDelConfirm(null);
    },
  });

  function openNew() {
    setEditing(null);
    setIsNew(true);
    setForm(EMPTY_PROCESS_FORM);
  }

  function openEdit(item: ProcessCapability) {
    setEditing(item);
    setIsNew(false);
    setForm({
      mold_process_id: item.mold_process_id,
      max_mold_length_mm: fmt(item.max_mold_length_mm),
      max_mold_width_mm: fmt(item.max_mold_width_mm),
      max_mold_height_mm: fmt(item.max_mold_height_mm),
      max_part_length_mm: fmt(item.max_part_length_mm),
      max_part_width_mm: fmt(item.max_part_width_mm),
      max_part_height_mm: fmt(item.max_part_height_mm),
      max_tonnage: fmt(item.max_tonnage),
      min_tonnage: fmt(item.min_tonnage),
      max_cavities: fmt(item.max_cavities),
      year_started: fmt(item.year_started),
      notes: item.notes || "",
    });
  }

  function cancelForm() {
    setEditing(null);
    setIsNew(false);
    setForm(EMPTY_PROCESS_FORM);
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { mold_process_id: form.mold_process_id };
    if (form.max_mold_length_mm) body.max_mold_length_mm = Number(form.max_mold_length_mm);
    if (form.max_mold_width_mm) body.max_mold_width_mm = Number(form.max_mold_width_mm);
    if (form.max_mold_height_mm) body.max_mold_height_mm = Number(form.max_mold_height_mm);
    if (form.max_part_length_mm) body.max_part_length_mm = Number(form.max_part_length_mm);
    if (form.max_part_width_mm) body.max_part_width_mm = Number(form.max_part_width_mm);
    if (form.max_part_height_mm) body.max_part_height_mm = Number(form.max_part_height_mm);
    if (form.max_tonnage) body.max_tonnage = Number(form.max_tonnage);
    if (form.min_tonnage) body.min_tonnage = Number(form.min_tonnage);
    if (form.max_cavities) body.max_cavities = Number(form.max_cavities);
    if (form.year_started) body.year_started = Number(form.year_started);
    if (form.notes) body.notes = form.notes;
    save.mutate(body);
  }

  const setF = (k: keyof ProcessForm) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const items = list.data;
  const cols = [t("process"), t("maxMoldSize"), t("maxPartSize"), t("tonnage"), t("cavities"), t("year"), t("verification"), t("actions")];
  const COL_COUNT = cols.length;

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-medium text-white">{t("stepProcesses")}</h2>
        <Button variant="primary" onClick={openNew}>
          + {t("addProcess")}
        </Button>
      </div>

      {/* Slide-down form */}
      {(isNew || editing) && (
        <form onSubmit={handleSubmit} className="mb-4 rounded-lg border border-slate-700 bg-slate-900/80 p-4">
          <h3 className="mb-3 text-sm font-medium text-white">{isNew ? t("addProcess") : t("editProcess")}</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Mold Process *</Label>
              <select className={selectClass} value={form.mold_process_id} onChange={setF("mold_process_id")} required>
                <option value="">Select process...</option>
                {(refProcesses.data || []).map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Max Mold Length (mm)</Label>
              <input type="number" className={numInputClass} value={form.max_mold_length_mm} onChange={setF("max_mold_length_mm")} />
            </div>
            <div>
              <Label>Max Mold Width (mm)</Label>
              <input type="number" className={numInputClass} value={form.max_mold_width_mm} onChange={setF("max_mold_width_mm")} />
            </div>
            <div>
              <Label>Max Mold Height (mm)</Label>
              <input type="number" className={numInputClass} value={form.max_mold_height_mm} onChange={setF("max_mold_height_mm")} />
            </div>
            <div>
              <Label>Max Part Length (mm)</Label>
              <input type="number" className={numInputClass} value={form.max_part_length_mm} onChange={setF("max_part_length_mm")} />
            </div>
            <div>
              <Label>Max Part Width (mm)</Label>
              <input type="number" className={numInputClass} value={form.max_part_width_mm} onChange={setF("max_part_width_mm")} />
            </div>
            <div>
              <Label>Max Part Height (mm)</Label>
              <input type="number" className={numInputClass} value={form.max_part_height_mm} onChange={setF("max_part_height_mm")} />
            </div>
            <div>
              <Label>Max Tonnage</Label>
              <input type="number" className={numInputClass} value={form.max_tonnage} onChange={setF("max_tonnage")} />
            </div>
            <div>
              <Label>Min Tonnage</Label>
              <input type="number" className={numInputClass} value={form.min_tonnage} onChange={setF("min_tonnage")} />
            </div>
            <div>
              <Label>Max Cavities</Label>
              <input type="number" className={numInputClass} value={form.max_cavities} onChange={setF("max_cavities")} />
            </div>
            <div>
              <Label>Year Started</Label>
              <input type="number" className={numInputClass} value={form.year_started} onChange={setF("year_started")} />
            </div>
          </div>
          <div className="mt-3">
            <Label>Notes</Label>
            <input type="text" className={numInputClass} value={form.notes} onChange={setF("notes")} />
          </div>
          <div className="mt-3 flex gap-2">
            <Button variant="primary" type="submit" disabled={save.isPending}>
              {save.isPending ? "Saving..." : "Save"}
            </Button>
            <Button variant="outline" type="button" onClick={cancelForm}>
              Cancel
            </Button>
          </div>
          {save.isError && <MutationError error={save.error} />}
        </form>
      )}

      <TableWrap>
        <THead cols={cols} />
        {list.isLoading ? (
          <LoadingRow colSpan={COL_COUNT} />
        ) : !items?.length ? (
          <EmptyRow colSpan={COL_COUNT} />
        ) : (
          <tbody>
            {items.map((item) => (
              <tr key={item.id} className="border-b border-slate-800/50 hover:bg-slate-900/40">
                <td className="px-4 py-3 text-slate-200">{item.mold_processes?.name || "—"}</td>
                <td className="px-4 py-3 text-slate-300">
                  {fmtSize(item.max_mold_length_mm, item.max_mold_width_mm, item.max_mold_height_mm)}
                </td>
                <td className="px-4 py-3 text-slate-300">
                  {fmtSize(item.max_part_length_mm, item.max_part_width_mm, item.max_part_height_mm)}
                </td>
                <td className="px-4 py-3 text-slate-300">
                  {item.min_tonnage || item.max_tonnage
                    ? `${fmt(item.min_tonnage)}–${fmt(item.max_tonnage)} T`
                    : "—"}
                </td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.max_cavities)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.year_started)}</td>
                <td className="px-4 py-3"><VerificationBadge level={item.verification_level} /></td>
                <td className="px-4 py-3">
                  {delConfirm === item.id ? (
                    <span className="inline-flex gap-2">
                      <button
                        className="text-xs text-red-400 hover:text-red-300"
                        onClick={() => remove.mutate(item.id)}
                      >
                        Confirm
                      </button>
                      <button className="text-xs text-slate-400 hover:text-slate-300" onClick={() => setDelConfirm(null)}>
                        Cancel
                      </button>
                    </span>
                  ) : (
                    <span className="inline-flex gap-2">
                      <button className="text-xs text-orange-400 hover:text-orange-300" onClick={() => openEdit(item)}>
                        Edit
                      </button>
                      <button className="text-xs text-red-400 hover:text-red-300" onClick={() => setDelConfirm(item.id)}>
                        Delete
                      </button>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        )}
      </TableWrap>
    </div>
  );
}

/* ================================================================== */
/*  2. Technologies Tab                                                */
/* ================================================================== */

function TechnologiesTab({ token }: { token: string }) {
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);

  const qk = ["supplier-portal", "technologies", token];

  const list = useQuery({
    queryKey: qk,
    queryFn: () => apiFetch<{ data: TechTag[] }>(`${BASE}/capabilities/tags`, { token }).then((r) => r.data),
  });

  const refTags = useQuery({
    queryKey: ["supplier-portal", "ref-capability-tags", token],
    queryFn: () => apiFetch<{ data: RefCapabilityTag[] }>(`${BASE}/reference/capability-tags`, { token }).then((r) => r.data),
  });

  const addTag = useMutation({
    mutationFn: (body: { capability_tag_id: string; notes?: string }) =>
      apiFetch(`${BASE}/capabilities/tags`, { method: "POST", token, body: JSON.stringify(body) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      setAdding(false);
    },
  });

  const removeTag = useMutation({
    mutationFn: (id: string) => apiFetch(`${BASE}/capabilities/tags/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
    },
  });

  const items = list.data || [];
  const existingIds = new Set(items.map((t) => t.capability_tag_id));
  const available = (refTags.data || []).filter((t) => !existingIds.has(t.id));

  // Group existing tags by group_code
  const groups: Record<string, TechTag[]> = {};
  for (const tag of items) {
    const group = tag.capability_tags?.group_code || "other";
    if (!groups[group]) groups[group] = [];
    groups[group].push(tag);
  }

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-medium text-white">Technology Tags</h2>
        <Button variant="primary" onClick={() => setAdding(!adding)} disabled={!available.length}>
          + Add Tag
        </Button>
      </div>

      {adding && (
        <div className="mb-4 rounded-lg border border-slate-700 bg-slate-900/80 p-4">
          <TagAddForm
            available={available}
            isPending={addTag.isPending}
            onSubmit={(capability_tag_id, notes) => addTag.mutate({ capability_tag_id, notes })}
            onCancel={() => setAdding(false)}
          />
          {addTag.isError && <MutationError error={addTag.error} />}
        </div>
      )}

      {list.isLoading ? (
        <p className="text-sm text-slate-400">Loading...</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-slate-500">No data yet. Add your first entry.</p>
      ) : (
        <div className="space-y-4">
          {Object.entries(groups).map(([group, tags]) => (
            <div key={group} className="rounded-lg border border-slate-800 bg-slate-900/40 p-4">
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-500">{group.replace(/_/g, " ")}</h3>
              <div className="flex flex-wrap gap-2">
                {tags.map((tag) => (
                  <span
                    key={tag.id}
                    className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-800 px-3 py-1 text-sm text-slate-200"
                  >
                    {tag.capability_tags?.name || tag.capability_tag_id}
                    <button
                      className="ml-1 text-slate-500 hover:text-red-400"
                      onClick={() => removeTag.mutate(tag.id)}
                      title="Remove"
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function TagAddForm({
  available,
  isPending,
  onSubmit,
  onCancel,
}: {
  available: RefCapabilityTag[];
  isPending: boolean;
  onSubmit: (id: string, notes?: string) => void;
  onCancel: () => void;
}) {
  const [tagId, setTagId] = useState(available[0]?.id || "");
  const [notes, setNotes] = useState("");

  // Group available by group_code for select optgroups
  const grouped: Record<string, RefCapabilityTag[]> = {};
  for (const t of available) {
    if (!grouped[t.group_code]) grouped[t.group_code] = [];
    grouped[t.group_code].push(t);
  }

  return (
    <div className="flex flex-wrap items-end gap-3">
      <div className="min-w-[200px] flex-1">
        <Label>Capability Tag *</Label>
        <select className={selectClass} value={tagId} onChange={(e) => setTagId(e.target.value)}>
          {Object.entries(grouped).map(([group, tags]) => (
            <optgroup key={group} label={group.replace(/_/g, " ")}>
              {tags.map((t) => (
                <option key={t.id} value={t.id}>{t.name}</option>
              ))}
            </optgroup>
          ))}
        </select>
      </div>
      <div className="min-w-[150px] flex-1">
        <Label>Notes</Label>
        <input type="text" className={numInputClass} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </div>
      <Button variant="primary" disabled={isPending || !tagId} onClick={() => onSubmit(tagId, notes || undefined)}>
        {isPending ? "Adding..." : "Add"}
      </Button>
      <Button variant="outline" onClick={onCancel}>
        Cancel
      </Button>
    </div>
  );
}

/* ================================================================== */
/*  3. Experience Tab                                                  */
/* ================================================================== */

type ExperienceForm = {
  application_category_id: string;
  product_family_id: string;
  mold_process_id: string;
  num_molds_completed: string;
  highest_cavity_count: string;
  max_mold_weight_kg: string;
  has_export_experience: boolean;
  export_markets: string;
};

const EMPTY_EXPERIENCE_FORM: ExperienceForm = {
  application_category_id: "",
  product_family_id: "",
  mold_process_id: "",
  num_molds_completed: "",
  highest_cavity_count: "",
  max_mold_weight_kg: "",
  has_export_experience: false,
  export_markets: "",
};

function ExperienceTab({ token }: { token: string }) {
  const t = useTranslations("supplier");
  const qc = useQueryClient();
  const [editing, setEditing] = useState<CategoryExperience | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);
  const [form, setForm] = useState<ExperienceForm>(EMPTY_EXPERIENCE_FORM);

  const qk = ["supplier-portal", "experience", token];

  const list = useQuery({
    queryKey: qk,
    queryFn: () => apiFetch<{ data: CategoryExperience[] }>(`${BASE}/capabilities/experience`, { token }).then((r) => r.data),
  });

  const refCategories = useQuery({
    queryKey: ["supplier-portal", "ref-categories", token],
    queryFn: () => apiFetch<{ data: RefCategory[] }>(`${BASE}/reference/categories`, { token }).then((r) => r.data),
  });

  const refFamilies = useQuery({
    queryKey: ["supplier-portal", "ref-product-families", token],
    queryFn: () => apiFetch<{ data: RefProductFamily[] }>(`${BASE}/reference/product-families`, { token }).then((r) => r.data),
  });

  const refProcesses = useQuery({
    queryKey: ["supplier-portal", "ref-mold-processes-exp", token],
    queryFn: () => apiFetch<{ data: RefMoldProcess[] }>(`${BASE}/reference/mold-processes`, { token }).then((r) => r.data),
  });

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (editing && !isNew) {
        return apiFetch(`${BASE}/capabilities/experience/${editing.id}`, { method: "PATCH", token, body: JSON.stringify(body) });
      }
      return apiFetch(`${BASE}/capabilities/experience`, { method: "POST", token, body: JSON.stringify(body) });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      cancelForm();
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => apiFetch(`${BASE}/capabilities/experience/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      setDelConfirm(null);
    },
  });

  function openNew() {
    setEditing(null);
    setIsNew(true);
    setForm(EMPTY_EXPERIENCE_FORM);
  }

  function openEdit(item: CategoryExperience) {
    setEditing(item);
    setIsNew(false);
    setForm({
      application_category_id: item.application_category_id,
      product_family_id: item.product_family_id || "",
      mold_process_id: item.mold_process_id || "",
      num_molds_completed: fmt(item.num_molds_completed),
      highest_cavity_count: fmt(item.highest_cavity_count),
      max_mold_weight_kg: fmt(item.max_mold_weight_kg),
      has_export_experience: !!item.has_export_experience,
      export_markets: item.export_markets || "",
    });
  }

  function cancelForm() {
    setEditing(null);
    setIsNew(false);
    setForm(EMPTY_EXPERIENCE_FORM);
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { application_category_id: form.application_category_id };
    if (form.product_family_id) body.product_family_id = form.product_family_id;
    if (form.mold_process_id) body.mold_process_id = form.mold_process_id;
    if (form.num_molds_completed) body.num_molds_completed = Number(form.num_molds_completed);
    if (form.highest_cavity_count) body.highest_cavity_count = Number(form.highest_cavity_count);
    if (form.max_mold_weight_kg) body.max_mold_weight_kg = Number(form.max_mold_weight_kg);
    body.has_export_experience = form.has_export_experience;
    if (form.export_markets) body.export_markets = form.export_markets;
    save.mutate(body);
  }

  const setF = (k: keyof ExperienceForm) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const items = list.data;
  const cols = [t("categoryCol"), t("productFamily"), t("process"), t("numMolds"), t("maxCavity"), t("weightKg"), t("export"), t("markets"), t("verification"), t("actions")];
  const COL_COUNT = cols.length;

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-medium text-white">{t("stepExperience")}</h2>
        <Button variant="primary" onClick={openNew}>
          + {t("addExperience")}
        </Button>
      </div>

      {(isNew || editing) && (
        <form onSubmit={handleSubmit} className="mb-4 rounded-lg border border-slate-700 bg-slate-900/80 p-4">
          <h3 className="mb-3 text-sm font-medium text-white">{isNew ? t("addExperience") : t("editExperience")}</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Application Category *</Label>
              <select className={selectClass} value={form.application_category_id} onChange={setF("application_category_id")} required>
                <option value="">Select category...</option>
                {(refCategories.data || []).map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Product Family</Label>
              <select className={selectClass} value={form.product_family_id} onChange={setF("product_family_id")}>
                <option value="">Select family...</option>
                {(refFamilies.data || []).map((f) => (
                  <option key={f.id} value={f.id}>{f.name}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Mold Process</Label>
              <select className={selectClass} value={form.mold_process_id} onChange={setF("mold_process_id")}>
                <option value="">Select process...</option>
                {(refProcesses.data || []).map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            </div>
            <div>
              <Label># Molds Completed</Label>
              <input type="number" className={numInputClass} value={form.num_molds_completed} onChange={setF("num_molds_completed")} />
            </div>
            <div>
              <Label>Highest Cavity Count</Label>
              <input type="number" className={numInputClass} value={form.highest_cavity_count} onChange={setF("highest_cavity_count")} />
            </div>
            <div>
              <Label>Max Mold Weight (kg)</Label>
              <input type="number" className={numInputClass} value={form.max_mold_weight_kg} onChange={setF("max_mold_weight_kg")} />
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-end gap-3">
            <label className="flex items-center gap-2 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={form.has_export_experience}
                onChange={(e) => setForm((f) => ({ ...f, has_export_experience: e.target.checked }))}
              />
              Has export experience
            </label>
            <div className="min-w-[200px] flex-1">
              <Label>Export Markets</Label>
              <input type="text" className={numInputClass} value={form.export_markets} onChange={setF("export_markets")} />
            </div>
          </div>
          <div className="mt-3 flex gap-2">
            <Button variant="primary" type="submit" disabled={save.isPending}>
              {save.isPending ? "Saving..." : "Save"}
            </Button>
            <Button variant="outline" type="button" onClick={cancelForm}>
              Cancel
            </Button>
          </div>
          {save.isError && <MutationError error={save.error} />}
        </form>
      )}

      <TableWrap>
        <THead cols={cols} />
        {list.isLoading ? (
          <LoadingRow colSpan={COL_COUNT} />
        ) : !items?.length ? (
          <EmptyRow colSpan={COL_COUNT} />
        ) : (
          <tbody>
            {items.map((item) => (
              <tr key={item.id} className="border-b border-slate-800/50 hover:bg-slate-900/40">
                <td className="px-4 py-3 text-slate-200">{item.application_categories?.name || "—"}</td>
                <td className="px-4 py-3 text-slate-300">{item.product_families?.name || "—"}</td>
                <td className="px-4 py-3 text-slate-300">{item.mold_processes?.name || "—"}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.num_molds_completed)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.highest_cavity_count)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.max_mold_weight_kg)}</td>
                <td className="px-4 py-3 text-slate-300">{item.has_export_experience ? "Yes" : "No"}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.export_markets)}</td>
                <td className="px-4 py-3"><VerificationBadge level={item.verification_level} /></td>
                <td className="px-4 py-3">
                  {delConfirm === item.id ? (
                    <span className="inline-flex gap-2">
                      <button className="text-xs text-red-400 hover:text-red-300" onClick={() => remove.mutate(item.id)}>Confirm</button>
                      <button className="text-xs text-slate-400 hover:text-slate-300" onClick={() => setDelConfirm(null)}>Cancel</button>
                    </span>
                  ) : (
                    <span className="inline-flex gap-2">
                      <button className="text-xs text-orange-400 hover:text-orange-300" onClick={() => openEdit(item)}>Edit</button>
                      <button className="text-xs text-red-400 hover:text-red-300" onClick={() => setDelConfirm(item.id)}>Delete</button>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        )}
      </TableWrap>
    </div>
  );
}

/* ================================================================== */
/*  4. Equipment Tab                                                   */
/* ================================================================== */

type EquipmentForm = {
  equipment_type_id: string;
  machine_count: string;
  brand: string;
  model: string;
  year_manufactured: string;
  condition: string;
  notes: string;
  /* dynamic attribute fields stored as key->string */
  attrValues: Record<string, string>;
};

const EMPTY_EQUIPMENT_FORM: EquipmentForm = {
  equipment_type_id: "",
  machine_count: "",
  brand: "",
  model: "",
  year_manufactured: "",
  condition: "",
  notes: "",
  attrValues: {},
};

function EquipmentTab({ token }: { token: string }) {
  const t = useTranslations("supplier");
  const qc = useQueryClient();
  const [editing, setEditing] = useState<Equipment | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);
  const [expandedAttr, setExpandedAttr] = useState<string | null>(null);
  const [form, setForm] = useState<EquipmentForm>(EMPTY_EQUIPMENT_FORM);

  const qk = ["supplier-portal", "equipment", token];

  const list = useQuery({
    queryKey: qk,
    queryFn: () => apiFetch<{ data: Equipment[] }>(`${BASE}/equipments`, { token }).then((r) => r.data),
  });

  const refTypes = useQuery({
    queryKey: ["supplier-portal", "ref-equipment-types", token],
    queryFn: () => apiFetch<{ data: RefEquipmentType[] }>(`${BASE}/reference/equipment-types`, { token }).then((r) => r.data),
  });

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (editing && !isNew) {
        return apiFetch(`${BASE}/equipments/${editing.id}`, { method: "PATCH", token, body: JSON.stringify(body) });
      }
      return apiFetch(`${BASE}/equipments`, { method: "POST", token, body: JSON.stringify(body) });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      cancelForm();
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => apiFetch(`${BASE}/equipments/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      setDelConfirm(null);
    },
  });

  function getSelectedTypeSchema() {
    if (!form.equipment_type_id || !refTypes.data) return null;
    return refTypes.data.find((t) => t.id === form.equipment_type_id)?.attribute_schema || null;
  }

  function openNew() {
    setEditing(null);
    setIsNew(true);
    setForm(EMPTY_EQUIPMENT_FORM);
  }

  function openEdit(item: Equipment) {
    setEditing(item);
    setIsNew(false);
    const existingAttrs: Record<string, string> = {};
    if (item.attributes && typeof item.attributes === "object") {
      for (const [k, v] of Object.entries(item.attributes)) {
        existingAttrs[k] = String(v ?? "");
      }
    }
    setForm({
      equipment_type_id: item.equipment_type_id,
      machine_count: fmt(item.machine_count),
      brand: item.brand || "",
      model: item.model || "",
      year_manufactured: fmt(item.year_manufactured),
      condition: item.condition || "",
      notes: item.notes || "",
      attrValues: existingAttrs,
    });
  }

  function cancelForm() {
    setEditing(null);
    setIsNew(false);
    setForm(EMPTY_EQUIPMENT_FORM);
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { equipment_type_id: form.equipment_type_id };
    if (form.machine_count) body.machine_count = Number(form.machine_count);
    if (form.brand) body.brand = form.brand;
    if (form.model) body.model = form.model;
    if (form.year_manufactured) body.year_manufactured = Number(form.year_manufactured);
    if (form.condition) body.condition = form.condition;
    if (form.notes) body.notes = form.notes;
    // Convert attrValues to proper types based on schema
    const schema = getSelectedTypeSchema();
    if (schema && Object.keys(form.attrValues).length > 0) {
      const attrs: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(form.attrValues)) {
        if (v === "") continue;
        const fieldDef = (schema as Record<string, Record<string, unknown>>)[k];
        if (fieldDef?.type === "number" || fieldDef?.type === "integer") {
          attrs[k] = Number(v);
        } else {
          attrs[k] = v;
        }
      }
      if (Object.keys(attrs).length > 0) body.attributes = attrs;
    }
    save.mutate(body);
  }

  const setF = (k: keyof Omit<EquipmentForm, "attrValues">) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const setAttr = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, attrValues: { ...f.attrValues, [k]: e.target.value } }));

  const items = list.data;
  const cols = [t("type"), t("categoryCol"), t("brand"), t("model"), t("year"), t("condition"), t("attributes"), t("actions")];
  const COL_COUNT = cols.length;
  const attrSchema = getSelectedTypeSchema();
  const attrFields = attrSchema ? Object.entries(attrSchema as Record<string, Record<string, unknown>>) : [];

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-medium text-white">{t("equipment")}</h2>
        <Button variant="primary" onClick={openNew}>
          + {t("addEquipment")}
        </Button>
      </div>

      {(isNew || editing) && (
        <form onSubmit={handleSubmit} className="mb-4 rounded-lg border border-slate-700 bg-slate-900/80 p-4">
          <h3 className="mb-3 text-sm font-medium text-white">{isNew ? t("addEquipment") : t("addEquipment")}</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Equipment Type *</Label>
              <select className={selectClass} value={form.equipment_type_id} onChange={setF("equipment_type_id")} required>
                <option value="">Select type...</option>
                {(refTypes.data || []).map((t) => (
                  <option key={t.id} value={t.id}>{t.name}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Machine Count</Label>
              <input type="number" className={numInputClass} value={form.machine_count} onChange={setF("machine_count")} />
            </div>
            <div>
              <Label>Brand</Label>
              <input type="text" className={numInputClass} value={form.brand} onChange={setF("brand")} />
            </div>
            <div>
              <Label>Model</Label>
              <input type="text" className={numInputClass} value={form.model} onChange={setF("model")} />
            </div>
            <div>
              <Label>Year Manufactured</Label>
              <input type="number" className={numInputClass} value={form.year_manufactured} onChange={setF("year_manufactured")} />
            </div>
            <div>
              <Label>Condition</Label>
              <select className={selectClass} value={form.condition} onChange={setF("condition")}>
                <option value="">Select...</option>
                {["New", "Excellent", "Good", "Fair", "Needs Repair", "Decommissioned"].map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
          </div>
          {attrFields.length > 0 && (
            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {attrFields.map(([key, def]) => (
                <div key={key}>
                  <Label>{String((def as Record<string, unknown>).label || key)}</Label>
                  <input
                    type={(def as Record<string, string>).type === "number" || (def as Record<string, string>).type === "integer" ? "number" : "text"}
                    className={numInputClass}
                    value={form.attrValues[key] || ""}
                    onChange={setAttr(key)}
                    placeholder={String((def as Record<string, unknown>).description || "")}
                  />
                </div>
              ))}
            </div>
          )}
          <div className="mt-3">
            <Label>Notes</Label>
            <input type="text" className={numInputClass} value={form.notes} onChange={setF("notes")} />
          </div>
          <div className="mt-3 flex gap-2">
            <Button variant="primary" type="submit" disabled={save.isPending}>
              {save.isPending ? "Saving..." : "Save"}
            </Button>
            <Button variant="outline" type="button" onClick={cancelForm}>
              Cancel
            </Button>
          </div>
          {save.isError && <MutationError error={save.error} />}
        </form>
      )}

      <TableWrap>
        <THead cols={cols} />
        {list.isLoading ? (
          <LoadingRow colSpan={COL_COUNT} />
        ) : !items?.length ? (
          <EmptyRow colSpan={COL_COUNT} />
        ) : (
          <tbody>
            {items.map((item) => (
              <tr key={item.id} className="border-b border-slate-800/50 hover:bg-slate-900/40">
                <td className="px-4 py-3 text-slate-200">{item.equipment_types?.name || "—"}</td>
                <td className="px-4 py-3 text-slate-300">{item.equipment_types?.category || "—"}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.brand)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.model)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.year_manufactured)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.condition)}</td>
                <td className="px-4 py-3">
                  {item.attributes && Object.keys(item.attributes).length > 0 ? (
                    <button
                      className="text-xs text-orange-400 hover:text-orange-300"
                      onClick={() => setExpandedAttr(expandedAttr === item.id ? null : item.id)}
                    >
                      {expandedAttr === item.id ? "Hide" : "Show"} ({Object.keys(item.attributes).length})
                    </button>
                  ) : (
                    <span className="text-xs text-slate-500">—</span>
                  )}
                </td>
                <td className="px-4 py-3">
                  {delConfirm === item.id ? (
                    <span className="inline-flex gap-2">
                      <button className="text-xs text-red-400 hover:text-red-300" onClick={() => remove.mutate(item.id)}>Confirm</button>
                      <button className="text-xs text-slate-400 hover:text-slate-300" onClick={() => setDelConfirm(null)}>Cancel</button>
                    </span>
                  ) : (
                    <span className="inline-flex gap-2">
                      <button className="text-xs text-orange-400 hover:text-orange-300" onClick={() => openEdit(item)}>Edit</button>
                      <button className="text-xs text-red-400 hover:text-red-300" onClick={() => setDelConfirm(item.id)}>Delete</button>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        )}
      </TableWrap>

      {expandedAttr && items?.filter((i) => i.id === expandedAttr && i.attributes).map((i) => (
        <div key={`${i.id}-attrs`} className="mt-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3">
          <pre className="text-xs text-slate-300 whitespace-pre-wrap">
            {JSON.stringify(i.attributes, null, 2)}
          </pre>
        </div>
      ))}
    </div>
  );
}

/* ================================================================== */
/*  5. Data Tab (Evidence + Quotations)                                */
/* ================================================================== */

/* --- Evidence sub-section --- */

type EvidenceForm = {
  evidence_type: string;
  capability_scope: string;
  scope_ref_id: string;
  title: string;
  description: string;
  evidence_date: string;
  confidential: boolean;
};

const EMPTY_EVIDENCE_FORM: EvidenceForm = {
  evidence_type: "",
  capability_scope: "",
  scope_ref_id: "",
  title: "",
  description: "",
  evidence_date: "",
  confidential: false,
};

function EvidenceSection({ token }: { token: string }) {
  const qc = useQueryClient();
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);
  const [form, setForm] = useState<EvidenceForm>(EMPTY_EVIDENCE_FORM);

  const qk = ["supplier-portal", "evidence", token];

  const list = useQuery({
    queryKey: qk,
    queryFn: () => apiFetch<{ data: Evidence[] }>(`${BASE}/evidence`, { token }).then((r) => r.data),
  });

  const refTypes = useQuery({
    queryKey: ["supplier-portal", "ref-evidence-types", token],
    queryFn: () => apiFetch<{ data: string[] }>(`${BASE}/reference/evidence-types`, { token }).then((r) => r.data),
  });

  const add = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch(`${BASE}/evidence`, { method: "POST", token, body: JSON.stringify(body) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      setIsNew(false);
      setForm(EMPTY_EVIDENCE_FORM);
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => apiFetch(`${BASE}/evidence/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "profile", token] });
      setDelConfirm(null);
    },
  });

  const setF = (k: keyof EvidenceForm) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { evidence_type: form.evidence_type, title: form.title };
    if (form.capability_scope) body.capability_scope = form.capability_scope;
    if (form.scope_ref_id) body.scope_ref_id = form.scope_ref_id;
    if (form.description) body.description = form.description;
    if (form.evidence_date) body.evidence_date = form.evidence_date;
    body.confidential = form.confidential;
    add.mutate(body);
  }

  const items = list.data;
  const cols = ["Type", "Title", "Date", "Scope", "Verification", "Confidential", "Actions"];
  const COL_COUNT = cols.length;

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-base font-medium text-white">Evidence</h3>
        <Button variant="primary" onClick={() => { setIsNew(!isNew); setForm(EMPTY_EVIDENCE_FORM); }}>
          + Add Evidence
        </Button>
      </div>

      {isNew && (
        <form onSubmit={handleSubmit} className="mb-4 rounded-lg border border-slate-700 bg-slate-900/80 p-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Evidence Type *</Label>
              <select className={selectClass} value={form.evidence_type} onChange={setF("evidence_type")} required>
                <option value="">Select type...</option>
                {(refTypes.data || []).map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Capability Scope</Label>
              <select className={selectClass} value={form.capability_scope} onChange={setF("capability_scope")}>
                <option value="">None</option>
                <option value="process">Process</option>
                <option value="technology">Technology</option>
                <option value="experience">Experience</option>
                <option value="equipment">Equipment</option>
              </select>
            </div>
            <div>
              <Label>Scope Ref ID</Label>
              <input type="text" className={numInputClass} value={form.scope_ref_id} onChange={setF("scope_ref_id")} />
            </div>
            <div className="sm:col-span-2">
              <Label>Title *</Label>
              <input type="text" className={numInputClass} value={form.title} onChange={setF("title")} required />
            </div>
            <div>
              <Label>Evidence Date</Label>
              <input type="date" className={numInputClass} value={form.evidence_date} onChange={setF("evidence_date")} />
            </div>
          </div>
          <div className="mt-3">
            <Label>Description</Label>
            <input type="text" className={numInputClass} value={form.description} onChange={setF("description")} />
          </div>
          <div className="mt-3">
            <label className="flex items-center gap-2 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={form.confidential}
                onChange={(e) => setForm((f) => ({ ...f, confidential: e.target.checked }))}
              />
              Confidential
            </label>
          </div>
          <div className="mt-3 flex gap-2">
            <Button variant="primary" type="submit" disabled={add.isPending}>
              {add.isPending ? "Adding..." : "Add"}
            </Button>
            <Button variant="outline" type="button" onClick={() => { setIsNew(false); setForm(EMPTY_EVIDENCE_FORM); }}>
              Cancel
            </Button>
          </div>
          {add.isError && <MutationError error={add.error} />}
        </form>
      )}

      <TableWrap>
        <THead cols={cols} />
        {list.isLoading ? (
          <LoadingRow colSpan={COL_COUNT} />
        ) : !items?.length ? (
          <EmptyRow colSpan={COL_COUNT} />
        ) : (
          <tbody>
            {items.map((item) => (
              <tr key={item.id} className="border-b border-slate-800/50 hover:bg-slate-900/40">
                <td className="px-4 py-3 text-slate-200">{item.evidence_type}</td>
                <td className="px-4 py-3 text-slate-200">{item.title}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.evidence_date)}</td>
                <td className="px-4 py-3 text-slate-300">
                  {item.capability_scope ? (
                    <span className="inline-block rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">{item.capability_scope}</span>
                  ) : "—"}
                </td>
                <td className="px-4 py-3"><VerificationBadge level={item.verification_level} /></td>
                <td className="px-4 py-3">
                  {item.confidential ? (
                    <span className="inline-block rounded-full bg-amber-900/50 px-2 py-0.5 text-xs text-amber-300">Confidential</span>
                  ) : (
                    <span className="text-xs text-slate-500">Public</span>
                  )}
                </td>
                <td className="px-4 py-3">
                  {delConfirm === item.id ? (
                    <span className="inline-flex gap-2">
                      <button className="text-xs text-red-400 hover:text-red-300" onClick={() => remove.mutate(item.id)}>Confirm</button>
                      <button className="text-xs text-slate-400 hover:text-slate-300" onClick={() => setDelConfirm(null)}>Cancel</button>
                    </span>
                  ) : (
                    <button className="text-xs text-red-400 hover:text-red-300" onClick={() => setDelConfirm(item.id)}>Delete</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        )}
      </TableWrap>
    </div>
  );
}

/* --- Quotations sub-section --- */

type QuotationForm = {
  application_category_id: string;
  product_family_id: string;
  mold_process_id: string;
  mold_length_mm: string;
  mold_width_mm: string;
  mold_height_mm: string;
  cavities: string;
  material: string;
  quoted_price: string;
  currency: string;
  quotation_date: string;
  internal_notes: string;
};

const EMPTY_QUOTATION_FORM: QuotationForm = {
  application_category_id: "",
  product_family_id: "",
  mold_process_id: "",
  mold_length_mm: "",
  mold_width_mm: "",
  mold_height_mm: "",
  cavities: "",
  material: "",
  quoted_price: "",
  currency: "CNY",
  quotation_date: "",
  internal_notes: "",
};

function QuotationsSection({ token }: { token: string }) {
  const qc = useQueryClient();
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);
  const [form, setForm] = useState<QuotationForm>(EMPTY_QUOTATION_FORM);

  const qk = ["supplier-portal", "quotations", token];

  const list = useQuery({
    queryKey: qk,
    queryFn: () => apiFetch<{ data: Quotation[] }>(`${BASE}/quotations`, { token }).then((r) => r.data),
  });

  const refCategories = useQuery({
    queryKey: ["supplier-portal", "ref-categories-qt", token],
    queryFn: () => apiFetch<{ data: RefCategory[] }>(`${BASE}/reference/categories`, { token }).then((r) => r.data),
  });

  const refFamilies = useQuery({
    queryKey: ["supplier-portal", "ref-families-qt", token],
    queryFn: () => apiFetch<{ data: RefProductFamily[] }>(`${BASE}/reference/product-families`, { token }).then((r) => r.data),
  });

  const refProcesses = useQuery({
    queryKey: ["supplier-portal", "ref-processes-qt", token],
    queryFn: () => apiFetch<{ data: RefMoldProcess[] }>(`${BASE}/reference/mold-processes`, { token }).then((r) => r.data),
  });

  const add = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch(`${BASE}/quotations`, { method: "POST", token, body: JSON.stringify(body) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      setIsNew(false);
      setForm(EMPTY_QUOTATION_FORM);
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => apiFetch(`${BASE}/quotations/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk });
      setDelConfirm(null);
    },
  });

  const setF = (k: keyof QuotationForm) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = {};
    if (form.application_category_id) body.application_category_id = form.application_category_id;
    if (form.product_family_id) body.product_family_id = form.product_family_id;
    if (form.mold_process_id) body.mold_process_id = form.mold_process_id;
    if (form.mold_length_mm) body.mold_length_mm = Number(form.mold_length_mm);
    if (form.mold_width_mm) body.mold_width_mm = Number(form.mold_width_mm);
    if (form.mold_height_mm) body.mold_height_mm = Number(form.mold_height_mm);
    if (form.cavities) body.cavities = Number(form.cavities);
    if (form.material) body.material = form.material;
    if (form.quoted_price) body.quoted_price = Number(form.quoted_price);
    if (form.currency) body.currency = form.currency;
    if (form.quotation_date) body.quotation_date = form.quotation_date;
    if (form.internal_notes) body.internal_notes = form.internal_notes;
    add.mutate(body);
  }

  const items = list.data;
  const cols = ["Category", "Family", "Mold Size", "Cavities", "Material", "Price", "Currency", "Date", "Outcome", "Actions"];
  const COL_COUNT = cols.length;

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-base font-medium text-white">Historical Quotations</h3>
        <Button variant="primary" onClick={() => { setIsNew(!isNew); setForm(EMPTY_QUOTATION_FORM); }}>
          + Add Quotation
        </Button>
      </div>

      {isNew && (
        <form onSubmit={handleSubmit} className="mb-4 rounded-lg border border-slate-700 bg-slate-900/80 p-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Application Category</Label>
              <select className={selectClass} value={form.application_category_id} onChange={setF("application_category_id")}>
                <option value="">Select...</option>
                {(refCategories.data || []).map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Product Family</Label>
              <select className={selectClass} value={form.product_family_id} onChange={setF("product_family_id")}>
                <option value="">Select...</option>
                {(refFamilies.data || []).map((f) => (
                  <option key={f.id} value={f.id}>{f.name}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Mold Process</Label>
              <select className={selectClass} value={form.mold_process_id} onChange={setF("mold_process_id")}>
                <option value="">Select...</option>
                {(refProcesses.data || []).map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Mold Length (mm)</Label>
              <input type="number" className={numInputClass} value={form.mold_length_mm} onChange={setF("mold_length_mm")} />
            </div>
            <div>
              <Label>Mold Width (mm)</Label>
              <input type="number" className={numInputClass} value={form.mold_width_mm} onChange={setF("mold_width_mm")} />
            </div>
            <div>
              <Label>Mold Height (mm)</Label>
              <input type="number" className={numInputClass} value={form.mold_height_mm} onChange={setF("mold_height_mm")} />
            </div>
            <div>
              <Label>Cavities</Label>
              <input type="number" className={numInputClass} value={form.cavities} onChange={setF("cavities")} />
            </div>
            <div>
              <Label>Material</Label>
              <input type="text" className={numInputClass} value={form.material} onChange={setF("material")} />
            </div>
            <div>
              <Label>Quoted Price</Label>
              <input type="number" step="0.01" className={numInputClass} value={form.quoted_price} onChange={setF("quoted_price")} />
            </div>
            <div>
              <Label>Currency</Label>
              <select className={selectClass} value={form.currency} onChange={setF("currency")}>
                {["CNY", "USD", "EUR", "JPY"].map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div>
              <Label>Quotation Date</Label>
              <input type="date" className={numInputClass} value={form.quotation_date} onChange={setF("quotation_date")} />
            </div>
          </div>
          <div className="mt-3">
            <Label>Internal Notes</Label>
            <input type="text" className={numInputClass} value={form.internal_notes} onChange={setF("internal_notes")} />
          </div>
          <div className="mt-3 flex gap-2">
            <Button variant="primary" type="submit" disabled={add.isPending}>
              {add.isPending ? "Adding..." : "Add"}
            </Button>
            <Button variant="outline" type="button" onClick={() => { setIsNew(false); setForm(EMPTY_QUOTATION_FORM); }}>
              Cancel
            </Button>
          </div>
          {add.isError && <MutationError error={add.error} />}
        </form>
      )}

      <TableWrap>
        <THead cols={cols} />
        {list.isLoading ? (
          <LoadingRow colSpan={COL_COUNT} />
        ) : !items?.length ? (
          <EmptyRow colSpan={COL_COUNT} />
        ) : (
          <tbody>
            {items.map((item) => (
              <tr key={item.id} className="border-b border-slate-800/50 hover:bg-slate-900/40">
                <td className="px-4 py-3 text-slate-200">{item.application_categories?.name || "—"}</td>
                <td className="px-4 py-3 text-slate-300">{item.product_families?.name || "—"}</td>
                <td className="px-4 py-3 text-slate-300">{fmtSize(item.mold_length_mm, item.mold_width_mm, item.mold_height_mm)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.cavities)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.material)}</td>
                <td className="px-4 py-3 text-slate-300">{item.quoted_price != null ? Number(item.quoted_price).toLocaleString() : "—"}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.currency)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.quotation_date)}</td>
                <td className="px-4 py-3 text-slate-300">{fmt(item.outcome)}</td>
                <td className="px-4 py-3">
                  {delConfirm === item.id ? (
                    <span className="inline-flex gap-2">
                      <button className="text-xs text-red-400 hover:text-red-300" onClick={() => remove.mutate(item.id)}>Confirm</button>
                      <button className="text-xs text-slate-400 hover:text-slate-300" onClick={() => setDelConfirm(null)}>Cancel</button>
                    </span>
                  ) : (
                    <button className="text-xs text-red-400 hover:text-red-300" onClick={() => setDelConfirm(item.id)}>Delete</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        )}
      </TableWrap>
    </div>
  );
}

/* ================================================================== */
/*  6. Opportunities Tab                                               */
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

/* --- Opportunity list row --- */

function OpportunityListRow({
  opp,
  onClick,
}: {
  opp: Opportunity;
  onClick: () => void;
}) {
  return (
    <tr
      className="cursor-pointer border-b border-slate-800 transition-colors hover:bg-slate-800/40"
      onClick={onClick}
    >
      <td className="px-4 py-3 font-medium text-slate-100">{opp.rfq_title}</td>
      <td className="px-4 py-3">
        <OpportunityStatusBadge status={opp.status} />
      </td>
      <td className="px-4 py-3">
        <MatchScoreBar score={opp.match_score} />
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-sm text-slate-400">
        {opp.dispatched_at ? new Date(opp.dispatched_at).toLocaleDateString() : "—"}
      </td>
    </tr>
  );
}

/* --- Quotation submission form --- */

type OppQuotationFormState = {
  amount: string;
  currency: string;
  lead_time_days: string;
  validity_days: string;
  notes: string;
  commercial_terms: string;
};

const EMPTY_OPP_QUOTATION_FORM: OppQuotationFormState = {
  amount: "",
  currency: "USD",
  lead_time_days: "",
  validity_days: "",
  notes: "",
  commercial_terms: "",
};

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
  const [form, setForm] = useState<OppQuotationFormState>(EMPTY_OPP_QUOTATION_FORM);
  const [validationError, setValidationError] = useState<string | null>(null);

  const submitMutation = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch(`${BASE}/opportunities/${opportunityId}/quotation`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["supplier-portal", "opportunity-detail", opportunityId] });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "opportunities"] });
      setForm(EMPTY_OPP_QUOTATION_FORM);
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
    if (form.validity_days) body.validity_days = parseInt(form.validity_days, 10);
    if (form.notes) body.notes = form.notes;
    if (form.commercial_terms) body.commercial_terms = form.commercial_terms;

    submitMutation.mutate(body);
  }

  function setField(key: keyof OppQuotationFormState, value: string) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <h4 className="text-sm font-semibold text-slate-200">{t("submitQuote")}</h4>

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
          <Label>{t("validity")}</Label>
          <Input
            type="number"
            min="1"
            placeholder="e.g. 90"
            value={form.validity_days}
            onChange={(e) => setField("validity_days", e.target.value)}
          />
        </div>
      </div>

      <div>
        <Label>{t("shippingTerms")}</Label>
        <Input
          placeholder="e.g. FOB Shanghai"
          value={form.commercial_terms}
          onChange={(e) => setField("commercial_terms", e.target.value)}
        />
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

/* --- Decline form --- */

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
      qc.invalidateQueries({ queryKey: ["supplier-portal", "opportunity-detail", opportunityId] });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "opportunities"] });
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
      <div className="flex gap-2">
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

/* --- Opportunity detail view --- */

function OpportunityDetail({
  opportunityId,
  token,
  onBack,
}: {
  opportunityId: string;
  token: string;
  onBack: () => void;
}) {
  const qc = useQueryClient();
  const t = useTranslations("supplier");
  const [showDeclineForm, setShowDeclineForm] = useState(false);
  const [quotationSuccess, setQuotationSuccess] = useState(false);

  const detail = useQuery({
    queryKey: ["supplier-portal", "opportunity-detail", opportunityId],
    enabled: !!opportunityId,
    queryFn: () =>
      apiFetch<{ data: OpportunityDetail }>(`${BASE}/opportunities/${opportunityId}`, { token }).then(
        (r) => r.data,
      ),
  });

  const acceptMutation = useMutation({
    mutationFn: () =>
      apiFetch(`${BASE}/opportunities/${opportunityId}/accept`, {
        method: "POST",
        token,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["supplier-portal", "opportunity-detail", opportunityId] });
      qc.invalidateQueries({ queryKey: ["supplier-portal", "opportunities"] });
    },
  });

  if (detail.isLoading) {
    return (
      <div className="py-12 text-center text-sm text-slate-400">{t("loadingDetails")}</div>
    );
  }

  if (detail.isError || !detail.data) {
    return (
      <div className="space-y-4">
        <Button variant="ghost" onClick={onBack}>
          ← {t("backToOpportunities")}
        </Button>
        <div className="rounded-lg border border-red-900/50 bg-red-950/20 p-4">
          <p className="text-sm text-red-400">
            {isAPIError(detail.error) ? detail.error.message : t("loadDetailsFailed")}
          </p>
        </div>
      </div>
    );
  }

  const opp = detail.data;
  const canAcceptDecline = opp.status === "assigned" || opp.status === "viewed";
  const canSubmitQuotation = opp.status === "accepted" || opp.status === "quotation_submitted";

  return (
    <div className="space-y-6">
      {/* Back button */}
      <Button variant="ghost" onClick={onBack}>
        ← {t("backToOpportunities")}
      </Button>

      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h3 className="text-lg font-semibold text-white">{opp.rfq_title}</h3>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <OpportunityStatusBadge status={opp.status} />
            <MatchScoreBar score={opp.match_score} />
          </div>
        </div>
        <span className="text-sm text-slate-500">
            {t("dispatched", { date: opp.dispatched_at ? new Date(opp.dispatched_at).toLocaleDateString() : "—" })}
        </span>
      </div>

      {/* RFQ info card */}
      <Card>
        <h4 className="mb-3 text-sm font-semibold text-slate-200">{t("rfqInformation")}</h4>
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
            <h4 className="mb-3 text-sm font-semibold text-slate-200">{t("matchReasons")}</h4>
          <ul className="space-y-1.5">
            {opp.match_reasons.map((reason, i) => (
              <li key={i} className="flex items-start gap-2 text-sm text-slate-300">
                <span className="mt-0.5 text-orange-500">•</span>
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
                onClick={onBack}
                className="text-orange-400 underline hover:text-orange-300"
              >
                {t("returnToList")}
            </button>
          </p>
        </div>
      )}

      {/* Previous quotation versions */}
      {opp.quotations && opp.quotations.length > 0 && (
        <Card>
          <h4 className="mb-3 text-sm font-semibold text-slate-200">
            {t("quotationHistory", { count: opp.quotations.length })}
          </h4>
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
                      {q.lead_time_days ? `${q.lead_time_days}d` : "—"}
                    </td>
                    <td className="px-4 py-3 text-slate-300">
                      {q.validity_days ? `${q.validity_days}d` : "—"}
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
  );
}

/* --- Main Opportunities tab --- */

function OpportunitiesTab({ token }: { token: string }) {
  const t = useTranslations("supplier");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const opportunities = useQuery({
    queryKey: ["supplier-portal", "opportunities"],
    enabled: !!token,
    queryFn: () =>
      apiFetch<{ data: Opportunity[] }>(`${BASE}/opportunities`, { token }).then((r) => r.data),
  });

  if (selectedId) {
    return (
      <OpportunityDetail
        opportunityId={selectedId}
        token={token}
        onBack={() => setSelectedId(null)}
      />
    );
  }

  return (
    <div className="space-y-4">
      <h3 className="text-lg font-semibold text-white">{t("opportunitiesTitle")}</h3>

      {opportunities.isLoading && (
        <p className="py-8 text-center text-sm text-slate-400">{t("loadingOpportunities")}</p>
      )}

      {opportunities.isError && (
        <div className="rounded-lg border border-red-900/50 bg-red-950/20 p-4">
          <p className="text-sm text-red-400">
            {isAPIError(opportunities.error)
              ? opportunities.error.message
              : t("loadOpportunitiesFailed")}
          </p>
        </div>
      )}

      {opportunities.data && opportunities.data.length === 0 && (
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-8 text-center">
          <p className="text-sm text-slate-400">{t("emptyOpportunities")}</p>
          <p className="mt-1 text-xs text-slate-500">
            {t("emptyHint")}
          </p>
        </div>
      )}

      {opportunities.data && opportunities.data.length > 0 && (
        <TableWrap>
          <THead cols={[t("rfqTitleCol"), t("quoteStatus"), t("matchScore"), t("colDate")]} />
          <tbody>
            {opportunities.data.map((opp) => (
              <OpportunityListRow
                key={opp.id}
                opp={opp}
                onClick={() => setSelectedId(opp.id)}
              />
            ))}
          </tbody>
        </TableWrap>
      )}
    </div>
  );
}

function DataTab({ token }: { token: string }) {
  return (
    <div className="space-y-8">
      <EvidenceSection token={token} />
      <hr className="border-slate-800" />
      <QuotationsSection token={token} />
    </div>
  );
}

/* ================================================================== */
/*  Main portal inner component                                        */
/* ================================================================== */

function PortalInner() {
  const { token, ready } = useAuthToken();
  const t = useTranslations("supplier");
  const common = useTranslations("common");
  const [activeTab, setActiveTab] = useState<TabKey>("processes");

  const opportunityCount = useQuery({
    queryKey: ["supplier-portal", "opportunity-count", token],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<{ data: { total: number } }>(`${BASE}/opportunities/count`, { token: token || "" }).then(
        (r) => r.data?.total ?? 0,
      ),
  });

  const profile = useQuery({
    queryKey: ["supplier-portal", "profile", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<{ data: SupplierProfile }>(`${BASE}/profile`, { token: token || "" }).then((r) => r.data),
  });

  if (!ready || !token) {
    return (
      <SupplierShell>
        <p className="text-slate-400">{common("loading")}</p>
      </SupplierShell>
    );
  }

  if (profile.isLoading) {
    return (
      <SupplierShell>
        <p className="text-slate-400">{common("loading")}</p>
      </SupplierShell>
    );
  }

  if (profile.isError || !profile.data) {
    return (
      <SupplierShell>
        <div className="rounded-lg border border-red-900/50 bg-red-950/20 p-4">
          <p className="text-sm text-red-400">{isAPIError(profile.error) ? profile.error.message : t("loadProfileFailed")}</p>
        </div>
      </SupplierShell>
    );
  }

  return (
    <SupplierShell>
      <div className="space-y-6">
        {/* Page heading */}
        <div>
          <h1 className="text-2xl font-semibold text-white">{t("portalTitle")}</h1>
          <p className="mt-1 text-sm text-slate-400">{t("portalSubtitle")}</p>
        </div>

        {/* Profile summary */}
        <ProfileCard profile={profile.data} />

        {/* Onboarding progress */}
        <OnboardingSteps profile={profile.data} />

        {/* Tab bar */}
        <TabBar active={activeTab} onChange={setActiveTab} opportunityCount={opportunityCount.data} />

        {/* Tab content */}
        <div>
          {activeTab === "membership" && <MembershipTab token={token} />}
          {activeTab === "processes" && <ProcessesTab token={token} />}
          {activeTab === "technologies" && <TechnologiesTab token={token} />}
          {activeTab === "experience" && <ExperienceTab token={token} />}
          {activeTab === "equipment" && <EquipmentTab token={token} />}
          {activeTab === "data" && <DataTab token={token} />}
          {activeTab === "opportunities" && <OpportunitiesTab token={token} />}
        </div>
      </div>
    </SupplierShell>
  );
}

/* ================================================================== */
/*  Page boundary (SSR-safe wrapper)                                   */
/* ================================================================== */

function PortalPage() {
  const common = useTranslations("common");
  return (
    <Suspense
      fallback={
        <SupplierShell>
          <p className="text-slate-400">{common("loading")}</p>
        </SupplierShell>
      }
    >
      <PortalInner />
    </Suspense>
  );
}

export default function PortalPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <PortalPage />
    </ClientOnly>
  );
}
