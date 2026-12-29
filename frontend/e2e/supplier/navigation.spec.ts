import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

test.describe("Supplier navigation integrity — authenticated", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("Opportunities link navigates to /opportunities", async ({ supplierPage }) => {
    await supplierPage.getByRole("link", { name: "Opportunities" }).click();
    await supplierPage.waitForURL(/\/opportunities/, { timeout: 15_000 });
    expect(supplierPage.url()).toContain("/opportunities");
  });

  test("Profile link navigates to /portal/profile (NOT /portal)", async ({ supplierPage }) => {
    const profileLink = supplierPage.getByRole("link", { name: "Profile" });
    await expect(profileLink).toBeVisible({ timeout: 10_000 });
    await profileLink.click();
    await supplierPage.waitForURL(/\/portal\/profile/, { timeout: 15_000 });
    expect(supplierPage.url()).toContain("/portal/profile");
    // Must NOT be just /portal
    expect(supplierPage.url()).not.toMatch(/\/portal$/);
  });

  test("My quotes is a filtered manufacturer destination", async ({ supplierPage }) => {
    await supplierPage.getByRole("link", { name: "My quotes" }).click();
    await supplierPage.waitForURL(/\/opportunities\?view=quotes/, { timeout: 15_000 });
    await expect(supplierPage.getByRole("heading", { name: "My quotes" })).toBeVisible();
  });

  test("Membership link navigates to /portal/membership", async ({ supplierPage }) => {
    await supplierPage.getByRole("link", { name: "Membership" }).click();
    await supplierPage.waitForURL(/\/portal\/membership/, { timeout: 15_000 });
  });

  test("/portal/profile loads without 404", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/profile");
    // Should not show a 404 page — the page should render content
    const notFound = supplierPage.getByText(/not found|404/i);
    const hasNotFound = await notFound.isVisible().catch(() => false);
    expect(hasNotFound).toBe(false);
  });

  test("/portal/profile has content (not blank)", async ({ supplierPage }) => {
    await supplierPage.goto("/portal/profile");
    // The profile page should render at least a heading or some form content
    const heading = supplierPage.getByRole("heading", { level: 1 });
    const headingVisible = await heading.isVisible().catch(() => false);
    const bodyText = supplierPage.locator("main, [data-muju-surface]");
    const hasBody = (await bodyText.count()) > 0;
    expect(headingVisible || hasBody).toBe(true);
  });
});
