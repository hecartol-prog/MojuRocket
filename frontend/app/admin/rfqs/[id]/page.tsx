"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";


/* eslint-disable @typescript-eslint/no-explicit-any */
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { AppShell } from "@/components/app-shell";
import { QueryStatus } from "@/components/query-status";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Label, Textarea } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { adminRoutes } from "@/lib/routes";
import { clientTimeZone } from "@/i18n/locales";
import { formatDateTime, formatMoney } from "@/lib/format";
import { customerFacingStatus } from "@/lib/status";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";

type TabId =
  | "overview"
  | "spec"
  | "suppliers"
  | "quotes"
  | "comparison"
  | "recommendation"
  | "payments"
  | "dispatch"
  | "notes";

const TABS: Array<{ id: TabId; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "spec", label: "Spec & Cost" },
  { id: "suppliers", label: "Suppliers" },
  { id: "quotes", label: "Quotes" },
  { id: "comparison", label: "Comparison" },
  { id: "recommendation", label: "Recommendation" },
  { id: "payments", label: "Payments" },
  { id: "dispatch", label: "Dispatch" },
  { id: "notes", label: "Notes & Activity" },
];

const SUPPLIER_REQUEST_STATUSES = [
  "pending",
  "invited",
  "contacted",
  "sent",
  "acknowledged",
  "clarification_requested",
  "responded",
  "quote_pending",
  "quote_received",
  "quote_rejected",
  "quote_normalized",
  "selected",
  "not_selected",
  "declined",
  "expired",
];

type AdminRfqDetail = {
  project: Record<string, any>;
  specification?: { spec?: Record<string, unknown> } | null;
  cost?: {
    low_amount?: number;
    target_amount?: number;
    high_amount?: number;
    confidence?: number;
    disclaimer?: string;
  } | null;
  costs?: Array<Record<string, any>>;
  quotation_scenarios?: Array<{ id: string; scenario_code?: string; name: string }>;
  matches?: Array<Record<string, any>>;
  quotes?: Array<Record<string, any>>;
  raw_quotes?: Array<Record<string, any>>;
  comparison?: {
    rows?: Array<Record<string, any>>;
    groups?: Array<{ scenario_name?: string; rows: Array<Record<string, any>> }>;
  } | null;
  recommendation?: Record<string, any> | null;
  company?: Record<string, any> | null;
  customer?: Record<string, any> | null;
  service_case?: Record<string, any> | null;
  supplier_requests?: Array<Record<string, any>>;
  payments?: Array<Record<string, any>>;
  communications?: Array<Record<string, any>>;
  human_corrections?: Array<Record<string, any>>;
  activity?: Array<Record<string, any>>;
  managed_project?: Record<string, any> | null;
  allowed_transitions?: string[];
  analysis_error?: Record<string, any> | null;
};

type StaffUser = { id: string; email: string; full_name?: string | null; role?: string };
type SupplierOption = {
  id: string;
  company_name: string;
  location_city?: string;
  verification_status?: string;
  preferred?: boolean;
  is_active?: boolean;
};

const selectClass =
  "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

