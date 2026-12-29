"use client";

import { setLocalePreference } from "@/i18n/actions";
import { SUPPORTED_LOCALES, type SupportedLocale } from "@/i18n/locales";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useLocale, useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useTransition } from "react";

export function LanguageSelector({
  token,
  className,
  compact = false,
}: {
  token?: string | null;
  className?: string;
  compact?: boolean;
}) {
  const common = useTranslations("common");
  const locale = useLocale();
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  function onChange(next: string) {
    startTransition(async () => {
      await setLocalePreference(next);
      if (token) {
        try {
          await apiFetch("/api/v1/me", {
            method: "PATCH",
            token,
            body: JSON.stringify({ preferred_language: next }),
          });
        } catch {
          /* cookie still persists the choice */
        }
      }
      router.refresh();
    });
  }

  return (
    <label className={cn("inline-flex items-center gap-2 text-xs text-slate-400", className)}>
      <span className="sr-only">{common("language")}</span>
      <select
        aria-label={common("language")}
        className={cn(
          "max-w-[11rem] rounded-md border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200 hover:border-slate-500",
          compact ? "py-1" : "sm:text-sm",
        )}
        value={locale}
        disabled={pending}
        onChange={(event) => onChange(event.target.value as SupportedLocale)}
      >
        {SUPPORTED_LOCALES.map((item) => (
          <option key={item.code} value={item.code}>
            {item.nativeName}
          </option>
        ))}
      </select>
    </label>
  );
}
