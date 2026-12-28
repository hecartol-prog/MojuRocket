"use client";

import { ClientOnly } from "@/components/client-only";
import { LanguageSelector } from "@/components/language-selector";
import { Logo } from "@/components/logo";
import { ANALYZE_CTA_HREF, MANUFACTURER_CTA_HREF, publicRoutes } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { useAuthToken } from "@/lib/use-auth";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect, useState } from "react";

export const ANALYZE_HREF = ANALYZE_CTA_HREF;
export const EXPERT_HREF = publicRoutes.contact;
export const MANUFACTURER_HREF = MANUFACTURER_CTA_HREF;
export const CONTACT_EMAIL = "info@mojurocket.com";
export const CONTACT_MAILTO = `mailto:${CONTACT_EMAIL}`;

type VersionInfo = {
  short_commit?: string;
  commit?: string;
  deployment_target?: string;
};

function DeploymentStamp() {
  const [label, setLabel] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/version", { cache: "no-store", signal: controller.signal })
      .then((response) => (response.ok ? response.json() : null))
      .then((data: VersionInfo | null) => {
        if (!data?.short_commit) return;
        const target = data.deployment_target || "hostinger-vps";
        setLabel(`${target} ${data.short_commit}`);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);
  if (!label) return null;
  return <p className="mt-2 font-mono text-[10px] tracking-wide text-slate-600">{label}</p>;
}

export function AnalyzeCta(props: {
  className?: string;
  href?: string;
  label?: string;
}) {
  return (
    <ClientOnly
      fallback={
        <span className="inline-flex h-10 min-w-32 rounded-md bg-orange-600/80 px-5 py-2.5" />
      }
    >
      <AnalyzeCtaInner {...props} />
    </ClientOnly>
  );
}

function AnalyzeCtaInner({
  className,
  href = ANALYZE_HREF,
  label,
}: {
  className?: string;
  href?: string;
  label?: string;
}) {
  const t = useTranslations("landing");
  return (
    <Link
      href={href}
      className={cn(
        "inline-flex items-center justify-center whitespace-normal text-center leading-snug rounded-md bg-orange-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-orange-500",
        className,
      )}
    >
      {label || t("primaryCta")}
    </Link>
  );
}

export function ManufacturerCta(props: {
  className?: string;
  href?: string;
  label?: string;
}) {
  return (
    <ClientOnly
      fallback={
        <span className="inline-flex h-10 min-w-40 rounded-md border border-slate-700 px-5 py-2.5" />
      }
    >
      <ManufacturerCtaInner {...props} />
    </ClientOnly>
  );
}

function ManufacturerCtaInner({
  className,
  href = MANUFACTURER_HREF,
  label,
}: {
  className?: string;
  href?: string;
  label?: string;
}) {
  const t = useTranslations("landing");
  return (
    <Link
      href={href}
      className={cn(
        "inline-flex items-center justify-center whitespace-normal text-center leading-snug rounded-md border border-slate-700 px-5 py-2.5 text-sm text-slate-200 hover:bg-slate-900",
        className,
      )}
    >
      {label || t("manufacturerCta")}
    </Link>
  );
}

export function SiteHeader({ current }: { current?: "about" | "privacy" | "terms" | "contact" | "home" }) {
  return (
    <ClientOnly fallback={<header className="sticky top-0 z-50 h-14 border-b border-slate-800 bg-slate-950" />}>
      <SiteHeaderInner current={current} />
    </ClientOnly>
  );
}

function SiteHeaderInner({ current }: { current?: "about" | "privacy" | "terms" | "contact" | "home" }) {
  const t = useTranslations("navigation");
  const common = useTranslations("common");
  const { email } = useAuthToken();
  const nav = [
    { href: "/#how-it-works", label: t("howItWorks") },
    { href: "/#for-buyers", label: t("forBuyers") },
    { href: "/#for-manufacturers", label: t("forManufacturers") },
    { href: "/#manufacturing", label: t("manufacturing") },
    { href: "/about", label: t("about") },
  ];

  return (
    <header className="sticky top-0 z-50 border-b border-slate-800 bg-slate-950/95">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6">
        {current === "home" ? (
          <Link href="/" className="text-sm font-semibold tracking-[0.14em] text-white">
            MOJU Rocket
          </Link>
        ) : (
          <Logo href="/" size="md" />
        )}
        <nav className="hidden min-w-0 flex-wrap items-center gap-4 text-sm text-slate-300 lg:flex xl:gap-6">
          {nav.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={cn("hover:text-white", current === "about" && item.href === "/about" ? "text-white" : "")}
            >
              {item.label}
            </Link>
          ))}
        </nav>
        <div className="flex min-w-0 shrink-0 flex-wrap items-center justify-end gap-2 sm:gap-3">
          <LanguageSelector compact />
          {email ? (
            <Link href="/app" className="hidden text-sm text-slate-300 hover:text-white sm:inline">
              {t("projects")}
            </Link>
          ) : (
            <Link href="/login" className="hidden text-sm text-slate-300 hover:text-white sm:inline">
              {common("login")}
            </Link>
          )}
          <AnalyzeCta className="px-3 py-2 text-xs sm:px-5 sm:py-2.5 sm:text-sm" />
          <details className="relative lg:hidden">
            <summary className="cursor-pointer list-none rounded-md border border-slate-700 px-3 py-2 text-xs text-slate-200">
              {common("menu")}
            </summary>
            <div className="absolute right-0 mt-2 w-48 rounded-md border border-slate-800 bg-slate-950 p-2 text-sm shadow-none">
              {nav.map((item) => (
                <Link key={item.href} href={item.href} className="block rounded px-3 py-2 text-slate-300 hover:bg-slate-900 hover:text-white">
                  {item.label}
                </Link>
              ))}
              <Link href={email ? "/app" : "/login"} className="block rounded px-3 py-2 text-slate-300 hover:bg-slate-900 hover:text-white sm:hidden">
                {email ? t("projects") : common("login")}
              </Link>
            </div>
          </details>
        </div>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <ClientOnly fallback={<footer className="border-t border-slate-800" />}>
      <SiteFooterInner />
    </ClientOnly>
  );
}

