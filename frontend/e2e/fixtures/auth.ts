import { test as base, type Page } from "@playwright/test";

/* ================================================================== */
/*  Auth fixtures — FAIL IN CI, SKIP LOCALLY                           */
/*                                                                     */
/*  Design:                                                            */
/*    • LOCAL:  missing credentials → skip authenticated suite         */
/*    • CI:     missing credentials → FAIL the E2E job                 */
/*                                                                     */
/*  Required environment variables:                                    */
/*    MUJU_E2E_BUYER_EMAIL       — Buyer test account email           */
/*    MUJU_E2E_BUYER_PASSWORD    — Buyer test account password        */
/*    MUJU_E2E_SUPPLIER_EMAIL    — Supplier test account email        */
/*    MUJU_E2E_SUPPLIER_PASSWORD — Supplier test account password     */
/*    MUJU_E2E_BASE_URL          — (optional) app base URL            */
/* ================================================================== */

type E2ECredentials = {
  buyerEmail: string;
  buyerPassword: string;
  supplierEmail: string;
  supplierPassword: string;
};

/**
 * Read E2E credentials from environment.
 * Returns null if any credential is missing.
 */
function readCredentials(): E2ECredentials | null {
  const buyerEmail = process.env.MUJU_E2E_BUYER_EMAIL;
  const buyerPassword = process.env.MUJU_E2E_BUYER_PASSWORD;
  const supplierEmail = process.env.MUJU_E2E_SUPPLIER_EMAIL;
  const supplierPassword = process.env.MUJU_E2E_SUPPLIER_PASSWORD;
  if (!buyerEmail || !buyerPassword || !supplierEmail || !supplierPassword) return null;
  return { buyerEmail, buyerPassword, supplierEmail, supplierPassword };
}

/**
 * Determine whether authenticated tests should run.
 *
 * - In CI (CI=true): credentials MUST be present → return true or throw
 * - Locally: credentials may be intentionally absent → return false (skip)
 */
export function shouldRunAuthenticated(): boolean {
  const isCI = !!process.env.CI;
  const creds = readCredentials();
  if (creds) return true;
  if (isCI) {
    // CRITICAL: In CI, missing credentials is a HARD FAILURE.
    // Do NOT silently skip authenticated tests in the release gate.
    throw new Error(
      "E2E RELEASE GATE FAILURE: Authenticated test credentials are missing in CI. " +
      "Set MUJU_E2E_BUYER_EMAIL, MUJU_E2E_BUYER_PASSWORD, " +
      "MUJU_E2E_SUPPLIER_EMAIL, MUJU_E2E_SUPPLIER_PASSWORD as GitHub Actions secrets."
    );
  }
  // Local: skip gracefully
  return false;
}

/** Log in via the UI and wait for redirect to the expected path */
async function loginAs(page: Page, email: string, password: string, expectedPath: string) {
  await page.goto("/login");
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  await page.waitForURL(`**${expectedPath}**`, { timeout: 30_000 });
}

type Fixtures = {
  buyerPage: Page;
  supplierPage: Page;
  credentials: E2ECredentials;
};

export const test = base.extend<Fixtures>({
  credentials: async ({}, use) => {
    // This fixture requires credentials — tests using it must call shouldRunAuthenticated() first
    const creds = readCredentials();
    if (!creds) throw new Error("credentials fixture used without E2E credentials");
    await use(creds);
  },

  buyerPage: async ({ browser, credentials }, use) => {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await loginAs(page, credentials.buyerEmail, credentials.buyerPassword, "/app");
    await use(page);
    await ctx.close();
  },

  supplierPage: async ({ browser, credentials }, use) => {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await loginAs(page, credentials.supplierEmail, credentials.supplierPassword, "/portal");
    await use(page);
    await ctx.close();
  },
});

export { expect } from "@playwright/test";
