"use client";

import { SupplierShell } from "@/components/supplier-shell";
import { Button } from "@/components/ui/button";
import { useTranslations } from "next-intl";

export default function SupplierErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const t = useTranslations("supplier");
  const dash = useTranslations("supplierDashboard");
  return (
    <SupplierShell>
      <div className="flex flex-col items-center justify-center py-20 text-center">
        <h1 className="text-xl font-semibold text-white">{t("errorTitle")}</h1>
        <p className="mt-2 text-sm text-slate-400">
          {t("errorBody")}
        </p>
        <Button onClick={reset} className="mt-4">{dash("tryAgain")}</Button>
      </div>
    </SupplierShell>
  );
}