function RfqDetailInner() {
  const params = useParams<{ id: string }>();
  const projectId = params.id;
  const router = useRouter();
  const { token, ready } = useAuthToken();
  const qc = useQueryClient();
  const locale = useLocale();
  const t = useTranslations("admin");
  const suppliersT = useTranslations("suppliers");
  const statusT = useTranslations("status");
  const serviceT = useTranslations("service");
  const comparisonT = useTranslations("comparison");
  const paymentsT = useTranslations("payments");

  const [tab, setTab] = useState<TabId>("overview");
  const [selected, setSelected] = useState<string[]>([]);
  const [quoteSupplier, setQuoteSupplier] = useState("");
  const [rawText, setRawText] = useState("");
  const [quoteFile, setQuoteFile] = useState<File | null>(null);
  const [scenarioPrices, setScenarioPrices] = useState<Record<string, string>>({});
  const [statusNote, setStatusNote] = useState("");
  const [pendingStatus, setPendingStatus] = useState("");
  const [assignSupplierId, setAssignSupplierId] = useState("");
  const [assignNotes, setAssignNotes] = useState("");
  const [assignStatus, setAssignStatus] = useState("invited");
  const [noteText, setNoteText] = useState("");
  const [dispatchSelected, setDispatchSelected] = useState<string[]>([]);
  const [recName, setRecName] = useState("");
  const [recReason, setRecReason] = useState("");
  const [recRisk, setRecRisk] = useState("");
  const [recTradeoffs, setRecTradeoffs] = useState("");
  const [recSupplierId, setRecSupplierId] = useState("");
  const [recAltId, setRecAltId] = useState("");
  const [patchForm, setPatchForm] = useState({
    title: "",
    priority: "normal",
    admin_notes: "",
    owner_id: "",
    blocked_reason: "",
    qa_required: false,
    needs_human_review: false,
    target_date: "",
    customer_update_status: "",
  });

  const money = (value: number | null | undefined, currency = "USD") => formatMoney(value, locale, currency);
  const cents = (value: number | null | undefined, currency = "USD") =>
    formatMoney(value == null ? null : value / 100, locale, currency);
  const when = (value: string | null | undefined) => formatDateTime(value, locale, clientTimeZone());

  const detailKey = ["admin-rfq", projectId, token, locale] as const;

  const detail = useQuery({
    queryKey: detailKey,
    enabled: ready && !!token && !!projectId,
    queryFn: () => apiFetch<AdminRfqDetail>(`/api/v1/admin/rfqs/${projectId}`, { token: token || undefined }),
  });

  const suppliers = useQuery({
    queryKey: ["admin-suppliers-active", token],
    enabled: ready && !!token,
    queryFn: () =>
      apiFetch<SupplierOption[]>("/api/v1/admin/suppliers?active=true", { token: token || undefined }),
  });

  const staff = useQuery({
    queryKey: ["admin-staff", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<StaffUser[]>("/api/v1/admin/staff", { token: token || undefined }),
  });

  const comparisonQuery = useQuery({
    queryKey: ["admin-rfq-comparison", projectId, token, locale],
    enabled: ready && !!token && !!projectId && tab === "comparison",
    queryFn: () =>
      apiFetch<Record<string, any>>(`/api/v1/admin/rfqs/${projectId}/comparison`, {
        token: token || undefined,
      }),
  });

  const data = detail.data;
  const project = data?.project;

  useEffect(() => {
    if (!project) return;
    setPatchForm({
      title: String(project.title || ""),
      priority: String(project.priority || "normal"),
      admin_notes: String(project.admin_notes || ""),
      owner_id: String(data?.service_case?.owner_id || project.owner_id || ""),
      blocked_reason: String(data?.service_case?.blocked_reason || project.blocked_reason || ""),
      qa_required: Boolean(data?.service_case?.qa_required ?? project.qa_required),
      needs_human_review: Boolean(project.needs_human_review),
      target_date: String(data?.service_case?.target_date || "").slice(0, 10),
      customer_update_status: String(data?.service_case?.customer_update_status || ""),
    });
    const payload = data?.recommendation?.payload || {};
    setRecName(String(payload.recommended_name || ""));
    setRecReason(String(payload.recommended_reason || ""));
    setRecRisk(String(payload.lowest_price_risk || ""));
    setRecTradeoffs(((payload.tradeoffs?.notes as string[]) || []).join("\n"));
    setRecSupplierId(String(data?.recommendation?.recommended_supplier_id || ""));
    setRecAltId(String(data?.recommendation?.alternative_supplier_id || ""));
  }, [project, data?.service_case, data?.recommendation]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["admin-rfq", projectId] });
    qc.invalidateQueries({ queryKey: ["admin-rfq-comparison", projectId] });
  };

  const patchRfq = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}`, {
        method: "PATCH",
        token: token || undefined,
        body: JSON.stringify({
          title: patchForm.title || undefined,
          priority: patchForm.priority || undefined,
          admin_notes: patchForm.admin_notes || null,
          owner_id: patchForm.owner_id || null,
          blocked_reason: patchForm.blocked_reason || null,
          qa_required: patchForm.qa_required,
          needs_human_review: patchForm.needs_human_review,
          target_date: patchForm.target_date || null,
          customer_update_status: patchForm.customer_update_status || null,
        }),
      }),
    onSuccess: invalidate,
  });

  const transition = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/status`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({ status: pendingStatus, note: statusNote || undefined }),
      }),
    onSuccess: () => {
      setStatusNote("");
      setPendingStatus("");
      invalidate();
    },
  });

  const runMatch = useMutation({
    mutationFn: () => apiFetch(`/api/v1/projects/${projectId}/matches`, { method: "POST", token: token || undefined }),
    onSuccess: invalidate,
  });

  const archiveRfq = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/archive`, { method: "POST", token: token || undefined }),
    onSuccess: invalidate,
  });

  const restoreRfq = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/restore`, { method: "POST", token: token || undefined }),
    onSuccess: invalidate,
  });

  const deleteRfq = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}`, { method: "DELETE", token: token || undefined }),
    onSuccess: () => router.push(adminRoutes.rfqs),
  });

  const dispatch = useMutation({
    mutationFn: async () => {
      await apiFetch(`/api/v1/projects/${projectId}/select-factories`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({ supplier_ids: selected }),
      });
      return apiFetch(`/api/v1/projects/${projectId}/dispatch`, { method: "POST", token: token || undefined });
    },
    onSuccess: invalidate,
  });

  const assignSupplier = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/suppliers`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({
          supplier_id: assignSupplierId,
          notes: assignNotes || undefined,
          status: assignStatus || "invited",
        }),
      }),
    onSuccess: () => {
      setAssignSupplierId("");
      setAssignNotes("");
      invalidate();
    },
  });

  const removeSupplier = useMutation({
    mutationFn: (supplierId: string) =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/suppliers/${supplierId}`, {
        method: "DELETE",
        token: token || undefined,
      }),
    onSuccess: invalidate,
  });

  const patchRequest = useMutation({
    mutationFn: ({ requestId, body }: { requestId: string; body: Record<string, unknown> }) =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/supplier-requests/${requestId}`, {
        method: "PATCH",
        token: token || undefined,
        body: JSON.stringify(body),
      }),
    onSuccess: invalidate,
  });

  const ingest = useMutation({
    mutationFn: async () => {
      if (quoteFile) {
        const body = new FormData();
        body.append("supplier_id", quoteSupplier);
        body.append("source_type", "pdf");
        body.append("file", quoteFile);
        return apiFetch(`/api/v1/projects/${projectId}/quotes/upload`, {
          method: "POST",
          token: token || undefined,
          body,
        });
      }
      return apiFetch(`/api/v1/projects/${projectId}/quotes`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({
          supplier_id: quoteSupplier,
          source_type: "manual",
          raw_text: rawText,
          scenario_quotes: (data?.quotation_scenarios || [])
            .map((scenario) => ({
              quotation_scenario_id: scenario.id,
              mold_price: scenarioPrices[scenario.id] ? Number(scenarioPrices[scenario.id]) : null,
            }))
            .filter((entry) => entry.mold_price && entry.mold_price > 0),
        }),
      });
    },
    onSuccess: () => {
      setRawText("");
      setQuoteFile(null);
      invalidate();
    },
  });

  const generateRec = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/projects/${projectId}/recommend`, { method: "POST", token: token || undefined }),
    onSuccess: invalidate,
  });

  const saveDraft = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/recommendation`, {
        method: "PUT",
        token: token || undefined,
        body: JSON.stringify({
          recommended_supplier_id: recSupplierId || null,
          alternative_supplier_id: recAltId || null,
          payload: {
            recommended_name: recName,
            recommended_reason: recReason,
            lowest_price_risk: recRisk || undefined,
            tradeoffs: { notes: recTradeoffs.split("\n").map((s) => s.trim()).filter(Boolean) },
          },
        }),
      }),
    onSuccess: invalidate,
  });

  const approveRec = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/recommendation/approve`, {
        method: "POST",
        token: token || undefined,
      }),
    onSuccess: invalidate,
  });

  const addNote = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/rfqs/${projectId}/notes`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({ text: noteText }),
      }),
    onSuccess: () => {
      setNoteText("");
      invalidate();
    },
  });

  // ── Opportunities / Dispatch ──
  type OpportunityRow = {
    id: string;
    supplier_id: string;
    supplier_name?: string;
    status: string;
    match_score?: number;
    verification_level?: string;
    dispatched_at?: string;
    viewed_at?: string;
    accepted_at?: string;
    declined_at?: string;
    quotation_submitted_at?: string;
    quotation?: Record<string, any> | null;
    expires_at?: string;
  };

  const opportunities = useQuery({
    queryKey: ["admin-rfq-opportunities", projectId, token],
    enabled: ready && !!token && !!projectId && tab === "dispatch",
    queryFn: () =>
      apiFetch<OpportunityRow[]>(`/api/v1/projects/${projectId}/opportunities`, {
        token: token || undefined,
      }),
  });

  const dispatchOpportunities = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/projects/${projectId}/dispatch-opportunities`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({ supplier_ids: dispatchSelected }),
      }),
    onSuccess: () => {
      setDispatchSelected([]);
      qc.invalidateQueries({ queryKey: ["admin-rfq-opportunities", projectId] });
      invalidate();
    },
  });

  const reopenOpportunity = useMutation({
    mutationFn: (opportunityId: string) =>
      apiFetch(`/api/v1/opportunities/${opportunityId}/reopen`, {
        method: "POST",
        token: token || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin-rfq-opportunities", projectId] });
    },
  });

  const VALID_CUSTOMER_STATUSES = ["submitted","under_review","analysis_failed","rfq_ready","sourcing","supplier_responses","quote_comparison","recommendation_ready","completed","cancelled"];
  const internalStatus = String(project?.status || "draft");
  const rawCustomerStatus = project?.customer_facing_status || project?.customer_status || customerFacingStatus(internalStatus);
  const customerStatus = VALID_CUSTOMER_STATUSES.includes(rawCustomerStatus) ? rawCustomerStatus : rawCustomerStatus || "submitted";
  const allowed = data?.allowed_transitions || [];
  const matches = data?.matches || [];
  const supplierRequests = data?.supplier_requests || [];
  const rawQuotes = data?.raw_quotes || [];
  const normalizedQuotes = data?.quotes || [];
  const comparisonSource = comparisonQuery.data || {
    comparison: data?.comparison,
    quotes: normalizedQuotes,
    highlights: [],
    note: "Lowest price is highlighted for attention only — it is not an automatic winner.",
  };
  const highlightMap = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const h of comparisonSource.highlights || []) {
      if (h?.quote_id) map.set(String(h.quote_id), h.flags || []);
    }
    return map;
  }, [comparisonSource.highlights]);

  const recStatus = String(data?.recommendation?.status || "none");
  const analysisError = data?.analysis_error || project?.analysis_error;

  if (!data) {
    return (
      <AppShell staff>
        <QueryStatus
          isError={detail.isError}
          error={detail.error instanceof Error ? detail.error : null}
          onRetry={() => detail.refetch()}
          loadingLabel={t("loadingQueue")}
        />
      </AppShell>
    );
  }

  return (
    <AppShell staff>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <AdminBreadcrumb crumbs={[{ label: "RFQs", href: adminRoutes.rfqs }, { label: projectId.slice(0, 8) }]} />
          <h1 className="truncate text-2xl font-semibold text-white">{String(project?.title || "RFQ")}</h1>
          <p className="mt-1 text-sm text-slate-400">
            {String(project?.customer_name || data.company?.name || "—")}
            {data.customer?.email ? ` · ${data.customer.email}` : ""}
            {project?.process_code ? ` · ${project.process_code}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="rounded-lg border border-slate-800 px-3 py-2 text-right">
            <p className="text-[10px] uppercase tracking-wide text-slate-500">Internal</p>
            <Badge tone="slate">{statusT(internalStatus as "draft")}</Badge>
          </div>
          <div className="rounded-lg border border-slate-800 px-3 py-2 text-right">
            <p className="text-[10px] uppercase tracking-wide text-slate-500">Customer-facing</p>
            <Badge>{VALID_CUSTOMER_STATUSES.includes(customerStatus) ? serviceT(customerStatus as "submitted") : customerStatus}</Badge>
          </div>
          {project?.needs_human_review ? <Badge tone="amber">Review</Badge> : null}
          {(data.service_case?.qa_required || project?.qa_required) ? <Badge tone="amber">QA</Badge> : null}
          {(data.service_case?.blocked_reason || project?.blocked_reason) ? (
            <Badge tone="amber">Blocked</Badge>
          ) : null}
          {project?.archived_at ? <Badge tone="amber">Archived</Badge> : null}
          {project?.archived_at ? (
            <Button variant="outline" onClick={() => restoreRfq.mutate()} disabled={restoreRfq.isPending}>
              Restore
            </Button>
          ) : (
            <Button variant="outline" onClick={() => archiveRfq.mutate()} disabled={archiveRfq.isPending}>
              Archive
            </Button>
          )}
          <Button
            variant="outline"
            onClick={() => {
              if (confirm("Permanently delete this RFQ? This cannot be undone.")) deleteRfq.mutate();
            }}
            disabled={deleteRfq.isPending}
          >
            Delete permanently
          </Button>
        </div>
      </div>

      <Card className="mb-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-[10px] uppercase tracking-wide text-slate-500">Next action</p>
            <p className="text-sm text-orange-200">{String(project?.next_action || "—")}</p>
          </div>
          <div className="text-xs text-slate-500">
            Created {when(project?.created_at)}
            {project?.aging_hours != null ? ` · ${project.aging_hours}h age` : ""}
            {project?.sla_status ? ` · SLA ${project.sla_status}` : ""}
          </div>
        </div>
      </Card>

      {internalStatus === "analysis_failed" || analysisError ? (
        <Card className="mb-4 border-red-900/80">
          <h2 className="font-medium text-white">{t("analysisFailure")}</h2>
          <p className="mt-2 text-sm text-slate-300">
            {analysisError?.message_internal || analysisError?.message_customer || "Analysis failed"}
          </p>
          <p className="mt-2 text-xs text-slate-500">
            {[analysisError?.code, analysisError?.stage, analysisError?.model, analysisError?.file_name]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </Card>
      ) : null}

      <div className="mb-4 flex gap-1 overflow-x-auto border-b border-slate-800 pb-px">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`whitespace-nowrap px-3 py-2 text-sm ${
              tab === item.id
                ? "border-b-2 border-orange-500 font-medium text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === "overview" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <h2 className="mb-3 font-medium text-white">Status transition</h2>
            <p className="mb-2 text-xs text-slate-500">
              Allowed: {allowed.length ? allowed.join(", ") : "none"}
            </p>
            <div className="grid gap-3">
              <div>
                <Label>New internal status</Label>
                <select
                  className={selectClass}
                  value={pendingStatus}
                  onChange={(e) => setPendingStatus(e.target.value)}
                >
                  <option value="">Select transition</option>
                  {allowed.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label>Note (optional)</Label>
                <Input value={statusNote} onChange={(e) => setStatusNote(e.target.value)} />
              </div>
              <Button
                disabled={!pendingStatus || transition.isPending}
                onClick={() => transition.mutate()}
              >
                Apply status
              </Button>
              {transition.isError ? (
                <p className="text-sm text-red-400">{(transition.error as Error).message}</p>
              ) : null}
            </div>
          </Card>

          <Card>
            <h2 className="mb-3 font-medium text-white">Service case / ownership</h2>
            <div className="grid gap-3">
              <div>
                <Label>Title</Label>
                <Input
                  value={patchForm.title}
                  onChange={(e) => setPatchForm((f) => ({ ...f, title: e.target.value }))}
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Priority</Label>
                  <select
                    className={selectClass}
                    value={patchForm.priority}
                    onChange={(e) => setPatchForm((f) => ({ ...f, priority: e.target.value }))}
                  >
                    {["low", "normal", "high", "urgent"].map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <Label>Owner</Label>
                  <select
                    className={selectClass}
                    value={patchForm.owner_id}
                    onChange={(e) => setPatchForm((f) => ({ ...f, owner_id: e.target.value }))}
                  >
                    <option value="">Unassigned</option>
                    {(staff.data || []).map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.full_name || u.email}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <Label>Blocked reason</Label>
                <Input
                  value={patchForm.blocked_reason}
                  onChange={(e) => setPatchForm((f) => ({ ...f, blocked_reason: e.target.value }))}
                  placeholder="Empty = not blocked"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Target date</Label>
                  <Input
                    type="date"
                    value={patchForm.target_date}
                    onChange={(e) => setPatchForm((f) => ({ ...f, target_date: e.target.value }))}
                  />
                </div>
                <div>
                  <Label>Customer update status</Label>
                  <Input
                    value={patchForm.customer_update_status}
                    onChange={(e) =>
                      setPatchForm((f) => ({ ...f, customer_update_status: e.target.value }))
                    }
                  />
                </div>
              </div>
              <label className="flex items-center gap-2 text-sm text-slate-300">
                <input
                  type="checkbox"
                  checked={patchForm.qa_required}
                  onChange={(e) => setPatchForm((f) => ({ ...f, qa_required: e.target.checked }))}
                />
                QA required
              </label>
              <label className="flex items-center gap-2 text-sm text-slate-300">
                <input
                  type="checkbox"
                  checked={patchForm.needs_human_review}
                  onChange={(e) =>
                    setPatchForm((f) => ({ ...f, needs_human_review: e.target.checked }))
                  }
                />
                Needs human review
              </label>
              <div>
                <Label>Admin notes</Label>
                <Textarea
                  rows={3}
                  value={patchForm.admin_notes}
                  onChange={(e) => setPatchForm((f) => ({ ...f, admin_notes: e.target.value }))}
                />
              </div>
              <Button disabled={patchRfq.isPending} onClick={() => patchRfq.mutate()}>
                Save case fields
              </Button>
              {patchRfq.isError ? (
                <p className="text-sm text-red-400">{(patchRfq.error as Error).message}</p>
              ) : null}
              {patchRfq.isSuccess ? <p className="text-sm text-emerald-400">Saved.</p> : null}
            </div>
          </Card>

          <Card className="lg:col-span-2">
            <h2 className="mb-2 font-medium text-white">Case snapshot</h2>
            <div className="grid gap-2 text-sm text-slate-300 sm:grid-cols-2 lg:grid-cols-4">
              <p>
                <span className="text-slate-500">Owner: </span>
                {staffLabel(staff.data, data.service_case?.owner_id || project?.owner_id)}
              </p>
              <p>
                <span className="text-slate-500">Blocked: </span>
                {String(data.service_case?.blocked_reason || project?.blocked_reason || "—")}
              </p>
              <p>
                <span className="text-slate-500">QA: </span>
                {data.service_case?.qa_required || project?.qa_required ? "Required" : "Not required"}
              </p>
              <p>
                <span className="text-slate-500">Payment: </span>
                {String(project?.payment_status || "none")}
              </p>
            </div>
          </Card>
        </div>
      ) : null}

      {tab === "spec" ? (
        <div className="grid gap-4">
          <Card>
            <h2 className="font-medium text-white">{t("extractedSpec")}</h2>
            <pre className="mt-2 max-h-[28rem] overflow-auto text-xs text-slate-400">
              {JSON.stringify(data.specification?.spec || {}, null, 2)}
            </pre>
          </Card>
          {data.cost || data.costs?.length ? (
            <Card>
              <p className="text-orange-300">{t("referenceShouldCost")}</p>
              {data.costs && data.costs.length > 1
                ? data.costs.map((row) => (
                    <p key={String(row.quotation_scenario_id || row.scenario_name)} className="text-white">
                      {row.scenario_name}:{" "}
                      {t("targetLine", {
                        amount: money(row.target_amount),
                        confidence: row.confidence,
                      })}
                    </p>
                  ))
                : data.cost ? (
                    <p className="text-white">
                      {t("targetLine", {
                        amount: money(data.cost.target_amount),
                        confidence: data.cost.confidence || 0,
                      })}
                    </p>
                  ) : null}
              {data.cost?.disclaimer ? (
                <p className="mt-2 text-xs text-slate-500">{data.cost.disclaimer}</p>
              ) : null}
            </Card>
          ) : (
            <Card>
              <p className="text-sm text-slate-500">No reference cost yet.</p>
            </Card>
          )}
        </div>
      ) : null}

      {tab === "suppliers" ? (
        <div className="grid gap-4">
          <Card>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-medium text-white">{t("candidateMatching")}</h2>
              <Button onClick={() => runMatch.mutate()} disabled={runMatch.isPending}>
                {t("runMatching")}
              </Button>
            </div>
            {matches.length === 0 ? (
              <p className="text-sm text-slate-500">No match candidates yet.</p>
            ) : (
              matches.map((m) => (
                <label key={String(m.supplier_id)} className="block border-b border-slate-800 py-2 text-sm">
                  <span className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={selected.includes(String(m.supplier_id))}
                      onChange={(e) =>
                        setSelected((cur) =>
                          e.target.checked
                            ? [...cur, String(m.supplier_id)]
                            : cur.filter((id) => id !== String(m.supplier_id)),
                        )
                      }
                    />
                    <span className="text-white">{String(m.company_name || m.supplier_id)}</span>
                    <span className="text-slate-500">{t("score", { score: m.total_score })}</span>
                    {m.selected_for_rfq ? <Badge tone="orange">Selected</Badge> : null}
                  </span>
                  {m.match_reasons?.length ? (
                    <p className="ml-6 text-xs text-emerald-300">
                      {suppliersT("why", { list: (m.match_reasons as string[]).join(" · ") })}
                    </p>
                  ) : null}
                  {m.unknowns?.length ? (
                    <p className="ml-6 text-xs text-amber-300">
                      {suppliersT("unknown", {
                        list: (m.unknowns as string[]).slice(0, 3).join(" · "),
                      })}
                    </p>
                  ) : null}
                </label>
              ))
            )}
            <Button
              className="mt-3"
              onClick={() => dispatch.mutate()}
              disabled={!selected.length || dispatch.isPending}
            >
              {t("sendRfq")}
            </Button>
          </Card>

          <Card>
            <h2 className="mb-3 font-medium text-white">Assign supplier manually</h2>
            <div className="grid gap-3 md:grid-cols-3">
              <div className="md:col-span-1">
                <Label>Supplier</Label>
                <select
                  className={selectClass}
                  value={assignSupplierId}
                  onChange={(e) => setAssignSupplierId(e.target.value)}
                >
                  <option value="">Select supplier</option>
                  {(suppliers.data || []).map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.company_name}
                      {s.preferred ? " ★" : ""}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label>Request status</Label>
                <select
                  className={selectClass}
                  value={assignStatus}
                  onChange={(e) => setAssignStatus(e.target.value)}
                >
                  {SUPPLIER_REQUEST_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label>Notes</Label>
                <Input value={assignNotes} onChange={(e) => setAssignNotes(e.target.value)} />
              </div>
            </div>
            <Button
              className="mt-3"
              disabled={!assignSupplierId || assignSupplier.isPending}
              onClick={() => assignSupplier.mutate()}
            >
              Assign to RFQ
            </Button>
            {assignSupplier.isError ? (
              <p className="mt-2 text-sm text-red-400">{(assignSupplier.error as Error).message}</p>
            ) : null}
          </Card>

          <Card>
            <h2 className="mb-3 font-medium text-white">Supplier requests</h2>
            {supplierRequests.length === 0 ? (
              <p className="text-sm text-slate-500">No supplier requests yet.</p>
            ) : (
              <div className="space-y-3">
                {supplierRequests.map((req) => {
                  const supplier = req.suppliers?.[0] || {};
                  return (
                    <div
                      key={String(req.id)}
                      className="rounded-lg border border-slate-800 p-3 text-sm"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <p className="font-medium text-white">
                            {String(supplier.company_name || req.supplier_id)}
                          </p>
                          <p className="text-xs text-slate-500">
                            {String(supplier.verification_status || "—")} · {when(req.created_at)}
                          </p>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <select
                            className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                            value={String(req.status || "pending")}
                            onChange={(e) =>
                              patchRequest.mutate({
                                requestId: String(req.id),
                                body: { status: e.target.value },
                              })
                            }
                          >
                            {SUPPLIER_REQUEST_STATUSES.map((s) => (
                              <option key={s} value={s}>
                                {s}
                              </option>
                            ))}
                          </select>
                          <Button
                            variant="danger"
                            className="px-2 py-1 text-xs"
                            onClick={() => removeSupplier.mutate(String(req.supplier_id))}
                          >
                            Remove
                          </Button>
                        </div>
                      </div>
                      {req.internal_notes || req.package_notes ? (
                        <p className="mt-2 text-xs text-slate-400">
                          {String(req.internal_notes || req.package_notes)}
                        </p>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}
          </Card>
        </div>
      ) : null}

      {tab === "quotes" ? (
        <div className="grid gap-4">
          <Card className="flex flex-wrap items-center justify-between gap-3 border-orange-900/50 bg-slate-950/60">
            <div>
              <h2 className="text-sm font-semibold text-white">Factory Quotation Intelligence (Phase 2.2)</h2>
              <p className="text-xs text-slate-400">
                Manage immutable supplier revisions, SHA-256 original documents, extraction evidence, and human verification logs for this RFQ.
              </p>
            </div>
            <Link
              href={`${adminRoutes.factoryQuotes}?rfq_project_id=${projectId}`}
              className="rounded-md border border-orange-500/60 bg-orange-950/40 px-3 py-1.5 text-xs font-medium text-orange-200 hover:bg-orange-950"
            >
              Open Factory Quotes Ledger →
            </Link>
          </Card>
          <Card>
            <h2 className="font-medium text-white">{t("ingestTitle")}</h2>
            <p className="mt-1 text-xs text-slate-500">{t("ingestBody")}</p>
            <div className="mt-3 grid gap-3">
              <div>
                <Label>{t("supplier")}</Label>
                <select
                  className={selectClass}
                  value={quoteSupplier}
                  onChange={(e) => setQuoteSupplier(e.target.value)}
                >
                  <option value="">{t("selectFactory")}</option>
                  {matches.map((m) => (
                    <option key={String(m.supplier_id)} value={String(m.supplier_id)}>
                      {String(m.company_name || m.supplier_id)}
                    </option>
                  ))}
                  {(suppliers.data || []).map((s) => (
                    <option key={`all-${s.id}`} value={s.id}>
                      {s.company_name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label>{t("originalText")}</Label>
                <Textarea rows={8} value={rawText} onChange={(e) => setRawText(e.target.value)} />
              </div>
              <div>
                <Label>{t("orUpload")}</Label>
                <Input type="file" onChange={(e) => setQuoteFile(e.target.files?.[0] || null)} />
              </div>
              {data.quotation_scenarios?.length ? (
                <div>
                  <Label>{t("scenarioPrices")}</Label>
                  <div className="mt-2 space-y-2">
                    {data.quotation_scenarios.map((scenario) => (
                      <div
                        key={scenario.id}
                        className="grid grid-cols-[1fr_8rem] items-center gap-2 text-sm"
                      >
                        <span className="text-slate-300">{scenario.name}</span>
                        <Input
                          inputMode="numeric"
                          placeholder={t("notQuoted")}
                          value={scenarioPrices[scenario.id] || ""}
                          onChange={(e) =>
                            setScenarioPrices((current) => ({
                              ...current,
                              [scenario.id]: e.target.value,
                            }))
                          }
                        />
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
            <Button
              className="mt-3"
              onClick={() => ingest.mutate()}
              disabled={!quoteSupplier || (!rawText && !quoteFile) || ingest.isPending}
            >
              {t("saveNormalize")}
            </Button>
          </Card>

          <Card>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h2 className="font-medium text-white">Raw quotes (immutable source)</h2>
              <Badge tone="amber">Never overwritten by normalize</Badge>
            </div>
            <p className="mb-3 text-xs text-slate-500">
              Raw supplier submissions stay intact. Normalization writes to a separate table.
            </p>
            {rawQuotes.length === 0 ? (
              <p className="text-sm text-slate-500">No raw quotes yet.</p>
            ) : (
              <div className="space-y-3">
                {rawQuotes.map((q) => (
                  <div key={String(q.id)} className="rounded-lg border border-slate-800 p-3">
                    <p className="text-sm text-white">
                      {String(q.supplier_name || q.supplier_id)}
                      {q.file_name ? ` · ${q.file_name}` : ""}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">{when(q.created_at)}</p>
                    {q.raw_text ? (
                      <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap text-xs text-slate-400">
                        {String(q.raw_text)}
                      </pre>
                    ) : (
                      <p className="mt-2 text-xs text-slate-500">File/binary source — no text body.</p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h2 className="font-medium text-white">Normalized quotes</h2>
              <Badge>Editable commercial fields</Badge>
            </div>
            {normalizedQuotes.length === 0 ? (
              <p className="text-sm text-slate-500">No normalized quotes yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-left text-sm">
                  <thead className="text-xs uppercase text-slate-500">
                    <tr>
                      <th className="px-2 py-1">Supplier</th>
                      <th className="px-2 py-1">Scenario</th>
                      <th className="px-2 py-1">Mold</th>
                      <th className="px-2 py-1">Lead</th>
                      <th className="px-2 py-1">Exclusions</th>
                      <th className="px-2 py-1">Flags</th>
                    </tr>
                  </thead>
                  <tbody>
                    {normalizedQuotes.map((q) => (
                      <tr key={String(q.id || `${q.supplier_id}-${q.quotation_scenario_id}`)} className="border-t border-slate-800">
                        <td className="px-2 py-2 text-slate-200">
                          {String(q.supplier_name || q.supplier_id)}
                        </td>
                        <td className="px-2 py-2 text-slate-400">
                          {data.quotation_scenarios?.find((s) => s.id === q.quotation_scenario_id)?.name ||
                            q.quotation_scenario_id ||
                            "—"}
                        </td>
                        <td className="px-2 py-2 text-white">
                          {q.mold_price == null
                            ? t("notQuoted")
                            : money(q.mold_price, q.original_currency || q.currency || "USD")}
                        </td>
                        <td className="px-2 py-2 text-slate-400">
                          {q.lead_time_days != null ? `${q.lead_time_days}d` : "—"}
                        </td>
                        <td className="px-2 py-2 text-xs text-amber-200">
                          {(q.excluded_operations as string[] | undefined)?.join(", ") || "—"}
                        </td>
                        <td className="px-2 py-2">
                          {q.reviewed ? <Badge tone="green">Reviewed</Badge> : <Badge tone="slate">Open</Badge>}
                          {Array.isArray(q.anomalies) && q.anomalies.length ? (
                            <Badge tone="amber">Anomalies</Badge>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      ) : null}

      {tab === "comparison" ? (
        <div className="grid gap-4">
          <Card>
            <h2 className="font-medium text-white">{t("comparison")}</h2>
            <p className="mt-2 rounded-md border border-amber-900/60 bg-amber-950/30 px-3 py-2 text-sm text-amber-100">
              {String(
                comparisonSource.note ||
                  "Lowest price is highlighted for attention only — it is not an automatic winner.",
              )}
            </p>
            {comparisonQuery.isPending && !data.comparison ? (
              <p className="mt-3 text-sm text-slate-500">Loading comparison…</p>
            ) : null}

            {comparisonSource.comparison?.groups?.length ? (
              comparisonSource.comparison.groups.map((group: any) => (
                <div key={group.scenario_name} className="mt-4">
                  <p className="text-sm text-orange-200">{group.scenario_name}</p>
                  {(group.rows || []).map((row: any) => (
                    <p key={`${group.scenario_name}-${row.name}`} className="text-sm text-slate-300">
                      {row.name}:{" "}
                      {row.position === "not_quoted" ? t("notQuoted") : money(row.mold_price)} ·{" "}
                      {positionLabel(comparisonT, String(row.position || ""))} — {row.note}
                    </p>
                  ))}
                </div>
              ))
            ) : comparisonSource.comparison?.rows?.length ? (
              <div className="mt-4 space-y-1">
                {comparisonSource.comparison.rows.map((row: any) => (
                  <p key={row.name} className="text-sm text-slate-300">
                    {row.name}: {money(row.mold_price)} ·{" "}
                    {positionLabel(comparisonT, String(row.position || ""))} — {row.note}
                  </p>
                ))}
              </div>
            ) : (
              <p className="mt-3 text-sm text-slate-500">No comparison rows yet.</p>
            )}
          </Card>

          <Card>
            <h2 className="mb-3 font-medium text-white">Quote highlights</h2>
            {(comparisonSource.quotes || []).length === 0 ? (
              <p className="text-sm text-slate-500">No quotes to highlight.</p>
            ) : (
              <div className="space-y-2">
                {(comparisonSource.quotes || []).map((q: any) => {
                  const flags = highlightMap.get(String(q.id)) || [];
                  return (
                    <div
                      key={String(q.id)}
                      className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-sm ${
                        flags.includes("lowest_price")
                          ? "border-emerald-800 bg-emerald-950/20"
                          : flags.includes("highest_price")
                            ? "border-orange-900 bg-orange-950/20"
                            : "border-slate-800"
                      }`}
                    >
                      <div>
                        <p className="text-white">{String(q.supplier_name || q.supplier_id)}</p>
                        <p className="text-slate-400">
                          {q.mold_price == null
                            ? t("notQuoted")
                            : money(q.mold_price, q.currency || "USD")}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {flags.includes("lowest_price") ? (
                          <Badge tone="green">Lowest (not auto-winner)</Badge>
                        ) : null}
                        {flags.includes("highest_price") ? <Badge tone="orange">Highest</Badge> : null}
                        {flags
                          .filter((f) => f !== "lowest_price" && f !== "highest_price")
                          .map((f) => (
                            <Badge key={f} tone="amber">
                              {f.replaceAll("_", " ")}
                            </Badge>
                          ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>
        </div>
      ) : null}

      {tab === "recommendation" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-medium text-white">Recommendation workspace</h2>
              <Badge tone={recStatus === "approved" ? "green" : recStatus === "draft" ? "amber" : "slate"}>
                {recStatus === "none" ? "No draft" : recStatus}
              </Badge>
            </div>
            <p className="mb-3 text-xs text-slate-500">
              Draft stays internal. Approve is required before the recommendation is customer-facing.
            </p>
            <div className="mb-3 flex flex-wrap gap-2">
              <Button onClick={() => generateRec.mutate()} disabled={generateRec.isPending}>
                {t("generateRecommendation")}
              </Button>
              <Button variant="outline" onClick={() => saveDraft.mutate()} disabled={saveDraft.isPending}>
                Save draft
              </Button>
              <Button
                onClick={() => approveRec.mutate()}
                disabled={approveRec.isPending || !data.recommendation}
              >
                Approve for customer
              </Button>
            </div>
            {(generateRec.isError || saveDraft.isError || approveRec.isError) && (
              <p className="mb-2 text-sm text-red-400">
                {(generateRec.error as Error)?.message ||
                  (saveDraft.error as Error)?.message ||
                  (approveRec.error as Error)?.message}
              </p>
            )}
            <div className="grid gap-3">
              <div>
                <Label>Recommended name</Label>
                <Input value={recName} onChange={(e) => setRecName(e.target.value)} />
              </div>
              <div>
                <Label>Recommended supplier ID</Label>
                <select
                  className={selectClass}
                  value={recSupplierId}
                  onChange={(e) => setRecSupplierId(e.target.value)}
                >
                  <option value="">Select</option>
                  {matches.map((m) => (
                    <option key={String(m.supplier_id)} value={String(m.supplier_id)}>
                      {String(m.company_name || m.supplier_id)}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label>Alternative supplier ID</Label>
                <select
                  className={selectClass}
                  value={recAltId}
                  onChange={(e) => setRecAltId(e.target.value)}
                >
                  <option value="">None</option>
                  {matches.map((m) => (
                    <option key={`alt-${m.supplier_id}`} value={String(m.supplier_id)}>
                      {String(m.company_name || m.supplier_id)}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label>Reason</Label>
                <Textarea rows={4} value={recReason} onChange={(e) => setRecReason(e.target.value)} />
              </div>
              <div>
                <Label>Lowest-price risk note</Label>
                <Textarea rows={2} value={recRisk} onChange={(e) => setRecRisk(e.target.value)} />
              </div>
              <div>
                <Label>Tradeoff notes (one per line)</Label>
                <Textarea
                  rows={3}
                  value={recTradeoffs}
                  onChange={(e) => setRecTradeoffs(e.target.value)}
                />
              </div>
            </div>
          </Card>

          <Card>
            <h2 className="mb-3 font-medium text-white">Customer visibility</h2>
            {recStatus === "approved" ? (
              <div>
                <Badge tone="green">Approved — customer-facing</Badge>
                <p className="mt-3 text-white">
                  {t("recommended", {
                    name: String(data.recommendation?.payload?.recommended_name || recName || "—"),
                  })}
                </p>
                <p className="mt-1 text-slate-400">
                  {String(data.recommendation?.payload?.recommended_reason || recReason)}
                </p>
                {data.recommendation?.approved_at ? (
                  <p className="mt-3 text-xs text-slate-500">
                    Approved {when(data.recommendation.approved_at)}
                  </p>
                ) : null}
              </div>
            ) : data.recommendation ? (
              <div>
                <Badge tone="amber">Draft only — not shown to customer</Badge>
                <p className="mt-3 text-sm text-slate-300">
                  Save edits, then click Approve for customer when ready.
                </p>
              </div>
            ) : (
              <p className="text-sm text-slate-500">Generate or write a draft first.</p>
            )}
          </Card>
        </div>
      ) : null}

      {tab === "payments" ? (
        <Card>
          <h2 className="mb-3 font-medium text-white">RFQ payments</h2>
          {(data.payments || []).length === 0 ? (
            <p className="text-sm text-slate-500">No payments linked to this RFQ.</p>
          ) : (
            <div className="space-y-2">
              {(data.payments || []).map((pay) => (
                <div
                  key={String(pay.id)}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 px-3 py-2 text-sm"
                >
                  <div>
                    <p className="text-slate-200">
                      {String(pay.pricing_plans?.[0]?.name || pay.pricing_plans?.[0]?.code || pay.id)}
                    </p>
                    <p className="text-xs text-slate-500">{when(pay.created_at)}</p>
                  </div>
                  <div className="flex items-center gap-3">
                    <Badge tone={pay.status === "paid" ? "orange" : "slate"}>
                      {paymentsT(String(pay.status || "pending") as "paid")}
                    </Badge>
                    <span className="text-slate-300">
                      {cents(Number(pay.amount_cents || 0), String(pay.currency || "USD"))}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      ) : null}

      {tab === "dispatch" ? (() => {
        const oppList = opportunities.data || [];
        const dispatchedIds = new Set(oppList.map((o) => o.supplier_id));
        const statusCounts = oppList.reduce<Record<string, number>>((acc, o) => {
          acc[o.status] = (acc[o.status] || 0) + 1;
          return acc;
        }, {});

        const OPP_STATUS_LABELS: Record<string, { label: string; tone: "green" | "amber" | "red" | "slate" | "orange" }> = {
          assigned: { label: "Assigned", tone: "orange" },
          viewed: { label: "Viewed", tone: "amber" },
          accepted: { label: "Accepted", tone: "green" },
          declined: { label: "Declined", tone: "red" },
          quotation_submitted: { label: "Quote Submitted", tone: "green" },
          expired: { label: "Expired", tone: "slate" },
        };

        return (
          <div className="grid gap-4 lg:grid-cols-3">
            {/* Summary card */}
            <Card className="lg:col-span-3">
              <h2 className="mb-3 font-medium text-white">Opportunity Dispatch Summary</h2>
              {oppList.length === 0 ? (
                <p className="text-sm text-slate-500">No opportunities dispatched yet.</p>
              ) : (
                <div className="flex flex-wrap gap-3">
                  <div className="rounded-lg border border-slate-800 px-4 py-2 text-center">
                    <p className="text-2xl font-semibold text-white">{oppList.length}</p>
                    <p className="text-[10px] uppercase tracking-wide text-slate-500">Dispatched</p>
                  </div>
                  {Object.entries(statusCounts).map(([status, count]) => {
                    const cfg = OPP_STATUS_LABELS[status] || { label: status, tone: "slate" as const };
                    return (
                      <div key={status} className="rounded-lg border border-slate-800 px-4 py-2 text-center">
                        <p className="text-2xl font-semibold text-white">{count}</p>
                        <p className="text-[10px] uppercase tracking-wide text-slate-500">{cfg.label}</p>
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>

            {/* Dispatch selection card */}
            <Card className="lg:col-span-2">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-medium text-white">Matched Suppliers</h2>
                <Button
                  onClick={() => dispatchOpportunities.mutate()}
                  disabled={!dispatchSelected.length || dispatchOpportunities.isPending}
                >
                  {dispatchOpportunities.isPending ? "Dispatching…" : `Dispatch to Selected (${dispatchSelected.length})`}
                </Button>
              </div>
              {dispatchOpportunities.isError ? (
                <p className="mb-2 text-sm text-red-400">{(dispatchOpportunities.error as Error).message}</p>
              ) : null}
              {dispatchOpportunities.isSuccess ? (
                <p className="mb-2 text-sm text-emerald-400">Opportunities dispatched successfully.</p>
              ) : null}
              {matches.length === 0 ? (
                <p className="text-sm text-slate-500">No match candidates. Run matching on the Suppliers tab first.</p>
              ) : (
                <div className="space-y-2">
                  {matches.map((m) => {
                    const sid = String(m.supplier_id);
                    const alreadyDispatched = dispatchedIds.has(sid);
                    const opp = oppList.find((o) => o.supplier_id === sid);
                    const oppStatus = opp?.status;
                    const statusCfg = oppStatus ? OPP_STATUS_LABELS[oppStatus] : undefined;

                    return (
                      <div
                        key={sid}
                        className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border px-4 py-3 text-sm ${
                          alreadyDispatched ? "border-slate-800 bg-slate-950/50" : "border-slate-800"
                        }`}
                      >
                        <label className="flex items-center gap-3">
                          <input
                            type="checkbox"
                            disabled={alreadyDispatched && oppStatus !== "declined" && oppStatus !== "expired"}
                            checked={
                              alreadyDispatched
                                ? oppStatus === "declined" || oppStatus === "expired"
                                  ? dispatchSelected.includes(sid)
                                  : true
                                : dispatchSelected.includes(sid)
                            }
                            onChange={(e) =>
                              setDispatchSelected((cur) =>
                                e.target.checked ? [...cur, sid] : cur.filter((id) => id !== sid),
                              )
                            }
                          />
                          <div>
                            <p className="font-medium text-white">{String(m.company_name || sid)}</p>
                            <p className="text-xs text-slate-500">
                              Score: {String(m.total_score ?? "—")}
                              {m.verification_level || opp?.verification_level
                                ? ` · Verify: ${m.verification_level || opp?.verification_level}`
                                : ""}
                            </p>
                          </div>
                        </label>
                        <div className="flex items-center gap-2">
                          {alreadyDispatched && statusCfg ? (
                            <Badge tone={statusCfg.tone}>{statusCfg.label}</Badge>
                          ) : alreadyDispatched ? (
                            <Badge tone="slate">{oppStatus}</Badge>
                          ) : null}
                          {alreadyDispatched && (oppStatus === "declined" || oppStatus === "expired") && opp ? (
                            <Button
                              variant="outline"
                              className="px-2 py-1 text-xs"
                              disabled={reopenOpportunity.isPending}
                              onClick={() => reopenOpportunity.mutate(opp.id)}
                            >
                              Reopen
                            </Button>
                          ) : null}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>

            {/* Dispatched opportunities detail card */}
            <Card>
              <h2 className="mb-3 font-medium text-white">Dispatched Opportunities</h2>
              {opportunities.isPending && !oppList.length ? (
                <p className="text-sm text-slate-500">Loading…</p>
              ) : oppList.length === 0 ? (
                <p className="text-sm text-slate-500">No opportunities yet.</p>
              ) : (
                <div className="max-h-96 space-y-3 overflow-auto">
                  {oppList.map((opp) => {
                    const statusCfg = OPP_STATUS_LABELS[opp.status] || { label: opp.status, tone: "slate" as const };
                    return (
                      <div key={opp.id} className="rounded-lg border border-slate-800 p-3 text-sm">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="font-medium text-white">{String(opp.supplier_name || opp.supplier_id)}</p>
                          <Badge tone={statusCfg.tone}>{statusCfg.label}</Badge>
                        </div>
                        <div className="mt-2 space-y-1 text-xs text-slate-400">
                          {opp.dispatched_at ? <p>Dispatched: {when(opp.dispatched_at)}</p> : null}
                          {opp.viewed_at ? <p>Viewed: {when(opp.viewed_at)}</p> : null}
                          {opp.accepted_at ? <p>Accepted: {when(opp.accepted_at)}</p> : null}
                          {opp.declined_at ? <p>Declined: {when(opp.declined_at)}</p> : null}
                          {opp.quotation_submitted_at ? (
                            <p>Quote submitted: {when(opp.quotation_submitted_at)}</p>
                          ) : null}
                          {opp.expires_at ? <p>Expires: {when(opp.expires_at)}</p> : null}
                        </div>
                        {opp.quotation ? (
                          <div className="mt-2 rounded border border-slate-800 p-2">
                            <p className="text-xs font-medium text-orange-200">Submitted Quotation</p>
                            <pre className="mt-1 max-h-40 overflow-auto text-xs text-slate-400">
                              {JSON.stringify(opp.quotation, null, 2)}
                            </pre>
                          </div>
                        ) : null}
                        {opp.status === "declined" || opp.status === "expired" ? (
                          <Button
                            variant="outline"
                            className="mt-2 px-2 py-1 text-xs"
                            disabled={reopenOpportunity.isPending}
                            onClick={() => reopenOpportunity.mutate(opp.id)}
                          >
                            Reopen
                          </Button>
                        ) : null}
                        {reopenOpportunity.isError && reopenOpportunity.variables === opp.id ? (
                          <p className="mt-1 text-xs text-red-400">{(reopenOpportunity.error as Error).message}</p>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>
          </div>
        );
      })() : null}

      {tab === "notes" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <h2 className="mb-3 font-medium text-white">Add internal note</h2>
            <Textarea rows={4} value={noteText} onChange={(e) => setNoteText(e.target.value)} />
            <Button
              className="mt-3"
              disabled={!noteText.trim() || addNote.isPending}
              onClick={() => addNote.mutate()}
            >
              Post note
            </Button>
            {addNote.isError ? (
              <p className="mt-2 text-sm text-red-400">{(addNote.error as Error).message}</p>
            ) : null}

            <h3 className="mb-2 mt-6 text-sm font-medium text-slate-300">Communications</h3>
            <div className="max-h-80 space-y-2 overflow-auto">
              {(data.communications || []).length === 0 ? (
                <p className="text-sm text-slate-500">No communications yet.</p>
              ) : (
                (data.communications || []).map((c) => (
                  <div key={String(c.id)} className="rounded border border-slate-800 p-2 text-xs">
                    <p className="text-slate-500">
                      {String(c.direction || c.context || "note")} · {when(c.created_at)}
                    </p>
                    <p className="mt-1 whitespace-pre-wrap text-slate-300">
                      {String(c.original_text || c.translated_text || "")}
                    </p>
                  </div>
                ))
              )}
            </div>
          </Card>

          <Card>
            <h2 className="mb-3 font-medium text-white">Activity log</h2>
            <div className="max-h-[32rem] space-y-2 overflow-auto">
              {(data.activity || []).length === 0 ? (
                <p className="text-sm text-slate-500">No activity recorded.</p>
              ) : (
                (data.activity || []).map((a) => (
                  <div key={String(a.id)} className="border-b border-slate-800 py-2 text-xs">
                    <p className="text-slate-200">{String(a.action)}</p>
                    <p className="text-slate-500">
                      {String(a.users?.[0]?.full_name || a.users?.[0]?.email || a.actor_id || "system")} ·{" "}
                      {when(a.created_at)}
                    </p>
                  </div>
                ))
              )}
            </div>
          </Card>
        </div>
      ) : null}
    </AppShell>
  );
}

function AdminRfqWorkspacePage() {
  return (
    <Suspense fallback={<AppShell staff><p className="text-slate-400">Loading...</p></AppShell>}>
      <RfqDetailInner />
    </Suspense>
  );
}

function staffLabel(staff: StaffUser[] | undefined, ownerId: unknown) {
  if (!ownerId) return "Unassigned";
  const found = (staff || []).find((u) => u.id === ownerId);
  return found?.full_name || found?.email || String(ownerId).slice(0, 8);
}

function positionLabel(comparisonT: ReturnType<typeof useTranslations>, position: string) {
  if (
    position === "within_range" ||
    position === "below_range" ||
    position === "above_range" ||
    position === "unknown" ||
    position === "not_quoted"
  ) {
    return comparisonT(position);
  }
  return position.replaceAll("_", " ");
}

export default function AdminRfqWorkspacePageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AdminRfqWorkspacePage />
    </ClientOnly>
  );
}

