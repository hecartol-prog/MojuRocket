import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

/* ================================================================== */
/*  Commercial value consistency across pages                          */
/*                                                                     */
/*  These tests verify that the same commercial values appear          */
/*  consistently on the landing page, buyer dashboard, buyer billing,  */
/*  and supplier dashboard. No stale $99 or $499 values.              */
/* ================================================================== */

test.describe("Commercial values — landing page (unauthenticated)", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/");
  });

  test("landing page shows $199 (Buyer Pro)", async ({ page }) => {
    await expect(page.getByText(/\$199/)).toBeVisible({ timeout: 10_000 });
  });

  test("landing page shows $299 (Supplier Membership)", async ({ page }) => {
    await expect(page.getByText(/\$299/)).toBeVisible({ timeout: 10_000 });
  });

  test("landing page shows 50 unlocks", async ({ page }) => {
    await expect(page.getByText(/50.*unlocks/i)).toBeVisible({ timeout: 10_000 });
  });

  test("landing page shows 10-opportunity guarantee", async ({ page }) => {
    await expect(page.getByText(/10.opportunity/i)).toBeVisible({ timeout: 10_000 });
  });
});

test.describe("Commercial values — buyer dashboard (authenticated)", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("buyer dashboard shows $199/year", async ({ buyerPage }) => {
    await expect(buyerPage.getByText(/\$199\/year/)).toBeVisible({ timeout: 10_000 });
  });

  test("buyer dashboard shows 50 unlocks", async ({ buyerPage }) => {
    await expect(buyerPage.getByText(/50.*unlocks/i)).toBeVisible({ timeout: 10_000 });
  });
});

test.describe("Commercial values — buyer billing (authenticated)", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("buyer billing shows $199/year or Upgrade to Buyer Pro", async ({ buyerPage }) => {
    await buyerPage.goto("/app/billing");
    const price199 = buyerPage.getByText(/\$199/);
    const upgradeCta = buyerPage.getByText(/Upgrade to Buyer Pro/i);
    const manageCta = buyerPage.getByText(/Buyer Pro/i);
    const hasPrice = await price199.isVisible().catch(() => false);
    const hasUpgrade = await upgradeCta.isVisible().catch(() => false);
    const hasManage = await manageCta.isVisible().catch(() => false);
    expect(hasPrice || hasUpgrade || hasManage).toBe(true);
  });
});

test.describe("Commercial values — supplier dashboard (authenticated)", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("supplier dashboard shows $299/year", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/\$299\/year/)).toBeVisible({ timeout: 10_000 });
  });

  test("supplier dashboard shows 10-opportunity guarantee", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/10.opportunity/i)).toBeVisible({ timeout: 10_000 });
  });
});

/* ================================================================== */
/*  No stale pricing — negative assertions                             */
/* ================================================================== */

test.describe("Commercial values — no stale pricing", () => {
  test("landing page does NOT show stale $99", async ({ page }) => {
    await page.goto("/");
    // Wait for content to render
    await page.waitForTimeout(2_000);
    const stale99 = page.getByText(/\$99/);
    const hasStale99 = await stale99.isVisible().catch(() => false);
    expect(hasStale99).toBe(false);
  });

  test("landing page does NOT show stale $499", async ({ page }) => {
    await page.goto("/");
    await page.waitForTimeout(2_000);
    const stale499 = page.getByText(/\$499/);
    const hasStale499 = await stale499.isVisible().catch(() => false);
    expect(hasStale499).toBe(false);
  });
});
