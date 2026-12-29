# MOJU ROCKET — Phase 2.1 Validation and Hardening

**Review date:** 2026-11-05  
**Disposition:** **NOT APPROVED for production; Phase 2.1 is not complete.** The code-level gaps addressed here are implemented and covered by tests, but no PostgreSQL/Supabase runtime was available. Rate evidence and engineer-role/scope governance also remain open. No Phase 3 work, production deployment, or manufacturing-rate seeding was performed.

## 1. Code-level audit

The review covered the actual engine, persistence service, request models, API endpoints, both migrations, buyer UI, and ledger tests.

| Surface | Implementation examined | Phase 2.1 result |
|---|---|---|
| Formula and eligibility | `backend/app/services/engineering_cost_engine.py`: `calculate_engineering_estimate`, `_select_rate`, `_fx_conversion`, `_quantity_in_rate_unit`, `validate_rate_payload` | Decimal calculations now run in a fixed precision/rounding context. The snapshot states the formula, rounding, selection and unit-conversion policy. Missing data prevents a total; unapproved rates/inferred inputs and missing build identity cannot be `CALCULABLE`. |
| Inputs and provenance | `backend/app/models/engineering_cost.py`: `EngineeringComponentInput`, `EngineeringCostRequest`, `EngineeringRateIn`, `EngineeringFxObservationIn`; `backend/app/api/routes.py`: `calculate_engineering_cost` | Strict request models reject extra fields and require each category to be represented. Confirmed API inputs are stamped with the authenticated staff ID and UTC confirmation time in the stored input snapshot. This is an auditable staff attestation, not proof of a separately governed engineering role. |
| Persistence and revisions | `backend/app/services/engineering_cost.py`: `calculate_for_project`, `approve_rate`, `rate_history`, `latest_for_project` | Estimate creation now uses a database RPC that locks the project row, returns an existing same-hash revision, and allocates the next revision atomically. The Python concurrency tests use a locked fake and do **not** substitute for database concurrency evidence. |
| Authorization and buyer response | `backend/app/api/routes.py`: `get_engineering_cost`, `calculate_engineering_cost`, rate administration/history routes; `backend/app/services/workflow.py`: `get_project`; `backend/app/db/client.py`: `get_supabase`, `rpc_call` | Routes use active-buyer/staff dependencies; administrative rate and FX endpoints additionally check `is_admin`. Project access uses `workflow.get_project` company ownership checks. The buyer serializer now strips specification, provenance, source references, and raw engineering inputs from the stored staff snapshot. Database-backed authorization is unverified. |
| Database | `supabase/migrations/20261105000000_engineering_cost_ledger.sql`; `supabase/migrations/20261106000000_engineering_cost_hardening.sql` | Additive schema, stricter service-role grants, immutable estimate/FX/rate content triggers, rate approval/activation audit history, and atomic estimate revision RPC are present. No migration was executed against PostgreSQL. |
| Frontend | `frontend/app/(buyer)/app/projects/[id]/page.tsx`: engineering estimate panel | The new panel explicitly distinguishes the engineering estimate from legacy reference cost, supplier quotations, and customer selling prices. Every eligibility state has a caution explaining that the amount is not a factory-confirmed cost. |
| Regression tests | `backend/tests/test_engineering_cost_ledger.py`; `backend/tests/test_phase2_final_blockers.py` | Added ambiguity, snapshot, buyer-data filtering, scope normalization, concurrency/idempotency and calculation-context regression coverage. Migration tests now launch `sys.executable`, not the Windows `python3` alias. |

### Findings addressed

