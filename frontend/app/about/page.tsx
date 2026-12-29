import { AnalyzeCta } from "@/components/landing/chrome";
import { PublicPage } from "@/components/landing/public-page";
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("legal");
  return { title: t("aboutMetaTitle"), description: t("aboutMetaDescription") };
}

export default async function AboutPage() {
  const t = await getTranslations("legal");
  return (
    <PublicPage title={t("aboutTitle")} current="about">
      <p>{t("about1")}</p>
      <p>{t("about2")}</p>
      <p>{t("about3")}</p>
      <p>{t("about4")}</p>
      <p>{t("about5")}</p>
      <div className="pt-4">
        <AnalyzeCta />
      </div>
    </PublicPage>
  );
}
