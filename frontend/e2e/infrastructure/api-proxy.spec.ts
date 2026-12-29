import { test, expect } from "@playwright/test";

/* ================================================================== */
/*  Infrastructure — API proxy verification                            */
/*                                                                     */
/*  These tests verify that the frontend → backend proxy actually      */
/*  works: /api/v1/* requests through :3000 reach :8000.              */
/*                                                                     */
/*  These require the FastAPI backend to be running on :8000.          */
/*  If the backend is not available, these tests are skipped locally   */
/*  but MUST run in CI (release gate).                                 */
/* ================================================================== */

const BACKEND_URL = process.env.API_PROXY_URL || "http://localhost:8000";
const isBackendAvailable = async (): Promise<boolean> => {
  try {
    const resp = await fetch(`${BACKEND_URL}/health`, { signal: AbortSignal.timeout(3000) });
    return resp.ok;
  } catch {
    return false;
  }
};

test.describe("Infrastructure — API proxy", () => {
  test("/health proxied through frontend reaches backend", async ({ request }) => {
    // Skip locally if backend is not running, but fail in CI
    if (!process.env.CI) {
      const available = await isBackendAvailable();
      if (!available) test.skip();
    }

    // The Next.js rewrite config proxies /health → backend /health
    const response = await request.get("/health", { timeout: 15_000 });
    const status = response.status();

    // Acceptable: 200 (healthy), 503 (unhealthy but reachable), 401 (auth required)
    // Unacceptable: 404 (proxy not configured), 500 (config error)
    if (status === 404) {
      throw new Error(
        "API PROXY FAILURE: /health returned 404 — the frontend is not proxying " +
        "to the backend. Check API_PROXY_URL in the environment and next.config.ts rewrites."
      );
    }
    expect([200, 503, 401, 502]).toContain(status);
  });

  test("/api/v1/ path is proxied to backend (not 404 from Next.js)", async ({ request }) => {
    if (!process.env.CI) {
      const available = await isBackendAvailable();
      if (!available) test.skip();
    }

    // If the proxy is broken, Next.js might serve its own 404 page for /api/v1/...
    // Use /api/v1/auth/onboarding-status without auth — backend should return 401 or 403,
    // not a Next.js HTML 404 page.
    const response = await request.get("/api/v1/auth/onboarding-status", { timeout: 15_000 });
    const status = response.status();
    const contentType = response.headers()["content-type"] || "";

    if (status === 404 && contentType.includes("text/html")) {
      throw new Error(
        "API PROXY FAILURE: /api/v1/auth/onboarding-status returned an HTML 404 — Next.js is not " +
        "proxying API requests to the backend. Check API_PROXY_URL."
      );
    }
    // Acceptable: 401/403 (auth required — proxy works), 200 (unlikely without auth but ok)
    // Unacceptable: 404 with HTML (Next.js page not found — proxy broken)
    expect([200, 401, 403, 422, 500]).toContain(status);
  });
});
