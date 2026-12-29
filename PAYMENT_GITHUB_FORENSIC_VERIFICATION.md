# PAYMENT GITHUB FORENSIC VERIFICATION

**Date:** 2026-09-11
**Repository:** https://github.com/hecartol-prog/muju-rocket-app
**Scope:** Verify the actual GitHub state of the payment-hardening work claimed in previous reports.
**Constraints:** No merge, no deploy, no push to main, no force-push, no M5/M6, no pricing changes, no live Stripe, no production migrations.

---

## PHASE 1 — GITHUB STATE

### 1.1 Current GitHub `main` HEAD

| Property | Value |
|----------|-------|
| **SHA** | `a9b88323a120d9fb2502d289e596f58fd1d3531a` |
| **Short** | `a9b8832` |
| **CI** | CI — Test Gate: **SUCCESS** (Run ID `34506801688`, 2026-09-10T17:12:37Z) |
| **Deploy** | Hostinger VPS deploy: **SUCCESS** (Run ID `34506835408`) |

### 1.2 Remote branches related to payment/forensic/hardening/release

| Branch | SHA | Relevant? |
|--------|-----|-----------|
| `cursor/p0-p1-production-hardening-bc37` | `d3b9fb635356` | ❌ Latest commit is `fix: stop swallowing Next connection() errors` (2026-08-28). Contains NO payment-hardening code. |
| `feat/payment-forensic-hardening` | **NOT ON GITHUB** | ⚠️ Exists **only locally** — never pushed |

**No remote branch contains the payment-hardening work.**

### 1.3 Commit `1ca29e6` on GitHub?

**❌ NOT FOUND.** GitHub API returns "No commit found for SHA: 1ca29e652c56b8c41a70e5759b226b203c26e845". This commit exists only in the local repository.

### 1.4 Commit `a582ab3` on GitHub?

**❌ NOT FOUND.** GitHub API returns "No commit found for SHA: a582ab3c28697aa2edc466a9be5b5e2a04418b53". This commit exists only in the local repository.

### 1.5 `PAYMENT_FINAL_RELEASE_GATE_REPORT.md` on GitHub?

**❌ NOT FOUND.** GitHub code search returns 0 results. The file exists only locally.

### 1.6 Key files on GitHub?

| File | On GitHub `main`? |
|------|-------------------|
| `backend/app/api/billing_routes.py` | ✅ YES — but **WITHOUT** the P2 durable lifecycle fix |
| `backend/app/services/payments/stripe_billing.py` | ✅ YES — but **WITHOUT** `create_invoice_with_durable_operation` |
| `backend/app/services/payments/stripe_service.py` | ✅ YES — WITH idempotency_key parameter (from prior P1-A fix) |
| `backend/app/services/payments/buyer_subscription.py` | ✅ YES — WITH fail-closed atomic RPC (from prior P1-C fix) |
| `backend/tests/test_final_payment_hardening.py` | ❌ NOT FOUND — exists only locally |
| `supabase/migrations/20260921000000_add_fail_invoice_operation.sql` | ❌ NOT FOUND — exists only locally |

---

## PHASE 2 — FINDING THE PAYMENT-HARDENING COMMIT

### 2.1 Reported commits

| Claimed SHA | Full SHA | Exists on GitHub? | Exists Locally? |
|-------------|----------|-------------------|-----------------|
| `1ca29e6` | `1ca29e652c56b8c41a70e5759b226b203c26e845` | ❌ NO | ✅ YES |
| `a582ab3` | `a582ab3c28697aa2edc466a9be5b5e2a04418b53` | ❌ NO | ✅ YES |

### 2.2 Commit chain (local only)

```
1ca29e6 ← docs: add PAYMENT_FINAL_RELEASE_GATE_REPORT.md
  └── a582ab3 ← feat(payment): P2 invoice durable lifecycle + fail_invoice_operation RPC + 36 behavioral tests
        └── 17aadee ← docs: add payment forensic remediation report
              └── 49f01eb ← test(payments): add behavioral payment invariants
                    └── 57dbff6 ← test(payments): add behavioral payment invariants
                          └── 7a0e231 ← fix(billing): harden durable invoice operation lifecycle
                                └── 217fb00 ← fix(payments): remove Buyer Pro activation and renewal fallback
                                      └── e023864 ← fix(payments): pass idempotency_key from routes to Stripe SDK
                                            └── cd34329 ← fix(payments): enforce Stripe checkout idempotency_key
                                                  └── a9b8832 ← (main HEAD)
```

