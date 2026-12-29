"use client";

import { NextIntlClientProvider } from "next-intl";
import type { AbstractIntlMessages } from "next-intl";
import type { SupportedLocale } from "@/i18n/locales";

/** Client provider so Docker SSR does not use next-intl's async server wrapper. */
export function IntlProvider({
  locale,
  messages,
  timeZone,
  children,
}: {
  locale: SupportedLocale;
  messages: AbstractIntlMessages;
  timeZone: string;
  children: React.ReactNode;
}) {
  return (
    <NextIntlClientProvider locale={locale} messages={messages} timeZone={timeZone}>
      {children}
    </NextIntlClientProvider>
  );
}
