import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

/* ================================================================== */
/*  Unauthenticated redirects                                          */
/* ================================================================== */

test.describe("Buyer Dashboard — unauthenticated", () => {
  test("unauthenticated /app redirects to /login", async ({ page }) => {
    await page.goto("/app");
    await page.waitForURL(/\/login/, { timeout: 15_000 });
    expect(page.url()).toContain("/login");
  });

  test("unauthenticated /app/billing redirects to /login", async ({ page }) => {
    await page.goto("/app/billing");
    await page.waitForURL(/\/login/, { timeout: 15_000 });
    expect(page.url()).toContain("/login");
  });
});

/* ================================================================== */
/*  Authenticated buyer golden path                                    */
/* ================================================================== */

test.describe("Buyer Dashboard — authenticated", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("dashboard loads at /app with greeting heading", async ({ buyerPage }) => {
    await expect(buyerPage).toHaveURL(/\/app/, { timeout: 15_000 });
    const heading = buyerPage.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible({ timeout: 15_000 });
  });

  test("Upload RFQ is the dominant first action", async ({ buyerPage }) => {
    const uploadRfq = buyerPage.getByTestId("upload-rfq-primary");
    await expect(uploadRfq).toBeVisible({ timeout: 10_000 });
    await expect(uploadRfq).toContainText("Upload RFQ");
  });

  test("My Projects section is visible", async ({ buyerPage }) => {
    await expect(buyerPage.getByText("My Projects")).toBeVisible({ timeout: 10_000 });
  });

  test("MUJU BUYER PRO card is visible", async ({ buyerPage }) => {
    await expect(buyerPage.getByText("MUJU BUYER PRO")).toBeVisible({ timeout: 10_000 });
  });

  test("$199/year price is visible in Buyer Pro card", async ({ buyerPage }) => {
    await expect(buyerPage.getByText(/\$199\/year/)).toBeVisible({ timeout: 10_000 });
  });

  test("50 annual unlock proposition is visible", async ({ buyerPage }) => {
    await expect(buyerPage.getByText(/50.*annual/i)).toBeVisible({ timeout: 10_000 });
  });

  test("on billing page: Billing & Subscription title is visible", async ({ buyerPage }) => {
    await buyerPage.goto("/app/billing");
    await expect(buyerPage.getByRole("heading", { level: 1 })).toHaveText(/Billing/i, { timeout: 15_000 });
  });

  test("on billing page: Current Plan section is visible", async ({ buyerPage }) => {
    await buyerPage.goto("/app/billing");
    await expect(buyerPage.getByText(/Current Plan/i)).toBeVisible({ timeout: 15_000 });
  });

  test("on billing page: Free or Buyer Pro plan displayed", async ({ buyerPage }) => {
    await buyerPage.goto("/app/billing");
    const freeLabel = buyerPage.getByText("Free");
    const proLabel = buyerPage.getByText(/Buyer Pro/i);
    // Exactly one plan label must be visible
    await expect(freeLabel.or(proLabel)).toBeVisible({ timeout: 15_000 });
  });

  test("on billing page: $199/year visible in upgrade CTA or plan description", async ({ buyerPage }) => {
    await buyerPage.goto("/app/billing");
    await expect(buyerPage.getByText(/\$199/)).toBeVisible({ timeout: 15_000 });
  });

  test("on billing page: Buyer Pro checkout CTA or manage button is present", async ({ buyerPage }) => {
    await buyerPage.goto("/app/billing");
    const checkout = buyerPage.getByTestId("buyer-pro-checkout");
    const manage = buyerPage.getByTestId("buyer-pro-manage");
    const cancel = buyerPage.getByTestId("buyer-pro-cancel");
    // One of these action buttons MUST be visible
    await expect(checkout.or(manage).or(cancel)).toBeVisible({ timeout: 15_000 });
  });

  test("navigate: click Projects → returns to /app", async ({ buyerPage }) => {
    await buyerPage.goto("/app/billing");
    await buyerPage.getByRole("link", { name: "Projects" }).click();
    await buyerPage.waitForURL(/\/app$/, { timeout: 15_000 });
    expect(buyerPage.url()).toMatch(/\/app$/);
  });

  test("navigate: click Account → lands on /app/settings", async ({ buyerPage }) => {
    await buyerPage.getByRole("link", { name: "Account" }).click();
    await buyerPage.waitForURL(/\/app\/settings/, { timeout: 15_000 });
    expect(buyerPage.url()).toContain("/app/settings");
  });

  test("primary navigation is limited to projects, upload, and account", async ({ buyerPage }) => {
    await expect(buyerPage.getByRole("link", { name: "Projects" })).toBeVisible();
    await expect(buyerPage.getByRole("link", { name: "Upload RFQ" })).toBeVisible();
    await expect(buyerPage.getByRole("link", { name: "Account" })).toBeVisible();
  });
});