### 2.3 GitHub code search for distinctive strings

| Search Term | GitHub Results |
|-------------|---------------|
| `create_invoice_with_durable_operation` | **0** |
| `fail_invoice_operation` | **0** |
| `test_final_payment_hardening` | **0** |
| `PAYMENT_FINAL_RELEASE_GATE_REPORT` | **0** |
| `20260921000000_add_fail_invoice_operation` | **0** |

**CONCLUSION: The payment-hardening work (P2 invoice lifecycle, new tests, new migration) has NEVER been pushed to GitHub. It exists only in the local workspace.**

---

## PHASE 3 — CODE VERIFICATION (LOCAL)

The code below has been verified in the local repository at commits `a582ab3` and `1ca29e6`. It is architecturally correct. **However, since it does not exist on GitHub, it is NOT CI-verified and NOT deployable in its current state.**

### 3.1 Invoice Lifecycle — Verified in Local Code

**`billing_routes.py`** (at `a582ab3`):

The `create_billing_invoice` route delegates to `create_invoice_with_durable_operation()` which implements:

1. **✅ Atomically claim BEFORE Stripe:** `claim_invoice_operation()` → `atomic_create_invoice_operation` RPC. Raises HTTPException(503) on failure — fail-closed.
2. **✅ If already completed → return existing:** Checks `operation_status == "created"`, returns `reused_existing=True` with `stripe_invoice_id`.
3. **✅ Stripe invoice with idempotency_key:** `idempotency_key = f"muju_invoice:{invoice_operation_id}"` passed to `create_invoice()`.
4. **✅ Invoice items with derived key:** `f"{idempotency_key}:item"` — deterministic, prevents duplicate items.
5. **✅ Finalize with derived key:** `f"{idempotency_key}:finalize"` — deterministic, prevents duplicate finalization.
6. **✅ Complete after success:** `complete_invoice_operation()` → `complete_invoice_operation` RPC. Logs warning on failure (reconciliation gap, not commercial error).
7. **✅ Mark failed on Stripe error:** `fail_invoice_operation()` → `fail_invoice_operation` RPC. Allows retry.
8. **✅ Crash recovery:** If process crashes between steps, the durable operation is in a known state (`pending`). On retry, `atomic_create_invoice_operation` returns the existing operation. If Stripe succeeded but completion didn't happen, the operation is `pending` with a Stripe invoice — reconciliation needed.

#### Crash-after-each-step analysis:

| Crash Point | State | Effect | Recovery |
|-------------|-------|--------|----------|
| After claim, before `invoices.create` | `pending`, no Stripe invoice | No commercial effect | Retry → same operation, Stripe idempotency key prevents duplicate |
| After `invoices.create`, before `invoice_items.create` | `pending`, empty Stripe invoice exists | Stripe invoice exists but has no items | Stripe idempotency: retry with same key → Stripe returns existing invoice. Item key `:item` creates item once. If void was attempted, invoice is voided. |
| After `invoice_items.create`, before `finalize_invoice` | `pending`, invoice has item but not finalized | Invoice is in `draft` state | Retry → `:finalize` key finalizes once. |
| After `finalize_invoice`, before DB insert | `pending`, finalized Stripe invoice exists | Commercial effect HAS occurred | Reconciliation: Stripe invoice is finalized but MUJU DB doesn't know. On retry, claim returns `pending`, Stripe idempotency returns existing invoice, DB insert succeeds. |
| After DB insert, before `complete_invoice_operation` | `pending`, DB record exists, Stripe invoice finalized | Commercial effect complete, but operation not marked | Reconciliation gap: `complete_invoice_operation` can be retried. If not, operation stays `pending` — manual reconciliation needed. |

**Key insight:** The `complete_invoice_operation` step is best-effort (logs warning on failure, does NOT raise). This is correct — the commercial effect (Stripe invoice) already succeeded, and failing the completion RPC should not undo it. The gap is logged as `INVOICE_OPERATION_COMPLETION_GAP` for manual reconciliation.

