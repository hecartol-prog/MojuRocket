#!/usr/bin/env node
/**
 * i18n QA: key completeness, empty values, English leakage, demo labels,
 * and manufacturing terminology consistency.
 * Usage: node scripts/check-i18n.mjs
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const messagesDir = join(root, "messages");
const locales = ["en", "es", "pt", "fr", "it", "de", "ru", "zh-CN"];

const ALLOW_EXACT = new Set([
  "MUJU Rocket",
  "MUJU ROCKET",
  "MUJU ROCKET. All rights reserved.",
  "RFQ",
  "CAD",
  "CNC",
  "EDM",
  "ISO",
  "ASTM",
  "DIN",
  "EN",
  "P20",
  "H13",
  "S136",
  "NAK80",
  "718H",
  "1.2344",
  "1.2738",
  "1.2316",
  "2K",
  "SPI",
  "VDI",
  "GD&T",
  "FOB",
  "EXW",
  "CIF",
  "DDP",
  "IATF",
  "USD",
  "STEP",
  "STP",
  "ABS",
  "OPS",
  "PDF",
  "Excel",
  "DME",
  "HASCO",
  "LKM",
  "MoldMaster",
  "Husky",
  "Yudo",
  "Incoterms",
  "Menu",
  "Legal",
  "—",
  "muju-rocket-report.pdf",
  "MUJU BUYER PRO",
  "SUPPLIER MEMBERSHIP",
  "MUJU Buyer Pro",
  "Buyer Pro",
  "$199/year",
  "$299/year",
]);

const ALLOW_EXACT_BY_KEY = {
  "supplierDashboard.membershipTitle": new Set(["de", "es", "fr", "it", "pt", "ru"]),
  "dashboard.buyerProTitle": new Set(["de", "es", "fr", "it", "pt", "ru"]),
  "buyerPro.title": new Set(["de", "es", "fr", "it", "pt", "ru"]),
  "specification.color": new Set(["es"]),
  "navigation.contact": new Set(["fr"]),
  "legal.contactTitle": new Set(["fr"]),
  "rfq.documents": new Set(["fr"]),
  "specification.texture": new Set(["fr", "it"]),
  "navigation.privacy": new Set(["it"]),
  "legal.privacyTitle": new Set(["it"]),
  "auth.email": new Set(["it", "ru", "pt", "fr", "de"]),
};

const LEGITIMATE_SHARED_FRAGMENTS = [
  "MUJU Rocket",
  "MUJU ROCKET",
  "RFQ",
  "CAD",
  "CNC",
  "EDM",
  "ISO",
  "ASTM",
  "DIN",
  "SPI",
  "VDI",
  "GD&T",
  "IATF",
  "USD",
  "STEP",
  "STP",
  "ABS",
  "P20",
  "H13",
  "S136",
  "NAK80",
  "718H",
  "FOB",
  "EXW",
  "CIF",
  "DDP",
  "PDF",
  "Excel",
];

const SUSPICIOUS_PHRASES = [
  /\bFactory [ABC]\b/,
  /\bSourcing\b/,
  /\bmarketplace\b/i,
  /\bengineering\b/i,
  /\btry-out\b/i,
  /\bmid-tier\b/i,
  /\bmanifold\b/i,
  /\bCandidate factory\b/i,
  /\bpending review\b/i,
  /\bRequest failed\b/i,
  /\bSign out\b/,
  /\bSign in\b/,
  /\bLoading[….]/,
  /\bshould-cost\b/i,
  /\bCheck My Mold\b/i,
  /\bConfirm My Mold\b/i,
  /\bUpload an RFQ\b/,
  /\bDownload report\b/,
  /\bWithin reference\b/,
  /\bRisk flag\b/,
  /\bHot runner system\b/,
  /\bMold life\b/,
  /\bLead time\b/,
  /\bReference cost\b/,
  /\bSupplier Discovery\b/,
];

const REQUIRED_EXPANDED_RFQ = {
  es: /solicitud de cotizaci[oó]n \(RFQ\)/i,
  pt: /solicita[cç][aã]o de cota[cç][aã]o \(RFQ\)/i,
  fr: /demande de devis \(RFQ\)/i,
  it: /richiesta di offerta \(RFQ\)/i,
  de: /angebotsanfrage \(RFQ\)/i,
  ru: /запрос коммерческого предложения \(RFQ\)/i,
  en: /request for quotation \(RFQ\)/i,
  "zh-CN": /询价单 \(RFQ\)/i,
};

const FIRST_RFQ_KEYS = [
  "landing.heroBody",
  "landing.metaDescription",
  "rfq.projectsSubtitle",
  "rfq.uploadTitle",
  "terms.rfq.label",
];

const PRIMARY_CTA_MOLD = {
  en: /injection molds/i,
  es: /moldes de inyecci[oó]n/i,
  pt: /moldes de inje[cç][aã]o/i,
  fr: /moules d['’]injection/i,
  it: /stampi a iniezione/i,
  de: /spritzgie(?:ss|ß)werkzeuge/i,
  ru: /пресс-форм/i,
  "zh-CN": /注塑模具/,
};

const PRIMARY_CTA_FORBIDDEN_QUOTE = {
  en: /\bquote\b/i,
  es: /cotizaci[oó]n/i,
  pt: /cota[cç][aã]o/i,
  fr: /\bdevis\b/i,
  it: /\bofferta\b/i,
  de: /\bangebot\b/i,
  ru: /котировк/i,
  "zh-CN": /报价|询价/,
};

const REQUIRED_GLOSSARY = {
  es: [
    { id: "supplier_quote", re: /cotizaci[oó]n/i, keys: ["quotes.title"] },
    { id: "reference_cost", re: /coste de referencia/i, keys: ["landing.valueCost"] },
    { id: "factory", re: /f[aá]brica/i, keys: ["landing.demoFactoryA", "rfq.demoFactoryA"] },
    { id: "shots", re: /ciclos de inyecci[oó]n/i, keys: ["preview.shots", "specification.shots500k"] },
  ],
  pt: [
    { id: "supplier_quote", re: /cota[cç][oõaã]/i, keys: ["quotes.title"] },
    { id: "reference_cost", re: /custo de refer[eê]ncia/i, keys: ["landing.valueCost"] },
    { id: "factory", re: /f[aá]brica/i, keys: ["landing.demoFactoryA", "rfq.demoFactoryA"] },
    { id: "shots", re: /ciclos de inje[cç][aã]o/i, keys: ["preview.shots", "specification.shots500k"] },
  ],
  fr: [
    { id: "supplier_quote", re: /devis/i, keys: ["quotes.title"] },
    { id: "reference_cost", re: /co[uû]t de r[eé]f[eé]rence/i, keys: ["landing.valueCost"] },
    { id: "factory", re: /usine/i, keys: ["landing.demoFactoryA", "rfq.demoFactoryA"] },
    { id: "shots", re: /cycles d['’]injection/i, keys: ["preview.shots", "specification.shots500k"] },
  ],
  it: [
    { id: "supplier_quote", re: /quotazion|offerta/i, keys: ["quotes.title"] },
    { id: "reference_cost", re: /costo di riferimento/i, keys: ["landing.valueCost"] },
    { id: "factory", re: /fabbrica/i, keys: ["landing.demoFactoryA", "rfq.demoFactoryA"] },
    { id: "shots", re: /cicli di iniezione/i, keys: ["preview.shots", "specification.shots500k"] },
  ],
  de: [
    { id: "supplier_quote", re: /angebot/i, keys: ["quotes.title"] },
    { id: "reference_cost", re: /referenzkosten/i, keys: ["landing.valueCost"] },
    { id: "factory", re: /fabrik/i, keys: ["landing.demoFactoryA", "rfq.demoFactoryA"] },
    { id: "shots", re: /spritzzyklen|schuss/i, keys: ["preview.shots", "specification.shots500k"] },
  ],
  ru: [
    { id: "supplier_quote", re: /котировк|коммерческ/i, keys: ["quotes.title"] },
    { id: "reference_cost", re: /эталонн/i, keys: ["landing.valueCost"] },
    { id: "factory", re: /фабрик/i, keys: ["landing.demoFactoryA", "rfq.demoFactoryA"] },
    { id: "shots", re: /цикл/i, keys: ["preview.shots", "specification.shots500k"] },
  ],
  "zh-CN": [
    { id: "supplier_quote", re: /报价/, keys: ["quotes.title"] },
    { id: "reference_cost", re: /参考成本/, keys: ["landing.valueCost"] },
    { id: "factory", re: /工厂/, keys: ["landing.demoFactoryA", "rfq.demoFactoryA"] },
    { id: "shots", re: /注塑/, keys: ["preview.shots", "specification.shots500k"] },
  ],
};

const FORBIDDEN_VARIANTS = {
  es: [
    { id: "presupuesto_as_quote", re: /presupuesto/, exceptKeys: [] },
    { id: "foto_shots", re: /\bfotos?\b/i, keys: ["preview.shots", "specification.shots100k", "specification.shots500k", "specification.shots1m", "specification.shots2m"] },
  ],
  pt: [
    { id: "european_carregar", re: /\bA carregar\b/ },
    { id: "european_palavra_passe", re: /Palavra-passe/ },
    { id: "european_terminar_sessao", re: /Terminar sess[aã]o/ },
    { id: "foto_shots", re: /\bfotos?\b/i, keys: ["preview.shots", "specification.shots100k", "specification.shots500k", "specification.shots1m", "specification.shots2m"] },
  ],
  it: [
    { id: "photo_shots", re: /\bfotograf/i, keys: ["preview.shots", "specification.shots100k", "specification.shots500k", "specification.shots1m", "specification.shots2m"] },
  ],
};

function flatten(value, prefix = "", acc = {}) {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    for (const [key, child] of Object.entries(value)) {
      flatten(child, prefix ? `${prefix}.${key}` : key, acc);
    }
    return acc;
  }
  acc[prefix] = value;
  return acc;
}

function load(locale) {
  const raw = readFileSync(join(messagesDir, `${locale}.json`), "utf8");
  JSON.parse(raw);
  return flatten(JSON.parse(raw));
}

function placeholders(value) {
  return [...String(value).matchAll(/\{([a-zA-Z0-9_]+)\}/g)].map((match) => match[1]).sort();
}

function looksLikeEnglishProse(value) {
  if (typeof value !== "string") return false;
  const trimmed = value.trim();
  if (!trimmed || ALLOW_EXACT.has(trimmed)) return false;
  if (/^[A-Z0-9._+\-]+$/.test(trimmed) && trimmed.length <= 8) return false;
  if (/\.(pdf|png|jpg)$/i.test(trimmed)) return false;
  const letters = trimmed.replace(/[^A-Za-z]/g, "");
  if (letters.length < 4) return false;
  const hasCyrillic = /[А-Яа-яЁё]/.test(trimmed);
  const hasExtended = /[áéíóúãõçàèìòùäëïöüÿñßæœÁÉÍÓÚÃÕÇÀÈÌÒÙÄËÏÖÜŸÑ]/.test(trimmed);
  const hasCjk = /[\u3400-\u9FFF]/.test(trimmed);
  if (hasCyrillic || hasExtended || hasCjk) return false;
  return /\b(the|and|with|from|your|this|that|not|for|upload|download|factory|quote|review|pending|loading|sign|save|cancel|request|failed|reference|mold|supplier)\b/i.test(
    trimmed,
  );
}

function stripLegitimate(value) {
  let next = value;
  for (const fragment of LEGITIMATE_SHARED_FRAGMENTS) {
    next = next.split(fragment).join(" ");
  }
  return next;
}

const english = load("en");
let failed = false;
const files = readdirSync(messagesDir).filter((name) => name.endsWith(".json"));
if (files.length !== locales.length) {
  console.error("Unexpected locale files:", files);
  failed = true;
}

const summary = [];

for (const locale of locales) {
  const row = {
    locale,
    missing: 0,
    extra: 0,
    empty: 0,
    leakage: 0,
    terminology: 0,
  };
  try {
    const catalog = load(locale);
    const missing = Object.keys(english).filter((key) => !(key in catalog));
    const extra = Object.keys(catalog).filter((key) => !(key in english));
    row.missing = missing.length;
    row.extra = extra.length;
    if (missing.length) {
      console.error(`[${locale}] missing ${missing.length} keys:`, missing.slice(0, 20).join(", "));
      failed = true;
    }
    if (extra.length) {
      console.error(`[${locale}] extra ${extra.length} keys:`, extra.slice(0, 20).join(", "));
      failed = true;
    }

    const empty = [];
    const leakage = [];
    const placeholdersMismatch = [];
    for (const [key, value] of Object.entries(catalog)) {
      if (typeof value !== "string" || value.trim() === "") {
        empty.push(key);
        continue;
      }
      if (locale !== "en") {
        const enValue = english[key];
        if (typeof enValue === "string") {
          const expected = placeholders(enValue).join(",");
          const actual = placeholders(value).join(",");
          if (expected !== actual) {
            placeholdersMismatch.push(`${key} expected {${expected}} got {${actual}}`);
          }
          if (/{.*,\s*plural,/i.test(enValue) && !/{.*,\s*plural,/i.test(value)) {
            placeholdersMismatch.push(`${key} missing plural variant`);
          }
        }
      }
      if (locale === "en") continue;
      const allowedForKey = ALLOW_EXACT_BY_KEY[key];
      if (allowedForKey?.has(locale)) continue;
      if (ALLOW_EXACT.has(value.trim())) continue;
      if (value === english[key] && looksLikeEnglishProse(value)) {
        leakage.push(`${key} = ${JSON.stringify(value)}`);
      } else {
        const remainder = stripLegitimate(value);
        for (const pattern of SUSPICIOUS_PHRASES) {
          if (pattern.test(remainder)) {
            leakage.push(`${key} suspicious ${pattern}`);
          }
        }
      }
      if (/\bFactory [ABC]\b/.test(value)) {
        leakage.push(`${key} untranslated demo label ${JSON.stringify(value)}`);
      }
    }
    row.empty = empty.length;
    row.leakage = leakage.length;
    if (empty.length) {
      console.error(`[${locale}] empty translations (${empty.length}):`, empty.slice(0, 12).join(", "));
      failed = true;
    }
    if (placeholdersMismatch.length) {
      console.error(`[${locale}] placeholder mismatch (${placeholdersMismatch.length}):`, placeholdersMismatch.slice(0, 12).join(" | "));
      failed = true;
    }
    if (leakage.length) {
      console.error(`[${locale}] English leakage (${leakage.length}):`, leakage.slice(0, 12).join(" | "));
      failed = true;
    }

    const termIssues = [];
    for (const key of FIRST_RFQ_KEYS) {
      const value = catalog[key];
      const required = REQUIRED_EXPANDED_RFQ[locale];
      if (typeof value === "string" && required && !required.test(value)) {
        termIssues.push(`${key} missing expanded RFQ`);
      }
    }
    const primaryCta = catalog["landing.primaryCta"];
    const primaryCtaMold = PRIMARY_CTA_MOLD[locale];
    const primaryCtaForbiddenQuote = PRIMARY_CTA_FORBIDDEN_QUOTE[locale];
    if (typeof primaryCta !== "string" || !primaryCta.trim()) {
      termIssues.push("landing.primaryCta missing");
    } else {
      if (primaryCtaMold && !primaryCtaMold.test(primaryCta)) {
        termIssues.push("landing.primaryCta missing buyer-role injection-mold meaning");
      }
      if (primaryCtaForbiddenQuote && primaryCtaForbiddenQuote.test(primaryCta)) {
        termIssues.push("landing.primaryCta still implies supplier-quote review");
      }
    }
    for (const rule of REQUIRED_GLOSSARY[locale] || []) {
      for (const key of rule.keys) {
        const value = catalog[key];
        if (typeof value === "string" && !rule.re.test(value)) {
          termIssues.push(`${key} missing ${rule.id}`);
        }
      }
    }
    for (const rule of FORBIDDEN_VARIANTS[locale] || []) {
      const keys = rule.keys || Object.keys(catalog);
      for (const key of keys) {
        const value = catalog[key];
        if (typeof value === "string" && rule.re.test(value)) {
          termIssues.push(`${key} forbidden ${rule.id}`);
        }
      }
    }
    if (locale === "es") {
      const quoteKeys = Object.entries(catalog).filter(
        ([key, value]) =>
          typeof value === "string" &&
          /presupuesto/i.test(value) &&
          /quote|quotation|factory|supplier|proveedor|f[aá]brica/i.test(`${key} ${value}`),
      );
      for (const [key] of quoteKeys) {
        termIssues.push(`${key} uses presupuesto for a supplier quotation`);
      }
    }
    row.terminology = termIssues.length;
    if (termIssues.length) {
      console.error(`[${locale}] terminology (${termIssues.length}):`, termIssues.slice(0, 12).join(" | "));
      failed = true;
    }
  } catch (err) {
    console.error(`[${locale}] malformed JSON`, err);
    failed = true;
  }
  summary.push(row);
}

console.log("");
for (const row of summary) {
  if (row.locale === "en") {
    console.log(`EN: keys ${Object.keys(english).length}`);
    continue;
  }
  console.log(
    `${row.locale.toUpperCase()}:\nmissing keys: ${row.missing}\nextra keys: ${row.extra}\nempty translations: ${row.empty}\nEnglish leakage: ${row.leakage}\nterminology inconsistencies: ${row.terminology}`,
  );
}

const SOURCE_ROOTS = [join(root, "app"), join(root, "components"), join(root, "lib")];
const ALLOW_FACTORY_LOOKUP = new Set(["display-names.ts"]);
const HARDCODED_UI = [
  { id: "Factory A/B/C", re: /["'`]Factory [ABC]["'`]/ },
  { id: "Candidate factory", re: /["'`]Candidate factory["'`]/ },
];

function walkFiles(dir, acc = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    const stat = statSync(full);
    if (stat.isDirectory()) {
      if (name === "node_modules" || name === ".next") continue;
      walkFiles(full, acc);
    } else if (/\.(tsx|ts|jsx|js)$/.test(name) && !ALLOW_FACTORY_LOOKUP.has(name)) {
      acc.push(full);
    }
  }
  return acc;
}

const sourceHits = [];
for (const dir of SOURCE_ROOTS) {
  for (const file of walkFiles(dir)) {
    const text = readFileSync(file, "utf8");
    for (const rule of HARDCODED_UI) {
      if (rule.re.test(text)) {
        sourceHits.push(`${file.replace(root, ".")} ${rule.id}`);
      }
    }
  }
}
if (sourceHits.length) {
  console.error("Hardcoded customer-facing English in source:", sourceHits.slice(0, 20).join(" | "));
  failed = true;
}

if (failed) {
  process.exit(1);
}
console.log(`i18n OK: ${Object.keys(english).length} keys × ${locales.length} locales`);