1. **Buyer snapshot overexposure:** the former response removed rate snapshots but retained the full specification, engineering inputs and source provenance. `_buyer_safe_engineering_snapshot` now returns only a reviewed field allowlist and removes those private data groups.
2. **Ambiguous rate selection:** ties at the best region/effective/source-date rank previously depended on input list order. `_select_rate` now rejects equal-priority competing records with an explicit ambiguity error; it never chooses arbitrarily.
3. **Ambiguous FX selection:** equal effective/retrieval timestamps now fail explicitly. Retrieval timestamps are parsed as timezone-aware UTC instants and observations retrieved after the calculation date are excluded.
4. **Snapshot gaps:** snapshots now preserve matched rate evidence even when rejected or blocked by missing FX, approval state and actor/reason, exact FX observation time and values, engineering input provenance, engine/rules/config versions, calculation date, USD rounding policy, calculation formula/selection policy, eligibility, itemized ledger, assumptions and exclusions. These values participate in the content hash except the snapshot creation timestamp.
5. **Calculation reproducibility:** Decimal precision is fixed at 28 with `ROUND_HALF_UP`; per-line and total rounding are explicit. Estimates with an unknown build identifier are `PROVISIONAL`, not `CALCULABLE`.
6. **Concurrent revisions:** the new `persist_engineering_cost_estimate_atomic(jsonb)` RPC locks the owning RFQ project, checks same-hash idempotency, validates company ownership, and allocates a unique next revision within that lock.
7. **Approval/activation audit:** `engineering_rate_change_audit` records initial creation and changes to approval metadata or activation, including before/after state and actor. The admin-only history endpoint retrieves the log. Rate content still requires a new version.
8. **Service-role overgrant:** the original ledger migration now grants only the required select/insert/update operations, not `TRUNCATE`/delete on immutable records. The new audit table is read-only to the service role through this API.
9. **Windows subprocess failures:** the four migration verifier tests in `test_phase2_final_blockers.py` now use `sys.executable`, preserving the same verifier arguments and assertions.
10. **UI status ambiguity:** the new estimate panel warns that `CALCULABLE` means calculation rules were met, not that a factory confirmed its cost. Provisional and insufficient-data states have explicit warnings and the legacy reference estimate remains separate.
11. **Snapshot/row consistency:** a database insert trigger rejects estimates whose persisted `content_hash` or `calculation_config_version` disagrees with the immutable JSON snapshot.

## 2. Snapshot completeness and reproducibility

| Required evidence | Persisted representation | Assessment |
|---|---|---|
| Exact engineering inputs and provenance | `calculation_snapshot.engineering_inputs`, including original source type/reference/page, explanation, scope keys, status, plus API-stamped `input_confirmed_by` / `input_confirmed_at` | Present for API-created estimates. An engineer-specific role is not yet defined. |
| Exact rate IDs, values and versions | `rate_snapshots` and ledger rate IDs/version/source values | Present for every matched rate, including rejected or missing-FX cases. |
| Approval state at calculation time | Rate snapshot approval state, approver, time and reason; ledger approval state | Present and content-hashed. Later approval creates a distinct content hash/revision; old snapshots are append-only. |
| FX observations | ID, currency pair, direction, value, effective dates, source/version, observation/retrieval timestamps, conversion factor | Present when FX is used; included in the hash. |
| Engine, formula/configuration | Engine name/version, rules version, `calculation_config_version`, formula and unit/rate/FX selection policy | Present in snapshot; config version is also stored on the estimate row. Code changes must bump the corresponding version. |
| Currency and rounding | USD base currency, precision 28, `ROUND_HALF_UP`, 0.01 line quantum, round-each-line-then-sum rule | Explicit and applied in a local Decimal context. |
| Date, eligibility and reasons | Calculation date, status, eligibility reasons and missing-data list | Present and hashed. |
| Itemized ledger | Quantity, rate-unit quantity/unit, converted unit rate, extended amount, status, source/provenance, scope and explanation | Present; total is the sum of rounded priced lines. |
| Assumptions and exclusions | Rate assumptions, input explanations, and engine exclusion list | Present. No commercial margin, freight, tax, duty or destination cost is added. |
| Source/build identity | Git SHA, application version and build time | Present, but a missing/placeholder Git SHA now forces `PROVISIONAL`. Production build pipelines must supply a stable SHA. |

The saved estimate rows and FX observations are protected by update/delete triggers; rate content changes are prohibited and must use a new version. Rate approval/activation metadata can change, but each such change is now written to an immutable audit table. The database-level guarantees remain unverified until migration replay.

## 3. Rate selection, approval, and tie behavior

