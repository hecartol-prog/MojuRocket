"use client";

import { SupplierShell } from "@/components/supplier-shell";
import { Button } from "@/components/ui/button";
import { supplierRoutes } from "@/lib/routes";
import { useTranslations } from "next-intl";
import Link from "next/link";

export default function SupplierNotFoundError() {
  const t = useTranslations("supplier");
  return (
    <SupplierShell>
      <div className="flex flex-col items-center justify-center py-20 text-center">
        <h1 className="text-4xl font-bold text-white">404</h1>
        <p className="mt-2 text-slate-400">{t("pageNotFound")}</p>
        <Link href={supplierRoutes.home} className="mt-4">
          <Button>{t("goToDashboard")}</Button>
        </Link>
      </div>
    </SupplierShell>
  );
}
