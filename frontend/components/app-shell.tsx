"use client";

import { ClientOnly, CLIENT_ONLY_FALLBACK } from "@/components/client-only";
import { LanguageSelector } from "@/components/language-selector";
import { Logo } from "@/components/logo";
import { AdminSidebar, AdminMobileNav } from "@/components/admin/admin-sidebar";
import { SiteFooter } from "@/components/landing/chrome";
import { TerminologyScope } from "@/components/term-hint";
import { appRoutes, publicRoutes } from "@/lib/routes";
import { createClient, isSupabaseConfigured } from "@/lib/supabase/client";
import { useAuthToken } from "@/lib/use-auth";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode } from "react";

export function AppShell({ children, staff = false }: { children: ReactNode; staff?: boolean }) {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <AppShellInner staff={staff}>{children}</AppShellInner>
    </ClientOnly>
  );
}

function AppShellInner({ children, staff = false }: { children: ReactNode; staff?: boolean }) {
  const pathname = usePathname();
  const router = useRouter();
  const { token } = useAuthToken();
  const t = useTranslations("navigation");
  const common = useTranslations("common");

  async function signOut() {
    if (isSupabaseConfigured()) {
      await createClient().auth.signOut({ scope: "global" });
    }
    router.replace(publicRoutes.home);
    router.refresh();
  }

  // ── Admin layout: sidebar + main content ──────────────────────────────
  if (staff) {
    return (
      <div className="flex min-h-screen flex-col" data-muju-surface="app">
        <div className="flex min-h-0 flex-1">
          <AdminSidebar />
          <main className="min-w-0 flex-1">
            <div className="border-b border-slate-800 px-4 py-3 sm:px-6">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <Logo href={publicRoutes.home} size="sm" />
                  <span className="text-xs font-medium tracking-[0.18em] text-orange-400">{t("ops")}</span>
                </div>
                <div className="flex items-center gap-2">
                  <LanguageSelector token={token} compact />
                  <Link href={publicRoutes.home} className="text-xs text-slate-400 hover:text-white">
                    {t("website")}
                  </Link>
                  <span className="text-slate-700">|</span>
                  <Link href={appRoutes.home} className="text-xs text-slate-400 hover:text-white">
                    {t("buyerApp")}
                  </Link>
                  <button
                    type="button"
                    onClick={signOut}
                    className="text-xs text-slate-400 hover:text-white"
                  >
                    {common("signOut")}
                  </button>
                </div>
              </div>
            </div>
            <AdminMobileNav />
            <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
              <TerminologyScope>{children}</TerminologyScope>
            </div>
          </main>
        </div>
      </div>
    );
  }

  // ── Buyer layout: header + content + footer ───────────────────────────
  return (
    <div className="flex min-h-screen flex-col" data-muju-surface="app">
      <header className="border-b border-slate-800 px-4 py-3 sm:px-6">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <Logo href={publicRoutes.home} size="sm" />
          <nav className="flex min-w-0 items-center gap-1 overflow-x-auto text-sm text-slate-300 sm:gap-3">
            <Link
              href={appRoutes.home}
              className={pathname === appRoutes.home ? "flex min-h-11 shrink-0 items-center rounded-md bg-slate-900 px-3 text-white" : "flex min-h-11 shrink-0 items-center rounded-md px-3 hover:bg-slate-900 hover:text-white"}
            >
              {t("projects")}
            </Link>
            <Link
              href={appRoutes.newProject}
              className={pathname === appRoutes.newProject ? "flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-md bg-orange-950 px-3 text-orange-200" : "flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-md px-3 hover:bg-slate-900 hover:text-white"}
            >
              {t("uploadRfq")}
            </Link>
            <Link
              href={appRoutes.settings}
              className={pathname === appRoutes.settings ? "hidden min-h-11 shrink-0 items-center whitespace-nowrap rounded-md bg-slate-900 px-3 text-white sm:flex" : "hidden min-h-11 shrink-0 items-center whitespace-nowrap rounded-md px-3 hover:bg-slate-900 hover:text-white sm:flex"}
            >
              {t("account")}
            </Link>
          </nav>
        </div>
        <div className="flex min-h-11 items-center gap-2">
          <LanguageSelector token={token} compact />
          <button
            type="button"
            onClick={signOut}
            className="min-h-11 px-2 text-sm text-slate-400 hover:text-white"
          >
            {common("signOut")}
          </button>
        </div>
        </div>
      </header>
      <div className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">
        <TerminologyScope>{children}</TerminologyScope>
      </div>
      <SiteFooter />
    </div>
  );
}
