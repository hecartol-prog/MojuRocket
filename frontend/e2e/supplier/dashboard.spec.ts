import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

/* ================================================================== */
/*  Unauthenticated redirects                                          */
/* ================================================================== */

test.describe("Supplier Dashboard — unauthenticated", () => {
  test("unauthenticated /portal redirects to /login", async ({ page }) => {
    await page.goto("/portal");
    await page.waitForURL(/\/login/, { timeout: 15_000 });
    expect(page.url()).toContain("/login");
  });

  test("unauthenticated /opportunities redirects to /login", async ({ page }) => {
    await page.goto("/opportunities");
    await page.waitForURL(/\/login/, { timeout: 15_000 });
    expect(page.url()).toContain("/login");
  });
});

/* ================================================================== */
/*  Authenticated supplier golden path                                 */
/* ================================================================== */

test.describe("Supplier Dashboard — authenticated", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("dashboard loads at /portal with Welcome heading", async ({ supplierPage }) => {
    await expect(supplierPage).toHaveURL(/\/portal/, { timeout: 15_000 });
    const heading = supplierPage.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
  });

  test("Opportunity Pipeline section is visible", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/Opportunity Pipeline/i)).toBeVisible({ timeout: 10_000 });
  });

  test("SUPPLIER MEMBERSHIP card is visible", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/SUPPLIER MEMBERSHIP/i)).toBeVisible({ timeout: 10_000 });
  });

  test("$299/year is visible in membership card", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/\$299\/year/)).toBeVisible({ timeout: 10_000 });
  });

  test("10-opportunity guarantee is visible", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/10.opportunity/i)).toBeVisible({ timeout: 10_000 });
  });

  test("Factory Profile section is visible (profile completeness)", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/Factory Profile/i)).toBeVisible({ timeout: 10_000 });
  });

  test("KPI strip renders (New Opportunities, Active Opportunities, Quotes Submitted)", async ({ supplierPage }) => {
    await expect(supplierPage.getByText(/New Opportunities/i)).toBeVisible({ timeout: 10_000 });
    await expect(supplierPage.getByText(/Active Opportunities/i)).toBeVisible({ timeout: 5_000 });
    await expect(supplierPage.getByText(/Quotes Submitted/i)).toBeVisible({ timeout: 5_000 });
  });

  test("Opportunities link is visible", async ({ supplierPage }) => {
    await expect(supplierPage.getByRole("link", { name: "Opportunities" })).toBeVisible({ timeout: 10_000 });
  });

  test("manufacturer navigation exposes quotes, profile, and membership", async ({ supplierPage }) => {
    const profileLink = supplierPage.getByRole("link", { name: "Profile" });
    await expect(profileLink).toBeVisible({ timeout: 10_000 });
    await expect(supplierPage.getByRole("link", { name: "My quotes" })).toBeVisible();
    await expect(supplierPage.getByRole("link", { name: "Membership" })).toBeVisible();
  });

  test("click View Opportunities CTA → navigates to /opportunities", async ({ supplierPage }) => {
    const viewOpp = supplierPage.getByRole("link", { name: /View Opportunities/i });
    const isVisible = await viewOpp.isVisible({ timeout: 10_000 }).catch(() => false);
    expect(isVisible).toBe(true);
    await viewOpp.click();
    await supplierPage.waitForURL(/\/opportunities/, { timeout: 15_000 });
    expect(supplierPage.url()).toContain("/opportunities");
  });

  test("on opportunities page: opportunity list or empty state visible (not blank)", async ({ supplierPage }) => {
    await supplierPage.goto("/opportunities");
    // Either a list of opportunities or an empty-state message must appear
    // The page MUST NOT be blank — one of these must be visible
    const emptyState = supplierPage.getByText(/no opportunities/i);
    const oppCards = supplierPage.locator("[data-muju-surface] a, main a");
    await expect(emptyState.or(oppCards.first())).toBeVisible({ timeout: 15_000 });
  });

  test("membership checkout CTA or manage button is present", async ({ supplierPage }) => {
    const checkout = supplierPage.getByTestId("supplier-membership-checkout");
    const manage = supplierPage.getByText(/Manage Membership/i);
    // One of these MUST be visible based on membership state
    await expect(checkout.or(manage)).toBeVisible({ timeout: 10_000 });
  });
});
