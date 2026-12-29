import { test, expect, shouldRunAuthenticated } from "../fixtures/auth";

/* ================================================================== */
/*  Unauthenticated — blocked routes                                   */
/* ================================================================== */

test.describe("Security — unauthenticated blocked", () => {
  const protectedRoutes = [
    { path: "/app", label: "buyer dashboard" },
    { path: "/portal", label: "supplier dashboard" },
    { path: "/admin", label: "admin" },
    { path: "/app/billing", label: "billing" },
    { path: "/opportunities", label: "opportunities" },
  ];

  for (const { path, label } of protectedRoutes) {
    test(`anonymous cannot access ${label} (${path})`, async ({ page }) => {
      await page.goto(path);
      await page.waitForURL(/\/login/, { timeout: 15_000 });
      expect(page.url()).toContain("/login");
    });
  }
});

/* ================================================================== */
/*  Cross-role isolation — authenticated                               */
/* ================================================================== */

test.describe("Security — cross-role isolation", () => {
  test.beforeEach(() => {
    if (!shouldRunAuthenticated()) test.skip();
  });

  test("buyer cannot access /portal — redirected to /app", async ({ buyerPage }) => {
    await buyerPage.goto("/portal");
    await buyerPage.waitForURL(/\/app/, { timeout: 15_000 });
    expect(buyerPage.url()).toContain("/app");
  });

  test("buyer cannot access /opportunities — redirected", async ({ buyerPage }) => {
    await buyerPage.goto("/opportunities");
    // Should be redirected away from /opportunities
    await buyerPage.waitForURL(/\/app|\/login/, { timeout: 15_000 });
    expect(buyerPage.url()).not.toContain("/opportunities");
  });

  test("supplier cannot access /app — redirected to /portal or /login", async ({ supplierPage }) => {
    await supplierPage.goto("/app");
    // Supplier should be redirected away from /app
    await supplierPage.waitForURL(/\/portal|\/login/, { timeout: 15_000 });
    expect(supplierPage.url()).not.toContain("/app");
  });

  test("supplier cannot access /app/billing — redirected", async ({ supplierPage }) => {
    await supplierPage.goto("/app/billing");
    // Should be redirected away from /app/billing
    await supplierPage.waitForURL(/\/portal|\/login/, { timeout: 15_000 });
    expect(supplierPage.url()).not.toContain("/app/billing");
  });
});
