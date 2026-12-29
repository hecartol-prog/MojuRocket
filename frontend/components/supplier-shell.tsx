"use client";

import { ClientOnly, CLIENT_ONLY_FALLBACK } from "@/components/client-only";
import { LanguageSelector } from "@/components/language-selector";
import { Logo } from "@/components/logo";
import { SiteFooter } from "@/components/landing/chrome";
import { TerminologyScope } from "@/components/term-hint";
import { publicRoutes, supplierRoutes } from "@/lib/routes";
import { createClient, isSupabaseConfigured } from "@/lib/supabase/client";
import { useAuthToken } from "@/lib/use-auth";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode } from "react";

export function SupplierShell({ children }: { children: ReactNode }) {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <SupplierShellInner>{children}</SupplierShellInner>
    </ClientOnly>
  );
}

function SupplierShellInner({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { token } = useAuthToken();
  const common = useTranslations("common");
  const t = useTranslations("supplier");

  async function signOut() {
    if (isSupabaseConfigured()) {
      await createClient().auth.signOut({ scope: "global" });
    }
    router.replace(publicRoutes.home);
    router.refresh();
  }

  /** Helper: is a nav item active? */
  function isActive(href: string) {
    if (href === supplierRoutes.home) return pathname === supplierRoutes.home;
    if (href === supplierRoutes.opportunities)
      return pathname.startsWith("/opportunities");
    return pathname.startsWith(href);
  }

  const navClass = (active: boolean) =>
    active
      ? "flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-md bg-slate-900 px-3 text-white"
      : "flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-md px-3 text-slate-500 hover:bg-slate-900 hover:text-white";

  return (
    <div className="flex min-h-screen flex-col" data-muju-surface="app">
      {/* ── Header ─────────────────────────────────────────────────────── */}
      <header className="flex items-center justify-between gap-3 border-b border-slate-800 px-4 py-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-3 sm:gap-4">
          <Logo href={publicRoutes.home} size="sm" />
          <span className="hidden text-[10px] font-semibold tracking-[0.12em] text-orange-400 uppercase sm:inline">
            {t("roleManufacturer")}
          </span>
          <nav className="hidden items-center gap-1 text-sm text-slate-300 sm:flex">
            <Link href={supplierRoutes.opportunities} className={navClass(isActive(supplierRoutes.opportunities))}>
              {t("navOpportunities")}
            </Link>
            <Link href={supplierRoutes.quotes} className={navClass(false)}>
              {t("navMyQuotes")}
            </Link>
            <Link href={supplierRoutes.profile} className={navClass(pathname.startsWith(supplierRoutes.profile))}>
              {t("navProfile")}
            </Link>
            <Link href={supplierRoutes.membership} className={navClass(pathname.startsWith(supplierRoutes.membership))}>
              {t("navMembership")}
            </Link>
          </nav>
        </div>
        <div className="flex shrink-0 items-center gap-3">
          <LanguageSelector token={token} compact />
          <button
            type="button"
            onClick={signOut}
            className="whitespace-nowrap text-sm text-slate-400 hover:text-white"
          >
            {common("signOut")}
          </button>
        </div>
      </header>

      {/* ── Mobile nav ─────────────────────────────────────────────────── */}
      <nav className="flex gap-1 overflow-x-auto border-b border-slate-800 px-3 py-1 text-sm text-slate-300 sm:hidden">
        <Link href={supplierRoutes.opportunities} className="flex min-h-11 shrink-0 items-center whitespace-nowrap px-3 text-slate-200">
          {t("navOpportunities")}
        </Link>
        <Link href={supplierRoutes.quotes} className="flex min-h-11 shrink-0 items-center whitespace-nowrap px-3 text-slate-400">
          {t("navMyQuotes")}
        </Link>
        <Link href={supplierRoutes.profile} className="flex min-h-11 shrink-0 items-center whitespace-nowrap px-3 text-slate-400">
          {t("navProfile")}
        </Link>
        <Link href={supplierRoutes.membership} className="flex min-h-11 shrink-0 items-center whitespace-nowrap px-3 text-slate-400">
          {t("navMembership")}
        </Link>
      </nav>

      {/* ── Content ────────────────────────────────────────────────────── */}
      <div className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">
        <TerminologyScope>{children}</TerminologyScope>
      </div>
      <SiteFooter />
    </div>
  );
}
