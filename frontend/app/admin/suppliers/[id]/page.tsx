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
import { formatDateTime } from "@/lib/format";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

type SupplierDetail = {
  supplier: Record<string, any>;
  capabilities?: Array<Record<string, any>>;
  performance?: Record<string, any>;
  recent_requests?: Array<Record<string, any>>;
  recent_quotes?: Array<Record<string, any>>;
  normalized_quotes?: Array<Record<string, any>>;
  verifier?: { id: string; email?: string; full_name?: string | null } | null;
};

const selectClass =
  "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

function SupplierDetailInner() {
  const params = useParams<{ id: string }>();
  const supplierId = params.id;
  const { token, ready } = useAuthToken();
  const qc = useQueryClient();
  const locale = useLocale();
  const t = useTranslations("suppliers");
  const provenanceT = useTranslations("provenance");
  const verificationT = useTranslations("verification");

  const [form, setForm] = useState({
    company_name: "",
    legal_name: "",
    location_city: "",
    location_province: "",
    location_country: "",
    website: "",
    contact_name: "",
    contact_email: "",
    contact_phone: "",
    estimated_price_positioning: "",
    lead_time_capability: "",
    machine_capacity: "",
    capacity_notes: "",
    internal_notes: "",
    source: "",
    evidence: "",
    data_provenance: "MUJU_RESEARCHED",
    verification_status: "unverified",
    preferred: false,
    is_active: true,
    force_verification_downgrade: false,
  });

  const detail = useQuery({
    queryKey: ["admin-supplier", supplierId, token],
    enabled: ready && !!token && !!supplierId,
    queryFn: () =>
      apiFetch<SupplierDetail>(`/api/v1/admin/suppliers/${supplierId}`, {
        token: token || undefined,
      }),
  });

  useEffect(() => {
    const s = detail.data?.supplier;
    if (!s) return;
    setForm({
      company_name: String(s.company_name || ""),
      legal_name: String(s.legal_name || ""),
      location_city: String(s.location_city || ""),
      location_province: String(s.location_province || ""),
      location_country: String(s.location_country || ""),
      website: String(s.website || ""),
      contact_name: String(s.contact_name || ""),
      contact_email: String(s.contact_email || ""),
      contact_phone: String(s.contact_phone || ""),
      estimated_price_positioning: String(s.estimated_price_positioning || ""),
      lead_time_capability: String(s.lead_time_capability || ""),
      machine_capacity: String(s.machine_capacity || ""),
      capacity_notes: String(s.capacity_notes || ""),
      internal_notes: String(s.internal_notes || ""),
      source: String(s.source || ""),
      evidence: String(s.evidence || ""),
      data_provenance: String(s.data_provenance || "MUJU_RESEARCHED"),
      verification_status: String(s.verification_status || "unverified"),
      preferred: Boolean(s.preferred),
      is_active: s.is_active !== false,
      force_verification_downgrade: false,
    });
  }, [detail.data?.supplier]);

  const save = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/admin/suppliers/${supplierId}`, {
        method: "PATCH",
        token: token || undefined,
        body: JSON.stringify({
          company_name: form.company_name,
          legal_name: form.legal_name || null,
          location_city: form.location_city || null,
          location_province: form.location_province || null,
          location_country: form.location_country || null,
          website: form.website || null,
          contact_name: form.contact_name || null,
          contact_email: form.contact_email || null,
          contact_phone: form.contact_phone || null,
          estimated_price_positioning: form.estimated_price_positioning || null,
          lead_time_capability: form.lead_time_capability || null,
          machine_capacity: form.machine_capacity || null,
          capacity_notes: form.capacity_notes || null,
          internal_notes: form.internal_notes || null,
          source: form.source || null,
          evidence: form.evidence || null,
          data_provenance: form.data_provenance,
          verification_status: form.verification_status,
          preferred: form.preferred,
          is_active: form.is_active,
          force_verification_downgrade: form.force_verification_downgrade || undefined,
        }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-supplier", supplierId] }),
  });

  const when = (value: string | null | undefined) => formatDateTime(value, locale, clientTimeZone());

  if (!detail.data) {
    return (
      <AppShell staff>
        <QueryStatus
          isError={detail.isError}
          error={detail.error instanceof Error ? detail.error : null}
          onRetry={() => detail.refetch()}
          loadingLabel={t("loading")}
        />
      </AppShell>
    );
  }

  const s = detail.data.supplier;
  const perf = detail.data.performance || {};
  const hasVerified = Boolean(perf.has_verified_metrics);

  return (
    <AppShell staff>
      <div className="mb-6">
        <AdminBreadcrumb crumbs={[{ label: "Suppliers", href: adminRoutes.suppliers }, { label: supplierId.slice(0, 8) }]} />
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold text-white">{String(s.company_name)}</h1>
          <Badge tone={s.data_provenance === "MOCK" ? "amber" : "slate"}>
            {provenanceLabel(provenanceT, s.data_provenance)}
          </Badge>
          {s.preferred ? <Badge tone="orange">Preferred</Badge> : null}
          {s.is_active === false ? <Badge tone="amber">Archived</Badge> : null}
        </div>
        <p className="mt-1 text-sm text-slate-400">
          {[s.location_city, s.location_province, s.location_country].filter(Boolean).join(", ") || "—"}
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 font-medium text-white">Profile</h2>
          <dl className="grid gap-2 text-sm">
            <Row label="Legal name" value={s.legal_name} />
            <Row label="Website" value={s.website} />
            <Row label="Contact" value={[s.contact_name, s.contact_email, s.contact_phone].filter(Boolean).join(" · ")} />
            <Row label="Processes" value={(s.manufacturing_processes || []).join(", ")} />
            <Row label="Materials" value={(s.materials || []).join(", ")} />
            <Row label="Certifications" value={(s.certifications || []).join(", ")} />
            <Row label="Price position" value={s.estimated_price_positioning} />
            <Row label="Lead time" value={s.lead_time_capability} />
            <Row label="Capacity" value={s.machine_capacity || s.capacity_notes} />
          </dl>
        </Card>

        <Card>
          <h2 className="mb-3 font-medium text-white">Verification</h2>
          <dl className="grid gap-2 text-sm">
            <Row label="Status" value={verificationLabel(verificationT, s.verification_status)} />
            <Row label="Provenance" value={provenanceLabel(provenanceT, s.data_provenance)} />
            <Row label="Last verified" value={s.last_verified_date || "—"} />
            <Row
              label="Verified by"
              value={detail.data.verifier?.full_name || detail.data.verifier?.email || "—"}
            />
            <Row label="Source" value={s.source} />
            <Row label="Evidence" value={s.evidence} />
          </dl>
        </Card>

        <Card>
          <h2 className="mb-3 font-medium text-white">Performance</h2>
          {!hasVerified ? (
            <p className="text-sm text-slate-400">{String(perf.message || "No verified data yet.")}</p>
          ) : (
            <dl className="grid gap-2 text-sm">
              <Row label="RFQs invited" value={perf.rfqs_invited} />
              <Row label="Quotes submitted" value={perf.quotes_submitted} />
              <Row label="Projects won" value={perf.projects_won} />
              <Row label="Projects completed" value={perf.projects_completed} />
              <Row label="Matches" value={perf.matches} />
              <Row label="Selected for RFQ" value={perf.selected_for_rfq} />
              <Row
                label="Communication"
                value={perf.communication_reliability != null ? String(perf.communication_reliability) : "—"}
              />
            </dl>
          )}
          {(detail.data.recent_requests || []).length ? (
            <div className="mt-4">
              <p className="mb-2 text-xs uppercase tracking-wide text-slate-500">Recent requests</p>
              {(detail.data.recent_requests || []).slice(0, 5).map((r) => (
                <p key={String(r.id)} className="text-xs text-slate-400">
                  {String(r.status)} · {when(r.created_at)} ·{" "}
                  <Link className="text-orange-400 hover:underline" href={adminRoutes.rfq(r.rfq_project_id)}>
                    RFQ
                  </Link>
                </p>
              ))}
            </div>
          ) : null}
        </Card>

        <Card>
          <h2 className="mb-3 font-medium text-white">Edit supplier</h2>
          <div className="grid gap-3 md:grid-cols-2">
            <div className="md:col-span-2">
              <Label>Company name</Label>
              <Input
                value={form.company_name}
                onChange={(e) => setForm((f) => ({ ...f, company_name: e.target.value }))}
              />
            </div>
            <div>
              <Label>Legal name</Label>
              <Input
                value={form.legal_name}
                onChange={(e) => setForm((f) => ({ ...f, legal_name: e.target.value }))}
              />
            </div>
            <div>
              <Label>Website</Label>
              <Input
                value={form.website}
                onChange={(e) => setForm((f) => ({ ...f, website: e.target.value }))}
              />
            </div>
            <div>
              <Label>City</Label>
              <Input
                value={form.location_city}
                onChange={(e) => setForm((f) => ({ ...f, location_city: e.target.value }))}
              />
            </div>
            <div>
              <Label>Province</Label>
              <Input
                value={form.location_province}
                onChange={(e) => setForm((f) => ({ ...f, location_province: e.target.value }))}
              />
            </div>
            <div>
              <Label>Country</Label>
              <Input
                value={form.location_country}
                onChange={(e) => setForm((f) => ({ ...f, location_country: e.target.value }))}
              />
            </div>
            <div>
              <Label>Contact name</Label>
              <Input
                value={form.contact_name}
                onChange={(e) => setForm((f) => ({ ...f, contact_name: e.target.value }))}
              />
            </div>
            <div>
              <Label>Contact email</Label>
              <Input
                value={form.contact_email}
                onChange={(e) => setForm((f) => ({ ...f, contact_email: e.target.value }))}
              />
            </div>
            <div>
              <Label>Contact phone</Label>
              <Input
                value={form.contact_phone}
                onChange={(e) => setForm((f) => ({ ...f, contact_phone: e.target.value }))}
              />
            </div>
            <div>
              <Label>Price positioning</Label>
              <Input
                value={form.estimated_price_positioning}
                onChange={(e) =>
                  setForm((f) => ({ ...f, estimated_price_positioning: e.target.value }))
                }
              />
            </div>
            <div>
              <Label>Lead time capability</Label>
              <Input
                value={form.lead_time_capability}
                onChange={(e) => setForm((f) => ({ ...f, lead_time_capability: e.target.value }))}
              />
            </div>
            <div>
              <Label>Verification</Label>
              <select
                className={selectClass}
                value={form.verification_status}
                onChange={(e) => setForm((f) => ({ ...f, verification_status: e.target.value }))}
              >
                {["unverified", "desktop_verified", "audited"].map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <Label>Provenance</Label>
              <select
                className={selectClass}
                value={form.data_provenance}
                onChange={(e) => setForm((f) => ({ ...f, data_provenance: e.target.value }))}
              >
                {["MOCK", "USER_PROVIDED", "MUJU_RESEARCHED", "SUPPLIER_VERIFIED", "TRANSACTION_VERIFIED"].map(
                  (v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ),
                )}
              </select>
            </div>
          </div>
          <div className="mt-3">
            <Label>Internal notes</Label>
            <Textarea
              rows={3}
              value={form.internal_notes}
              onChange={(e) => setForm((f) => ({ ...f, internal_notes: e.target.value }))}
            />
          </div>
          <div className="mt-3 grid gap-2">
            <label className="flex items-center gap-2 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={form.preferred}
                onChange={(e) => setForm((f) => ({ ...f, preferred: e.target.checked }))}
              />
              Preferred
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={form.is_active}
                onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.checked }))}
              />
              Active
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={form.force_verification_downgrade}
                onChange={(e) =>
                  setForm((f) => ({ ...f, force_verification_downgrade: e.target.checked }))
                }
              />
              Force verification downgrade
            </label>
          </div>
          <Button className="mt-3" disabled={save.isPending} onClick={() => save.mutate()}>
            Save changes
          </Button>
          {save.isError ? (
            <p className="mt-2 text-sm text-red-400">{(save.error as Error).message}</p>
          ) : null}
          {save.isSuccess ? <p className="mt-2 text-sm text-emerald-400">Saved.</p> : null}
        </Card>
      </div>
    </AppShell>
  );
}

function SupplierDetailPage() {
  return (
    <Suspense fallback={<AppShell staff><p className="text-slate-400">Loading...</p></AppShell>}>
      <SupplierDetailInner />
    </Suspense>
  );
}

function Row({ label, value }: { label: string; value: unknown }) {
  const text = value == null || value === "" ? "—" : String(value);
  return (
    <div className="grid grid-cols-[8rem_1fr] gap-2">
      <dt className="text-slate-500">{label}</dt>
      <dd className="text-slate-200">{text}</dd>
    </div>
  );
}

function provenanceLabel(t: ReturnType<typeof useTranslations>, value?: string) {
  if (
    value === "MOCK" ||
    value === "MUJU_RESEARCHED" ||
    value === "USER_PROVIDED" ||
    value === "TRANSACTION_VERIFIED"
  ) {
    return t(value);
  }
  return value || t("MUJU_RESEARCHED");
}

function verificationLabel(t: ReturnType<typeof useTranslations>, value?: string) {
  if (
    value === "unverified" ||
    value === "researched" ||
    value === "transaction_verified" ||
    value === "mock"
  ) {
    return t(value);
  }
  return value?.replaceAll("_", " ") || t("unverified");
}

export default function SupplierDetailPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <SupplierDetailPage />
    </ClientOnly>
  );
}