`_select_rate` accepts only exact category/item matches that are active, match the requested manufacturing region or the global `*` region, have `source_date <= calculation_date`, and have effective dates covering the calculation date. It ranks candidates by:

1. Exact requested region ahead of global `*`.
2. Latest `effective_from`.
3. Latest `source_date`.

If more than one candidate has the same best rank, calculation fails with an ambiguity error. Creation timestamps and lexical version labels are not used to break ties. Operations must deactivate or supersede competing records.

`_fx_conversion` selects an applicable USD/currency pair by latest `effective_date`, then latest valid timezone-aware `retrieved_at`. Equal-ranked observations are rejected. `quote_per_base` direction is preserved; USD-base observations are inverted, foreign-base/USD-quote observations are multiplied. No implicit FX rate is used.

An unapproved/unverified rate can produce only `PROVISIONAL`; a rejected rate produces `INSUFFICIENT DATA`; an approved rate plus confirmed inputs and a known build ID is required for `CALCULABLE`. Inactive, future-effective, expired, wrong-region and future-source-date rates are not eligible. Historical rate rows cannot be deleted, and their calculation-time contents remain in prior estimate snapshots.

## 4. Proposed scope-key taxonomy and overlap controls

Keys below are a **proposal for engineering review**, not an approved production classification. The current model canonicalizes keys to lowercase ASCII and rejects exact duplicate keys across a calculation. It does not understand parent/child relationships, package contents, or engineering operation overlap. A unique key is not evidence that the underlying scope is exclusive.

| Cost category | Proposed key form | Review examples / possible overlap |
|---|---|---|
| Mold steel | `mold.steel.{block\|plate\|insert}.{part_ref}` | Compare with base plate material and steel included in a complete mold-base quote. |
| Mold base | `mold.base.{component_or_set}.{part_ref}` | A complete base set may include plates/material that must not also be priced as loose mold steel. |
| CNC machining | `machining.cnc.{operation}.{part_ref}` | Ensure setup, tool changes, and included machine labor are not counted in a composite hourly package. |
| EDM | `machining.edm.{operation}.{part_ref}` | EDM setup/finishing may overlap CNC or finishing operation scopes. |
| Wire cutting | `machining.wire.{operation}.{part_ref}` | Separate machine time from EDM/CNC bundled rates. |
| Heat treatment | `process.heat_treatment.{part_ref}` | Confirm whether included in steel supplier price or rate. |
| Standard components | `component.standard.{item_code}.{instance_id}` | Do not also price components included in hot-runner or mechanism assembly packages. |
| Hot runner | `hot_runner.assembly.{assembly_id}` **or** `hot_runner.component.{type}.{id}` | Complete set and its manifold/nozzles/controllers must be mutually exclusive by reviewed convention. |
| Mechanisms | `mechanism.{slide\|lifter\|unscrewing\|other}.{id}` | Slides/lifters can also appear as standard components or a complete side-action package. |
| Cooling / ejection | `cooling.{circuit_or_component}.{id}`; `ejection.{component}.{id}` | Ejector pins/cooling fittings may be included in standard-component sets. |
| Finishing | `finishing.{operation}.{part_ref}` | EDM polish, hand fitting and surface finishing may be embedded in machining rates. |
| Assembly | `assembly.{stage}.{assembly_id}` | Avoid charging labor already included in a complete mold or mechanism package. |
| Trials / validation | `trial.{stage}.{iteration_id}` | Separate trial time from mold adjustment/rework, assembly and validation labor. |
| Inspection / QC | `inspection.{stage}.{tool_or_lot_id}` | Establish whether inspection is bundled with trials or supplier overhead. |
| Packaging | `packaging.{package_type}.{shipment_id}` | Confirm whether factory quotation already includes export packaging. |

**Code-prevented:** normalized exact duplicate keys within a component are rejected by `EngineeringComponentInput`; duplicate keys claimed by separate lines are rejected by `calculate_engineering_estimate`. Required categories cannot be silently omitted from the request.  
**Still engineering-controlled:** aliases, parent/child keys, overlapping machining operations, complete-set versus subcomponent pricing, package inclusions, and whether an operation's rate already includes setup/inspection/trials. The proposed taxonomy must be approved and then implemented as enforceable scope rules before production use.

