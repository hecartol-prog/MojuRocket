# MOJU ROCKET — Engineering Should-Cost Phase 2 Report

## Outcome

The new versioned engineering ledger path is implemented alongside, not in place of, the existing `injection_mold_v2` reference-cost engine. It does not modify historical quotation intelligence, payment/disclosure behavior, or existing `cost_benchmarks` records.

This phase is **not ready for production calculation or Phase 3 approval**: the repository contains no verified factory rate registry or rate-source documents. No manufacturing rates were seeded. The new path therefore returns `INSUFFICIENT DATA` until all applicable component inputs and rates are supplied; present but unapproved rates or inferred inputs produce `PROVISIONAL`, never `CALCULABLE`.

## Architecture and data model

### New modules

- `backend/app/services/engineering_cost_engine.py` — pure, deterministic ledger calculation, component/rate matching, effective-date and regional checks, unit and FX conversion, eligibility, scope-overlap checks, and snapshot hashing.
- `backend/app/services/engineering_cost.py` — rate/FX persistence, project estimate calculation, append-only estimate revisions, idempotency lookup, and latest-estimate retrieval.
- `backend/app/models/engineering_cost.py` — strict request validation for component evidence, rate evidence, FX observations, and all required component categories.
- `backend/app/api/routes.py` — separate routes for engineering estimates, staff rate administration, and dated FX observations.
- `frontend/app/(buyer)/app/projects/[id]/page.tsx` — separate engineering ledger display; existing reference-cost UI remains unchanged.

### Additive migration

`supabase/migrations/20261105000000_engineering_cost_ledger.sql` creates:

- `engineering_rate_registry`: category/item/unit rate, currency, region, evidence type/source/reference/date, effective period, version, approval state/reason, activation, assumptions, and actor/audit timestamps. API-created rates default to `unapproved`; zero rates are rejected. There are no seeded rates.
- `engineering_fx_observations`: dated, sourced, directional FX observations with rate type, source version, observation/retrieval timestamps, and effective period.
- `engineering_cost_estimates`: append-only revisions tied to the RFQ project/company/specification, with eligibility, total, content hash, and immutable JSON calculation snapshot. Unique constraints protect revision order and same-input idempotency.

Rates and FX records are readable only by staff through RLS. Estimate snapshots are readable by the owning company and staff. No authenticated write policy is defined: mutations use service-role-backed routes with explicit staff/admin checks. Estimate FKs use `ON DELETE RESTRICT` so stored snapshots are not silently removed with a project/company.
Database triggers reject updates/deletes of estimate and FX rows, reject rate-content changes (a new rate version must be inserted), and permit only rate approval/activation metadata to change.

Migration impact is additive; existing quotation and cost tables/rows are unchanged. The migration was not applied to any database.

## Ledger rules and calculation

Required categories are explicit and cannot be omitted from an estimate request:

`mold_steel`, `mold_base`, `cnc_machining`, `edm`, `wire_cutting`, `heat_treatment`, `standard_components`, `hot_runner`, `mechanisms`, `cooling_ejection`, `finishing`, `assembly`, `trials_validation`, `inspection_qc`, and `packaging`.

Every category must have one or more engineering entries, or an explicitly evidenced “not applicable” entry. Mold steel, mold base, and CNC machining cannot be marked not applicable. Applicable lines require an explicit quantity, unit, status, explanation, and scope key. Confirmed inputs require an authoritative source reference; AI-derived, assumed, and calculated inputs cannot be marked confirmed.

For each applicable line:

1. Select an active category/item rate whose region, source date, and effective dates apply to the calculation date.
2. Convert only supported explicit unit pairs (g/kg, mm/m, minutes/hours, piece/each/unit). Unsupported conversions are rejected; there is no implicit unit assumption.
3. If the rate currency is not USD, find a dated FX observation effective on the calculation date and retrieved no later than that date. No observation means the line is unpriced and the estimate is `INSUFFICIENT DATA`.
4. Compute `extended_amount = round_half_up(converted_quantity × USD_unit_rate, 0.01)`.
5. Sum the rounded priced line amounts. The total reconciles to the ledger exactly at currency precision.

No manufacturing hours, steel mass, mold construction, mechanism quantity, or operation scope is inferred from drawings or RFQ fields. Engineering quantities must be explicitly provided and sourced. Components can declare `scope_keys`; duplicate keys are rejected to prevent declared overlapping scope (for example, mold-base steel, a complete hot-runner set versus its subcomponents, or trial adjustment labor). The new engine has no legacy complexity/material/destination multiplier, so those factors cannot duplicate ledger items.

No freight, insurance, tax, import duty, destination charges, or commercial margin is included. USD is the initial total currency. Foreign-currency rate conversion requires a traceable FX observation; no fixed FX rate exists.

## API and compatibility

