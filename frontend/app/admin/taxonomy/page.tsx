"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { Suspense, useCallback, useMemo, useState } from "react";
import { AppShell } from "@/components/app-shell";
import { AdminBreadcrumb } from "@/components/admin/admin-breadcrumb";
import { QueryStatus } from "@/components/query-status";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Label, Textarea } from "@/components/ui/input";
import { apiFetch, isAPIError } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */

type MoldProcess = {
  id: string;
  code: string;
  name: string;
  description?: string | null;
  sort_order?: number | null;
  is_active?: boolean;
};

type Category = {
  id: string;
  parent_id?: string | null;
  name: string;
  slug: string;
  description?: string | null;
  sort_order?: number | null;
  is_active?: boolean;
  mold_process_id?: string | null;
  mold_processes?: { name: string } | null;
};

type CategoryTree = Category & { children: CategoryTree[] };

type ProductFamily = {
  id: string;
  name: string;
  slug: string;
  description?: string | null;
  sort_order?: number | null;
  is_active?: boolean;
};

type ProductFamilyCategory = {
  id: string;
  product_family_id: string;
  application_category_id: string;
  product_family?: { name: string } | null;
  application_category?: { name: string } | null;
};

type CapabilityTag = {
  id: string;
  group_code: string;
  code: string;
  name: string;
  description?: string | null;
  sort_order?: number | null;
  is_active?: boolean;
};

type EquipmentType = {
  id: string;
  category: string;
  code: string;
  name: string;
  description?: string | null;
  sort_order?: number | null;
  is_active?: boolean;
  attribute_schema?: Record<string, unknown> | null;
};

/* ------------------------------------------------------------------ */
/*  Constants                                                          */
/* ------------------------------------------------------------------ */

const TABS = [
  "mold-processes",
  "categories",
  "product-families",
  "capability-tags",
  "equipment-types",
  "links",
] as const;

type TabKey = (typeof TABS)[number];

const TAB_LABELS: Record<TabKey, string> = {
  "mold-processes": "Mold Processes",
  categories: "Categories",
  "product-families": "Product Families",
  "capability-tags": "Capability Tags",
  "equipment-types": "Equipment Types",
  links: "Links",
};

const BASE = "/api/v1/admin/taxonomy";

const selectClass =
  "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white";

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */

function StatusBadge({ active }: { active?: boolean | null }) {
  return active ? (
    <span className="inline-flex items-center gap-1.5 text-xs text-emerald-400">
      <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" />
      Active
    </span>
  ) : (
    <span className="inline-flex items-center gap-1.5 text-xs text-slate-500">
      <span className="inline-block h-2 w-2 rounded-full bg-slate-600" />
      Inactive
    </span>
  );
}

function buildTree(items: Category[]): CategoryTree[] {
  const map = new Map<string, CategoryTree>();
  for (const item of items) {
    map.set(item.id, { ...item, children: [] });
  }
  const roots: CategoryTree[] = [];
  for (const item of items) {
    const node = map.get(item.id)!;
    if (item.parent_id && map.has(item.parent_id)) {
      map.get(item.parent_id)!.children.push(node);
    } else {
      roots.push(node);
    }
  }
  return roots;
}

function MutationError({ error }: { error: unknown }) {
  const msg = isAPIError(error) ? error.message : String(error);
  return <p className="mt-2 text-sm text-red-400">{msg}</p>;
}

/* ------------------------------------------------------------------ */
/*  Generic table wrapper                                              */
/* ------------------------------------------------------------------ */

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

/* ------------------------------------------------------------------ */
/*  1. Mold Processes Tab                                              */
/* ------------------------------------------------------------------ */