### 3.2 Buyer Pro Fail-Closed — Verified in Local Code

**`buyer_subscription.py:314-328`:**

```python
except Exception as exc:
    # FAIL-CLOSED: If the atomic RPC fails for initial activation,
    # we MUST NOT fall through to an application-level update.
    logger.error(
        "atomic_activate_buyer_pro_failed FAIL CLOSED id=%s error=%s — "
        "no app-level fallback for initial activation",
        subscription_id, str(exc)[:200],
    )
    raise HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        f"Atomic Buyer Pro activation failed (retryable): {str(exc)[:100]}",
    ) from exc
```

**✅ VERIFIED:** There is NO fallback path. When `atomic_activate_buyer_pro` RPC fails for initial activation, the function raises HTTPException(503). The code comment explicitly states "no app-level fallback for initial activation." A search for any bypass pattern (`falling back`, `fallback`) in the activation path finds nothing.

**Recovery path (past_due → active):** Uses application-level update that PRESERVES `disclosure_allowance` and `disclosures_consumed` — does NOT grant extra disclosures. This is correct.

### 3.3 Stripe Checkout Idempotency — Verified in Local Code

All three checkout paths are traced below. Each route creates `checkout_operation_id = str(uuid.uuid4())`, persists it via `get_or_create_checkout_operation()`, then passes `idempotency_key = f"muju_checkout:{checkout_operation_id}"` to the Stripe SDK.

#### Path 1: Buyer Disclosure Checkout

**Route:** `routes.py:~1309` — `disclosure_checkout`

```
checkout_operation_id = str(uuid.uuid4())
op = get_or_create_checkout_operation(checkout_operation_id=proposed_operation_id, ...)
idempotency_key = f"muju_checkout:{checkout_operation_id}"
result = create_checkout_session(plan=..., idempotency_key=idempotency_key)
```

**Stripe SDK call:** `stripe_service.py:58` — `client.checkout.sessions.create({...}, **create_kwargs)` where `create_kwargs["idempotency_key"] = idempotency_key`

**✅ BEHAVIORAL TEST PROOF:** `test_final_payment_hardening.py::TestStripeCheckoutIdempotency::test_disclosure_checkout_receives_idempotency_key` — mocks Stripe client, asserts `call_args.kwargs["idempotency_key"] == idem_key`

#### Path 2: Buyer Pro Subscription Checkout

**Route:** `routes.py:~1503` — `buyer_pro_checkout`

```
checkout_operation_id = str(uuid.uuid4())
op = get_or_create_checkout_operation(checkout_operation_id=proposed_operation_id, ...)
idempotency_key = f"muju_checkout:{checkout_operation_id}"
result = create_subscription_checkout_session(price_id=..., idempotency_key=idempotency_key)
```

**Stripe SDK call:** `stripe_service.py:125` — `client.checkout.sessions.create({...}, **create_kwargs)`

**✅ BEHAVIORAL TEST PROOF:** `test_final_payment_hardening.py::TestStripeCheckoutIdempotency::test_buyer_pro_subscription_checkout_receives_idempBency_key`

#### Path 3: Supplier Membership Checkout

**Route:** `routes.py:~1719` — `supplier_membership_checkout`

```
checkout_operation_id = str(uuid.uuid4())
op = get_or_create_checkout_operation(checkout_operation_id=proposed_operation_id, ...)
idempotency_key = f"muju_checkout:{checkout_operation_id}"
result = create_subscription_checkout_session(price_id=..., idempotency_key=idempotency_key)
```

**Stripe SDK call:** Same `stripe_service.py:125` — `client.checkout.sessions.create({...}, **create_kwargs)`

**✅ BEHAVIORAL TEST PROOF:** `test_final_payment_hardening.py::TestStripeCheckoutIdempotency::test_supplier_membership_checkout_receives_idempotency_key`

### 3.4 Invoice Idempotency — Verified in Local Code

**`stripe_billing.py:create_invoice()`** (called from `create_invoice_with_durable_operation`):

```
create_kwargs["idempotency_key"] = idempotency_key         # muju_invoice:{op_id}
item_kwargs["idempotency_key"] = f"{idempotency_key}:item"   # muju_invoice:{op_id}:item
finalize_kwargs["idempotency_key"] = f"{idempotency_key}:finalize"  # muju_invoice:{op_id}:finalize

invoice = client.invoices.create(payload, **create_kwargs)
client.invoice_items.create({...}, **item_kwargs)
finalized = client.invoices.finalize_invoice(invoice.id, **finalize_kwargs)
```

