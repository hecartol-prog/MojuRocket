import { cookies, headers } from "next/headers";
import { connection } from "next/server";
import { getRequestConfig } from "next-intl/server";
import {
  DEFAULT_LOCALE,
  LOCALE_COOKIE,
  TIMEZONE_COOKIE,
  isValidTimeZone,
  localeDefinition,
  matchSupportedLocale,
  parseAcceptLanguage,
  type SupportedLocale,
} from "./locales";

async function loadMessages(locale: SupportedLocale) {
  switch (locale) {
    case "es":
      return (await import("../messages/es.json")).default;
    case "pt":
      return (await import("../messages/pt.json")).default;
    case "fr":
      return (await import("../messages/fr.json")).default;
    case "it":
      return (await import("../messages/it.json")).default;
    case "de":
      return (await import("../messages/de.json")).default;
    case "ru":
      return (await import("../messages/ru.json")).default;
    case "zh-CN":
      return (await import("../messages/zh-CN.json")).default;
    default:
      return (await import("../messages/en.json")).default;
  }
}

async function cookieValue(name: string): Promise<string | undefined> {
  // Do not catch cookies()/headers() errors. Next.js uses those throws
  // (digest DYNAMIC_SERVER_USAGE) to attach the request store. Swallowing
  // them left NextIntlClientProvider without context in Docker SSR, which
  // next-intl's production client hook rethrows as Error(undefined).
  return (await cookies()).get(name)?.value;
}

export async function resolveRequestLocale(): Promise<SupportedLocale> {
  const explicit = await cookieValue(LOCALE_COOKIE);
  const fromCookie = matchSupportedLocale(explicit);
  if (fromCookie) return fromCookie;
  const headerStore = await headers();
  const fromBrowser = parseAcceptLanguage(headerStore.get("accept-language"));
  return fromBrowser ?? DEFAULT_LOCALE;
}

export default getRequestConfig(async () => {
  await connection();
  const locale = await resolveRequestLocale();
  const english = (await import("../messages/en.json")).default;
  const messages = locale === DEFAULT_LOCALE ? english : await loadMessages(locale);
  const definition = localeDefinition(locale);
  const timeZoneCookie = await cookieValue(TIMEZONE_COOKIE);
  const timeZone = isValidTimeZone(timeZoneCookie) ? timeZoneCookie : "UTC";

  return {
    locale,
    messages,
    timeZone,
    getMessageFallback({ namespace, key }) {
      const path = [namespace, key].filter(Boolean).join(".");
      if (process.env.NODE_ENV !== "production") {
        return `⟦${path}⟧`;
      }
      return path;
    },
    formats: {
      number: {
        currency: {
          style: "currency",
          currency: definition.currencyDefault,
          maximumFractionDigits: 0,
        },
      },
    },
  };
});