## 5. Migration, database runtime, RLS and authorization evidence

The environment has Supabase CLI **2.109.0**, but no working Docker engine and no `psql`/local PostgreSQL executable. A disposable stack was attempted with `supabase start`; it failed because `//./pipe/docker_engine` is unavailable. Therefore the following were **not executed** against a database: migration replay, table/FK/unique-constraint behavior, trigger behavior, RLS policies, cross-company reads, staff/admin API authorization with persistence, service-role RPC grants, concurrent revision allocation, and repeated-request idempotency. Do not treat SQL review or mocked tests as runtime evidence.

Structural verification did pass for 46 timestamped migration files using `python scripts/verify_migrations.py --structural-only`; the verifier correctly reports execution as **NOT VERIFIED**.

Security design inspected:

- The first migration enables RLS; direct authenticated reads of rates/FX are limited to `private.is_muju_staff()`, while estimates are limited to the owning company or staff.
- Authenticated users receive no mutation policy. Service-role table grants are limited to required operations; immutable rows are guarded against update/delete and service-role `TRUNCATE` is not granted.
- Buyer HTTP retrieval calls `workflow.get_project`, which checks the buyer company, then returns a sanitized snapshot.
- Calculation requires `require_staff` and an approved specification. Rate/FX create, approve, list and history routes additionally require admin status. Those routes use the service-role Supabase client, so their server-side authorization is a critical boundary.
- The atomic persistence RPC is executable only by `service_role`, locks the project row, verifies the estimate company matches the project company, then performs same-hash lookup and revision allocation.

These are source-level conclusions only. RLS and API isolation remain a production blocker until exercised against a disposable migrated Supabase/PostgreSQL database.

## 6. Frontend and terminology

`frontend/app/(buyer)/app/projects/[id]/page.tsx` displays the new estimate separately from the legacy reference-cost estimate. It explicitly says it is not a confirmed factory cost, supplier quotation, or customer selling price. `PROVISIONAL` and `INSUFFICIENT DATA` show explanatory warnings; a `CALCULABLE` badge is accompanied by a notice that it is still an engineering estimate.

The page has no workflow for entering supplier quotations or customer selling prices inside the engineering ledger. These remain different commercial data types and are not represented as ledger costs. The rate-review/approval workflow also has no dedicated admin UI; administration remains API-only. Existing English-only ledger labels need localization before broad multi-locale release.

## 7. Windows migration test repair and verification

The four previous failures were `subprocess.run(["python3", ...])` calls in `backend/tests/test_phase2_final_blockers.py`. On Windows, `python3` resolved to the Microsoft Store alias. Those invocations now use `sys.executable`; no checks or assertions were weakened.

Executed after the repair:

- `python -m pytest tests/ -q --ignore=tests/test_customer_deletion.py` — **1,227 passed, 73 skipped, 0 failed**.
- Focused ledger + legacy cost engine + intelligence integration suite — **128 passed**.
- `python -m compileall -q app tests` — **passed**.
- `python scripts/verify_migrations.py --structural-only` — **46 migrations structurally passed; execution not verified**.
- Frontend `npx tsc --noEmit` — **passed**.
- Frontend `npm test` — **8 test files, 67 tests passed**.
- Targeted ESLint on the changed project page — **0 errors, 1 warning** (`competitive` unused at line 397; outside the Phase 2.1 UI changes).

`npm ci` initially failed due to a network `ECONNRESET`; retrying with `--prefer-offline` succeeded (412 packages installed from the locked dependency set). Neither package manifest nor lockfile was changed. No Playwright/browser E2E suite was run because no backend/database test environment was available.

## 8. Real-data onboarding templates

- [Factory rate import template](./templates/manufacturing_rate_import_template.csv) — blank import header for category, operation/item, unit/rate/currency/region, source evidence, source/effective dates, approval status, version, reviewer, and limitations. API-created rates remain **unapproved** until reviewed. Do not populate with synthetic/illustrative prices.
- [Engineering input worksheet](./templates/engineering_input_worksheet.csv) — blank line-oriented worksheet for steel grade/weight, mold-base specification and price basis, CNC/EDM/wire hours by operation, heat treatment, standard components, hot runner, mechanisms, cooling/ejection, finishing, assembly, trials, inspection, packaging, quantities/units, evidence, scope, and engineer confirmation. Duplicate a row per separately scoped operation/item. Confirm all engineering drivers from authoritative evidence; never infer hours, weight or included scope from drawings without an engineer's signed review.

