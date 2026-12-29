"use client";

import Link from "next/link";
import { adminRoutes } from "@/lib/routes";

type Crumb = { label: string; href?: string };

/**
 * Standardized admin breadcrumbs.
 *
 * @example
 * <AdminBreadcrumb crumbs={[{ label: "RFQs", href: adminRoutes.rfqs }, { label: projectId }]} />
 */
export function AdminBreadcrumb({ crumbs }: { crumbs: Crumb[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-4 flex items-center gap-1.5 text-xs text-slate-500">
      <Link href={adminRoutes.home} className="hover:text-white">
        Admin
      </Link>
      {crumbs.map((crumb, i) => (
        <span key={i} className="flex items-center gap-1.5">
          <span className="text-slate-700">/</span>
          {crumb.href ? (
            <Link href={crumb.href} className="hover:text-white">
              {crumb.label}
            </Link>
          ) : (
            <span className="text-slate-300">{crumb.label}</span>
          )}
        </span>
      ))}
    </nav>
  );
}
