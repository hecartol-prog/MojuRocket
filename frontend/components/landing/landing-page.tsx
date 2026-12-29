"use client";

import { ClientOnly } from "@/components/client-only";
import { AnalyzeCta, EXPERT_HREF, ManufacturerCta, SiteFooter, SiteHeader } from "@/components/landing/chrome";
import { Logo } from "@/components/logo";
import { ProductPreview } from "@/components/landing/product-preview";
import { TermHint, TerminologyScope } from "@/components/term-hint";
import { Badge, Card } from "@/components/ui/card";
import { formatMoney } from "@/lib/format";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";

export function LandingPage() {
  return (
    <ClientOnly fallback={<div className="min-h-screen bg-slate-950" data-muju-surface="landing" />}>
      <LandingPageInner />
    </ClientOnly>
  );
}

function LandingPageInner() {
  const t = useTranslations("landing");
  const common = useTranslations("common");
  const quotes = useTranslations("quotes");
  const locale = useLocale();

  const valueStrip = [
    { title: <TermHint term="rfq" expand />, body: t("valueRfqBody") },
    { title: <TermHint term="referenceCost">{t("valueCost")}</TermHint>, body: t("valueCostBody") },
    { title: t("valueFactories"), body: t("valueFactoriesBody") },
    { title: t("valueQuotes"), body: t("valueQuotesBody") },
    { title: t("valueDecision"), body: t("valueDecisionBody") },
  ];
  const steps = [
    { n: "01", title: t("step1Title"), body: t("step1Body") },
    { n: "02", title: t("step2Title"), body: t("step2Body") },
    { n: "03", title: t("step3Title"), body: t("step3Body"), note: t("step3Note") },
    { n: "04", title: t("step4Title"), body: t("step4Body") },
    { n: "05", title: t("step5Title"), body: t("step5Body") },
  ];
  const comparison = [
    { factory: t("demoFactoryA"), price: formatMoney(16800, locale, "USD"), completeness: t("demoHighCompleteness"), lead: quotes("days", { days: 32 }), tag: t("demoRecommended"), tone: "green" as const },
    { factory: t("demoFactoryB"), price: formatMoney(14900, locale, "USD"), completeness: t("demoMissingHotRunner"), lead: quotes("days", { days: 28 }), tag: t("demoReviewExclusions"), tone: "amber" as const },
    { factory: t("demoFactoryC"), price: formatMoney(19600, locale, "USD"), completeness: t("demoComplete"), lead: quotes("days", { days: 45 }), tag: t("demoAboveReference"), tone: "orange" as const },
  ];
  const problems = [
    t("problemExcludeHotRunner"),
    t("problemDifferentSteel"),
    t("problemShorterLife"),
    t("problemExcludeEngineering"),
    t("problemUnrealisticLead"),
    t("problemLaterCosts"),
  ];
  const factors = [
    { label: t("factorSteel"), term: "steelGrade" as const },
    { label: t("factorCavities"), term: "cavity" as const },
    { label: t("factorHotRunner"), term: "hotRunner" as const },
    { label: t("factorSlides") },
    { label: t("factorLifters") },
    { label: t("factorEdm") },
    { label: t("factorFinish") },
    { label: t("factorLife"), term: "moldLife" as const },
    { label: t("factorTolerances") },
    { label: t("factorEngineering") },
    { label: t("factorLead"), term: "leadTime" as const },
  ];
  const audience = [
    { title: t("audienceProcurement"), body: t("audienceProcurementBody") },
    { title: t("audienceProduct"), body: t("audienceProductBody") },
    { title: t("audienceEngineering"), body: t("audienceEngineeringBody") },
    { title: t("audienceSourcing"), body: t("audienceSourcingBody") },
  ];
  const techItems = [t("techExtract"), t("techMissing"), t("techEstimate"), t("techNormalize"), t("techCompare"), t("techOrganize")];
  const peopleItems = [t("peopleReview"), t("peopleCommunicate"), t("peopleClarify"), t("peopleEvaluate"), t("peopleNormalize"), t("peopleRecommend")];

  return (
    <TerminologyScope>
    <div className="min-h-screen" data-muju-surface="landing">
      <SiteHeader current="home" />

      <section className="mx-auto max-w-6xl px-4 pb-16 pt-10 sm:px-6 sm:pt-16">
        <div className="grid items-start gap-10 lg:grid-cols-[1.05fr_0.95fr] lg:gap-12">
          <div>
            <Logo href="/" size="lg" className="mb-6 overflow-visible" />
            <p className="text-xs font-medium uppercase tracking-[0.2em] text-orange-400">{t("eyebrow")}</p>
            <h1 className="mt-4 max-w-xl text-4xl font-semibold leading-[1.12] text-white sm:text-5xl">{t("heroTitle")}</h1>
            <p className="mt-5 max-w-lg text-base leading-relaxed text-slate-400 sm:text-lg">{t("heroBody")}</p>
            <div className="mt-7 flex flex-wrap items-center gap-3">
              <AnalyzeCta />
              <ManufacturerCta />
            </div>
            <p className="mt-3 text-sm text-slate-500">
              {t("alreadyRegistered")}{" "}
              <Link href="/login" className="text-slate-300 underline-offset-2 hover:text-white hover:underline">
                {common("login")}
              </Link>
            </p>
          </div>
          <ProductPreview />
        </div>
      </section>

      <section className="border-y border-slate-800 bg-slate-950/40">
        <div className="mx-auto grid max-w-6xl gap-6 px-4 py-8 sm:px-6 md:grid-cols-5">
          {valueStrip.map((item, index) => (
            <div key={index}>
              <p className="text-xs font-medium uppercase tracking-widest text-orange-300">{item.title}</p>
              <p className="mt-2 text-sm text-slate-400">{item.body}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <p className="text-xs uppercase tracking-[0.2em] text-orange-400">{t("problemEyebrow")}</p>
        <h2 className="mt-3 max-w-2xl text-3xl font-semibold text-white">{t("problemTitle")}</h2>
        <p className="mt-4 max-w-2xl text-lg text-slate-300">
          {t("problemLead", { low: formatMoney(15000, locale, "USD"), high: formatMoney(18000, locale, "USD") })}
        </p>
        <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {problems.map((item) => (
            <Card key={item} className="py-4">
              <p className="text-sm text-slate-200">{item}</p>
            </Card>
          ))}
        </div>
        <p className="mt-8 max-w-2xl text-slate-400">{t("problemOverseas")}</p>
        <p className="mt-3 text-lg text-white">{t("problemClose")}</p>
      </section>

      <section id="how-it-works" className="scroll-mt-24 border-y border-slate-800 bg-slate-950/40">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
          <p className="text-xs uppercase tracking-[0.2em] text-orange-400">{t("howEyebrow")}</p>
          <h2 className="mt-3 text-3xl font-semibold text-white">{t("howTitle")}</h2>
          <div className="mt-10 grid gap-6 sm:grid-cols-2 lg:grid-cols-5">
            {steps.map((step) => (
              <div key={step.n}>
                <p className="text-xs font-medium text-orange-400">{step.n}</p>
                <h3 className="mt-2 text-base font-medium text-white">{step.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-slate-400">{step.body}</p>
                {"note" in step && step.note ? <p className="mt-2 text-xs text-orange-300">{step.note}</p> : null}
              </div>
            ))}
          </div>
          <p className="mt-10 text-sm text-slate-300">{t("howClose")}</p>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <p className="text-xs uppercase tracking-[0.2em] text-orange-400">{t("humanEyebrow")}</p>
        <h2 className="mt-3 max-w-3xl text-3xl font-semibold text-white">{t("humanTitle")}</h2>
        <div className="mt-8 grid gap-4 md:grid-cols-2">
          <Card>
            <h3 className="text-lg font-medium text-white">{t("techTitle")}</h3>
            <p className="mt-2 text-sm text-slate-400">{t("techBody")}</p>
            <ul className="mt-4 list-disc space-y-1 pl-5 text-sm text-slate-300">
              {techItems.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </Card>
          <Card>
            <h3 className="text-lg font-medium text-white">{t("peopleTitle")}</h3>
            <p className="mt-2 text-sm text-slate-400">{t("peopleBody")}</p>
            <ul className="mt-4 list-disc space-y-1 pl-5 text-sm text-slate-300">
              {peopleItems.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </Card>
        </div>
      </section>

      <section className="border-y border-slate-800 bg-slate-950/40">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
          <h2 className="text-3xl font-semibold text-white">{t("offersTitle")}</h2>
          <p className="mt-3 max-w-2xl text-sm text-slate-400">{t("offersLead")}</p>
          <div className="mt-8 grid gap-4 lg:grid-cols-4">
            <Card>
              <Badge tone="green">{t("offerRefState")}</Badge>
              <h3 className="mt-3 text-lg font-medium text-white">{t("offerRefName")}</h3>
              <p className="mt-2 text-sm text-orange-200">{t("offerRefPrice")}</p>
              <p className="mt-2 text-sm text-slate-400">{t("offerRefBody")}</p>
            </Card>
            <Card>
              <Badge>{t("offerUnlockState")}</Badge>
              <h3 className="mt-3 text-lg font-medium text-white">{t("offerUnlockName")}</h3>
              <p className="mt-2 text-sm text-orange-200">{t("offerUnlockPrice")}</p>
              <p className="mt-2 text-sm text-slate-400">{t("offerUnlockBody")}</p>
            </Card>
            <Card>
              <Badge tone="slate">{t("offerProState")}</Badge>
              <h3 className="mt-3 text-lg font-medium text-white">{t("offerProName")}</h3>
              <p className="mt-2 text-sm text-orange-200">{t("offerProPrice")}</p>
              <p className="mt-2 text-sm text-slate-400">{t("offerProBody")}</p>
            </Card>
            <Card>
              <Badge tone="amber">{t("offerMembershipState")}</Badge>
              <h3 className="mt-3 text-lg font-medium text-white">{t("offerMembershipName")}</h3>
              <p className="mt-2 text-sm text-orange-200">{t("offerMembershipPrice")}</p>
              <p className="mt-2 text-sm text-slate-400">{t("offerMembershipBody")}</p>
            </Card>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <h2 className="max-w-2xl text-3xl font-semibold text-white">{t("lowestTitle")}</h2>
        <div className="mt-8 hidden overflow-hidden rounded-xl border border-slate-800 md:block">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-900 text-slate-400">
              <tr>
                <th className="px-4 py-3 font-medium">{t("tableFactory")}</th>
                <th className="px-4 py-3 font-medium">{t("tableQuotedPrice")}</th>
                <th className="px-4 py-3 font-medium">{t("tableCompleteness")}</th>
                <th className="px-4 py-3 font-medium">{t("tableLeadTime")}</th>
                <th className="px-4 py-3 font-medium">{t("tableRead")}</th>
              </tr>
            </thead>
            <tbody>
              {comparison.map((row) => (
                <tr key={row.factory} className="border-t border-slate-800">
                  <td className="px-4 py-4 break-words text-white">{row.factory}</td>
                  <td className="px-4 py-4 text-slate-200">{row.price}</td>
                  <td className="px-4 py-4 break-words text-slate-300">{row.completeness}</td>
                  <td className="px-4 py-4 text-slate-300">{row.lead}</td>
                  <td className="px-4 py-4">
                    <Badge tone={row.tone}>{row.tag}</Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-6 grid gap-3 md:hidden">
          {comparison.map((row) => (
            <Card key={row.factory}>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="font-medium text-white">{row.factory}</p>
                  <p className="mt-1 text-sm text-slate-300">{row.price}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    {row.completeness} · {row.lead}
                  </p>
                </div>
                <Badge tone={row.tone}>{row.tag}</Badge>
              </div>
            </Card>
          ))}
        </div>
        <p className="mt-8 text-lg text-white">{t("lowestClose")}</p>
        <p className="mt-2 text-slate-400">{t("lowestSub")}</p>
      </section>

      <section className="border-y border-slate-800 bg-slate-950/40">
        <div className="mx-auto grid max-w-6xl items-center gap-10 px-4 py-16 sm:px-6 sm:py-20 lg:grid-cols-2">
          <div>
            <h2 className="text-3xl font-semibold text-white">{t("referenceTitle")}</h2>
            <p className="mt-4 text-slate-400">{t("referenceBody1")}</p>
            <p className="mt-4 text-slate-400">{t("referenceBody2")}</p>
            <p className="mt-6 text-sm text-orange-300">{t("referenceNote")}</p>
          </div>
          <Card>
            <p className="text-[11px] uppercase tracking-widest text-orange-300">{t("referenceLabel")}</p>
            <p className="mt-3 text-4xl font-semibold text-white">
              {formatMoney(14500, locale, "USD")} — {formatMoney(18200, locale, "USD")}
            </p>
            <p className="mt-2 text-sm text-orange-200">{t("referenceNotQuote")}</p>
            <p className="mt-4 text-sm text-slate-400">{t("referenceExample")}</p>
          </Card>
        </div>
      </section>

      <section id="manufacturing" className="scroll-mt-24 mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <h2 className="max-w-2xl text-3xl font-semibold text-white">{t("manufacturingTitle")}</h2>
        <p className="mt-4 max-w-2xl text-slate-400">{t("manufacturingBody")}</p>
        <div className="mt-6 flex flex-wrap gap-2">
          {factors.map((factor) => (
            <span key={factor.label} className="rounded-full border border-slate-800 px-3 py-1 text-xs text-slate-300">
              {factor.term ? <TermHint term={factor.term}>{factor.label}</TermHint> : factor.label}
            </span>
          ))}
        </div>
      </section>

      <section id="for-buyers" className="scroll-mt-24 border-y border-slate-800 bg-slate-950/40">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
          <h2 className="text-3xl font-semibold text-white">{t("audienceTitle")}</h2>
          <div className="mt-8 grid gap-4 sm:grid-cols-2">
            {audience.map((item) => (
              <Card key={item.title}>
                <h3 className="text-lg font-medium text-white">{item.title}</h3>
                <p className="mt-2 text-sm text-slate-400">{item.body}</p>
              </Card>
            ))}
          </div>
        </div>
      </section>

      <section id="for-manufacturers" className="scroll-mt-24 mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <p className="text-xs uppercase tracking-[0.2em] text-orange-400">{t("manufacturersEyebrow")}</p>
        <h2 className="mt-3 max-w-2xl text-3xl font-semibold text-white">{t("manufacturersTitle")}</h2>
        <p className="mt-4 max-w-2xl text-slate-400">{t("manufacturersBody")}</p>
        <div className="mt-6">
          <ManufacturerCta />
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <h2 className="max-w-2xl text-3xl font-semibold text-white">{t("aiTitle")}</h2>
        <p className="mt-4 max-w-2xl text-slate-400">{t("aiBody")}</p>
        <div className="mt-8 grid gap-4 md:grid-cols-3">
          <Card>
            <Badge tone="green">{t("known")}</Badge>
            <p className="mt-3 text-sm text-slate-300">{t("knownBody")}</p>
          </Card>
          <Card>
            <Badge tone="orange">{t("inferred")}</Badge>
            <p className="mt-3 text-sm text-slate-300">{t("inferredBody")}</p>
          </Card>
          <Card>
            <Badge tone="amber">{t("verify")}</Badge>
            <p className="mt-3 text-sm text-slate-300">{t("verifyBody")}</p>
          </Card>
        </div>
        <p className="mt-8 text-sm text-slate-400">{t("aiClose")}</p>
      </section>

      <section className="border-y border-slate-800 bg-slate-950/40">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
          <h2 className="max-w-2xl text-3xl font-semibold text-white">{t("dataTitle")}</h2>
          <p className="mt-4 max-w-2xl text-slate-400">{t("dataBody")}</p>
          <div className="mt-8 flex flex-wrap items-center gap-2 text-sm">
            {[t("dataRfqs"), t("dataCost"), t("dataSupplier"), t("dataProcurement")].map((item, i) => (
              <span key={item} className="flex items-center gap-2">
                <span className="rounded-full border border-slate-700 px-3 py-1 text-slate-200">{item}</span>
                {i < 3 ? <span className="text-slate-600">→</span> : null}
              </span>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-3xl px-4 py-20 text-center sm:px-6 sm:py-24">
        <h2 className="text-3xl font-semibold text-white sm:text-4xl">{t("closeTitle")}</h2>
        <p className="mt-4 text-lg text-slate-300">{t("closeLead")}</p>
        <p className="mt-4 text-slate-400">{t("closeBody")}</p>
        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <AnalyzeCta className="px-8 py-3" />
          <ManufacturerCta className="px-8 py-3" />
        </div>
        <p className="mt-3 text-sm text-slate-500">
          <Link href={EXPERT_HREF} className="text-slate-300 underline-offset-2 hover:text-white hover:underline">
            {t("secondaryCta")}
          </Link>
        </p>
        <p className="mt-3 text-sm text-slate-500">{t("closeNote")}</p>
      </section>

      <SiteFooter />
    </div>
    </TerminologyScope>
  );
}
