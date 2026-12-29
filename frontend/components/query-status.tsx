"use client";

import { Button } from "@/components/ui/button";
import { useTranslations } from "next-intl";
import { isAPIError } from "@/lib/api";

export function QueryStatus({
  error,
  onRetry,
  loadingLabel,
  isError,
}: {
  error?: Error | null;
  onRetry?: () => void;
  loadingLabel?: string;
  isError?: boolean;
}) {
  const t = useTranslations("errors");
  const common = useTranslations("common");
  if (isError) {
    // Extract the actual server message for display
    let detail = "";
    if (isAPIError(error)) {
      detail = error.message || "";
    } else if (error?.message) {
      const msg = error.message;
      if (msg === "timeout") detail = t("timeout");
      else if (msg === "apiDown") detail = t("apiDown");
      else detail = msg;
    }
    // Fall back to generic i18n message if no useful detail
    const display = detail && detail !== "requestFailed" && detail !== "server_error" ? detail : t("generic");
    return (
      <div className="space-y-3">
        <p className="text-sm text-red-400">{display}</p>
        {onRetry ? (
          <Button type="button" variant="outline" onClick={onRetry}>
            {common("retry")}
          </Button>
        ) : null}
      </div>
    );
  }
  return <p className="text-slate-400">{loadingLabel || common("loading")}</p>;
}
