import { PublicPage } from "@/components/landing/public-page";
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("legal");
  return { title: t("termsMetaTitle"), description: t("termsMetaDescription") };
}

export default async function TermsPage() {
  const t = await getTranslations("legal");
  return (
    <PublicPage title={t("termsTitle")} current="terms">
      <p>{t("terms1")}</p>
      <p>{t("terms2")}</p>
      <p>{t("terms3")}</p>
    </PublicPage>
  );
}
