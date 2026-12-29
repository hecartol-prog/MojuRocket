import { PublicPage } from "@/components/landing/public-page";
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("legal");
  return { title: t("privacyMetaTitle"), description: t("privacyMetaDescription") };
}

export default async function PrivacyPage() {
  const t = await getTranslations("legal");
  return (
    <PublicPage title={t("privacyTitle")} current="privacy">
      <p>{t("privacy1")}</p>
      <p>{t("privacy2")}</p>
      <p>{t("privacy3")}</p>
    </PublicPage>
  );
}
