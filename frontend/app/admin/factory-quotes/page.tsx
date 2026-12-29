"use client";

import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { AppShell } from "@/components/app-shell";
import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { QueryStatus } from "@/components/query-status";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Label, Textarea } from "@/components/ui/input";
import { apiFetch, apiFetchAuth, safeErrorMessage } from "@/lib/api";
import { adminRoutes } from "@/lib/routes";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

interface FactoryQuote {
  id: string;
  rfq_project_id: string;
  company_id: string;
  supplier_id?: string | null;
  supplier_name_raw: string;
  external_quote_reference?: string | null;
  currency: string;
  status: string;
  created_at: string;
}

interface QuoteDocument {
  id: string;
  quotation_id: string;
  storage_path: string;
  original_filename: string;
  mime_type: string;
  byte_size: number;
  sha256_checksum: string;
  uploaded_at: string;
}

interface QuoteRevision {
  id: string;
  quotation_id: string;
  document_id?: string | null;
  revision_number: number;
  currency: string;
  total_quote_amount?: number | null;
  mold_price?: number | null;
  part_price?: number | null;
  lead_time_days?: number | null;
  payment_terms?: string | null;
  delivery_terms?: string | null;
  created_at: string;
}

interface ExtractionRun {
  id: string;
  revision_id: string;
  document_id: string;
  parser_type: string;
  model_name?: string | null;
  status: string;
  created_at: string;
}

interface ExtractedField {
  id: string;
  extraction_run_id: string;
  field_name: string;
  extracted_value: string;
  confidence?: number | null;
  source_excerpt?: string | null;
}

interface ReviewEvent {
  id: string;
  revision_id: string;
  reviewer_id: string;
  decision: "accepted" | "corrected" | "rejected";
  verified_fields: Record<string, unknown>;
  review_notes?: string | null;
  created_at: string;
}

interface FactoryQuotationDetail {
  quotation: FactoryQuote;
  documents: QuoteDocument[];
  revisions: QuoteRevision[];
  line_items: Array<{
    id: string;
    revision_id: string;
    item_type: string;
    description: string;
    quantity: number;
    unit: string;
    unit_price: number;
    total_amount: number;
    currency: string;
  }>;
  extraction_runs: ExtractionRun[];
  extracted_fields: ExtractedField[];
  review_events: ReviewEvent[];
}

interface SupplierAlias {
  id: string;
  supplier_id: string;
  alias_name: string;
  alias_normalized_key: string;
  status: string;
  notes?: string | null;
  created_at: string;
}

interface AdminRfqSummary {
  id: string;
  title: string;
  status: string;
}

interface AdminSupplierSummary {
  id: string;
  company_name: string;
}

const SELECT_CLASS =
  "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

function statusTone(status: string): "slate" | "green" | "amber" | "red" {
  if (status === "reviewed" || status === "accepted" || status === "confirmed") return "green";
  if (status === "parsed" || status === "corrected") return "amber";
  if (status === "rejected" || status === "failed") return "red";
  return "slate";
}