**✅ BEHAVIORAL TEST PROOF:** `test_final_payment_hardening.py::TestInvoiceDurableLifecycle::test_create_invoice_passes_idempotency_key_to_stripe` — asserts all three keys reach the Stripe SDK.

On failure, the invoice is voided: `client.invoices.void_invoice(invoice.id)`.

---

## PHASE 4 — TEST QUALITY

### 4.1 `test_final_payment_hardening.py` — 36 tests

| Class | Tests | Type | Uses `inspect.getsource`? |
|-------|-------|------|---------------------------|
| `TestInvoiceDurableLifecycle` | 7 | **BEHAVIORAL** | ❌ NO |
| `TestBuyerProActivationFailClosed` | 2 | **BEHAVIORAL** | ❌ NO |
| `TestStripeCheckoutIdempotency` | 5 | **BEHAVIORAL** | ❌ NO |
| `TestTenantIsolationBehavioral` | 3 | **BEHAVIORAL** | ❌ NO |
| `TestWebhookIdempotencyBehavioral` | 2 | **BEHAVIORAL** | ❌ NO |
| `TestDisclosureIdempotencyBehavioral` | 1 | **BEHAVIORAL** | ❌ NO |
| `TestCommercialModelInvariants` | 8 | **CONSTANT** | ❌ NO |
| `TestConfigCompleteness` | 4 | **STRUCTURAL** | ❌ NO |
| `TestMigrationIntegrity` | 1 | **FILE-SCAN** | ❌ NO |
| `TestBuyerProStateMachine` | 3 | **CONSTANT** | ❌ NO |

**Genuinely behavioral tests:** 20 (the 6 behavioral classes that mock Stripe SDK and assert actual call arguments).

**Tests using `inspect.getsource`:** **0** in `test_final_payment_hardening.py`. (The comment on line 8 says "NO inspect.getsource()" — verified that no `import inspect` or `inspect.getsource` call exists.)

### 4.2 `test_final_hardening.py` — 56 tests

This file **does** use `inspect.getsource` extensively (e.g., lines 31, 39, 48, etc.). These tests verify code structure, NOT runtime behavior. They are valid as implementation-structure tests but **must NOT be counted as behavioral proof.**

**Behavioral tests in this file:** 0 (all are source-inspection or constant-check).

### 4.3 PostgreSQL Integration Tests

`test_postgres_integration.py` contains **34 tests** across **10 classes**, including:

| Class | Tests | Target | Actually Runs Against PostgreSQL? |
|-------|-------|--------|----------------------------------|
| `TestBuyerProConcurrency` | 2 | Concurrent activation | ❌ NOT VERIFIED — requires `TEST_DATABASE_URL` |
| `TestDisclosureConcurrency` | 2 | Last-credit consumption | ❌ NOT VERIFIED — requires `TEST_DATABASE_URL` |
| `TestWebhookReplay` | 2 | Duplicate webhook handling | ❌ NOT VERIFIED — requires `TEST_DATABASE_URL` |
| `TestInvoiceOperationLifecycle` | 4 | Invoice operation state machine | ❌ NOT VERIFIED — requires `TEST_DATABASE_URL` |

**These tests exist in code but have NOT been executed locally** (no `TEST_DATABASE_URL` configured). They ARE executed in CI on `main` (CI Run `34506801688` shows "PostgreSQL integration tests: SUCCESS" and "Verify integration tests were not skipped: SUCCESS"). However, CI runs against `main` HEAD, not the hardening branch.

---

## PHASE 5 — CI PROOF

### 5.1 CI for payment-hardening commits

| Commit | CI Run ID | Conclusion |
|--------|-----------|------------|
| `a582ab3` | **NONE** | ⚠️ Commit does not exist on GitHub |
| `1ca29e6` | **NONE** | ⚠️ Commit does not exist on GitHub |

**There is NO completed GitHub Actions run for either hardening commit.** The branch `feat/payment-forensic-hardening` has never been pushed to GitHub, so CI has never been triggered for it.

### 5.2 CI for `main` HEAD

