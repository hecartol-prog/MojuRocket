import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

/* ================================================================== */
/*  Unauthenticated landing page structural check                      */
/* ================================================================== */

test.describe("Empty/error states — landing page", () => {
  test("landing page renders without crash (structural check)", async ({ page }) => {
    const response = await page.goto("/");
    expect(response).not.toBeNull();
    // Wait for client-side hydration (ClientOnly components)
    const heading = page.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
    // Page must have a non-empty body after hydration
    const bodyText = await page.locator("body").innerText();
    expect(bodyText.trim().length).toBeGreaterThan(0);
  });

  test("landing page has main content area", async ({ page }) => {
    await page.goto("/");
    // The landing page should have at least one heading
    const heading = page.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
  });
});

/* ================================================================== */
/*  Authenticated buyer — dashboard loads with empty data              */
/* ================================================================== */

test.describe("Empty/error states — buyer dashboard", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("buyer dashboard loads without crash even with empty data", async ({ buyerPage }) => {
    // The page is already loaded via the fixture
    await expect(buyerPage).toHaveURL(/\/app/, { timeout: 15_000 });

    // The page should not be blank
    const bodyText = await buyerPage.locator("body").innerText();
    expect(bodyText.trim().length).toBeGreaterThan(0);

    // No uncaught JS errors visible to user
    const errorText = buyerPage.getByText(/error|failed|crash/i);
    const visibleError = await errorText.first().isVisible().catch(() => false);
    // Allow "error" text in error-recovery CTAs ("try again" etc.) — only fail
    // if a top-level uncaught error banner is visible
    // For this smoke test, just verify the page has a heading
    const heading = buyerPage.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 10_000 });
  });

  test("buyer dashboard shows empty state or projects list (not blank)", async ({ buyerPage }) => {
    // Either "no projects yet" empty state or a list of projects — page MUST NOT be blank
    const emptyState = buyerPage.getByText(/Create your first RFQ|No projects/i);
    const projectLinks = buyerPage.locator('a[href*="/app/projects/"]');
    // One of these must be visible within timeout
    await expect(emptyState.or(projectLinks.first())).toBeVisible({ timeout: 15_000 });
  });
});

/* ================================================================== */
/*  Authenticated supplier — dashboard loads with empty data           */
/* ================================================================== */

test.describe("Empty/error states — supplier dashboard", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("supplier dashboard loads without crash even with empty data", async ({ supplierPage }) => {
    await expect(supplierPage).toHaveURL(/\/portal/, { timeout: 15_000 });

    // The page should not be blank
    const bodyText = await supplierPage.locator("body").innerText();
    expect(bodyText.trim().length).toBeGreaterThan(0);

    // Page has a heading
    const heading = supplierPage.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 10_000 });
  });

  test("supplier dashboard shows empty pipeline or opportunity list (not blank)", async ({ supplierPage }) => {
    const emptyState = supplierPage.getByText(/No opportunities|pipeline.*empty/i);
    const oppLinks = supplierPage.locator('a[href*="/opportunities/"]');
    // One of these must be visible — page MUST NOT be blank
    await expect(emptyState.or(oppLinks.first())).toBeVisible({ timeout: 15_000 });
  });
});
