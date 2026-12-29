"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { AppShell } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { setTimezonePreference } from "@/i18n/actions";
import { SUPPORTED_LOCALES, isSupportedLocale, type SupportedLocale } from "@/i18n/locales";
import { apiFetch } from "@/lib/api";
import { useAuthToken } from "@/lib/use-auth";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

type Profile = {
  preferred_language?: string;
  communication_language?: string;
  country?: string | null;
  currency?: string;
  timezone?: string;
};

function SettingsPage() {
  const { token, ready } = useAuthToken();
  const t = useTranslations("profile");
  const common = useTranslations("common");
  const locale = useLocale();
  const [country, setCountry] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [timezone, setTimezone] = useState("UTC");
  const [communicationLanguage, setCommunicationLanguage] = useState<SupportedLocale>(
    isSupportedLocale(locale) ? locale : "en",
  );
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch<Profile>("/api/v1/me", { token })
      .then((profile) => {
        setCountry(profile.country || "");
        setCurrency(profile.currency || "USD");
        setTimezone(profile.timezone || "UTC");
        if (profile.timezone) {
          void setTimezonePreference(profile.timezone);
        }
        if (isSupportedLocale(profile.communication_language)) {
          setCommunicationLanguage(profile.communication_language);
        }
      })
      .catch(() => undefined);
  }, [token]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!token) return;
    setMessage(null);
    try {
      await setTimezonePreference(timezone);
      await apiFetch("/api/v1/me", {
        method: "PATCH",
        token,
        body: JSON.stringify({
          preferred_language: locale,
          communication_language: communicationLanguage,
          country,
          currency,
          timezone,
        }),
      });
      setMessage(t("saved"));
    } catch {
      setMessage(t("saveFailed"));
    }
  }

  return (
    <AppShell>
      <Card className="max-w-xl">
        <h1 className="text-2xl font-semibold text-white">{t("title")}</h1>
        <p className="mt-2 text-sm text-slate-400">{t("subtitle")}</p>
        <form className="mt-6 space-y-4" onSubmit={save}>
          <div>
            <Label>{t("preferredLanguage")}</Label>
            <p className="mt-1 text-sm text-slate-300">
              {SUPPORTED_LOCALES.find((item) => item.code === locale)?.nativeName}
            </p>
            <p className="mt-1 text-xs text-slate-500">{t("preferredLanguageHint")}</p>
          </div>
          <div>
            <Label htmlFor="communication-language">{t("communicationLanguage")}</Label>
            <select
              id="communication-language"
              className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-200"
              value={communicationLanguage}
              onChange={(event) => setCommunicationLanguage(event.target.value as SupportedLocale)}
            >
              {SUPPORTED_LOCALES.map((item) => (
                <option key={item.code} value={item.code}>
                  {item.nativeName}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-slate-500">{t("communicationLanguageHint")}</p>
          </div>
          <div>
            <Label>{t("country")}</Label>
            <Input value={country} placeholder={t("countryPlaceholder")} onChange={(e) => setCountry(e.target.value)} />
          </div>
          <div>
            <Label>{t("currency")}</Label>
            <Input value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} />
            <p className="mt-1 text-xs text-slate-500">{t("currencyHint")}</p>
          </div>
          <div>
            <Label>{t("timezone")}</Label>
            <Input value={timezone} onChange={(e) => setTimezone(e.target.value)} />
          </div>
          {message ? <p className="text-sm text-orange-200">{message}</p> : null}
          <Button type="submit" disabled={!ready || !token}>
            {common("save")}
          </Button>
        </form>
      </Card>
    </AppShell>
  );
}

export default function SettingsPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <SettingsPage />
    </ClientOnly>
  );
}

