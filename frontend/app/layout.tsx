import type { Metadata } from "next";
import { IntlProvider } from "@/components/intl-provider";
import { getLocale, getMessages, getTimeZone } from "next-intl/server";
import { Providers } from "@/components/providers";
import { isSupportedLocale } from "@/i18n/locales";
import "./globals.css";

export const dynamic = "force-dynamic";
export const revalidate = 0;

export const metadata: Metadata = {
  title: "MOJU ROCKET — Injection Molding Sourcing",
  description: "AI-powered injection molding sourcing platform. Submit RFQs, get matched with verified suppliers.",
  icons: {
    icon: [
      { url: "/favicon.ico", sizes: "32x32", type: "image/x-icon" },
      { url: "/icon.png", sizes: "192x192", type: "image/png" },
    ],
    apple: [{ url: "/apple-icon.png", sizes: "180x180", type: "image/png" }],
  },
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const resolved = await getLocale();
  const locale = isSupportedLocale(resolved) ? resolved : "en";
  const messages = await getMessages();
  const timeZone = await getTimeZone();
  return (
    <html lang={locale} className="scroll-smooth" data-muju-root="intl-provider">
      <body className="min-h-screen font-sans antialiased">
        <IntlProvider locale={locale} messages={messages} timeZone={timeZone}>
          <Providers>{children}</Providers>
        </IntlProvider>
      </body>
    </html>
  );
}
