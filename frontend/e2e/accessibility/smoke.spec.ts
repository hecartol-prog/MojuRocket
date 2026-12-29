import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

/* ================================================================== */
/*  Accessibility smoke — Landing page (unauthenticated)              */
/* ================================================================== */

test.describe("Accessibility — landing page", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/");
  });

  test("primary CTAs have accessible names (not empty buttons)", async ({ page }) => {
    const buttons = page.getByRole("button");
    const count = await buttons.count();
    for (let i = 0; i < count; i++) {
      const name = await buttons.nth(i).getAttribute("aria-label");
      const text = await buttons.nth(i).innerText().catch(() => "");
      // Every button should have either an aria-label or inner text
      const hasAccessibleName = !!(name || text.trim());
      expect(hasAccessibleName).toBe(true);
    }
  });

  test("links have meaningful text", async ({ page }) => {
    const links = page.getByRole("link");
    const count = await links.count();
    for (let i = 0; i < Math.min(count, 30); i++) {
      // Only check first 30 links to avoid timeout
      const name = await links.nth(i).getAttribute("aria-label");
      const text = await links.nth(i).innerText().catch(() => "");
      const hasAccessibleName = !!(name || text.trim());
      expect(hasAccessibleName).toBe(true);
    }
  });

  test("no images without alt text", async ({ page }) => {
    const images = page.getByRole("img");
    const count = await images.count();
    for (let i = 0; i < count; i++) {
      const alt = await images.nth(i).getAttribute("alt");
      // All images must have an alt attribute (even empty alt is ok for decorative)
      expect(alt).not.toBeNull();
    }
  });
});

/* ================================================================== */
/*  Accessibility smoke — Buyer dashboard (authenticated)              */
/* ================================================================== */

test.describe("Accessibility — buyer dashboard", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("primary heading exists", async ({ buyerPage }) => {
    const heading = buyerPage.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
  });

  test("buttons have accessible names", async ({ buyerPage }) => {
    const buttons = buyerPage.getByRole("button");
    const count = await buttons.count();
    for (let i = 0; i < count; i++) {
      const name = await buttons.nth(i).getAttribute("aria-label");
      const text = await buttons.nth(i).innerText().catch(() => "");
      const hasAccessibleName = !!(name || text.trim());
      expect(hasAccessibleName).toBe(true);
    }
  });

  test("New RFQ CTA is keyboard-reachable (focusable)", async ({ buyerPage }) => {
    const newRfq = buyerPage.getByRole("link", { name: /New RFQ/i });
    await expect(newRfq).toBeVisible({ timeout: 10_000 });
    // Tab to it or verify it's focusable
    const tabIndex = await newRfq.getAttribute("tabindex");
    // -1 means not keyboard-reachable, null or 0 is reachable
    expect(tabIndex).not.toBe("-1");
  });

  test("no duplicate main landmark", async ({ buyerPage }) => {
    const mains = buyerPage.getByRole("main");
    const count = await mains.count();
    expect(count).toBeLessThanOrEqual(1);
  });
});

/* ================================================================== */
/*  Accessibility smoke — Supplier dashboard (authenticated)           */
/* ================================================================== */

test.describe("Accessibility — supplier dashboard", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("primary heading exists", async ({ supplierPage }) => {
    const heading = supplierPage.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
  });

  test("buttons have accessible names", async ({ supplierPage }) => {
    const buttons = supplierPage.getByRole("button");
    const count = await buttons.count();
    for (let i = 0; i < count; i++) {
      const name = await buttons.nth(i).getAttribute("aria-label");
      const text = await buttons.nth(i).innerText().catch(() => "");
      const hasAccessibleName = !!(name || text.trim());
      expect(hasAccessibleName).toBe(true);
    }
  });

  test("membership CTA is keyboard-reachable", async ({ supplierPage }) => {
    const membershipCta = supplierPage.getByTestId("supplier-membership-checkout");
    const manageCta = supplierPage.locator("button, a").filter({ hasText: /Manage Membership/i });

    const hasCheckout = await membershipCta.isVisible().catch(() => false);
    const hasManage = await manageCta.isVisible().catch(() => false);

    if (hasCheckout) {
      const tabIndex = await membershipCta.getAttribute("tabindex");
      expect(tabIndex).not.toBe("-1");
    } else if (hasManage) {
      const tabIndex = await manageCta.first().getAttribute("tabindex");
      // Manage button should be reachable (null or 0 is ok)
      expect(tabIndex).not.toBe("-1");
    }
    // At least one must have been tested
    expect(hasCheckout || hasManage).toBe(true);
  });
});
