export const DEFAULT_LOCALE = "en" as const;

export const SUPPORTED_LOCALE_CODES = ["en", "es", "pt", "fr", "it", "de", "ru", "zh-CN"] as const;

export type SupportedLocale = (typeof SUPPORTED_LOCALE_CODES)[number];

export type LocaleDefinition = {
  code: SupportedLocale;
  displayName: string;
  nativeName: string;
  locale: string;
  direction: "ltr";
  currencyDefault: string;
};

export const SUPPORTED_LOCALES: readonly LocaleDefinition[] = [
  { code: "en", displayName: "English", nativeName: "English", locale: "en-US", direction: "ltr", currencyDefault: "USD" },
  { code: "es", displayName: "Spanish", nativeName: "Español", locale: "es-419", direction: "ltr", currencyDefault: "USD" },
  { code: "pt", displayName: "Portuguese", nativeName: "Português", locale: "pt-BR", direction: "ltr", currencyDefault: "USD" },
  { code: "fr", displayName: "French", nativeName: "Français", locale: "fr-FR", direction: "ltr", currencyDefault: "USD" },
  { code: "it", displayName: "Italian", nativeName: "Italiano", locale: "it-IT", direction: "ltr", currencyDefault: "USD" },
  { code: "de", displayName: "German", nativeName: "Deutsch", locale: "de-DE", direction: "ltr", currencyDefault: "USD" },
  { code: "ru", displayName: "Russian", nativeName: "Русский", locale: "ru-RU", direction: "ltr", currencyDefault: "USD" },
  { code: "zh-CN", displayName: "Chinese", nativeName: "中文", locale: "zh-CN", direction: "ltr", currencyDefault: "USD" },
] as const;

/** Map browser / API language tags onto the locales we actually ship. */
const LOCALE_ALIASES: Record<string, SupportedLocale> = {
  zh: "zh-CN",
  "zh-cn": "zh-CN",
  "zh-hans": "zh-CN",
  "zh-hans-cn": "zh-CN",
};

export const LOCALE_COOKIE = "MUJU_LOCALE";
export const LOCALE_EXPLICIT_COOKIE = "MUJU_LOCALE_EXPLICIT";
export const TIMEZONE_COOKIE = "MUJU_TIMEZONE";

export function isValidTimeZone(value: string | null | undefined): boolean {
  if (!value) return false;
  try {
    Intl.DateTimeFormat("en", { timeZone: value }).format(new Date());
    return true;
  } catch {
    return false;
  }
}

export function clientTimeZone(): string {
  if (typeof document === "undefined") return "UTC";
  const match = document.cookie.match(new RegExp(`(?:^|; )${TIMEZONE_COOKIE}=([^;]+)`));
  const value = match ? decodeURIComponent(match[1]) : "";
  return isValidTimeZone(value) ? value : "UTC";
}

export function isSupportedLocale(value: string | null | undefined): value is SupportedLocale {
  return matchSupportedLocale(value) !== null;
}

export function matchSupportedLocale(value: string | null | undefined): SupportedLocale | null {
  if (!value) return null;
  const lowered = value.trim().toLowerCase().replace(/_/g, "-");
  if (!lowered) return null;
  const aliased = LOCALE_ALIASES[lowered];
  if (aliased) return aliased;
  const exact = SUPPORTED_LOCALE_CODES.find((code) => code.toLowerCase() === lowered);
  if (exact) return exact;
  const prefix = lowered.split("-")[0];
  const prefixAlias = LOCALE_ALIASES[prefix];
  if (prefixAlias) return prefixAlias;
  if ((SUPPORTED_LOCALE_CODES as readonly string[]).includes(prefix)) {
    return prefix as SupportedLocale;
  }
  return null;
}

export function normalizeLocale(value: string | null | undefined): SupportedLocale {
  return matchSupportedLocale(value) ?? DEFAULT_LOCALE;
}

export function localeDefinition(code: string | null | undefined): LocaleDefinition {
  const normalized = normalizeLocale(code);
  return SUPPORTED_LOCALES.find((item) => item.code === normalized) ?? SUPPORTED_LOCALES[0];
}

export function parseAcceptLanguage(header: string | null | undefined): SupportedLocale | null {
  if (!header) return null;
  const candidates = header
    .split(",")
    .map((part) => {
      const [tag, ...params] = part.trim().split(";");
      const q = params.find((p) => p.trim().startsWith("q="));
      const quality = q ? Number(q.trim().slice(2)) : 1;
      return { tag: tag.trim().toLowerCase(), quality: Number.isFinite(quality) ? quality : 1 };
    })
    .sort((a, b) => b.quality - a.quality);
  for (const candidate of candidates) {
    const matched = matchSupportedLocale(candidate.tag);
    if (matched) return matched;
  }
  return null;
}