function MoldProcessesTab({ token }: { token: string }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<MoldProcess | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);

  const [form, setForm] = useState({ code: "", name: "", description: "", sort_order: "", is_active: true });

  const qk = ["admin-taxonomy", "mold-processes"];
  const list = useQuery({
    queryKey: qk,
    queryFn: () =>
      apiFetch<{ data: MoldProcess[] }>(`${BASE}/mold-processes`, { token }).then((r) => r.data),
  });

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (editing && !isNew) {
        return apiFetch<{ data: MoldProcess }>(`${BASE}/mold-processes/${editing.id}`, {
          method: "PATCH",
          token,
          body: JSON.stringify(body),
        });
      }
      return apiFetch<{ data: MoldProcess }>(`${BASE}/mold-processes`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      });
    },
    onSuccess: () => {
      setEditing(null);
      setIsNew(false);
      setForm({ code: "", name: "", description: "", sort_order: "", is_active: true });
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`${BASE}/mold-processes/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      setDelConfirm(null);
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const openAdd = () => {
    setForm({ code: "", name: "", description: "", sort_order: "", is_active: true });
    setEditing(null);
    setIsNew(true);
  };

  const openEdit = (item: MoldProcess) => {
    setForm({
      code: item.code,
      name: item.name,
      description: item.description || "",
      sort_order: item.sort_order != null ? String(item.sort_order) : "",
      is_active: item.is_active ?? true,
    });
    setEditing(item);
    setIsNew(false);
  };

  const handleSave = () => {
    save.mutate({
      code: form.code,
      name: form.name,
      description: form.description || undefined,
      sort_order: form.sort_order ? Number(form.sort_order) : undefined,
      is_active: form.is_active,
    });
  };

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <p className="text-sm text-slate-400">Manage mold processes used across the platform.</p>
        <Button onClick={openAdd} disabled={!!editing || isNew}>
          + Add Process
        </Button>
      </div>

      {(editing !== null || isNew) && (
        <Card className="mb-6">
          <h3 className="mb-3 font-medium text-white">
            {isNew ? "Create Mold Process" : "Edit Mold Process"}
          </h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Code *</Label>
              <Input
                value={form.code}
                onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
              />
            </div>
            <div>
              <Label>Name *</Label>
              <Input
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              />
            </div>
            <div>
              <Label>Sort Order</Label>
              <Input
                type="number"
                value={form.sort_order}
                onChange={(e) => setForm((f) => ({ ...f, sort_order: e.target.value }))}
              />
            </div>
          </div>
          <div className="mt-3">
            <Label>Description</Label>
            <Textarea
              rows={2}
              value={form.description}
              onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
            />
          </div>
          <label className="mt-3 flex items-center gap-2 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.checked }))}
            />
            Active
          </label>
          <div className="mt-3 flex gap-2">
            <Button
              disabled={!form.code.trim() || !form.name.trim() || save.isPending}
              onClick={handleSave}
            >
              {save.isPending ? "Saving..." : isNew ? "Create" : "Update"}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setEditing(null);
                setIsNew(false);
              }}
            >
              Cancel
            </Button>
          </div>
          {save.isError && <MutationError error={save.error} />}
        </Card>
      )}

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel="Loading mold processes..."
        />
      ) : null}

      {list.data && (
        <TableWrap>
          <THead cols={["Code", "Name", "Description", "Sort", "Status", "Actions"]} />
          <tbody className="divide-y divide-slate-800/60">
            {list.data.map((item) => (
              <tr key={item.id} className="hover:bg-slate-800/30">
                <td className="px-4 py-3 font-mono text-slate-200">{item.code}</td>
                <td className="px-4 py-3 text-white">{item.name}</td>
                <td className="max-w-[200px] truncate px-4 py-3 text-slate-400">
                  {item.description || "—"}
                </td>
                <td className="px-4 py-3 text-slate-400">{item.sort_order ?? "—"}</td>
                <td className="px-4 py-3">
                  <StatusBadge active={item.is_active} />
                </td>
                <td className="px-4 py-3">
                  <div className="flex gap-2">
                    <Button
                      variant="ghost"
                      className="px-2 text-xs"
                      onClick={() => openEdit(item)}
                    >
                      Edit
                    </Button>
                    {delConfirm === item.id ? (
                      <div className="flex items-center gap-1">
                        <Button
                          variant="danger"
                          className="px-2 text-xs"
                          disabled={remove.isPending}
                          onClick={() => remove.mutate(item.id)}
                        >
                          Confirm
                        </Button>
                        <Button
                          variant="ghost"
                          className="px-2 text-xs"
                          onClick={() => setDelConfirm(null)}
                        >
                          No
                        </Button>
                      </div>
                    ) : (
                      <Button
                        variant="ghost"
                        className="px-2 text-xs text-red-400"
                        onClick={() => setDelConfirm(item.id)}
                      >
                        Delete
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  2. Categories Tab                                                  */
/* ------------------------------------------------------------------ */

function CategoryRow({
  node,
  level,
  onEdit,
  delConfirm,
  setDelConfirm,
  remove,
}: {
  node: CategoryTree;
  level: number;
  onEdit: (c: Category) => void;
  delConfirm: string | null;
  setDelConfirm: (id: string | null) => void;
  remove: { mutate: (id: string) => void; isPending: boolean };
}) {
  return (
    <>
      <tr className="hover:bg-slate-800/30">
        <td
          className="px-4 py-3 text-white"
          style={{ paddingLeft: `${16 + level * 16}px` }}
        >
          {level > 0 && <span className="mr-2 text-slate-600">└</span>}
          {node.name}
        </td>
        <td className="px-4 py-3 font-mono text-sm text-slate-400">{node.slug}</td>
        <td className="px-4 py-3 text-slate-400">
          {level === 0 ? (
            <span className="text-slate-500">root</span>
          ) : (
            <span className="text-slate-500">sub-category</span>
          )}
        </td>
        <td className="px-4 py-3 text-slate-400">{node.mold_processes?.name || "—"}</td>
        <td className="px-4 py-3 text-slate-400">{node.sort_order ?? "—"}</td>
        <td className="px-4 py-3">
          <StatusBadge active={node.is_active} />
        </td>
        <td className="px-4 py-3">
          <div className="flex gap-2">
            <Button
              variant="ghost"
              className="px-2 text-xs"
              onClick={() => onEdit(node)}
            >
              Edit
            </Button>
            {delConfirm === node.id ? (
              <div className="flex items-center gap-1">
                <Button
                  variant="danger"
                  className="px-2 text-xs"
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(node.id)}
                >
                  Confirm
                </Button>
                <Button
                  variant="ghost"
                  className="px-2 text-xs"
                  onClick={() => setDelConfirm(null)}
                >
                  No
                </Button>
              </div>
            ) : (
              <Button
                variant="ghost"
                className="px-2 text-xs text-red-400"
                onClick={() => setDelConfirm(node.id)}
              >
                Delete
              </Button>
            )}
          </div>
        </td>
      </tr>
      {node.children.map((child) => (
        <CategoryRow
          key={child.id}
          node={child}
          level={level + 1}
          onEdit={onEdit}
          delConfirm={delConfirm}
          setDelConfirm={setDelConfirm}
          remove={remove}
        />
      ))}
    </>
  );
}

function CategoriesTab({ token }: { token: string }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<Category | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);

  const [form, setForm] = useState({
    name: "",
    slug: "",
    description: "",
    sort_order: "",
    is_active: true,
    parent_id: "",
    mold_process_id: "",
  });

  const qk = ["admin-taxonomy", "categories"];
  const list = useQuery({
    queryKey: qk,
    queryFn: () =>
      apiFetch<{ data: Category[] }>(`${BASE}/categories`, { token }).then((r) => r.data),
  });

  const processes = useQuery({
    queryKey: ["admin-taxonomy", "mold-processes-opts"],
    queryFn: () =>
      apiFetch<{ data: MoldProcess[] }>(`${BASE}/mold-processes`, { token }).then(
        (r) => r.data,
      ),
  });

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (editing && !isNew) {
        return apiFetch<{ data: Category }>(`${BASE}/categories/${editing.id}`, {
          method: "PATCH",
          token,
          body: JSON.stringify(body),
        });
      }
      return apiFetch<{ data: Category }>(`${BASE}/categories`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      });
    },
    onSuccess: () => {
      setEditing(null);
      setIsNew(false);
      setForm({
        name: "",
        slug: "",
        description: "",
        sort_order: "",
        is_active: true,
        parent_id: "",
        mold_process_id: "",
      });
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`${BASE}/categories/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      setDelConfirm(null);
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const tree = useMemo(() => buildTree(list.data || []), [list.data]);

  const openAdd = () => {
    setForm({
      name: "",
      slug: "",
      description: "",
      sort_order: "",
      is_active: true,
      parent_id: "",
      mold_process_id: "",
    });
    setEditing(null);
    setIsNew(true);
  };

  const openEdit = (item: Category) => {
    setForm({
      name: item.name,
      slug: item.slug,
      description: item.description || "",
      sort_order: item.sort_order != null ? String(item.sort_order) : "",
      is_active: item.is_active ?? true,
      parent_id: item.parent_id || "",
      mold_process_id: item.mold_process_id || "",
    });
    setEditing(item);
    setIsNew(false);
  };

  const handleSave = () => {
    save.mutate({
      name: form.name,
      slug: form.slug,
      description: form.description || undefined,
      sort_order: form.sort_order ? Number(form.sort_order) : undefined,
      is_active: form.is_active,
      parent_id: form.parent_id || undefined,
      mold_process_id: form.mold_process_id || undefined,
    });
  };

  const allCategories = list.data || [];

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <p className="text-sm text-slate-400">
          Application categories with parent-child hierarchy.
        </p>
        <Button onClick={openAdd} disabled={!!editing || isNew}>
          + Add Category
        </Button>
      </div>

      {(editing !== null || isNew) && (
        <Card className="mb-6">
          <h3 className="mb-3 font-medium text-white">
            {isNew ? "Create Category" : "Edit Category"}
          </h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Name *</Label>
              <Input
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              />
            </div>
            <div>
              <Label>Slug *</Label>
              <Input
                value={form.slug}
                onChange={(e) => setForm((f) => ({ ...f, slug: e.target.value }))}
              />
            </div>
            <div>
              <Label>Sort Order</Label>
              <Input
                type="number"
                value={form.sort_order}
                onChange={(e) => setForm((f) => ({ ...f, sort_order: e.target.value }))}
              />
            </div>
            <div>
              <Label>Parent Category</Label>
              <select
                className={selectClass}
                value={form.parent_id}
                onChange={(e) =>
                  setForm((f) => ({ ...f, parent_id: e.target.value }))
                }
              >
                <option value="">None (root)</option>
                {allCategories
                  .filter((c) => !editing || c.id !== editing.id)
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
              </select>
            </div>
            <div>
              <Label>Mold Process</Label>
              <select
                className={selectClass}
                value={form.mold_process_id}
                onChange={(e) =>
                  setForm((f) => ({ ...f, mold_process_id: e.target.value }))
                }
              >
                <option value="">None</option>
                {(processes.data || []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="mt-3">
            <Label>Description</Label>
            <Textarea
              rows={2}
              value={form.description}
              onChange={(e) =>
                setForm((f) => ({ ...f, description: e.target.value }))
              }
            />
          </div>
          <label className="mt-3 flex items-center gap-2 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={(e) =>
                setForm((f) => ({ ...f, is_active: e.target.checked }))
              }
            />
            Active
          </label>
          <div className="mt-3 flex gap-2">
            <Button
              disabled={!form.name.trim() || !form.slug.trim() || save.isPending}
              onClick={handleSave}
            >
              {save.isPending ? "Saving..." : isNew ? "Create" : "Update"}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setEditing(null);
                setIsNew(false);
              }}
            >
              Cancel
            </Button>
          </div>
          {save.isError && <MutationError error={save.error} />}
        </Card>
      )}

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel="Loading categories..."
        />
      ) : null}

      {list.data && (
        <TableWrap>
          <THead
            cols={["Name", "Slug", "Parent", "Process", "Sort", "Status", "Actions"]}
          />
          <tbody className="divide-y divide-slate-800/60">
            {tree.map((node) => (
              <CategoryRow
                key={node.id}
                node={node}
                level={0}
                onEdit={openEdit}
                delConfirm={delConfirm}
                setDelConfirm={setDelConfirm}
                remove={remove}
              />
            ))}
          </tbody>
        </TableWrap>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  3. Product Families Tab                                            */
/* ------------------------------------------------------------------ */

function ProductFamiliesTab({ token }: { token: string }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<ProductFamily | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);

  const [form, setForm] = useState({
    name: "",
    slug: "",
    description: "",
    sort_order: "",
    is_active: true,
  });

  const qk = ["admin-taxonomy", "product-families"];
  const list = useQuery({
    queryKey: qk,
    queryFn: () =>
      apiFetch<{ data: ProductFamily[] }>(`${BASE}/product-families`, { token }).then(
        (r) => r.data,
      ),
  });

  const links = useQuery({
    queryKey: ["admin-taxonomy", "pf-links"],
    queryFn: () =>
      apiFetch<{ data: ProductFamilyCategory[] }>(
        `${BASE}/product-family-categories`,
        { token },
      ).then((r) => r.data),
  });

  const getLinkedCategoryNames = useCallback(
    (familyId: string) => {
      const linksForFamily = (links.data || []).filter(
        (l) => l.product_family_id === familyId,
      );
      return linksForFamily
        .map((l) => l.application_category?.name || l.application_category_id)
        .filter(Boolean);
    },
    [links.data],
  );

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (editing && !isNew) {
        return apiFetch<{ data: ProductFamily }>(
          `${BASE}/product-families/${editing.id}`,
          {
            method: "PATCH",
            token,
            body: JSON.stringify(body),
          },
        );
      }
      return apiFetch<{ data: ProductFamily }>(`${BASE}/product-families`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      });
    },
    onSuccess: () => {
      setEditing(null);
      setIsNew(false);
      setForm({
        name: "",
        slug: "",
        description: "",
        sort_order: "",
        is_active: true,
      });
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`${BASE}/product-families/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      setDelConfirm(null);
      qc.invalidateQueries({ queryKey: qk });
      qc.invalidateQueries({ queryKey: ["admin-taxonomy", "pf-links"] });
    },
  });

  const openAdd = () => {
    setForm({ name: "", slug: "", description: "", sort_order: "", is_active: true });
    setEditing(null);
    setIsNew(true);
  };

  const openEdit = (item: ProductFamily) => {
    setForm({
      name: item.name,
      slug: item.slug,
      description: item.description || "",
      sort_order: item.sort_order != null ? String(item.sort_order) : "",
      is_active: item.is_active ?? true,
    });
    setEditing(item);
    setIsNew(false);
  };

  const handleSave = () => {
    save.mutate({
      name: form.name,
      slug: form.slug,
      description: form.description || undefined,
      sort_order: form.sort_order ? Number(form.sort_order) : undefined,
      is_active: form.is_active,
    });
  };

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <p className="text-sm text-slate-400">
          Product families with linked application categories.
        </p>
        <Button onClick={openAdd} disabled={!!editing || isNew}>
          + Add Family
        </Button>
      </div>

      {(editing !== null || isNew) && (
        <Card className="mb-6">
          <h3 className="mb-3 font-medium text-white">
            {isNew ? "Create Product Family" : "Edit Product Family"}
          </h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Name *</Label>
              <Input
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              />
            </div>
            <div>
              <Label>Slug *</Label>
              <Input
                value={form.slug}
                onChange={(e) => setForm((f) => ({ ...f, slug: e.target.value }))}
              />
            </div>
            <div>
              <Label>Sort Order</Label>
              <Input
                type="number"
                value={form.sort_order}
                onChange={(e) => setForm((f) => ({ ...f, sort_order: e.target.value }))}
              />
            </div>
          </div>
          <div className="mt-3">
            <Label>Description</Label>
            <Textarea
              rows={2}
              value={form.description}
              onChange={(e) =>
                setForm((f) => ({ ...f, description: e.target.value }))
              }
            />
          </div>
          <label className="mt-3 flex items-center gap-2 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={(e) =>
                setForm((f) => ({ ...f, is_active: e.target.checked }))
              }
            />
            Active
          </label>
          <div className="mt-3 flex gap-2">
            <Button
              disabled={!form.name.trim() || !form.slug.trim() || save.isPending}
              onClick={handleSave}
            >
              {save.isPending ? "Saving..." : isNew ? "Create" : "Update"}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setEditing(null);
                setIsNew(false);
              }}
            >
              Cancel
            </Button>
          </div>
          {save.isError && <MutationError error={save.error} />}
        </Card>
      )}

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel="Loading product families..."
        />
      ) : null}

      {list.data && (
        <TableWrap>
          <THead
            cols={[
              "Name",
              "Slug",
              "Linked Categories",
              "Sort",
              "Status",
              "Actions",
            ]}
          />
          <tbody className="divide-y divide-slate-800/60">
            {list.data.map((item) => {
              const linkedNames = getLinkedCategoryNames(item.id);
              return (
                <tr key={item.id} className="hover:bg-slate-800/30">
                  <td className="px-4 py-3 font-medium text-white">
                    {item.name}
                  </td>
                  <td className="px-4 py-3 font-mono text-sm text-slate-400">
                    {item.slug}
                  </td>
                  <td className="max-w-[240px] px-4 py-3">
                    {linkedNames.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {linkedNames.map((n) => (
                          <span
                            key={n}
                            className="rounded-full bg-slate-800 px-2 py-0.5 text-xs text-slate-300"
                          >
                            {n}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <span className="text-slate-500">—</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-slate-400">
                    {item.sort_order ?? "—"}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge active={item.is_active} />
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex gap-2">
                      <Button
                        variant="ghost"
                        className="px-2 text-xs"
                        onClick={() => openEdit(item)}
                      >
                        Edit
                      </Button>
                      {delConfirm === item.id ? (
                        <div className="flex items-center gap-1">
                          <Button
                            variant="danger"
                            className="px-2 text-xs"
                            disabled={remove.isPending}
                            onClick={() => remove.mutate(item.id)}
                          >
                            Confirm
                          </Button>
                          <Button
                            variant="ghost"
                            className="px-2 text-xs"
                            onClick={() => setDelConfirm(null)}
                          >
                            No
                          </Button>
                        </div>
                      ) : (
                        <Button
                          variant="ghost"
                          className="px-2 text-xs text-red-400"
                          onClick={() => setDelConfirm(item.id)}
                        >
                          Delete
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </TableWrap>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  4. Capability Tags Tab                                             */
/* ------------------------------------------------------------------ */

function CapabilityTagsTab({ token }: { token: string }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<CapabilityTag | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);

  const [form, setForm] = useState({
    group_code: "",
    code: "",
    name: "",
    description: "",
    sort_order: "",
    is_active: true,
  });

  const qk = ["admin-taxonomy", "capability-tags"];
  const list = useQuery({
    queryKey: qk,
    queryFn: () =>
      apiFetch<{ data: CapabilityTag[] }>(`${BASE}/capability-tags`, { token }).then(
        (r) => r.data,
      ),
  });

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (editing && !isNew) {
        return apiFetch<{ data: CapabilityTag }>(
          `${BASE}/capability-tags/${editing.id}`,
          {
            method: "PATCH",
            token,
            body: JSON.stringify(body),
          },
        );
      }
      return apiFetch<{ data: CapabilityTag }>(`${BASE}/capability-tags`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      });
    },
    onSuccess: () => {
      setEditing(null);
      setIsNew(false);
      setForm({
        group_code: "",
        code: "",
        name: "",
        description: "",
        sort_order: "",
        is_active: true,
      });
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`${BASE}/capability-tags/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      setDelConfirm(null);
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const grouped = useMemo(() => {
    const items = list.data || [];
    const groups = new Map<string, CapabilityTag[]>();
    for (const item of items) {
      const g = item.group_code || "(none)";
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g)!.push(item);
    }
    return groups;
  }, [list.data]);

  const openAdd = () => {
    setForm({
      group_code: "",
      code: "",
      name: "",
      description: "",
      sort_order: "",
      is_active: true,
    });
    setEditing(null);
    setIsNew(true);
  };

  const openEdit = (item: CapabilityTag) => {
    setForm({
      group_code: item.group_code,
      code: item.code,
      name: item.name,
      description: item.description || "",
      sort_order: item.sort_order != null ? String(item.sort_order) : "",
      is_active: item.is_active ?? true,
    });
    setEditing(item);
    setIsNew(false);
  };

  const handleSave = () => {
    save.mutate({
      group_code: form.group_code,
      code: form.code,
      name: form.name,
      description: form.description || undefined,
      sort_order: form.sort_order ? Number(form.sort_order) : undefined,
      is_active: form.is_active,
    });
  };

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <p className="text-sm text-slate-400">
          Capability tags grouped by category code.
        </p>
        <Button onClick={openAdd} disabled={!!editing || isNew}>
          + Add Tag
        </Button>
      </div>

      {(editing !== null || isNew) && (
        <Card className="mb-6">
          <h3 className="mb-3 font-medium text-white">
            {isNew ? "Create Capability Tag" : "Edit Capability Tag"}
          </h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Group Code *</Label>
              <Input
                value={form.group_code}
                onChange={(e) =>
                  setForm((f) => ({ ...f, group_code: e.target.value }))
                }
              />
            </div>
            <div>
              <Label>Code *</Label>
              <Input
                value={form.code}
                onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
              />
            </div>
            <div>
              <Label>Name *</Label>
              <Input
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              />
            </div>
            <div>
              <Label>Sort Order</Label>
              <Input
                type="number"
                value={form.sort_order}
                onChange={(e) =>
                  setForm((f) => ({ ...f, sort_order: e.target.value }))
                }
              />
            </div>
          </div>
          <div className="mt-3">
            <Label>Description</Label>
            <Textarea
              rows={2}
              value={form.description}
              onChange={(e) =>
                setForm((f) => ({ ...f, description: e.target.value }))
              }
            />
          </div>
          <label className="mt-3 flex items-center gap-2 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={(e) =>
                setForm((f) => ({ ...f, is_active: e.target.checked }))
              }
            />
            Active
          </label>
          <div className="mt-3 flex gap-2">
            <Button
              disabled={
                !form.group_code.trim() ||
                !form.code.trim() ||
                !form.name.trim() ||
                save.isPending
              }
              onClick={handleSave}
            >
              {save.isPending ? "Saving..." : isNew ? "Create" : "Update"}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setEditing(null);
                setIsNew(false);
              }}
            >
              Cancel
            </Button>
          </div>
          {save.isError && <MutationError error={save.error} />}
        </Card>
      )}

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel="Loading capability tags..."
        />
      ) : null}

      {list.data && (
        <div className="space-y-6">
          {Array.from(grouped.entries()).map(([group, items]) => (
            <div key={group}>
              <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-orange-500">
                {group}
              </h4>
              <TableWrap>
                <THead cols={["Code", "Name", "Sort", "Status", "Actions"]} />
                <tbody className="divide-y divide-slate-800/60">
                  {items.map((item) => (
                    <tr key={item.id} className="hover:bg-slate-800/30">
                      <td className="px-4 py-3 font-mono text-slate-200">
                        {item.code}
                      </td>
                      <td className="px-4 py-3 text-white">{item.name}</td>
                      <td className="px-4 py-3 text-slate-400">
                        {item.sort_order ?? "—"}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge active={item.is_active} />
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex gap-2">
                          <Button
                            variant="ghost"
                            className="px-2 text-xs"
                            onClick={() => openEdit(item)}
                          >
                            Edit
                          </Button>
                          {delConfirm === item.id ? (
                            <div className="flex items-center gap-1">
                              <Button
                                variant="danger"
                                className="px-2 text-xs"
                                disabled={remove.isPending}
                                onClick={() => remove.mutate(item.id)}
                              >
                                Confirm
                              </Button>
                              <Button
                                variant="ghost"
                                className="px-2 text-xs"
                                onClick={() => setDelConfirm(null)}
                              >
                                No
                              </Button>
                            </div>
                          ) : (
                            <Button
                              variant="ghost"
                              className="px-2 text-xs text-red-400"
                              onClick={() => setDelConfirm(item.id)}
                            >
                              Delete
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  5. Equipment Types Tab                                             */
/* ------------------------------------------------------------------ */

function EquipmentTypesTab({ token }: { token: string }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<EquipmentType | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [delConfirm, setDelConfirm] = useState<string | null>(null);
  const [expandedSchema, setExpandedSchema] = useState<string | null>(null);
  const [schemaError, setSchemaError] = useState(false);

  const [form, setForm] = useState({
    category: "",
    code: "",
    name: "",
    description: "",
    sort_order: "",
    is_active: true,
    attribute_schema: "",
  });

  const qk = ["admin-taxonomy", "equipment-types"];
  const list = useQuery({
    queryKey: qk,
    queryFn: () =>
      apiFetch<{ data: EquipmentType[] }>(`${BASE}/equipment-types`, { token }).then(
        (r) => r.data,
      ),
  });

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (editing && !isNew) {
        return apiFetch<{ data: EquipmentType }>(
          `${BASE}/equipment-types/${editing.id}`,
          {
            method: "PATCH",
            token,
            body: JSON.stringify(body),
          },
        );
      }
      return apiFetch<{ data: EquipmentType }>(`${BASE}/equipment-types`, {
        method: "POST",
        token,
        body: JSON.stringify(body),
      });
    },
    onSuccess: () => {
      setEditing(null);
      setIsNew(false);
      setSchemaError(false);
      setForm({
        category: "",
        code: "",
        name: "",
        description: "",
        sort_order: "",
        is_active: true,
        attribute_schema: "",
      });
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`${BASE}/equipment-types/${id}`, { method: "DELETE", token }),
    onSuccess: () => {
      setDelConfirm(null);
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const openAdd = () => {
    setForm({
      category: "",
      code: "",
      name: "",
      description: "",
      sort_order: "",
      is_active: true,
      attribute_schema: "",
    });
    setEditing(null);
    setIsNew(true);
  };

  const openEdit = (item: EquipmentType) => {
    setForm({
      category: item.category,
      code: item.code,
      name: item.name,
      description: item.description || "",
      sort_order: item.sort_order != null ? String(item.sort_order) : "",
      is_active: item.is_active ?? true,
      attribute_schema: item.attribute_schema
        ? JSON.stringify(item.attribute_schema, null, 2)
        : "",
    });
    setEditing(item);
    setIsNew(false);
  };

  const handleSave = () => {
 let parsedSchema: Record<string, unknown> | undefined;
    if (form.attribute_schema.trim()) {
      try {
        parsedSchema = JSON.parse(form.attribute_schema);
      } catch {
        return;
      }
    }
    save.mutate({
      category: form.category,
      code: form.code,
      name: form.name,
      description: form.description || undefined,
      sort_order: form.sort_order ? Number(form.sort_order) : undefined,
      is_active: form.is_active,
      attribute_schema: parsedSchema,
    });
  };

  const handleSaveWithValidation = () => {
    if (form.attribute_schema.trim()) {
      try {
        JSON.parse(form.attribute_schema);
        setSchemaError(false);
      } catch {
        setSchemaError(true);
        return;
      }
    } else {
      setSchemaError(false);
    }
    handleSave();
  };

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <p className="text-sm text-slate-400">
          Equipment types with extensible attribute schemas.
        </p>
        <Button onClick={openAdd} disabled={!!editing || isNew}>
          + Add Equipment Type
        </Button>
      </div>

      {(editing !== null || isNew) && (
        <Card className="mb-6">
          <h3 className="mb-3 font-medium text-white">
            {isNew ? "Create Equipment Type" : "Edit Equipment Type"}
          </h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label>Category *</Label>
              <Input
                value={form.category}
                onChange={(e) =>
                  setForm((f) => ({ ...f, category: e.target.value }))
                }
              />
            </div>
            <div>
              <Label>Code *</Label>
              <Input
                value={form.code}
                onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
              />
            </div>
            <div>
              <Label>Name *</Label>
              <Input
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              />
            </div>
            <div>
              <Label>Sort Order</Label>
              <Input
                type="number"
                value={form.sort_order}
                onChange={(e) =>
                  setForm((f) => ({ ...f, sort_order: e.target.value }))
                }
              />
            </div>
          </div>
          <div className="mt-3">
            <Label>Description</Label>
            <Textarea
              rows={2}
              value={form.description}
              onChange={(e) =>
                setForm((f) => ({ ...f, description: e.target.value }))
              }
            />
          </div>
          <div className="mt-3">
            <Label>Attribute Schema (JSON)</Label>
            <Textarea
              rows={4}
              className={schemaError ? "border-red-500" : ""}
              value={form.attribute_schema}
              placeholder='{ "key": "value" }'
              onChange={(e) => {
                setForm((f) => ({ ...f, attribute_schema: e.target.value }));
                setSchemaError(false);
              }}
            />
            {schemaError && (
              <p className="mt-1 text-xs text-red-400">Invalid JSON</p>
            )}
          </div>
          <label className="mt-3 flex items-center gap-2 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={(e) =>
                setForm((f) => ({ ...f, is_active: e.target.checked }))
              }
            />
            Active
          </label>
          <div className="mt-3 flex gap-2">
            <Button
              disabled={
                !form.category.trim() ||
                !form.code.trim() ||
                !form.name.trim() ||
                save.isPending
              }
              onClick={handleSaveWithValidation}
            >
              {save.isPending ? "Saving..." : isNew ? "Create" : "Update"}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setEditing(null);
                setIsNew(false);
                setSchemaError(false);
              }}
            >
              Cancel
            </Button>
          </div>
          {save.isError && <MutationError error={save.error} />}
        </Card>
      )}

      {list.isError || (!list.data && list.isPending) ? (
        <QueryStatus
          isError={list.isError}
          error={list.error instanceof Error ? list.error : null}
          onRetry={() => list.refetch()}
          loadingLabel="Loading equipment types..."
        />
      ) : null}

      {list.data && (
        <TableWrap>
          <THead
            cols={[
              "Category",
              "Code",
              "Name",
              "Sort",
              "Status",
              "Schema",
              "Actions",
            ]}
          />
          <tbody className="divide-y divide-slate-800/60">
            {list.data.map((item) => (
              <tr key={item.id} className="hover:bg-slate-800/30">
                <td className="px-4 py-3 text-slate-200">{item.category}</td>
                <td className="px-4 py-3 font-mono text-slate-200">{item.code}</td>
                <td className="px-4 py-3 text-white">{item.name}</td>
                <td className="px-4 py-3 text-slate-400">
                  {item.sort_order ?? "—"}
                </td>
                <td className="px-4 py-3">
                  <StatusBadge active={item.is_active} />
                </td>
                <td className="px-4 py-3">
                  {item.attribute_schema ? (
                    <button
                      className="text-xs text-orange-400 hover:text-orange-300"
                      onClick={() =>
                        setExpandedSchema(
                          expandedSchema === item.id ? null : item.id,
                        )
                      }
                    >
                      {expandedSchema === item.id ? "Hide" : "View"} JSON
                    </button>
                  ) : (
                    <span className="text-slate-500">—</span>
                  )}
                </td>
                <td className="px-4 py-3">
                  <div className="flex gap-2">
                    <Button
                      variant="ghost"
                      className="px-2 text-xs"
                      onClick={() => openEdit(item)}
                    >
                      Edit
                    </Button>
                    {delConfirm === item.id ? (
                      <div className="flex items-center gap-1">
                        <Button
                          variant="danger"
                          className="px-2 text-xs"
                          disabled={remove.isPending}
                          onClick={() => remove.mutate(item.id)}
                        >
                          Confirm
                        </Button>
                        <Button
                          variant="ghost"
                          className="px-2 text-xs"
                          onClick={() => setDelConfirm(null)}
                        >
                          No
                        </Button>
                      </div>
                    ) : (
                      <Button
                        variant="ghost"
                        className="px-2 text-xs text-red-400"
                        onClick={() => setDelConfirm(item.id)}
                      >
                        Delete
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}

      {list.data && expandedSchema && (
        <div className="mt-4">
          {list.data
            .filter(
              (item) => item.id === expandedSchema && item.attribute_schema,
            )
            .map((item) => (
              <Card key={item.id} className="!p-4">
                <p className="mb-2 text-xs font-medium text-slate-400">
                  Schema for {item.name}:
                </p>
                <pre className="max-h-64 overflow-auto rounded-md bg-slate-950 p-3 text-xs text-slate-300">
                  {JSON.stringify(item.attribute_schema, null, 2)}
                </pre>
              </Card>
            ))}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  6. Links Tab (M:N Product Family ↔ Category)                       */
/* ------------------------------------------------------------------ */

function LinksTab({ token }: { token: string }) {
  const qc = useQueryClient();
  const [familyId, setFamilyId] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [delConfirm, setDelConfirm] = useState<string | null>(null);

  const qk = ["admin-taxonomy", "pf-links"];
  const links = useQuery({
    queryKey: qk,
    queryFn: () =>
      apiFetch<{ data: ProductFamilyCategory[] }>(
        `${BASE}/product-family-categories`,
        { token },
      ).then((r) => r.data),
  });

  const families = useQuery({
    queryKey: ["admin-taxonomy", "pf-links-families"],
    queryFn: () =>
      apiFetch<{ data: ProductFamily[] }>(`${BASE}/product-families`, { token }).then(
        (r) => r.data,
      ),
  });

  const categories = useQuery({
    queryKey: ["admin-taxonomy", "pf-links-categories"],
    queryFn: () =>
      apiFetch<{ data: Category[] }>(`${BASE}/categories`, { token }).then(
        (r) => r.data,
      ),
  });

  const addLink = useMutation({
    mutationFn: () =>
      apiFetch<{ data: ProductFamilyCategory }>(
        `${BASE}/product-family-categories`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            product_family_id: familyId,
            application_category_id: categoryId,
          }),
        },
      ),
    onSuccess: () => {
      setFamilyId("");
      setCategoryId("");
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const removeLink = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`${BASE}/product-family-categories/${id}`, {
        method: "DELETE",
        token,
      }),
    onSuccess: () => {
      setDelConfirm(null);
      qc.invalidateQueries({ queryKey: qk });
    },
  });

  const familyMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const f of families.data || []) m.set(f.id, f.name);
    return m;
  }, [families.data]);

  const categoryMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of categories.data || []) m.set(c.id, c.name);
    return m;
  }, [categories.data]);

  return (
    <div>
      <div className="mb-4">
        <p className="text-sm text-slate-400">
          Manage many-to-many links between product families and application
          categories.
        </p>
      </div>

      <Card className="mb-6">
        <h3 className="mb-3 font-medium text-white">Add Link</h3>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <Label>Product Family *</Label>
            <select
              className={selectClass}
              value={familyId}
              onChange={(e) => setFamilyId(e.target.value)}
            >
              <option value="">Select family...</option>
              {(families.data || []).map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <Label>Application Category *</Label>
            <select
              className={selectClass}
              value={categoryId}
              onChange={(e) => setCategoryId(e.target.value)}
            >
              <option value="">Select category...</option>
              {(categories.data || []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-end">
            <Button
              disabled={!familyId || !categoryId || addLink.isPending}
              onClick={() => addLink.mutate()}
            >
              {addLink.isPending ? "Adding..." : "Add Link"}
            </Button>
          </div>
        </div>
        {addLink.isError && <MutationError error={addLink.error} />}
      </Card>

      {links.isError || (!links.data && links.isPending) ? (
        <QueryStatus
          isError={links.isError}
          error={links.error instanceof Error ? links.error : null}
          onRetry={() => links.refetch()}
          loadingLabel="Loading links..."
        />
      ) : null}

      {links.data && (
        <TableWrap>
          <THead cols={["Product Family", "Application Category", "Actions"]} />
          <tbody className="divide-y divide-slate-800/60">
            {links.data.map((link) => {
              const famName =
                link.product_family?.name ||
                familyMap.get(link.product_family_id) ||
                link.product_family_id;
              const catName =
                link.application_category?.name ||
                categoryMap.get(link.application_category_id) ||
                link.application_category_id;
              return (
                <tr key={link.id} className="hover:bg-slate-800/30">
                  <td className="px-4 py-3 text-white">{famName}</td>
                  <td className="px-4 py-3 text-slate-300">{catName}</td>
                  <td className="px-4 py-3">
                    {delConfirm === link.id ? (
                      <div className="flex items-center gap-1">
                        <Button
                          variant="danger"
                          className="px-2 text-xs"
                          disabled={removeLink.isPending}
                          onClick={() => removeLink.mutate(link.id)}
                        >
                          Confirm
                        </Button>
                        <Button
                          variant="ghost"
                          className="px-2 text-xs"
                          onClick={() => setDelConfirm(null)}
                        >
                          No
                        </Button>
                      </div>
                    ) : (
                      <Button
                        variant="ghost"
                        className="px-2 text-xs text-red-400"
                        onClick={() => setDelConfirm(link.id)}
                      >
                        Remove
                      </Button>
                    )}
                  </td>
                </tr>
              );
            })}
            {links.data.length === 0 && (
              <tr>
                <td
                  colSpan={3}
                  className="px-4 py-6 text-center text-sm text-slate-500"
                >
                  No links yet. Use the form above to create one.
                </td>
              </tr>
            )}
          </tbody>
        </TableWrap>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Main inner component                                               */
/* ------------------------------------------------------------------ */

function TaxonomyInner() {
  const { token, ready } = useAuthToken();
  const [activeTab, setActiveTab] = useState<TabKey>(TABS[0]);

  if (!ready || !token) {
    return (
      <AppShell staff>
        <p className="text-slate-400">Loading...</p>
      </AppShell>
    );
  }

  return (
    <AppShell staff>
      <div className="mb-6">
        <AdminBreadcrumb crumbs={[{ label: "Taxonomy" }]} />
        <h1 className="text-2xl font-semibold text-white">Taxonomy Management</h1>
        <p className="mt-1 text-sm text-slate-400">
          Manage mold processes, categories, product families, capability tags,
          equipment types, and their relationships.
        </p>
      </div>

      {/* Tab bar */}
      <nav
        className="mb-6 flex flex-wrap gap-1 rounded-lg border border-slate-800 bg-slate-900/60 p-1"
        role="tablist"
      >
        {TABS.map((tab) => (
          <button
            key={tab}
            role="tab"
            aria-selected={activeTab === tab}
            onClick={() => setActiveTab(tab)}
            className={`rounded-md px-4 py-2 text-sm font-medium transition-colors ${
              activeTab === tab
                ? "bg-orange-600 text-white shadow-sm"
                : "text-slate-400 hover:bg-slate-800 hover:text-slate-200"
            }`}
          >
            {TAB_LABELS[tab]}
          </button>
        ))}
      </nav>

      {/* Tab content */}
      <section role="tabpanel">
        {activeTab === "mold-processes" && <MoldProcessesTab token={token} />}
        {activeTab === "categories" && <CategoriesTab token={token} />}
        {activeTab === "product-families" && (
          <ProductFamiliesTab token={token} />
        )}
        {activeTab === "capability-tags" && (
          <CapabilityTagsTab token={token} />
        )}
        {activeTab === "equipment-types" && (
          <EquipmentTypesTab token={token} />
        )}
        {activeTab === "links" && <LinksTab token={token} />}
      </section>
    </AppShell>
  );
}

/* ------------------------------------------------------------------ */
/*  Page boundary (SSR-safe wrapper)                                  */
/* ------------------------------------------------------------------ */

function TaxonomyPage() {
  return (
    <Suspense
      fallback={
        <AppShell staff>
          <p className="text-slate-400">Loading...</p>
        </AppShell>
      }
    >
      <TaxonomyInner />
    </Suspense>
  );
}

export default function TaxonomyPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <TaxonomyPage />
    </ClientOnly>
  );
}
