"use client";

import { Badge } from "@/components/ui/card";
import { TermHint } from "@/components/term-hint";
import { formatMoney } from "@/lib/format";
import { useLocale, useTranslations } from "next-intl";

export function ProductPreview() {
  const t = useTranslations("preview");
  const locale = useLocale();
  return (
    <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-950">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
        <div>
          <p className="text-[11px] uppercase tracking-[0.18em] text-orange-400">{t("analysis")}</p>
          <p className="mt-1 text-sm font-medium text-white">{t("examplePart")}</p>
        </div>
        <Badge>{t("pendingReview")}</Badge>
      </div>
      <div className="grid gap-0 lg:grid-cols-[0.9fr_1.1fr]">
        <div className="border-b border-slate-800 p-3 sm:p-4 lg:border-b-0 lg:border-r">
          <p className="text-xs text-slate-500">{t("extractedSpec")}</p>
          <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
            <div>
              <dt className="text-slate-500">{t("steel")}</dt>
              <dd className="text-slate-100">P20</dd>
            </div>
            <div>
              <dt className="text-slate-500"><TermHint term="cavity">{t("cavities")}</TermHint></dt>
              <dd className="text-slate-100">2</dd>
            </div>
            <div>
              <dt className="text-slate-500"><TermHint term="hotRunner">{t("hotRunner")}</TermHint></dt>
              <dd className="text-slate-100">{t("included")}</dd>
            </div>
            <div>
              <dt className="text-slate-500"><TermHint term="moldLife">{t("moldLife")}</TermHint></dt>
              <dd className="text-slate-100">{t("shots")}</dd>
            </div>
          </dl>
          <div className="mt-4 rounded-lg border border-orange-900/70 bg-orange-950/30 p-3">
            <p className="text-[11px] uppercase tracking-widest text-orange-300">{t("referenceEstimate")}</p>
            <p className="mt-1 text-2xl font-semibold text-white">
              {formatMoney(14500, locale, "USD")} — {formatMoney(18200, locale, "USD")}
            </p>
            <p className="mt-1 text-xs text-orange-200">{t("notSupplierQuote")}</p>
          </div>
        </div>
        <div className="p-3 sm:p-4">
          <p className="text-xs text-slate-500">{t("marketCheck")}</p>
          <div className="mt-3 space-y-2">
            <QuoteRow name={t("demoFactoryA")} price={formatMoney(16800, locale, "USD")} note={t("withinReference")} tone="green" tag={t("recommended")} />
            <QuoteRow name={t("demoFactoryB")} price={formatMoney(15200, locale, "USD")} note={t("reviewExclusions")} tone="amber" tag={t("riskFlag")} />
            <QuoteRow name={t("demoFactoryC")} price={formatMoney(19600, locale, "USD")} note={t("aboveReference")} tone="orange" tag={t("aboveRange")} />
          </div>
          <p className="mt-4 text-sm text-slate-300">{t("balance")}</p>
        </div>
      </div>
    </div>
  );
}

function QuoteRow({
  name,
  price,
  note,
  tone,
  tag,
}: {
  name: string;
  price: string;
  note: string;
  tone: "green" | "amber" | "orange";
  tag: string;
}) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border border-slate-800 px-3 py-2">
      <div>
        <p className="text-sm text-white">{name}</p>
        <p className="text-xs text-slate-500">{note}</p>
      </div>
      <div className="text-right">
        <p className="text-sm font-medium text-white">{price}</p>
        <Badge tone={tone}>{tag}</Badge>
      </div>
    </div>
  );
}