function FactoryQuotesInner() {
  const { token, ready } = useAuthToken();
  const qc = useQueryClient();
  const searchParams = useSearchParams();
  const initialRfqId = searchParams.get("rfq_project_id") || "";

  const [filterRfqId, setFilterRfqId] = useState(initialRfqId);
  const [filterStatus, setFilterStatus] = useState("");
  const [selectedQuoteId, setSelectedQuoteId] = useState<string | null>(null);
  const [bannerError, setBannerError] = useState<string | null>(null);
  const [bannerSuccess, setBannerSuccess] = useState<string | null>(null);

  // Create Quotation form
  const [rfqProjectId, setRfqProjectId] = useState(initialRfqId);
  const [supplierName, setSupplierName] = useState("");
  const [externalRef, setExternalRef] = useState("");
  const [currency, setCurrency] = useState("USD");

  // Upload document form
  const [uploadFile, setUploadFile] = useState<File | null>(null);

  // Add Revision form
  const [revDocumentId, setRevDocumentId] = useState("");
  const [revCurrency, setRevCurrency] = useState("USD");
  const [revMoldPrice, setRevMoldPrice] = useState("");
  const [revPartPrice, setRevPartPrice] = useState("");
  const [revLeadDays, setRevLeadDays] = useState("");
  const [revPaymentTerms, setRevPaymentTerms] = useState("");
  const [revDeliveryTerms, setRevDeliveryTerms] = useState("");

  // Extraction trigger
  const [extractRevId, setExtractRevId] = useState("");
  const [extractDocId, setExtractDocId] = useState("");

  // Review event form
  const [reviewRevId, setReviewRevId] = useState("");
  const [reviewDecision, setReviewDecision] = useState<"accepted" | "corrected" | "rejected">("accepted");
  const [reviewMoldPrice, setReviewMoldPrice] = useState("");
  const [reviewLeadDays, setReviewLeadDays] = useState("");
  const [reviewNotes, setReviewNotes] = useState("");

  // Supplier Alias Admin form
  const [aliasSupplierId, setAliasSupplierId] = useState("");
  const [aliasName, setAliasName] = useState("");
  const [aliasNotes, setAliasNotes] = useState("");

  const queueQuery = useQuery({
    queryKey: ["factory-quotations", token, filterRfqId, filterStatus],
    enabled: ready && !!token,
    queryFn: () => {
      const sp = new URLSearchParams();
      if (filterRfqId.trim()) sp.set("rfq_project_id", filterRfqId.trim());
      if (filterStatus) sp.set("status", filterStatus);
      const qs = sp.toString();
      return apiFetch<{ items: FactoryQuote[] }>(
        `/api/v1/admin/factory-quotations${qs ? `?${qs}` : ""}`,
        { token: token || undefined },
      );
    },
  });

  const detailQuery = useQuery({
    queryKey: ["factory-quotation-detail", token, selectedQuoteId],
    enabled: ready && !!token && !!selectedQuoteId,
    queryFn: () =>
      apiFetch<FactoryQuotationDetail>(`/api/v1/admin/factory-quotations/${selectedQuoteId}`, {
        token: token || undefined,
      }),
  });

  const rfqsQuery = useQuery({
    queryKey: ["admin-rfqs-selector", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<{ items: AdminRfqSummary[] }>("/api/v1/admin/rfqs?limit=100", { token: token || undefined }),
  });

  const suppliersQuery = useQuery({
    queryKey: ["admin-suppliers-selector", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<AdminSupplierSummary[]>("/api/v1/admin/suppliers", { token: token || undefined }),
  });

  const aliasesQuery = useQuery({
    queryKey: ["factory-quote-aliases", token],
    enabled: ready && !!token,
    queryFn: () => apiFetch<SupplierAlias[]>("/api/v1/admin/factory-quotations/supplier-aliases", { token: token || undefined }),
  });

  function clearAlerts() {
    setBannerError(null);
    setBannerSuccess(null);
  }

  const createMutation = useMutation({
    mutationFn: async () => {
      return apiFetchAuth<FactoryQuote>("/api/v1/admin/factory-quotations", {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({
          rfq_project_id: rfqProjectId.trim(),
          supplier_name_raw: supplierName.trim(),
          external_quote_reference: externalRef.trim() || undefined,
          currency: currency.trim().toUpperCase(),
        }),
      });
    },
    onSuccess: (created) => {
      clearAlerts();
      setBannerSuccess(`Factory quotation registered: ${created.id}`);
      setSupplierName("");
      setExternalRef("");
      setSelectedQuoteId(created.id);
      qc.invalidateQueries({ queryKey: ["factory-quotations"] });
    },
    onError: (err) => {
      setBannerSuccess(null);
      setBannerError(safeErrorMessage(err, "Failed to register factory quotation."));
    },
  });

  const uploadDocMutation = useMutation({
    mutationFn: async () => {
      if (!selectedQuoteId || !uploadFile) throw new Error("Select a quotation and file first.");
      const formData = new FormData();
      formData.append("file", uploadFile);
      return apiFetchAuth<QuoteDocument>(`/api/v1/admin/factory-quotations/${selectedQuoteId}/documents`, {
        method: "POST",
        token: token || undefined,
        body: formData,
      });
    },
    onSuccess: (doc) => {
      clearAlerts();
      setBannerSuccess(`Stored immutable document ${doc.original_filename} (SHA-256 ${doc.sha256_checksum.slice(0, 12)}...).`);
      setUploadFile(null);
      qc.invalidateQueries({ queryKey: ["factory-quotation-detail", token, selectedQuoteId] });
    },
    onError: (err) => {
      setBannerSuccess(null);
      setBannerError(safeErrorMessage(err, "Failed to upload quotation document."));
    },
  });

  const addRevisionMutation = useMutation({
    mutationFn: async () => {
      if (!selectedQuoteId) throw new Error("Select a quotation first.");
      return apiFetchAuth<QuoteRevision>(`/api/v1/admin/factory-quotations/${selectedQuoteId}/revisions`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({
          document_id: revDocumentId || undefined,
          currency: revCurrency.trim().toUpperCase(),
          mold_price: revMoldPrice ? Number(revMoldPrice) : undefined,
          part_price: revPartPrice ? Number(revPartPrice) : undefined,
          lead_time_days: revLeadDays ? Number(revLeadDays) : undefined,
          payment_terms: revPaymentTerms.trim() || undefined,
          delivery_terms: revDeliveryTerms.trim() || undefined,
        }),
      });
    },
    onSuccess: (rev) => {
      clearAlerts();
      setBannerSuccess(`Appended immutable revision Rev ${rev.revision_number}.`);
      setRevMoldPrice("");
      setRevPartPrice("");
      setRevLeadDays("");
      setRevPaymentTerms("");
      setRevDeliveryTerms("");
      qc.invalidateQueries({ queryKey: ["factory-quotation-detail", token, selectedQuoteId] });
    },
    onError: (err) => {
      setBannerSuccess(null);
      setBannerError(safeErrorMessage(err, "Failed to append revision."));
    },
  });

  const runExtractionMutation = useMutation({
    mutationFn: async () => {
      const targetRevId = extractRevId || detailQuery.data?.revisions[0]?.id;
      const targetDocId = extractDocId || detailQuery.data?.documents[0]?.id;
      if (!targetRevId || !targetDocId) throw new Error("Both a revision and an uploaded document are required.");
      return apiFetchAuth<{ run: ExtractionRun; fields: ExtractedField[] }>(
        `/api/v1/admin/factory-quotations/revisions/${targetRevId}/extraction-runs`,
        {
          method: "POST",
          token: token || undefined,
          body: JSON.stringify({ document_id: targetDocId, parser_type: "heuristic" }),
        },
      );
    },
    onSuccess: (res) => {
      clearAlerts();
      setBannerSuccess(`Extraction run completed (${res.fields.length} field observations recorded; still requires human review).`);
      qc.invalidateQueries({ queryKey: ["factory-quotations"] });
      qc.invalidateQueries({ queryKey: ["factory-quotation-detail", token, selectedQuoteId] });
    },
    onError: (err) => {
      setBannerSuccess(null);
      setBannerError(safeErrorMessage(err, "Extraction run failed."));
    },
  });

  const reviewMutation = useMutation({
    mutationFn: async () => {
      const targetRevId = reviewRevId || detailQuery.data?.revisions[0]?.id;
      if (!targetRevId) throw new Error("Select or create a revision before recording a review.");
      const verifiedFields: Record<string, unknown> = {};
      if (reviewMoldPrice) verifiedFields.mold_price = Number(reviewMoldPrice);
      if (reviewLeadDays) verifiedFields.lead_time_days = Number(reviewLeadDays);
      return apiFetchAuth<ReviewEvent>(`/api/v1/admin/factory-quotations/revisions/${targetRevId}/reviews`, {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({
          decision: reviewDecision,
          verified_fields: verifiedFields,
          review_notes: reviewNotes.trim() || undefined,
        }),
      });
    },
    onSuccess: (evt) => {
      clearAlerts();
      setBannerSuccess(`Human review event recorded (${evt.decision}).`);
      setReviewMoldPrice("");
      setReviewLeadDays("");
      setReviewNotes("");
      qc.invalidateQueries({ queryKey: ["factory-quotations"] });
      qc.invalidateQueries({ queryKey: ["factory-quotation-detail", token, selectedQuoteId] });
    },
    onError: (err) => {
      setBannerSuccess(null);
      setBannerError(safeErrorMessage(err, "Failed to record review event."));
    },
  });

  const confirmAliasMutation = useMutation({
    mutationFn: async () => {
      return apiFetchAuth<SupplierAlias>("/api/v1/admin/factory-quotations/supplier-aliases", {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({
          supplier_id: aliasSupplierId,
          alias_name: aliasName.trim(),
          notes: aliasNotes.trim() || undefined,
        }),
      });
    },
    onSuccess: (alias) => {
      clearAlerts();
      setBannerSuccess(`Confirmed supplier alias "${alias.alias_name}" (${alias.alias_normalized_key}).`);
      setAliasName("");
      setAliasNotes("");
      qc.invalidateQueries({ queryKey: ["factory-quote-aliases"] });
    },
    onError: (err) => {
      setBannerSuccess(null);
      setBannerError(safeErrorMessage(err, "Failed to confirm supplier alias (admin role required)."));
    },
  });

  const quotes = queueQuery.data?.items || [];
  const detail = detailQuery.data;

  return (
    <AppShell staff>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <AdminBreadcrumb crumbs={[{ label: "Factory Quotes", href: adminRoutes.factoryQuotes }]} />
          <h1 className="text-2xl font-semibold text-white">Factory Quotation Intelligence</h1>
          <p className="mt-1 text-sm text-slate-400">
            Staff-only ledger for RFQ-linked supplier quotations, immutable revisions, extraction evidence, and human verification.
            Factory quotations are kept separate from engineering should-cost estimates and buyer prices.
          </p>
        </div>
      </div>

      {bannerError ? (
        <div className="mb-4 rounded-md border border-red-800 bg-red-950/50 p-3 text-sm text-red-300" role="alert">
          {bannerError}
        </div>
      ) : null}

      {bannerSuccess ? (
        <div className="mb-4 rounded-md border border-emerald-800 bg-emerald-950/50 p-3 text-sm text-emerald-300">
          {bannerSuccess}
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-[1.15fr_0.85fr]">
        <div className="space-y-6">
          <Card className="p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold text-white">Quotation Queue</h2>
                <p className="text-xs text-slate-400">Select a factory quotation to inspect documents, revisions, extraction, and reviews.</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Input
                  className="w-56"
                  placeholder="Filter by RFQ Project ID"
                  value={filterRfqId}
                  onChange={(e) => setFilterRfqId(e.target.value)}
                />
                <select
                  className="rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  value={filterStatus}
                  onChange={(e) => setFilterStatus(e.target.value)}
                >
                  <option value="">All statuses</option>
                  <option value="received">received</option>
                  <option value="parsed">parsed</option>
                  <option value="reviewed">reviewed</option>
                  <option value="rejected">rejected</option>
                  <option value="superseded">superseded</option>
                </select>
              </div>
            </div>

            {queueQuery.isLoading || queueQuery.isError ? (
              <QueryStatus
                isError={queueQuery.isError}
                error={queueQuery.error instanceof Error ? queueQuery.error : null}
                onRetry={() => queueQuery.refetch()}
                loadingLabel="Loading factory quotations..."
              />
            ) : quotes.length === 0 ? (
              <p className="text-sm text-slate-500">No factory quotations found for the current filters.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm text-slate-300">
                  <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                    <tr>
                      <th className="py-2 pr-3">Supplier (Quoted)</th>
                      <th className="py-2 pr-3">RFQ Project</th>
                      <th className="py-2 pr-3">Currency</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800">
                    {quotes.map((q) => (
                      <tr
                        key={q.id}
                        className={selectedQuoteId === q.id ? "bg-slate-900/80" : undefined}
                      >
                        <td className="py-2.5 pr-3 font-medium text-white">
                          {q.supplier_name_raw}
                          {q.external_quote_reference ? (
                            <span className="block text-xs text-slate-500">Ref: {q.external_quote_reference}</span>
                          ) : null}
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-xs">
                          <Link className="text-orange-300 hover:underline" href={adminRoutes.rfq(q.rfq_project_id)}>
                            {q.rfq_project_id.slice(0, 8)}…
                          </Link>
                        </td>
                        <td className="py-2.5 pr-3">{q.currency}</td>
                        <td className="py-2.5 pr-3">
                          <Badge tone={statusTone(q.status)}>{q.status}</Badge>
                        </td>
                        <td className="py-2.5 text-right">
                          <Button
                            type="button"
                            variant={selectedQuoteId === q.id ? "primary" : "outline"}
                            onClick={() => setSelectedQuoteId(q.id)}
                          >
                            {selectedQuoteId === q.id ? "Inspecting" : "Inspect"}
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {selectedQuoteId ? (
            <Card className="p-5">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
                <div>
                  <h2 className="text-lg font-semibold text-white">
                    Evidence Workspace {detail ? `— ${detail.quotation.supplier_name_raw}` : ""}
                  </h2>
                  <p className="font-mono text-xs text-slate-400">Quotation ID: {selectedQuoteId}</p>
                </div>
                {detail ? <Badge tone={statusTone(detail.quotation.status)}>{detail.quotation.status}</Badge> : null}
              </div>

              {detailQuery.isLoading || detailQuery.isError ? (
                <QueryStatus
                  isError={detailQuery.isError}
                  error={detailQuery.error instanceof Error ? detailQuery.error : null}
                  onRetry={() => detailQuery.refetch()}
                  loadingLabel="Loading quotation evidence..."
                />
              ) : detail ? (
                <div className="space-y-6">
                  <section className="space-y-3">
                    <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
                      1. Immutable Original Documents ({detail.documents.length})
                    </h3>
                    <div className="flex flex-wrap items-center gap-2">
                      <Input
                        type="file"
                        accept=".pdf,.xlsx,.xls,.csv,.png,.jpg,.jpeg"
                        onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                        className="max-w-xs"
                      />
                      <Button
                        type="button"
                        disabled={!uploadFile || uploadDocMutation.isPending}
                        onClick={() => uploadDocMutation.mutate()}
                      >
                        {uploadDocMutation.isPending ? "Uploading..." : "Upload Document"}
                      </Button>
                    </div>
                    {detail.documents.length ? (
                      <ul className="space-y-1.5 text-xs text-slate-300">
                        {detail.documents.map((d) => (
                          <li key={d.id} className="rounded border border-slate-800 bg-slate-950/60 px-3 py-2">
                            <span className="font-medium text-white">{d.original_filename}</span> · {d.byte_size} bytes ·{" "}
                            <span className="font-mono text-slate-400">SHA256:{d.sha256_checksum.slice(0, 16)}…</span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-xs text-slate-500">No source documents uploaded yet.</p>
                    )}
                  </section>

                  <section className="space-y-3 border-t border-slate-800 pt-4">
                    <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
                      2. Immutable Supplier Revisions ({detail.revisions.length})
                    </h3>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        addRevisionMutation.mutate();
                      }}
                      className="grid gap-3 rounded-lg border border-slate-800 bg-slate-950/40 p-3 sm:grid-cols-3"
                    >
                      <div>
                        <Label>Linked Document</Label>
                        <select className={SELECT_CLASS} value={revDocumentId} onChange={(e) => setRevDocumentId(e.target.value)}>
                          <option value="">None / Manual Entry</option>
                          {detail.documents.map((d) => (
                            <option key={d.id} value={d.id}>{d.original_filename}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <Label>Currency</Label>
                        <Input value={revCurrency} maxLength={3} onChange={(e) => setRevCurrency(e.target.value)} required />
                      </div>
                      <div>
                        <Label>Mold Price</Label>
                        <Input type="number" step="0.01" value={revMoldPrice} onChange={(e) => setRevMoldPrice(e.target.value)} />
                      </div>
                      <div>
                        <Label>Part Price</Label>
                        <Input type="number" step="0.0001" value={revPartPrice} onChange={(e) => setRevPartPrice(e.target.value)} />
                      </div>
                      <div>
                        <Label>Lead Time (days)</Label>
                        <Input type="number" value={revLeadDays} onChange={(e) => setRevLeadDays(e.target.value)} />
                      </div>
                      <div>
                        <Label>Payment Terms</Label>
                        <Input value={revPaymentTerms} onChange={(e) => setRevPaymentTerms(e.target.value)} placeholder="e.g. 40/30/30" />
                      </div>
                      <div className="sm:col-span-2">
                        <Label>Delivery / Incoterms</Label>
                        <Input value={revDeliveryTerms} onChange={(e) => setRevDeliveryTerms(e.target.value)} placeholder="e.g. FOB Shenzhen" />
                      </div>
                      <div className="flex items-end">
                        <Button type="submit" disabled={addRevisionMutation.isPending}>
                          {addRevisionMutation.isPending ? "Saving..." : "Append Revision"}
                        </Button>
                      </div>
                    </form>

                    {detail.revisions.length ? (
                      <div className="space-y-2">
                        {detail.revisions.map((r) => (
                          <div key={r.id} className="rounded border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-300">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-semibold text-white">
                                Revision #{r.revision_number} ({r.currency})
                              </span>
                              <span className="font-mono text-slate-500">{r.id}</span>
                            </div>
                            <p className="mt-1">
                              Mold: {r.mold_price ?? "—"} · Part: {r.part_price ?? "—"} · Lead: {r.lead_time_days ?? "—"}d ·{" "}
                              Terms: {r.payment_terms || "—"} / {r.delivery_terms || "—"}
                            </p>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-xs text-slate-500">No supplier revisions appended yet.</p>
                    )}
                  </section>

                  <section className="space-y-3 border-t border-slate-800 pt-4">
                    <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
                      3. Automated Extraction &amp; Field Evidence ({detail.extraction_runs.length} runs)
                    </h3>
                    <div className="flex flex-wrap items-end gap-2">
                      <div>
                        <Label>Revision</Label>
                        <select className={SELECT_CLASS} value={extractRevId} onChange={(e) => setExtractRevId(e.target.value)}>
                          <option value="">Latest revision</option>
                          {detail.revisions.map((r) => (
                            <option key={r.id} value={r.id}>Rev #{r.revision_number}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <Label>Document</Label>
                        <select className={SELECT_CLASS} value={extractDocId} onChange={(e) => setExtractDocId(e.target.value)}>
                          <option value="">Latest document</option>
                          {detail.documents.map((d) => (
                            <option key={d.id} value={d.id}>{d.original_filename}</option>
                          ))}
                        </select>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        disabled={!detail.revisions.length || !detail.documents.length || runExtractionMutation.isPending}
                        onClick={() => runExtractionMutation.mutate()}
                      >
                        {runExtractionMutation.isPending ? "Extracting..." : "Run Extraction"}
                      </Button>
                    </div>
                    {detail.extracted_fields.length ? (
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-xs text-slate-300">
                          <thead className="border-b border-slate-800 text-slate-400">
                            <tr>
                              <th className="py-1.5 pr-2">Field</th>
                              <th className="py-1.5 pr-2">Extracted Value</th>
                              <th className="py-1.5 pr-2">Confidence</th>
                              <th className="py-1.5">Excerpt</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-800">
                            {detail.extracted_fields.map((f) => (
                              <tr key={f.id}>
                                <td className="py-1.5 pr-2 font-mono text-orange-300">{f.field_name}</td>
                                <td className="py-1.5 pr-2 text-white">{f.extracted_value}</td>
                                <td className="py-1.5 pr-2">{f.confidence ?? "—"}</td>
                                <td className="py-1.5 max-w-xs truncate text-slate-400">{f.source_excerpt || "—"}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="text-xs text-slate-500">No extracted fields recorded yet.</p>
                    )}
                  </section>

                  <section className="space-y-3 border-t border-slate-800 pt-4">
                    <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
                      4. Staff Human Review Events ({detail.review_events.length})
                    </h3>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        reviewMutation.mutate();
                      }}
                      className="grid gap-3 rounded-lg border border-slate-800 bg-slate-950/40 p-3 sm:grid-cols-2"
                    >
                      <div>
                        <Label>Revision to Verify</Label>
                        <select className={SELECT_CLASS} value={reviewRevId} onChange={(e) => setReviewRevId(e.target.value)}>
                          <option value="">Latest revision</option>
                          {detail.revisions.map((r) => (
                            <option key={r.id} value={r.id}>Rev #{r.revision_number}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <Label>Review Decision</Label>
                        <select
                          className={SELECT_CLASS}
                          value={reviewDecision}
                          onChange={(e) => setReviewDecision(e.target.value as "accepted" | "corrected" | "rejected")}
                        >
                          <option value="accepted">accepted</option>
                          <option value="corrected">corrected</option>
                          <option value="rejected">rejected</option>
                        </select>
                      </div>
                      <div>
                        <Label>Verified Mold Price (optional)</Label>
                        <Input type="number" step="0.01" value={reviewMoldPrice} onChange={(e) => setReviewMoldPrice(e.target.value)} />
                      </div>
                      <div>
                        <Label>Verified Lead Time Days (optional)</Label>
                        <Input type="number" value={reviewLeadDays} onChange={(e) => setReviewLeadDays(e.target.value)} />
                      </div>
                      <div className="sm:col-span-2">
                        <Label>Audit Review Notes</Label>
                        <Textarea rows={2} value={reviewNotes} onChange={(e) => setReviewNotes(e.target.value)} placeholder="Evidence & verification notes..." />
                      </div>
                      <div className="sm:col-span-2">
                        <Button type="submit" disabled={!detail.revisions.length || reviewMutation.isPending}>
                          {reviewMutation.isPending ? "Recording..." : "Record Immutable Review Event"}
                        </Button>
                      </div>
                    </form>

                    {detail.review_events.length ? (
                      <ul className="space-y-1.5 text-xs text-slate-300">
                        {detail.review_events.map((ev) => (
                          <li key={ev.id} className="rounded border border-slate-800 bg-slate-950/60 px-3 py-2">
                            <Badge tone={statusTone(ev.decision)}>{ev.decision}</Badge>{" "}
                            <span className="ml-2 text-white">{JSON.stringify(ev.verified_fields)}</span>
                            {ev.review_notes ? <p className="mt-1 text-slate-400">{ev.review_notes}</p> : null}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-xs text-slate-500">No human verification events recorded yet.</p>
                    )}
                  </section>
                </div>
              ) : null}
            </Card>
          ) : null}
        </div>

        <div className="space-y-6">
          <Card className="p-5">
            <h2 className="text-lg font-semibold text-white">Register Factory Quotation</h2>
            <p className="mb-4 text-xs text-slate-400">
              Every factory quotation must be linked to an existing RFQ Project.
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createMutation.mutate();
              }}
              className="grid gap-3"
            >
              <div>
                <Label htmlFor="fq-rfq-select">Select Recent RFQ (optional helper)</Label>
                <select
                  id="fq-rfq-select"
                  className={SELECT_CLASS}
                  value={rfqProjectId}
                  onChange={(e) => setRfqProjectId(e.target.value)}
                >
                  <option value="">-- Paste UUID below or pick RFQ --</option>
                  {(rfqsQuery.data?.items || []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.title} ({r.status})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <Label htmlFor="rfq_project_id">RFQ Project ID</Label>
                <Input
                  id="rfq_project_id"
                  value={rfqProjectId}
                  onChange={(e) => setRfqProjectId(e.target.value)}
                  placeholder="550e8400-e29b-41d4-a716-446655440000"
                  required
                />
              </div>
              <div>
                <Label htmlFor="supplier_name">Supplier Name (as quoted)</Label>
                <Input
                  id="supplier_name"
                  value={supplierName}
                  onChange={(e) => setSupplierName(e.target.value)}
                  placeholder="e.g. Shenzhen Precision Injection Co."
                  required
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label htmlFor="currency">Currency</Label>
                  <Input
                    id="currency"
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value)}
                    maxLength={3}
                    placeholder="USD"
                    required
                  />
                </div>
                <div>
                  <Label htmlFor="ext_ref">External Quote Ref</Label>
                  <Input
                    id="ext_ref"
                    value={externalRef}
                    onChange={(e) => setExternalRef(e.target.value)}
                    placeholder="Optional"
                  />
                </div>
              </div>
              <Button type="submit" disabled={createMutation.isPending} variant="primary">
                {createMutation.isPending ? "Registering..." : "Register Quotation"}
              </Button>
            </form>
          </Card>

          <Card className="p-5">
            <h2 className="text-lg font-semibold text-white">Supplier Aliases (Admin Confirmation)</h2>
            <p className="mb-4 text-xs text-slate-400">
              Staff can inspect normalized aliases; administrator role is required to confirm new supplier alias mappings.
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                confirmAliasMutation.mutate();
              }}
              className="grid gap-3 border-b border-slate-800 pb-4"
            >
              <div>
                <Label htmlFor="alias_supplier">Canonical Supplier</Label>
                <select
                  id="alias_supplier"
                  className={SELECT_CLASS}
                  value={aliasSupplierId}
                  onChange={(e) => setAliasSupplierId(e.target.value)}
                  required
                >
                  <option value="">-- Select supplier --</option>
                  {(suppliersQuery.data || []).map((s) => (
                    <option key={s.id} value={s.id}>{s.company_name}</option>
                  ))}
                </select>
              </div>
              <div>
                <Label htmlFor="alias_name">Alias Name (as seen on quotes)</Label>
                <Input
                  id="alias_name"
                  value={aliasName}
                  onChange={(e) => setAliasName(e.target.value)}
                  placeholder="e.g. Dongguan QuickMold Ltd."
                  required
                />
              </div>
              <div>
                <Label htmlFor="alias_notes">Notes</Label>
                <Input
                  id="alias_notes"
                  value={aliasNotes}
                  onChange={(e) => setAliasNotes(e.target.value)}
                  placeholder="Optional verification note"
                />
              </div>
              <Button type="submit" variant="outline" disabled={!aliasSupplierId || confirmAliasMutation.isPending}>
                {confirmAliasMutation.isPending ? "Confirming..." : "Confirm Alias (Admin Only)"}
              </Button>
            </form>

            <div className="mt-4 space-y-2">
              {(aliasesQuery.data || []).length === 0 ? (
                <p className="text-xs text-slate-500">No supplier aliases configured yet.</p>
              ) : (
                (aliasesQuery.data || []).map((a) => (
                  <div key={a.id} className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs">
                    <div>
                      <span className="font-medium text-white">{a.alias_name}</span>
                      <span className="ml-2 font-mono text-slate-400">({a.alias_normalized_key})</span>
                    </div>
                    <Badge tone={statusTone(a.status)}>{a.status}</Badge>
                  </div>
                ))
              )}
            </div>
          </Card>
        </div>
      </div>
    </AppShell>
  );
}

function FactoryQuotesAdminPage() {
  return (
    <Suspense fallback={<AppShell staff><p className="text-slate-400">Loading…</p></AppShell>}>
      <FactoryQuotesInner />
    </Suspense>
  );
}

export default function FactoryQuotesPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <FactoryQuotesAdminPage />
    </ClientOnly>
  );
}
