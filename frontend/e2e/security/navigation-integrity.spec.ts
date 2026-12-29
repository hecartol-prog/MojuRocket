import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

/* ================================================================== */
/*  Buyer navigation integrity                                         */
/* ================================================================== */

test.describe("Navigation integrity — buyer", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("Dashboard link → /app", async ({ buyerPage }) => {
    // Navigate away first to test the link
    await buyerPage.goto("/app/billing");
    await buyerPage.getByRole("link", { name: "Dashboard" }).click();
    await buyerPage.waitForURL(/\/app$/, { timeout: 15_000 });
    expect(buyerPage.url()).toMatch(/\/app$/);
  });

  test("Billing link → /app/billing", async ({ buyerPage }) => {
    await buyerPage.getByRole("link", { name: "Billing" }).click();
    await buyerPage.waitForURL(/\/app\/billing/, { timeout: 15_000 });
    expect(buyerPage.url()).toContain("/app/billing");
  });

  test("Settings link → /app/settings", async ({ buyerPage }) => {
    await buyerPage.getByRole("link", { name: "Settings" }).click();
    await buyerPage.waitForURL(/\/app\/settings/, { timeout: 15_000 });
    expect(buyerPage.url()).toContain("/app/settings");
  });
});

/* ================================================================== */
/*  Supplier navigation integrity                                      */
/* ================================================================== */

test.describe("Navigation integrity — supplier", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("Dashboard link → /portal", async ({ buyerPage: _bp, supplierPage }) => {
    // Navigate away first to test the link
    await supplierPage.goto("/opportunities");
    await supplierPage.getByRole("link", { name: "Dashboard" }).click();
    await supplierPage.waitForURL(/\/portal$/, { timeout: 15_000 });
    expect(supplierPage.url()).toMatch(/\/portal$/);
  });

  test("Opportunities link → /opportunities", async ({ supplierPage }) => {
    await supplierPage.getByRole("link", { name: "Opportunities" }).click();
    await supplierPage.waitForURL(/\/opportunities/, { timeout: 15_000 });
    expect(supplierPage.url()).toContain("/opportunities");
  });

  test("Factory Profile link → /portal/profile (NOT /portal!)", async ({ supplierPage }) => {
    const profileLink = supplierPage.getByRole("link", { name: /Factory Profile/i });
    await expect(profileLink).toBeVisible({ timeout: 10_000 });
    await profileLink.click();
    await supplierPage.waitForURL(/\/portal\/profile/, { timeout: 15_000 });
    expect(supplierPage.url()).toContain("/portal/profile");
    // Critical: must NOT be /portal
    expect(supplierPage.url()).not.toMatch(/\/portal$/);
  });
});
