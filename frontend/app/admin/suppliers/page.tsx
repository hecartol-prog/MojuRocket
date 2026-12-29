"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";


import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { QueryStatus } from "@/components/query-status";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Label, Textarea } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { adminRoutes } from "@/lib/routes";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useMemo, useState } from "react";

type Supplier = {
  id: string;
  company_name: string;
  legal_name?: string | null;
  location_city?: string | null;
  location_province?: string | null;
  location_country?: string | null;
  verification_status?: string;
  data_provenance?: string;
  internal_notes?: string | null;
  estimated_price_positioning?: string | null;
  preferred?: boolean;
  is_active?: boolean;
  contact_email?: string | null;
  manufacturing_processes?: string[];
};

const selectClass =
  "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

function SuppliersPage() {
  const { token, ready } = useAuthToken();
  const qc = useQueryClient();
  const t = useTranslations("suppliers");
  const provenanceT = useTranslations("provenance");
  const verificationT = useTranslations("verification");

  const [q, setQ] = useState("");
  const [location, setLocation] = useState("");
  const [verification, setVerification] = useState("");
  const [provenance, setProvenance] = useState("");
  const [activeFilter, setActiveFilter] = useState<"true" | "false" | "all">("true");
  const [preferredOnly, setPreferredOnly] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [form, setForm] = useState({
    company_name: "",
    location_city: "",
    location_country: "China",
    contact_email: "",
    contact_name: "",
    verification_status: "unverified",
    data_provenance: "MUJU_RESEARCHED",
    estimated_price_positioning: "",
    internal_notes: "",
    preferred: false,
  });

  const queryString = useMemo(() => {
    const sp = new URLSearchParams();
    if (q) sp.set("q", q);
    if (location) sp.set("location", location);
    if (verification) sp.set("verification", verification);
    if (provenance) sp.set("provenance", provenance);
    if (preferredOnly) sp.set("preferred", "true");
    if (activeFilter === "true") sp.set("active", "true");
    else if (activeFilter === "false") sp.set("active", "false");
    return sp.toString();
  }, [q, location, verification, provenance, preferredOnly, activeFilter]);

  const list = useQuery({
    queryKey: ["admin-suppliers", token, queryString, activeFilter],
    enabled: ready && !!token,
    queryFn: async () => {
      if (activeFilter === "all") {
        const base = new URLSearchParams(queryString);
        base.delete("active");
        const [activeRows, archivedRows] = await Promise.all([
          apiFetch<Supplier[]>(`/api/v1/admin/suppliers?${base}&active=true`, {
            token: token || undefined,
          }),
          apiFetch<Supplier[]>(`/api/v1/admin/suppliers?${base}&active=false`, {
            token: token || undefined,
          }),
        ]);
        return [...activeRows, ...archivedRows];
      }
      return apiFetch<Supplier[]>(`/api/v1/admin/suppliers?${queryString}`, {
        token: token || undefined,
      });
    },
  });

  const create = useMutation({
    mutationFn: () =>
      apiFetch<Supplier>("/api/v1/admin/suppliers", {
        method: "POST",
        token: token || undefined,
        body: JSON.stringify({
          company_name: form.company_name,
          location_city: form.location_city || undefined,
          location_country: form.location_country || undefined,
          contact_email: form.contact_email || undefined,
          contact_name: form.contact_name || undefined,
          verification_status: form.verification_status,
          data_provenance: form.data_provenance,
          estimated_price_positioning: form.estimated_price_positioning || undefined,
          internal_notes: form.internal_notes || undefined,
          preferred: form.preferred,
        }),
      }),
    onSuccess: () => {
      setShowCreate(false);
      setForm({
        company_name: "",
        location_city: "",
        location_country: "China",
        contact_email: "",
        contact_name: "",
        verification_status: "unverified",
        data_provenance: "MUJU_RESEARCHED",
        estimated_price_positioning: "",
        internal_notes: "",
        preferred: false,
      });
      qc.invalidateQueries({ queryKey: ["admin-suppliers"] });
    },
  });

  const archive = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/v1/admin/suppliers/${id}`, {
        method: "PATCH",
        token: token || undefined,
        body: JSON.stringify({ is_active: false }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-suppliers"] }),
  });

  return (
    <AppShell staff>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <AdminBreadcrumb crumbs={[{ label: "Suppliers", href: adminRoutes.suppliers }]} />
          <h1 className="text-2xl font-semibold text-white">{t("adminTitle")}</h1>
          <p className="mt-1 text-sm text-slate-400">{t("adminBody")}</p>
        </div>
        <Button onClick={() => setShowCreate((v) => !v)}>{showCreate ? "Cancel" : "Add supplier"}</Button>
      </div>

      {showCreate ? (
        <Card className="mb-6">
          <h2 className="mb-3 font-medium text-white">Create supplier</h2>
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <Label>Company name</Label>
              <Input
                value={form.company_name}
                onChange={(e) => setForm((f) => ({ ...f, company_name: e.target.value }))}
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
              <Label>Country</Label>
              <Input
                value={form.location_country}
                onChange={(e) => setForm((f) => ({ ...f, location_country: e.target.value }))}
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
              <Label>Contact name</Label>
              <Input
                value={form.contact_name}
                onChange={(e) => setForm((f) => ({ ...f, contact_name: e.target.value }))}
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
          <label className="mt-3 flex items-center gap-2 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={form.preferred}
              onChange={(e) => setForm((f) => ({ ...f, preferred: e.target.checked }))}
            />
            Preferred supplier
          </label>
          <Button
            className="mt-3"
            disabled={!form.company_name.trim() || create.isPending}
            onClick={() => create.mutate()}
          >
            Create
          </Button>
          {create.isError ? (
            <p className="mt-2 text-sm text-red-400">{(create.error as Error).message}</p>
          ) : null}
        </Card>
      ) : null}

      <div className="mb-4 grid gap-3 md:grid-cols-3 lg:grid-cols-6">
        <div>
          <Label>Search</Label>
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, email" />
        </div>
        <div>
          <Label>Location</Label>
          <Input value={location} onChange={(e) => setLocation(e.target.value)} placeholder="City / country" />
        </div>
        <div>
          <Label>Verification</Label>
          <select
            className={selectClass}
            value={verification}
            onChange={(e) => setVerification(e.target.value)}
          >
            <option value="">All</option>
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
            value={provenance}
            onChange={(e) => setProvenance(e.target.value)}
          >
            <option value="">All</option>
            {["MOCK", "USER_PROVIDED", "MUJU_RESEARCHED", "SUPPLIER_VERIFIED", "TRANSACTION_VERIFIED"].map(
              (v) => (
                <option key={v} value={v}>
                  {v}
                </option>
              ),
            )}
          </select>
        </div>
        <div>
          <Label>Active</Label>
          <select
            className={selectClass}
            value={activeFilter}
            onChange={(e) => setActiveFilter(e.target.value as "true" | "false" | "all")}
          >
            <option value="true">Active</option>
            <option value="false">Archived</option>
            <option value="all">All</option>
          </select>
        </div>
        <div className="flex items-end">
          <label className="flex items-center gap-2 pb-2 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={preferredOnly}
              onChange={(e) => setPreferredOnly(e.target.checked)}
            />
            Preferred only
          </label>
        </div>
      </div>

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel={t("loading")}
        />
      ) : null}

      <div className="grid gap-3">
        {(list.data || []).map((s) => (
          <Card key={s.id}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <Link
                    href={adminRoutes.supplier(s.id)}
                    className="font-medium text-orange-400 hover:underline"
                  >
                    {s.company_name}
                  </Link>
                  <Badge tone={s.data_provenance === "MOCK" ? "amber" : "slate"}>
                    {provenanceLabel(provenanceT, s.data_provenance)}
                  </Badge>
                  {s.preferred ? <Badge tone="orange">Preferred</Badge> : null}
                  {s.is_active === false ? <Badge tone="amber">Archived</Badge> : null}
                </div>
                <p className="mt-1 text-sm text-slate-400">
                  {[s.location_city, s.location_province, s.location_country].filter(Boolean).join(", ") ||
                    "—"}{" "}
                  · {verificationLabel(verificationT, s.verification_status)}
                  {s.estimated_price_positioning ? ` · ${s.estimated_price_positioning}` : ""}
                </p>
                {s.internal_notes ? (
                  <p className="mt-2 text-sm text-amber-200">
                    {t("internal", { notes: s.internal_notes })}
                  </p>
                ) : null}
              </div>
              <div className="flex gap-2">
                <Link href={adminRoutes.supplier(s.id)}>
                  <Button variant="outline">Open</Button>
                </Link>
                {s.is_active !== false ? (
                  <Button
                    variant="danger"
                    disabled={archive.isPending}
                    onClick={() => archive.mutate(s.id)}
                  >
                    Archive
                  </Button>
                ) : null}
              </div>
            </div>
          </Card>
        ))}
        {list.data && list.data.length === 0 ? (
          <p className="text-sm text-slate-500">No suppliers match the current filters.</p>
        ) : null}
      </div>
    </AppShell>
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

export default function SuppliersPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <SuppliersPage />
    </ClientOnly>
  );
}

