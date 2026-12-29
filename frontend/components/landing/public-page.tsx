import { SiteFooter, SiteHeader } from "@/components/landing/chrome";
import type { ReactNode } from "react";

export function PublicPage({
  title,
  children,
  current,
}: {
  title: string;
  children: ReactNode;
  current?: "about" | "privacy" | "terms" | "contact";
}) {
  return (
    <div className="min-h-screen">
      <SiteHeader current={current} />
      <main className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
        <h1 className="text-3xl font-semibold text-white">{title}</h1>
        <div className="mt-6 space-y-4 text-slate-400">{children}</div>
      </main>
      <SiteFooter />
    </div>
  );
}