The CSVs were parsed and checked for consistent column counts; neither contains example prices or pre-populated manufacturing quantities.

## 9. Updated risk register

| Priority | Risk | Evidence / consequence | Required closure |
|---|---|---|---|
| **Blocking** | Database runtime evidence absent | No Docker engine, PostgreSQL executable or database DSN; migration/RLS/trigger/RPC behavior has not been exercised. | Apply both migrations to a disposable database; run schema, trigger, RLS, ownership, authorization, concurrency and idempotency tests before production approval. |
| **Blocking** | No independently verified manufacturing rate registry or populated engineer-reviewed mold case | No actual factory rates or confirmed engineering quantities were supplied; test fixtures are synthetic only. | Obtain and approve source documents and an engineer-reviewed populated case. Do not seed illustrative numbers. |
| **Blocking design decision** | No explicit engineering-authority role or governance model | `require_staff` permits staff calculation; a confirmed input is stamped with the staff actor, but code cannot distinguish a mold engineer from other staff. | Define who may attest engineering quantities/approvals and enforce that role or a governed reviewer workflow. Do not claim engineer authorization until decided and tested. |
| **High** | Scope-key taxonomy is only exact-key uniqueness | Parent/child/package overlap and included operation costs are not recognized by code. | Engineering must approve the proposal above; implement overlap/group rules and adversarial tests before enabling estimates. |
| **High** | Build pipeline may emit `git_sha=unknown` | Such estimates are downgraded to `PROVISIONAL`; they are not reproducible enough for `CALCULABLE`. | Ensure deployed API builds inject immutable Git SHA and verify it in the runtime snapshot. |
| **High** | Migration DDL and service-role boundaries are source-reviewed, not run | SQL parser/database semantics, policies and PostgREST RPC shape remain untested. | Runtime replay and integration suite, including direct authenticated SQL and HTTP boundary tests. |
| **Medium** | Rate and FX administration is API-only | Evidence review/version comparison lacks a purpose-built staff UI. | Build admin UX only after rate governance is approved; preserve audit records. |
| **Medium** | Ledger copy is English-only | Multi-locale buyer UI would show untranslated engineering warnings. | Localize before multi-locale rollout. |

## 10. Phase 2 acceptance matrix

| Acceptance criterion | Phase 2.1 status |
|---|---|
| Preserve existing v2 reference-cost engine and commercial monetization | **Preserved; focused legacy regression passed** |
| Complete code review of engine/models/service/routes/migrations/UI/tests | **Done; findings documented above** |
| Snapshot captures requested evidence, formula/config, date, rounding, eligibility and ledger | **Implemented and unit-tested; database immutability not runtime-verified** |
| Rate and FX selection deterministic; ties never arbitrary | **Implemented and unit-tested** |
| Approval and activation changes are auditable | **Append-only audit schema, trigger, API read route implemented; database behavior unverified** |
| Prevent scope double-counting | **Partial only: canonical exact duplicates blocked; overlapping/package scopes require taxonomy governance** |
| Database migration, RLS, tenant isolation, triggers, RPC concurrency/idempotency | **NOT VERIFIED; production-blocking** |
| Frontend validation and warnings | **TypeScript passed; unit tests passed; targeted lint has one unrelated warning** |
| Windows migration tests fixed and backend suite green | **Passed: 1,227 passed, 73 skipped** |
| Real factory rates and engineering input validation | **NOT READY; no real rates/case; engineering role decision pending** |
| Production readiness / Phase 3 authorization | **NO** |

**Next permitted work:** arrange a disposable database runtime and obtain an engineering owner to approve the authority model and scope taxonomy. Do not begin Phase 3 or deploy until the blocking matrix rows have runtime evidence and the real-data evidence gates are met.