- `GET /projects/{project_id}/engineering-cost` — requires active-buyer authorization, verifies project/company ownership, and returns the latest estimate without exposing rate source snapshots to buyers.
- `POST /admin/projects/{project_id}/engineering-cost` — staff-only; requires an approved specification and persists a new revision or returns the identical existing revision for the same snapshot.
- `GET /admin/engineering-rates` — administrator-only.
- `POST /admin/engineering-rates` — administrator-only; creates a new, unapproved evidence-backed rate record.
- `POST /admin/engineering-rates/{rate_id}/approve` — administrator-only approval action with actor and timestamp.
- `POST /admin/engineering-fx-observations` — administrator-only insertion of a dated observation.

The existing `POST /projects/{project_id}/cost`, v2 engine, `cost_benchmarks` writes, and `cost_intelligence.py` integration were not changed. The new UI labels the ledger as a separate engineering estimate, displays eligibility, reasons, revision, line items, and total when available.

The previously observed `rfq_cost_estimates` code/migration discrepancy remains unresolved. No payment, disclosure, or supplier-opportunity behavior was changed; the mismatch still needs separate live-schema verification.

## Verification

Executed:

- `python -m pytest tests/test_engineering_cost_ledger.py -q` — **38 passed**.
- `python -m pytest tests/test_cost_engine_v2.py tests/test_intelligence_integration.py -q` — **81 passed**.
- `python -m compileall -q app tests` — **passed**.
- `python scripts/verify_migrations.py --structural-only` — **45 migration files structurally passed**; migration execution was **not verified**.
- `python -m pytest tests/ -q --ignore=tests/test_customer_deletion.py` — **1,214 passed, 4 failed, 73 skipped**. All four failures are migration-check tests in `test_phase2_final_blockers.py` that spawn `python3`, which resolves to the Microsoft Store alias on this Windows machine (exit 9009). Running the migration verifier directly with `python` passed structurally.

Blocked/unexecuted:

- Frontend TypeScript validation — **blocked** because `frontend/node_modules/.bin/tsc.cmd` is absent. Dependencies were not installed because no manifest changed.
- Database migration replay/RLS runtime tests — **not executed**; no test database/DSN was configured.
- Production deployment and production data access — intentionally not performed.

Test rate/FX values in `backend/tests/test_engineering_cost_ledger.py` are explicitly synthetic test fixtures, not manufacturing evidence, and are not present in the rate registry migration.

## Acceptance evidence and remaining gaps

| Criterion | Status |
|---|---|
| Separate versioned engine; legacy v2 retained | Implemented |
| Itemized component framework and exact ledger reconciliation | Implemented; verified with synthetic arithmetic fixtures only |
| Source/effective date/region/version/approval for rates | Implemented in schema and API |
| No unverified rate silently becomes confirmed | Implemented; yields `PROVISIONAL` or `INSUFFICIENT DATA` |
| Reproducible snapshots, hashes, revisions, same-input idempotency | Implemented; unit-tested with mocked persistence |
| Explicit missing inputs/rates and eligibility | Implemented |
| Dated FX conversion | Implemented; unit-tested in both date selection and missing-observation behavior |
| Double-count scope checks | Implemented for explicitly declared scope keys; engineering review still required to define the production scope-key catalog |
| Existing v2 and historical intelligence compatibility | Regression tests passed; the old paths were not modified |
| Realistic, evidence-backed mold example with actual rates | **Not demonstrated** — no verified source rates or engineering quantities were supplied |
| Migration replay and live RLS authorization | **Not verified** — no test database |
| Phase 3 readiness | **NO** — requires verified rates, input evidence, an engineering review, and database migration/RLS validation |

### Remaining defect/risk register

1. **Blocking — rate evidence absent:** obtain rate sheets/invoices/machine rate cards and authoritative rates by region, category, item, unit, and effective period; review and approve them through the admin flow.
2. **Blocking — engineering driver data absent:** define approved engineering worksheets/inputs for steel weights, machining/EDM/wire hours, component counts, mechanisms, trials, inspection, and packaging. Drawings alone must not auto-fill hidden manufacturing scope.
3. **High — scope catalog not yet governed:** standardize scope keys and overlap rules with manufacturing engineering before treating double-count prevention as complete.
4. **High — database runtime unverified:** replay the additive migration in a disposable test database, then execute RLS, ownership, revision, and service-role authorization integration tests.
5. **Medium — administrator UX absent:** rates and FX can be managed through API routes, but there is no dedicated admin UI for evidence review, version comparison, or approval history.
6. **Medium — buyer labels are currently English-only:** localize the new engineering ledger UI before enabling it for all locales.
7. **Existing unrelated discrepancy:** `rfq_cost_estimates` references remain in other code paths without a matching checked-in migration; investigate against live schema before changing those payment/disclosure paths.

## Phase 3 recommendation

Do not begin historical quotation normalization yet. First load and independently verify real factory engineering rates, define the engineering-input worksheet and scope-key taxonomy, replay this migration in a test database, and have a mold engineer review a populated case. Reassess the Phase 2 acceptance table only after those evidence gates are met.
