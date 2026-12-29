import { test, expect } from "@playwright/test";

/* ================================================================== */
/*  Landing page — unauthenticated, public                             */
/*                                                                     */
/*  These tests verify the landing page renders correctly with the      */
/*  correct commercial values and structure.                            */
/* ================================================================== */

test.describe("Landing page", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/");
  });

  test("loads and shows MUJU ROCKET branding in title", async ({ page }) => {
    await expect(page).toHaveTitle(/MUJU ROCKET/, { timeout: 15_000 });
  });

  test("Buyer Pro pricing $199/year is visible", async ({ page }) => {
    await expect(page.getByText("$199/year")).toBeVisible({ timeout: 10_000 });
  });

  test("Supplier Membership pricing $299/year is visible", async ({ page }) => {
    await expect(page.getByText("$299/year")).toBeVisible({ timeout: 10_000 });
  });

  test("0.07% disclosure fee is visible", async ({ page }) => {
    // 0.07% appears in multiple elements — use first match
    await expect(page.getByText(/0\.07%/).first()).toBeVisible({ timeout: 10_000 });
  });

  test("50 annual unlocks is visible", async ({ page }) => {
    await expect(page.getByText(/50.*unlocks/i)).toBeVisible({ timeout: 10_000 });
  });

  test("10-opportunity guarantee is visible", async ({ page }) => {
    await expect(page.getByText(/10.*opportunity/i)).toBeVisible({ timeout: 10_000 });
  });

  test("landing page has primary heading", async ({ page }) => {
    const heading = page.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
  });

  test("landing page has at least one CTA link", async ({ page }) => {
    // Wait for client-side hydration
    const heading = page.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
    // The landing page should have call-to-action links
    const ctaLinks = page.getByRole("link");
    const count = await ctaLinks.count();
    expect(count).toBeGreaterThan(0);
  });

  test("buyer CTA says I need injection molds and goes to signup", async ({ page }) => {
    const buyerCta = page.getByRole("link", { name: /I need injection molds/i }).first();
    await expect(buyerCta).toBeVisible({ timeout: 15_000 });
    await expect(buyerCta).toHaveAttribute("href", /\/signup/);
  });

  test("manufacturer CTA goes to contact invitation, not signup", async ({ page }) => {
    const manufacturerCta = page.getByRole("link", { name: /I am an injection mold manufacturer/i }).first();
    await expect(manufacturerCta).toBeVisible({ timeout: 15_000 });
    const href = await manufacturerCta.getAttribute("href");
    expect(href).toContain("/contact");
    expect(href).not.toContain("/signup");
    expect(href).not.toContain("/portal");
  });

  test("landing page body is not blank", async ({ page }) => {
    // Wait for hydration
    const heading = page.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
    const bodyText = await page.locator("body").innerText();
    expect(bodyText.trim().length).toBeGreaterThan(100);
  });
});
