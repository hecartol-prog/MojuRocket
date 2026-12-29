"use client";

import { LanguageSelector } from "@/components/language-selector";
import { Logo } from "@/components/logo";
import { Card } from "@/components/ui/card";
import { useTranslations } from "next-intl";
import Link from "next/link";

export function MissingConfigScreen() {
  const t = useTranslations("errors");
  const landing = useTranslations("landing");
  return (
    <main className="mx-auto flex min-h-screen max-w-lg items-center px-4">
      <Card className="w-full">
        <div className="mb-4 flex items-start justify-between gap-3">
          <Logo size="md" />
          <LanguageSelector compact />
        </div>
        <h1 className="text-xl font-semibold text-white">{t("configTitle")}</h1>
        <p className="mt-3 text-sm leading-relaxed text-slate-400">{t("configBody")}</p>
        <Link
          href="/contact"
          className="mt-6 inline-flex items-center justify-center rounded-md bg-orange-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-orange-500"
        >
          {landing("secondaryCta")}
        </Link>
      </Card>
    </main>
  );
}
