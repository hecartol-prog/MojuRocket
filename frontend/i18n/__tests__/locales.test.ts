import { describe, expect, it } from "vitest";
import {
  DEFAULT_LOCALE,
  matchSupportedLocale,
  normalizeLocale,
  parseAcceptLanguage,
  SUPPORTED_LOCALE_CODES,
  SUPPORTED_LOCALES,
} from "../locales";

describe("locale registry", () => {
  it("includes Simplified Chinese as a first-class locale", () => {
    expect(SUPPORTED_LOCALE_CODES).toContain("zh-CN");
    expect(SUPPORTED_LOCALES.find((item) => item.code === "zh-CN")?.nativeName).toBe("中文");
  });

  it("maps zh aliases onto zh-CN", () => {
    expect(matchSupportedLocale("zh")).toBe("zh-CN");
    expect(matchSupportedLocale("zh-Hans")).toBe("zh-CN");
    expect(matchSupportedLocale("zh-CN")).toBe("zh-CN");
    expect(normalizeLocale("zh-Hans-CN")).toBe("zh-CN");
  });

  it("keeps the html lang tag intact for zh-CN", () => {
    expect(normalizeLocale("zh-CN")).toBe("zh-CN");
    expect(DEFAULT_LOCALE).toBe("en");
  });

  it("prefers Chinese from Accept-Language", () => {
    expect(parseAcceptLanguage("zh-CN,zh;q=0.9,en;q=0.8")).toBe("zh-CN");
    expect(parseAcceptLanguage("es-MX,es;q=0.9")).toBe("es");
  });
});