function SiteFooterInner() {
  const t = useTranslations("navigation");
  const landing = useTranslations("landing");
  return (
    <footer className="border-t border-slate-800">
      <div className="mx-auto grid max-w-6xl gap-8 px-4 py-12 sm:px-6 md:grid-cols-[1.4fr_1fr_1fr]">
        <div>
          <Logo href="/" size="md" />
          <p className="mt-4 max-w-sm text-sm text-slate-400">{landing("footerTagline")}</p>
        </div>
        <div>
          <p className="text-xs font-medium uppercase tracking-widest text-slate-500">{t("product")}</p>
          <div className="mt-3 grid gap-2 text-sm text-slate-300">
            <Link href="/#how-it-works" className="hover:text-white">
              {t("howItWorks")}
            </Link>
            <Link href="/#for-buyers" className="hover:text-white">
              {t("forBuyers")}
            </Link>
            <Link href="/#for-manufacturers" className="hover:text-white">
              {t("forManufacturers")}
            </Link>
            <Link href="/#manufacturing" className="hover:text-white">
              {t("manufacturing")}
            </Link>
            <Link href="/about" className="hover:text-white">
              {t("about")}
            </Link>
          </div>
        </div>
        <div>
          <p className="text-xs font-medium uppercase tracking-widest text-slate-500">{t("legal")}</p>
          <div className="mt-3 grid gap-2 text-sm text-slate-300">
            <Link href="/privacy" className="hover:text-white">
              {t("privacy")}
            </Link>
            <Link href="/terms" className="hover:text-white">
              {t("terms")}
            </Link>
            <Link href="/contact" className="hover:text-white">
              {t("contact")}
            </Link>
          </div>
        </div>
      </div>
      <div className="border-t border-slate-800 py-4 text-center text-xs text-slate-500">
        {landing("copyright", { year: new Date().getFullYear() })}
        <DeploymentStamp />
      </div>
    </footer>
  );
}
