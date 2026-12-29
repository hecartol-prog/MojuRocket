import { AnalyzeCta, CONTACT_MAILTO } from "@/components/landing/chrome";
import { PublicPage } from "@/components/landing/public-page";
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("legal");
  return { title: t("contactMetaTitle"), description: t("contactMetaDescription") };
}

export default async function ContactPage() {
  const t = await getTranslations("legal");
  return (
    <PublicPage title={t("contactTitle")} current="contact">
      <p>{t("contact1")}</p>
      <h2 id="manufacturers" className="scroll-mt-24 pt-4 text-xl font-semibold text-white">
        {t("contactManufacturerTitle")}
      </h2>
      <p>{t("contact2")}</p>
      <div className="flex flex-wrap items-center gap-3 pt-4">
        <a
          href={CONTACT_MAILTO}
          className="inline-flex items-center justify-center whitespace-normal text-center leading-snug rounded-md bg-orange-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-orange-500"
        >
          {t("emailUs")}
        </a>
        <AnalyzeCta className="border border-slate-700 bg-transparent text-slate-200 hover:bg-slate-900 hover:text-white" />
      </div>
    </PublicPage>
  );
}
