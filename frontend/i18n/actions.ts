"use server";

import { cookies } from "next/headers";
import { LOCALE_COOKIE, LOCALE_EXPLICIT_COOKIE, TIMEZONE_COOKIE, isSupportedLocale, isValidTimeZone, type SupportedLocale } from "./locales";

const ONE_YEAR = 60 * 60 * 24 * 365;

export async function setLocalePreference(locale: string): Promise<SupportedLocale> {
  if (!isSupportedLocale(locale)) {
    throw new Error("Unsupported locale");
  }
  const jar = await cookies();
  jar.set(LOCALE_COOKIE, locale, { path: "/", maxAge: ONE_YEAR, sameSite: "lax" });
  jar.set(LOCALE_EXPLICIT_COOKIE, "1", { path: "/", maxAge: ONE_YEAR, sameSite: "lax" });
  return locale;
}

export async function setTimezonePreference(timezone: string): Promise<string> {
  const zone = isValidTimeZone(timezone) ? timezone : "UTC";
  const jar = await cookies();
  jar.set(TIMEZONE_COOKIE, zone, { path: "/", maxAge: ONE_YEAR, sameSite: "lax" });
  return zone;
}