| Commit | CI Run ID | Workflow | Conclusion |
|--------|-----------|----------|------------|
| `a9b8832` | `34506801688` | CI — Test Gate | ✅ SUCCESS |
| `a9b8832` | `34506835408` | Hostinger VPS deploy | ✅ SUCCESS |
| `a9b8832` | `34506801716` | Localization QA | ✅ SUCCESS |

CI for `main` includes: migration verification ✅, backend tests ✅, PostgreSQL integration ✅ (verified not skipped ✅), frontend tests + typecheck + build ✅, deploy gate ✅.

**But this proves NOTHING about the hardening commits.** The hardening commits are 9 commits ahead of `main` HEAD.

---

## PHASE 6 — MIGRATION

### `20260921000000_add_fail_invoice_operation.sql`

**Verified in local repository at commit `a582ab3`:**

| Property | Value |
|----------|-------|
| **`fail_invoice_operation` signature** | `(p_invoice_operation_id UUID, p_reason TEXT DEFAULT NULL) RETURNS JSONB` |
| **`fail_invoice_operation` language** | `PLPGSQL` |
| **`fail_invoice_operation` security** | `SECURITY DEFINER`, `SET search_path = public` ✅ |
| **`fail_invoice_operation` permissions** | `REVOKE ALL FROM PUBLIC; GRANT EXECUTE TO service_role` ✅ |
| **`fail_invoice_operation` transition** | Only `pending → failed`. Already-created or already-failed returns with reason. |
| **`get_invoice_operation_by_id` signature** | `(p_invoice_operation_id UUID) RETURNS JSONB` |
| **`get_invoice_operation_by_id` security** | `SECURITY DEFINER`, `SET search_path = public` ✅ |
| **`get_invoice_operation_by_id` permissions** | `REVOKE ALL FROM PUBLIC; GRANT EXECUTE TO service_role` ✅ |
| **Prerequisite check** | Verifies `invoice_operations` table exists before creating functions ✅ |
| **Schema migration record** | `INSERT INTO schema_migrations (id, description) VALUES ('20260921000000', '...') ON CONFLICT (id) DO NOTHING` ✅ |
| **RLS/security implications** | Functions are `SECURITY DEFINER` with `service_role` access only — no public access. No RLS changes. ✅ |
| **Compatibility with existing RPCs** | Uses same `invoice_operations` table. `fail_invoice_operation` only updates `status` column. No conflicts with `atomic_create_invoice_operation` or `complete_invoice_operation`. ✅ |
| **Applied to production?** | ❌ **NOT APPLIED** — migration does not exist on GitHub, not deployed |
| **Applied to staging?** | ❌ **NOT VERIFIED** — no staging PostgreSQL accessible for verification |

---

## PHASE 7 — `name_normalized`

### 7.1 Does `complete_profile_atomic` populate `companies.name_normalized`?

**❌ NO.** The INSERT statement in `20260908000000_atomic_complete_profile.sql:97` explicitly omits `name_normalized` from its column list. Companies created via this path have `name_normalized = NULL`.

### 7.2 All company-creation paths

| Path | Sets `name_normalized`? |
|------|------------------------|
| `complete_profile_atomic` | ❌ NO |
| `atomic_get_or_create_company` | ✅ YES (`lower(trim(p_name))`) |
| Backfill migration `20260913000000` | ✅ YES (one-time `UPDATE SET name_normalized = lower(trim(name))`) |
| No auto-populating trigger exists | ⚠️ No `BEFORE INSERT` trigger on `companies` |

### 7.3 Unique index strategy

A **partial unique index** exists: `companies_name_normalized_uniq ON companies (name_normalized) WHERE name_normalized IS NOT NULL`. This means:
- Rows with `name_normalized = NULL` are **exempt** from uniqueness
- `complete_profile_atomic`-created companies can duplicate names because they're NULL
- The index is compatible with the application's current state but is NOT effective at deduplication while NULLs exist

### 7.4 47 duplicate companies

**UNRESOLVED.** The 47 duplicate "MUJU Smoke Co" companies remain. M5/M6 (consolidation + unique index enforcement) have not been executed and are prohibited.

**Risk:** `atomic_get_or_create_company` cannot find companies created by `complete_profile_atomic` (because they have NULL `name_normalized`), leading to duplicate companies for the same logical name.

