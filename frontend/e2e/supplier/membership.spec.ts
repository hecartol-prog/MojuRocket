import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

/* ================================================================== */
/*  Supplier Membership page — /portal/membership                       */
/*                                                                     */
/*  Tests that the membership management page exists and renders,       */
/*  replacing the previous dead route that sent users to a 404.        */
/* ================================================================== */

test.describe("Supplier Membership page — authenticated", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("/portal/membership loads without 404", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/membership");
    // Must NOT show a 404
    const notFound = supplierPage.getByText(/not found|404/i);
    const hasNotFound = await notFound.isVisible({ timeout: 5_000 }).catch(() => false);
    expect(hasNotFound).toBe(false);
    // Page must have content
    const body = supplierPage.locator("body");
    const bodyText = await body.innerText();
    expect(bodyText.trim().length).toBeGreaterThan(0);
  });

  test("membership page has a heading", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/membership");
    const heading = supplierPage.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
  });

  test("membership page shows $299/year", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/membership");
    await expect(supplierPage.getByText(/\$299/)).toBeVisible({ timeout: 15_000 });
  });

  test("membership page shows 10-opportunity guarantee", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/membership");
    await expect(supplierPage.getByText(/10.*opportunity/i)).toBeVisible({ timeout: 15_000 });
  });

  test("membership page has checkout or manage CTA", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/membership");
    const checkout = supplierPage.getByTestId("supplier-membership-checkout");
    const manage = supplierPage.getByTestId("supplier-membership-manage");
    // One of these MUST be visible based on membership state
    await expect(checkout.or(manage)).toBeVisible({ timeout: 15_000 });
  });

  test("Manage Membership link from dashboard reaches membership page", async ({ supplierPage }) => {
    await supplierPage.goto("/portal");
    // The "Manage Membership" button should link to /portal/membership
    const manageLink = supplierPage.getByRole("link", { name: /Manage Membership/i });
    const isVisible = await manageLink.isVisible({ timeout: 10_000 }).catch(() => false);

    if (isVisible) {
      await manageLink.click();
      await supplierPage.waitForURL(/\/portal\/membership/, { timeout: 15_000 });
      expect(supplierPage.url()).toContain("/portal/membership");
    } else {
      // Not a member yet — checkout button should be visible instead
      const checkout = supplierPage.getByTestId("supplier-membership-checkout");
      await expect(checkout).toBeVisible({ timeout: 5_000 });
    }
  });

  test("membership page has back navigation to dashboard", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/membership");
    const dashboardLink = supplierPage.getByRole("link", { name: "Dashboard" });
    await expect(dashboardLink).toBeVisible({ timeout: 10_000 });
    await dashboardLink.click();
    await supplierPage.waitForURL(/\/portal$/, { timeout: 15_000 });
    expect(supplierPage.url()).toMatch(/\/portal$/);
  });
});
