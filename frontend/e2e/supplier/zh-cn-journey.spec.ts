import { expect, test } from "@playwright/test";
import { shouldRunAuthenticated, test as authTest } from "../fixtures/auth";

test.describe("Brand assets", () => {
  test("GET /muju-rocket-logo.png returns a PNG body", async ({ request }) => {
    const response = await request.get("/muju-rocket-logo.png");
    expect(response.status()).toBe(200);
    expect(response.headers()["content-type"]).toMatch(/image\/png/i);
    const body = await response.body();
    expect(body.subarray(0, 8)).toEqual(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]));
    expect(body.length).toBeGreaterThan(1000);
  });

  test("GET /favicon.ico returns an icon", async ({ request }) => {
    const response = await request.get("/favicon.ico");
    expect(response.status()).toBe(200);
    const type = response.headers()["content-type"] || "";
    expect(type).toMatch(/image\/(x-icon|vnd\.microsoft\.icon|png|ico)/i);
    const body = await response.body();
    expect(body.length).toBeGreaterThan(16);
  });

  test("homepage logo image loads", async ({ page }) => {
    const imageResponse = page.waitForResponse(
      (res) => res.url().includes("muju-rocket-logo.png") && res.request().method() === "GET",
    );
    await page.goto("/");
    const res = await imageResponse;
    expect(res.status()).toBe(200);
    await expect(page.locator('img[src="/muju-rocket-logo.png"]').first()).toBeVisible({ timeout: 15_000 });
  });
});

test.describe("Chinese supplier language", () => {
  test("language selector offers 中文 and switches the document locale", async ({ page }) => {
    await page.goto("/");
    const selector = page.getByLabel(/language|idioma|langue|sprache|lingua|язык|语言/i).or(page.locator("select[aria-label]")).first();
    await expect(selector).toBeVisible({ timeout: 15_000 });
    await expect(selector).toContainText("中文");
    await selector.selectOption("zh-CN");
    await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN", { timeout: 15_000 });
    await expect(page.getByRole("link", { name: /我需要注塑模具|注塑模具/ }).first()).toBeVisible({ timeout: 15_000 });
  });

  test("login and manufacturer signup chrome render in Chinese", async ({ page }) => {
    await page.goto("/");
    const selector = page.locator("select").filter({ has: page.locator('option[value="zh-CN"]') }).first();
    await selector.selectOption("zh-CN");
    await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN", { timeout: 15_000 });

    await page.goto("/login");
    await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
    const loginBody = await page.locator("body").innerText();
    expect(loginBody).toMatch(/登录|登入|邮箱|密码/);
    expect(loginBody).not.toMatch(/⟦/);

    await page.goto("/signup");
    const signupBody = await page.locator("body").innerText();
    expect(signupBody).toMatch(/制造商|工厂|注册/);
    expect(signupBody).not.toMatch(/⟦/);
  });
});

authTest.describe("Chinese supplier journey", () => {
  authTest.beforeEach(() => {
    if (!shouldRunAuthenticated()) authTest.skip();
  });

  authTest("supplier dashboard, RFQ, quote form, and profile stay in Chinese", async ({ supplierPage }) => {
    const selector = supplierPage.locator("select").filter({ has: supplierPage.locator('option[value="zh-CN"]') }).first();
    await selector.selectOption("zh-CN");
    await expect(supplierPage.locator("html")).toHaveAttribute("lang", "zh-CN", { timeout: 15_000 });

    await supplierPage.goto("/portal");
    await expect(supplierPage.getByRole("link", { name: "询价" }).first()).toBeVisible({ timeout: 15_000 });
    await expect(supplierPage.getByRole("link", { name: "工厂资料" }).first()).toBeVisible();
    await expect(supplierPage.getByRole("link", { name: "我的报价" }).first()).toBeVisible();
    const portalText = await supplierPage.locator("body").innerText();
    expect(portalText).not.toMatch(/⟦|undefined|null/);

    await supplierPage.goto("/opportunities");
    await expect(supplierPage.getByRole("heading", { name: /询价|商机/ }).first()).toBeVisible({ timeout: 15_000 });
    const firstView = supplierPage.getByRole("link", { name: /查看/ }).first();
    if (await firstView.isVisible().catch(() => false)) {
      await firstView.click();
      await expect(supplierPage.getByText(/询价单|RFQ|规格|交期|报价/)).toBeVisible({ timeout: 15_000 });
      const quoteHeading = supplierPage.getByRole("heading", { name: /提交报价/ });
      if (await quoteHeading.isVisible().catch(() => false)) {
        await expect(supplierPage.getByText("MOQ")).toBeVisible();
        await expect(supplierPage.getByText(/交期/)).toBeVisible();
        await expect(supplierPage.getByRole("button", { name: /提交报价/ })).toBeVisible();
      }
      const fileLink = supplierPage.getByRole("link", { name: /下载|文件|图纸/ }).first();
      if (await fileLink.isVisible().catch(() => false)) {
        await expect(fileLink).toBeVisible();
      }
    }

    await supplierPage.goto("/portal/profile");
    await expect(supplierPage.getByText(/工厂|资料|能力|会员/).first()).toBeVisible({ timeout: 15_000 });
    const profileText = await supplierPage.locator("body").innerText();
    expect(profileText).not.toMatch(/⟦/);
  });
});