---

## PHASE 8 — COMMERCIAL INVARIANTS

### All values verified in `backend/app/services/payments/pricing.py`:

| Invariant | Expected | Actual | Status |
|-----------|----------|--------|--------|
| Buyer Pro Price | $199.00 (19900 cents) | **19900** | ✅ VERIFIED |
| Supplier Membership Price | $299.00 (29900 cents) | **29900** | ✅ VERIFIED |
| Buyer Pro Allowance | 50 annual disclosures | **50** | ✅ VERIFIED |
| Supplier Membership Duration | 365 days | **365** | ✅ VERIFIED |
| Disclosure Fee BPS | 7 (0.07%) | **7** | ✅ VERIFIED |
| Disclosure Min Fee | $5.00 (500 cents) | **500** | ✅ VERIFIED |
| Disclosure Max Fee | $99.00 (9900 cents) | **9900** | ✅ VERIFIED |
| Guarantee Target | 10 opportunities | **10** | ✅ VERIFIED |

**No unauthorized legacy pricing found.** Retired plan codes (`supplier_discovery`, `competitive_rfq`, `managed_procurement`) exist in `RETIRED_PLAN_CODES` frozenset but are not referenced by active code.

**Note:** SQL migrations contain hardcoded schema defaults (e.g., `amount_cents INTEGER DEFAULT 19900`) that match `pricing.py` but are not mechanically linked — a future schema drift risk but not a current violation.

---

## PHASE 9 — RELEASE VERDICT

### VERIFIED (from GitHub code/commits/CI on `main`)

| Item | Evidence |
|------|----------|
| Main HEAD is `a9b8832` | GitHub API + `git rev-parse origin/main` |
| CI green on `main` | Run ID `34506801688`, all 4 jobs SUCCESS |
| PostgreSQL integration tests run on CI | CI step "PostgreSQL integration tests: SUCCESS" + "Verify not skipped: SUCCESS" |
| Stripe checkout accepts `idempotency_key` parameter | `stripe_service.py:24` and `stripe_service.py:86` on `main` |
| Buyer Pro activation is fail-closed | `buyer_subscription.py:314-328` on `main` — raises 503, no fallback |
| Disclosure consumption is fail-closed | `buyer_subscription.py:910` on `main` — raises 503 |
| Commercial model invariants unchanged | `pricing.py` on `main` — all 8 values correct |
| RLS enabled on sensitive tables | Migrations on `main` verified |
| Migration chain has no duplicate timestamps | CI "Migration verification" job passes |
| Webhook claim is fail-closed | `stripe_service.py:claim_webhook_event` on `main` |

### NOT VERIFIED (exists locally but NOT on GitHub)

| Item | Evidence |
|------|----------|
| P2 invoice durable lifecycle fix | Commit `a582ab3` not on GitHub |
| `create_invoice_with_durable_operation` function | GitHub code search: 0 results |
| `fail_invoice_operation` migration | GitHub code search: 0 results |
| `test_final_payment_hardening.py` (36 behavioral tests) | GitHub code search: 0 results |
| `PAYMENT_FINAL_RELEASE_GATE_REPORT.md` | GitHub code search: 0 results |
| CI run for hardening commits | No CI run exists |
| Invoice lifecycle: claim → Stripe → complete | Code exists locally, not on GitHub |
| Invoice idempotency behavioral proof | Tests pass locally (122/122), not CI-verified |
| Checkout idempotency behavioral proof for all 3 paths | Tests pass locally, not CI-verified |
| PostgreSQL integration tests for hardening branch | Not executed — branch not pushed |

### BLOCKERS (prevent production release)

| # | Blocker | Severity | Resolution |
|---|---------|----------|------------|
| 1 | **Hardening commits not on GitHub** | 🔴 CRITICAL | Push `feat/payment-forensic-hardening` to GitHub |
| 2 | **No CI run for hardening commits** | 🔴 CRITICAL | CI must pass on the pushed branch/PR |
| 3 | **Migration `20260921000000` not deployed** | 🔴 CRITICAL | Must be applied to production before invoice lifecycle is active |
| 4 | **`complete_profile_atomic` doesn't set `name_normalized`** | 🟡 HIGH | Either fix the RPC or execute M5/M6 |
| 5 | **47 duplicate companies unresolved** | 🟡 HIGH | M5/M6 consolidation required |

