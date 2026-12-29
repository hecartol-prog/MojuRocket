import { localeDefinition, type SupportedLocale } from "@/i18n/locales";

export const CALCULATION_CURRENCY = "USD";

export function formatMoney(
  value: number | null | undefined,
  locale: string = "en",
  displayCurrency: string = CALCULATION_CURRENCY,
) {
  if (value == null) return "—";
  // Guard: ensure displayCurrency is a valid ISO 4217 code (3 uppercase letters),
  // not accidentally a locale string like "en" or "pt".
  const safeCurrency = /^[A-Z]{3}$/.test(displayCurrency)
    ? displayCurrency
    : CALCULATION_CURRENCY;
  const definition = localeDefinition(locale);
  return new Intl.NumberFormat(definition.locale, {
    style: "currency",
    currency: safeCurrency,
    maximumFractionDigits: 0,
  }).format(value);
}

export function formatNumber(value: number | null | undefined, locale: string = "en", options?: Intl.NumberFormatOptions) {
  if (value == null) return "—";
  const definition = localeDefinition(locale);
  return new Intl.NumberFormat(definition.locale, options).format(value);
}

export function formatPercent(value: number | null | undefined, locale: string = "en") {
  if (value == null) return "—";
  const definition = localeDefinition(locale);
  return new Intl.NumberFormat(definition.locale, { style: "percent", maximumFractionDigits: 0 }).format(value / 100);
}

export function formatDateTime(
  value: string | Date | null | undefined,
  locale: string = "en",
  timeZone: string = "UTC",
) {
  if (!value) return "—";
  const definition = localeDefinition(locale);
  const date = typeof value === "string" ? new Date(value) : value;
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(definition.locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: timeZone || "UTC",
  }).format(date);
}

export function formatTechnicalDimension(value: string | number | null | undefined, unit?: string) {
  if (value == null || value === "") return "—";
  return unit ? `${value} ${unit}` : String(value);
}

export type MoneyFormatOptions = {
  locale?: SupportedLocale | string;
  currency?: string;
};
