# E2E Baseline — MUJU Rocket

## Repository Baseline at Start of Work

| Item | Value |
|------|-------|
| Branch | `main` (bf4f583) |
| Working branch | `fix/authenticated-playwright-release-gate` |
| Playwright version | 1.62.1 |
| TypeScript | passes |
| Vitest | 45/45 pass |
| i18n | 0 leakage, 1066 keys × 7 locales |
| Next.js build | passes |

---

## Previous E2E State (BEFORE this work)

| Metric | Value |
|--------|-------|
| Test files | 4 |
| Tests total | 27 |
| Unauthenticated tests (actually run) | 10 |
| Authenticated tests (ALL SKIPPED) | 17 |

### Root Causes of Skipped Authenticated Tests

- No credentials configured in CI environment
- `auth` fixture silently skipped in CI when credentials absent
- `playwright.config.ts` had invalid `reuseExistingDevServer` property (should be `reuseExistingServer`)
- `tsconfig.json` excluded `playwright.config.ts` from type-checking (hiding the config error)

### Missing Test Coverage

- No `data-testid` on commercial CTAs
- No navigation integrity tests
- No cross-role security tests
- No billing integrity tests
- No supplier navigation tests

### Navigation / Link Defects

| Defect | Detail |
|--------|--------|
| SupplierShell "Factory Profile" | Linked to `/portal` instead of `/portal/profile` |
| Billing "Manage Subscription" | Linked to `/app` (dashboard) — misleading |
| `/portal/membership` route | Defined in `routes.ts` but no page exists — dead route |