### NON-BLOCKING FOLLOW-UPS

| Item | Priority | Notes |
|------|----------|-------|
| Full PostgreSQL concurrency proof (local) | Medium | Requires `TEST_DATABASE_URL`; CI proves it for `main` but not for hardening branch |
| Stripe test mode verification | Low | Behavioral mocks are sufficient for logic proof |
| Schema drift risk (hardcoded SQL defaults) | Low | Values match `pricing.py` but not mechanically linked |
| `test_final_hardening.py` uses `inspect.getsource` | Low | 56 structural tests should be migrated to behavioral pattern |
| `complete_invoice_operation` best-effort logging | Low | Reconciliation gap is logged; manual intervention may be needed |

---

## FINAL VERDICT

# RELEASE GATE CONDITIONAL

The payment-hardening code is **architecturally correct** and **locally verified** (122/122 hardening tests pass), but it **does not exist on GitHub** and has **no CI proof**. The previous "RELEASE GATE PASS" conclusion was premature — it was based on local-only evidence without GitHub verification.

**Conditions for RELEASE GATE PASS:**

1. Push `feat/payment-forensic-hardening` to GitHub
2. Open a PR against `main`
3. CI — Test Gate must pass (all 4 jobs: migration, backend, PostgreSQL integration, frontend)
4. Verify PostgreSQL integration tests pass against the hardening branch
5. Deploy migration `20260921000000` to production
6. Make M5/M6 decision for company consolidation

---

## 15 REQUIRED OUTPUTS

| # | Output | Value |
|---|--------|-------|
| 1 | **Current GitHub main SHA** | `a9b88323a120d9fb2502d289e596f58fd1d3531a` |
| 2 | **Payment-hardening branch name** | `feat/payment-forensic-hardening` (local only, NOT on GitHub) |
| 3 | **Payment-hardening FULL SHA** | `a582ab3c28697aa2edc466a9be5b5e2a04418b53` |
| 4 | **Parent SHA** | `17aadee7b7575beccece6c2975dd7e6c1eacb0ff` |
| 5 | **Exact files changed** | 19 files: `billing_routes.py` (+30/-4), `stripe_billing.py` (+321/0), `test_final_payment_hardening.py` (NEW +755), `test_postgres_integration.py` (+651/0), `20260921000000_add_fail_invoice_operation.sql` (NEW +120), 14 other files (mode changes/minor updates) |
| 6 | **Actual CI run ID** | **NONE** — no CI run exists for the hardening commits |
| 7 | **CI conclusion** | **N/A** — commits not on GitHub, CI never triggered |
| 8 | **PostgreSQL integration result** | **NOT EXECUTED** for hardening branch; passes on `main` (Run ID `34506801688`) |
| 9 | **Invoice lifecycle result** | **VERIFIED locally** — full claim→Stripe→complete/fail lifecycle with behavioral tests; **NOT on GitHub** |
| 10 | **Checkout idempotency result** | **VERIFIED locally** — all 3 paths pass `idempotency_key` to `checkout.sessions.create` with behavioral proof; **also on `main`** for the parameter plumbing (P1-A fix was already deployed) |
| 11 | **Buyer Pro fail-closed result** | **VERIFIED on `main`** — `atomic_activate_buyer_pro` failure raises 503, no fallback. Confirmed in code at `buyer_subscription.py:314-328`. |
| 12 | **`name_normalized` result** | **INCONSISTENT** — `complete_profile_atomic` does NOT set `name_normalized`. `atomic_get_or_create_company` depends on it. Partial unique index exists but NULLs are exempt. 47 duplicates unresolved. |
| 13 | **M5/M6 status** | **NOT EXECUTED** — prohibited by constraints. Company consolidation and unique index enforcement not performed. |
| 14 | **Final release verdict** | **RELEASE GATE CONDITIONAL** — code is correct but not on GitHub, no CI proof, migration not deployed |
| 15 | **Exact safest next action** | Push `feat/payment-forensic-hardening` to GitHub as a PR against `main`, then verify CI passes (all 4 jobs including PostgreSQL integration), then deploy migration `20260921000000` to production, then make M5/M6 decision. |
