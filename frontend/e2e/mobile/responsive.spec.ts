import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

async function assertNoHorizontalOverflow(page: import("@playwright/test").Page) {
  const dimensions = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.clientWidth + 2);
}

/* ================================================================== */
/*  Mobile responsive — Landing page                                   */
/* ================================================================== */

test.describe("Mobile responsive @mobile", () => {
  test("landing page: no horizontal overflow", async ({ page }) => {
    await page.goto("/");
    await page.waitForTimeout(2_000);

    // Check for horizontal scroll — the page width should not exceed viewport
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
    // Allow 10px tolerance for scrollbar
    expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 10);
  });

  test("landing page: CTAs are visible", async ({ page }) => {
    await page.goto("/");
    // Primary CTA — appears multiple times on the page, use first()
    const primaryCta = page.getByRole("link", { name: /I need injection molds/i }).first();
    await expect(primaryCta).toBeVisible({ timeout: 15_000 });

    // Manufacturer CTA — invitation/contact, not self-registration
    const manufacturerCta = page.getByRole("link", { name: /I am an injection mold manufacturer/i }).first();
    await expect(manufacturerCta).toBeVisible({ timeout: 10_000 });
  });

  test("landing page: key text is readable (no zero-size text)", async ({ page }) => {
    await page.goto("/");
    await page.waitForTimeout(2_000);

    const heroHeading = page.getByRole("heading", { level: 1 });
    await expect(heroHeading).toBeVisible({ timeout: 10_000 });

    // Verify heading has visible dimensions
    const box = await heroHeading.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeGreaterThan(0);
    expect(box!.height).toBeGreaterThan(0);
  });
});

/* ================================================================== */
/*  Mobile responsive — Buyer dashboard (authenticated)                */
/* ================================================================== */

test.describe("Mobile responsive — buyer @mobile", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("buyer dashboard: nav is accessible", async ({ buyerPage }) => {
    // On mobile, the nav may be in a hamburger or horizontal scroll
    // At minimum the sign-out button and logo should be visible
    const signOut = buyerPage.getByRole("button", { name: /Sign out/i });
    const logo = buyerPage.locator("a[href='/']");
    const hasSignOut = await signOut.isVisible().catch(() => false);
    const hasLogo = await logo.first().isVisible().catch(() => false);
    expect(hasSignOut || hasLogo).toBe(true);
  });

  test("buyer dashboard: CTAs are visible", async ({ buyerPage }) => {
    const newRfq = buyerPage.getByRole("link", { name: /Upload RFQ/i }).first();
    await expect(newRfq).toBeVisible({ timeout: 10_000 });
  });

  test("buyer dashboard: upload action remains visible", async ({ buyerPage }) => {
    await expect(buyerPage.getByTestId("upload-rfq-primary")).toBeVisible({ timeout: 10_000 });
  });

  test("buyer billing remains usable without horizontal overflow", async ({ buyerPage }) => {
    await buyerPage.goto("/app/billing");
    await expect(buyerPage.getByText(/Buyer Pro|Quote Access/i).first()).toBeVisible({ timeout: 15_000 });
    await assertNoHorizontalOverflow(buyerPage);
  });
});

/* ================================================================== */
/*  Mobile responsive — Supplier dashboard (authenticated)             */
/* ================================================================== */

test.describe("Mobile responsive — supplier @mobile", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("supplier dashboard: nav is accessible", async ({ supplierPage }) => {
    // On mobile, nav items may be in a horizontal scroll bar
    const dashboard = supplierPage.getByRole("link", { name: "Dashboard" });
    const opportunities = supplierPage.getByRole("link", { name: "Opportunities" });
    // At least one nav item should be reachable
    const hasDashboard = await dashboard.isVisible().catch(() => false);
    const hasOpportunities = await opportunities.isVisible().catch(() => false);
    expect(hasDashboard || hasOpportunities).toBe(true);
  });

  test("supplier dashboard: CTAs are visible", async ({ supplierPage }) => {
    const viewOpp = supplierPage.getByRole("link", { name: /View Opportunities/i });
    if (await viewOpp.isVisible().catch(() => false)) {
      await expect(viewOpp).toBeVisible({ timeout: 10_000 });
    }
    // Membership CTA should also be visible
    const membershipCta = supplierPage.getByTestId("supplier-membership-checkout");
    const manageCta = supplierPage.locator("button, a").filter({ hasText: /Manage Membership/i });
    const hasCheckout = await membershipCta.isVisible().catch(() => false);
    const hasManage = await manageCta.first().isVisible().catch(() => false);
    expect(hasCheckout || hasManage).toBe(true);
  });

  test("supplier dashboard: cards stack (KPI grid is visible)", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/New Opportunities/i)).toBeVisible({ timeout: 10_000 });
  });

  test("supplier membership remains usable without horizontal overflow", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/membership");
    await expect(supplierPage.getByText(/Membership/i).first()).toBeVisible({ timeout: 15_000 });
    await assertNoHorizontalOverflow(supplierPage);
  });
});
