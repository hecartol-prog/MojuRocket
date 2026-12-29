# MOJU ROCKET — Phase 2.2 Stage 0 and Stage 1 Assessment

**Status:** Stage 0 partially validated; Stage 1 architecture audit and proposal complete.  
**Decision:** Not approved for production. No Phase 2.2 quotation schema, API, or UI has been implemented. Stop here for review.

## Executive summary

The available environment had no Docker daemon, native PostgreSQL service/binaries, configured Git remote, or CI dispatch path. A disposable PGlite 0.5.15 instance (PostgreSQL 18.6 WASM) provided real PostgreSQL-engine behavior, but it is not the application's configured PostgreSQL 17 Supabase runtime.

The complete 46-file timestamped migration chain did **not** replay:

1. Executing a migration file as a batch fails at `20260905000000_phase2_commercial_monetization.sql`: PostgreSQL reports unsafe use of the newly added `membership_status` enum value `inactive` within the same transaction.
2. Executing statements individually (a diagnostic replay mode, not a claim about Supabase CLI transaction semantics) progresses through migration 32 of 46, then fails at statement 10 in migration 33, `20260916000000_renewal_period_idempotency_and_fk_fix.sql`: the unqualified `REVOKE` is ambiguous because `atomic_consume_buyer_pro_disclosure` is overloaded.

Separately, a clean PGlite instance replayed the first 15 migrations and both Phase 2.1 engineering-ledger migrations, with test-only bootstrap definitions for Supabase-managed `auth` and `storage` objects. Actual database assertions passed for the listed RPC, immutability, audit, grants, and RLS behaviors. These results validate PostgreSQL behavior under that bootstrap, **not** Supabase Auth, Storage, PostgREST, configured PostgreSQL 17, API authorization, or database concurrency.

The Stage 1 audit found four legacy quotation stores with different semantics. The new domain should not reuse them as a canonical immutable source: one is mutable normalized output, one is opportunity-versioned but updateable, and one combines quoted, negotiated, and actual-cost observations. No supplier-alias table was found. Existing upload and AI-normalization flows are useful integration references, but their upload failure handling, revision history, provenance, and verification semantics are not suitable as-is for a verified quotation record.

## 1. Stage 0 — Runtime and migration validation

### Runtime and compatibility

| Item | Result |
|---|---|
| Disposable runtime | PGlite 0.5.15, PostgreSQL 18.6 WASM; installed outside the repository. |
| Configured target | `supabase/config.toml` specifies PostgreSQL major version 17. |
| Supabase services | Not available. Test bootstrap supplied `auth.users`, `auth.uid()`, `auth.jwt()`, storage tables, and `storage.foldername`; it did not emulate GoTrue, Supabase Storage API, PostgREST, or service-role HTTP behavior. |
| Extension compatibility | The PGlite replay omitted `CREATE EXTENSION pgcrypto`; the tested migrations relied on `gen_random_uuid()`, available in PostgreSQL 18 core. No claim is made that every extension or Supabase-managed object was validated. |
| Full migration replay | **Failed / blocked**, as detailed below. |
| Phase 2.1 engineering migrations | Both applied after the first 15 timestamped migrations in a separate clean instance with the bootstrap above. |
| Concurrency | **Unverified in a live database.** Existing mocked/unit concurrency coverage is not database concurrency evidence. |

### Migration replay results

| Replay attempt | Actual result |
|---|---|
| Migration files executed as batches | Failed at `20260905000000_phase2_commercial_monetization.sql`. The file adds enum value `inactive` and uses it in a default in the same file execution; PGlite returned `unsafe use of new value "inactive" of enum type membership_status`. |
| Statements executed individually in timestamp order | Applied migrations 1–32 of 46; failed at statement 10 of `20260916000000_renewal_period_idempotency_and_fk_fix.sql`. PostgreSQL returned that `public.atomic_consume_buyer_pro_disclosure` is not unique, because the `REVOKE` at line 209 omits the function argument signature while overloads exist. |
| Phase 2.1-only database replay | First 15 timestamped migrations plus `20261105000000_engineering_cost_ledger.sql` and `20261106000000_engineering_cost_hardening.sql` applied in the isolated PGlite instance. This does not establish that later migrations or the complete chain work. |

Do not silently edit or replay-fix either historical migration. Before remediation, establish whether either migration has already been applied in any shared or deployed environment, then agree on a forward-only corrective migration and the exact supported runner semantics.

### Phase 2.1 runtime assertion results

Assertions were run against the PostgreSQL engine, not mocks. They passed for:

- Atomic estimate creation and revision through `persist_engineering_cost_estimate_atomic(jsonb)`.
- Same-hash idempotency and rejection of project/company mismatch.
- Estimate revision uniqueness and estimate-row immutability.
- Rate creation, approval/activation audit, rate-content immutability, and audit-row immutability.
- FX observation update/delete immutability.
- Service-role grants on the tested RPC/tables.
- Buyer A/B project/company RLS isolation; buyer denial of rate/FX reads; staff rate/FX reads.
- No direct authenticated staff insert into the rate registry.

The harness used test-only records and inserted no manufacturing rates into the repository or a production system. RLS assertions used PostgreSQL roles and test request-claim settings with stubbed auth functions. This is useful RLS-policy execution evidence, but it is not validation of Supabase JWT verification, real `auth.uid()`/JWT claims, Storage access, API dependencies, or service-role key handling. No actual concurrent estimate RPC calls were run.

Foreign-key DDL was applied, but an invalid-reference/constraint-violation assertion was **not separately executed**. The project/company mismatch test exercised RPC validation, not a foreign-key constraint. Revision uniqueness and estimate idempotency were exercised; do not interpret this as a test of every unique constraint in the full migration set.

### Phase 2.1 service integration correction

During the source audit, the Python service called `create_engineering_cost_estimate`, while the hardening migration defines `persist_engineering_cost_estimate_atomic(jsonb)`. The service and its test fake now use the SQL-defined RPC name: [`engineering_cost.py`](../backend/app/services/engineering_cost.py#L160), [`test_engineering_cost_ledger.py`](../backend/tests/test_engineering_cost_ledger.py#L588), and [`20261106000000_engineering_cost_hardening.sql`](../supabase/migrations/20261106000000_engineering_cost_hardening.sql#L183). This is a Phase 2.1 integration correction; it does not change calculation behavior.

### Backend tests executed

| Command/scope | Result |
|---|---|
| Focused engineering-ledger and supplier-authorization tests | **Passed:** 92 passed. |
| Full relevant backend suite: `python -m pytest tests/ -q --ignore=tests/test_customer_deletion.py` | **Passed:** 1,227 passed, 73 skipped. 18 warnings, including short test JWT secrets and Starlette/httpx deprecation. |
| Earlier combined focused run including `test_part8_commercial_transaction.py` | **One test failed, 171 passed.** `test_get_supplier_for_user_enforces_company_id_match` called `asyncio.get_event_loop()` when Python 3.11 had no current loop. The same test passed in the full suite. This is an order-dependent test-harness issue; it was not changed or represented as a product authorization failure. |

The skipped tests were not treated as passing. Frontend tests and TypeScript validation were not run as part of this Stage 0/1 report; no frontend files were changed.

## 2. Stage 1 — Existing quotation architecture

### Existing data stores and evidence semantics

| Object | Verified role and limitation |
|---|---|
| `public.suppliers` | Existing supplier master with `company_name`, `legal_name`, location, capabilities, and verification status. Defined in [`20260818100000_initial_schema.sql`](../supabase/migrations/20260818100000_initial_schema.sql#L144). No supplier alias/identity-normalization table was found. |
| `public.supplier_quotes` | RFQ/project-scoped upload/source row: supplier, company, `storage_path`, filename, raw text/payload, uploader, and creation time. Defined at [`20260818100000_initial_schema.sql`](../supabase/migrations/20260818100000_initial_schema.sql#L224). It has no explicit quotation revision number or content checksum. |
| `public.normalized_quotes` | Structured comparison output, including currency, mold/part price, technical and commercial fields, assumptions, anomalies, review fields, and line items. Defined at [`20260818100000_initial_schema.sql`](../supabase/migrations/20260818100000_initial_schema.sql#L238). `workflow.normalize_quote` updates an existing row for a source quote/scenario rather than preserving immutable normalization revisions ([`workflow.py`](../backend/app/services/workflow.py#L1591)). |
| `public.supplier_quotations` | Supplier/opportunity submissions with a `version`, original and normalized amount/currency fields, and unique `(rfq_opportunity_id, version)` index. Defined in [`20260906000000_part8_opportunity_state_machine.sql`](../supabase/migrations/20260906000000_part8_opportunity_state_machine.sql#L82). Its policies permit staff and supplier-owner updates, so version uniqueness does not itself make rows immutable. |
| `public.historical_quotations` | Historical specification and commercial/outcome table with `quoted_price`, `final_negotiated_price`, and `final_actual_cost` on the same row. Defined in [`20260830000000_capability_intelligence_schema.sql`](../supabase/migrations/20260830000000_capability_intelligence_schema.sql#L391). These are different evidence classes and must not be used interchangeably. |

The existing supplier quote tables are protected by company-or-staff read policies and staff-only write policies in [`20260818100000_initial_schema.sql`](../supabase/migrations/20260818100000_initial_schema.sql#L554). This is a baseline to review, not proof of tenant isolation in Supabase runtime.

### Upload, extraction, normalization, authorization

- Staff-only JSON and file upload routes are [`routes.py`](../backend/app/api/routes.py#L1054) and [`routes.py`](../backend/app/api/routes.py#L1072), both using `require_staff`. Staff/admin dependencies are [`auth.py`](../backend/app/core/auth.py#L521) and [`auth.py`](../backend/app/core/auth.py#L527).
- The quote upload route reads the entire file into memory before calling `workflow.ingest_quote`. The service extracts text, constructs a storage key using the raw filename, and catches any storage exception by setting `storage_path = None` while continuing to insert the quote row ([`workflow.py`](../backend/app/services/workflow.py#L1551)). This can leave a persisted quote with no retrievable original document. It also lacks the shared upload validator used by RFQ uploads.
- The `quote-files` bucket is private and its storage policy is staff-only, defined at [`20260818100000_initial_schema.sql`](../supabase/migrations/20260818100000_initial_schema.sql#L605) and [`20260818100000_initial_schema.sql`](../supabase/migrations/20260818100000_initial_schema.sql#L637). RFQ upload utilities have a random object-key helper and size/type checks ([`uploads.py`](../backend/app/services/uploads.py#L91), [`uploads.py`](../backend/app/services/uploads.py#L128)); quote upload does not use them.
- `parse_quote_text` provides deterministic keyword/regex extraction and assigns heuristic field confidence; unknowns can remain unknown ([`normalization.py`](../backend/app/engines/normalization.py#L164)). AI normalization is invoked from [`workflow.normalize_quote`](../backend/app/services/workflow.py#L1591). `NormalizedQuote` contains `field_confidence`, `original_text_excerpt`, and line-item confidence ([`specs.py`](../backend/app/models/specs.py#L235)), but persisted normalized data is not an immutable, field-level extraction/provenance ledger.
- `_persist` unconditionally sets `reviewed=True` and `reviewed_by=user.id`, including when the row was AI-normalized, and later normalization updates that same row ([`workflow.py`](../backend/app/services/workflow.py#L1617)). The data therefore does not prove a distinct human verification action.
- `quotation_normalization.py` uses fixed in-code currency factors for USD comparison ([`quotation_normalization.py`](../backend/app/services/quotation_normalization.py#L22)). It is not a dated FX-observation ledger and must not be reused to produce traceable historical normalized values.

### Existing frontend integration points

- Staff interface: [`frontend/app/admin/rfqs/[id]/page.tsx`](../frontend/app/admin/rfqs/%5Bid%5D/page.tsx), within the staff-gated admin layout. Admin navigation is centralized in [`frontend/lib/routes.ts`](../frontend/lib/routes.ts), rendered by [`admin-sidebar.tsx`](../frontend/components/admin/admin-sidebar.tsx).
- Buyer project interface: [`frontend/app/(buyer)/app/projects/[id]/page.tsx`](../frontend/app/%28buyer%29/app/projects/%5Bid%5D/page.tsx). Raw supplier quotation documents should not be exposed there by default.
- There is no dedicated factory-quotation intelligence UI today. The recommended first UI is a staff-only quotation queue/detail/revision-review screen, with a contextual link from the existing RFQ detail page. Keep new quotation data out of existing buyer price displays until explicit product and access decisions are approved.

## 3. Proposed additive quotation schema (design only)

Use a new namespace of `factory_quote_*` objects. These tables should not read/write `engineering_rate_registry`, `engineering_cost_estimates`, legacy `cost_benchmarks`, legacy `injection_mold_v2`, or commercial/payment tables. No migration is authorized in this stage.

| Proposed table | Purpose and minimum fields |
|---|---|
| `factory_quotations` | Stable quotation identity: UUID, optional RFQ project/company link, nullable matched `supplier_id`, original supplier name as stated, external quote reference, source channel, created/received timestamps, lifecycle status. Require `company_id` when linked to a buyer project; unlinked historical imports remain staff-only. |
| `factory_quote_documents` | One immutable original per upload: quotation/revision link, private bucket and opaque object key, original filename, MIME, byte size, SHA-256, uploader, upload time, extraction status. Do not put untrusted filenames in object keys. A required checksum and retrievable object are prerequisites for an accepted revision. |
| `factory_quotation_revisions` | Immutable supplier-issued revisions, unique `(quotation_id, revision_number)`: document ID, quote date, received date, original currency and total exactly as quoted, original payment/delivery/warranty/validity terms, source provenance, supersedes link, and revision actor/time. A correction creates a new revision or append-only review event; never overwrite source facts. |
| `factory_quotation_line_items` | One or more source lines per revision: source row/order, original description/text, original quantity/unit/amount/currency, inclusion status, page/region locator, and optional source line reference. Preserve the source amount; do not aggregate into manufacturing cost. |
| `factory_quote_extraction_runs` | Append-only extraction execution: document/revision, parser and model/provider versions, prompt/config version, run time, output hash, status/error, and raw structured output or protected object reference. |
| `factory_quote_extracted_fields` | Field-level observations: extraction run, field key, extracted value, confidence, exact source text/page/coordinates, and method. Preserve multiple observations rather than silently selecting one. |
| `factory_quote_review_events` | Append-only human review: actor, timestamp, decision, field-level accepted/rejected/corrected values, reason, and evidence references. A separate verified snapshot may materialize the accepted values; AI extraction alone never sets a human-verified flag. |
| `factory_quote_normalization_snapshots` | Immutable, versioned technical normalization: source revision and accepted review snapshot, taxonomy/config version, normalized technical fields, included/excluded/unknown scope, assumptions, exceptions, and per-field provenance. No rate or should-cost fields. |
| `factory_quote_supplier_aliases` | Human-confirmed supplier identity aliases linked to `public.suppliers`: normalized alias key, original alias, source, confirming actor/time, active/superseded state. Enforce deterministic uniqueness for active keys and retain unmatched names as candidates; do not auto-merge suppliers based only on fuzzy similarity. |
| `factory_quote_fx_snapshots` | Optional derived-currency observation only: original/target currencies, original amount, FX rate, source/provider and observation ID, observed/effective timestamp, retrieved time, rounding rule, conversion version, converted amount, and actor/status. Keep the original amount immutable. Do not make or approve engineering rates. Prefer a quotation-owned auditable snapshot initially; consider a narrowly scoped FK to the Phase 2.1 FX observation only after that foundation is validated. |
| `factory_quote_benchmark_snapshots` and members | Future-only, immutable dataset snapshot: dataset/config version, eligibility rules, build time, privacy/anonymization review, and explicit source normalization/revision membership. This is not a write path into legacy benchmarks. |

### Required database and evidence controls

1. Apply append-only triggers to source revisions, extracted observations, review events, and normalization/FX snapshots. Superseding, invalidating, or correcting should be represented by new rows/events, not mutation of the evidence.
2. Keep offer price evidence separate from negotiated, awarded, and actual manufacturing spend. If outcome tracking is later authorized, use distinct outcome records with their own source documents, event date, evidence class, and verification status.
3. Use a composite company/project relationship or constraint so a quotation cannot claim a project from one company and a different `company_id`. Use RLS plus staff-only document access; service-role API calls must perform explicit authorization because service role bypasses RLS.
4. Default buyer access to **none** for source documents, extraction payloads, and supplier-specific offers. Any later buyer disclosure requires explicit product approval, disclosure rules, and runtime isolation tests.
5. Upload under opaque UUID keys, enforce byte-size and MIME/signature checks before buffering/extraction, calculate a checksum, and fail closed (or persist a clearly failed upload state) when original storage fails.
6. Normalize original currency only through a dated, versioned, auditable FX snapshot. Unsupported currency or missing observation means “not normalized,” never an implicit factor or USD assumption.
7. Record source-document/revision ID and field provenance in every accepted technical normalization. No quote-derived record may create or approve an engineering rate automatically.

## 4. Proposed API and UI integration (not implemented)

### API

Add a separate staff-only router, for example `/api/v1/admin/factory-quotations`, rather than changing the legacy `/projects/{project_id}/quotes` flow:

- `POST /uploads` — validate and store original document; return a document/quotation draft only after checksum and private-object confirmation.
- `POST /{quotation_id}/revisions` — append a supplier-issued revision and its line items.
- `POST /{revision_id}/extraction-runs` — run extraction and persist model/config versions and field-level evidence.
- `POST /{revision_id}/reviews` — append a staff verification event; no in-place edits.
- `POST /{revision_id}/normalizations` — create an immutable technical snapshot.
- `GET /`, `GET /{quotation_id}`, `GET /{revision_id}` — staff views with explicit company/project filters and no cross-tenant inference.
- `POST /supplier-aliases` — staff-confirmed alias mapping with deterministic uniqueness and audit.

Require staff at every route, admin for alias administration or policy changes, idempotency keys for upload/revision/extraction requests, and explicit company/project authorization. Do not expose service-role credentials or assume RLS protects service-role-backed requests.

### Frontend

Add a staff-only route such as `frontend/app/admin/factory-quotations/` and navigation entry in `frontend/lib/routes.ts`. Provide a queue, source-document viewer, revision history, field evidence/AI confidence, and explicit human accept/correct/reject actions. Link to it from the admin RFQ detail. Clearly label a supplier offer as **factory quotation**, separate from engineering estimate, negotiated/awarded price, actual manufacturing cost, and customer selling price. Do not add a buyer-facing view in this phase.

## 5. Prioritized risks and unresolved decisions

| Priority | Risk / evidence | Required resolution |
|---|---|---|
| Blocker | Full chronological migration replay fails at the enum migration in file-batch mode and at an ambiguous overloaded-function `REVOKE` in statement mode. | Establish migration state and supported runner; approve forward-only fixes; replay all 46 migrations against disposable PostgreSQL 17/Supabase-compatible runtime. |
| Blocker | PGlite does not validate Supabase Auth, Storage, PostgREST, or production service-role authorization. | Obtain a disposable Supabase stack/CI database matching PostgreSQL 17 and execute RLS, storage, route authorization, role grants, and concurrency checks there. |
| High | Quote upload can persist a row after private storage failure, uses a raw filename in the object key, and reads all bytes before validation. | New module must use opaque keys, strict pre-read/stream limits, checksum, and fail-closed storage semantics; decide whether to remediate legacy flow separately. |
| High | AI-normalized rows are marked reviewed and updated in place. | Separate extraction, human review, and immutable normalized snapshots; define accepted reviewer roles. |
| High | Fixed FX factors are not historical observations. | Decide approved FX provider/source, effective-date policy, target currency, and rounding rules; preserve submitted amount and quote currency. |
| High | Historical table combines quote, negotiated, and actual-cost values. | Define evidence-class rules and migration/eligibility policy before any benchmark use; do not reinterpret existing values as actual cost. |
| Medium | Supplier master has names/legal names but no alias resolution. | Decide alias normalization key, duplicate handling, who can confirm identity, and whether unresolved suppliers may be imported. |
| Medium | Existing quotation UI/API operates on mutable legacy records. | Keep the proposed module separate and staff-only; define retention, document access, and buyer disclosure policy before implementation. |
| Medium | A focused test is order-dependent around event-loop setup, although it passes in the full suite. | Stabilize the test runner/test fixture in a separately authorized test-maintenance change; do not treat full-suite pass as proof the isolated invocation is reliable. |

### Decisions needed before Stage 2

1. Which disposable target is authoritative: Supabase CLI stack, hosted isolated Supabase project, or PostgreSQL 17 plus separately tested Supabase Auth/Storage?
2. Should the new module accept only RFQ-linked supplier quotations initially, or also staff-imported historical documents? If historical imports are included, what owner/tenant and retention policy applies?
3. Should buyers ever receive supplier-specific quotations or source documents, or should all quotation intelligence remain staff-only?
4. Which FX source, target reporting currency, as-of-date rule, and rounding policy are acceptable?
5. Who may verify supplier identity aliases and quotation fields, and what evidence threshold qualifies as verified?
6. What storage/extraction size limits and supported file types should be enforced?
7. How should the existing migration blockers be remediated without risking environments where the migrations may already have run?

## 6. Acceptance status

| Requirement | Status |
|---|---|
| Disposable PostgreSQL-compatible runtime found | **Partial:** PGlite works; version/service mismatch with configured Supabase target. |
| All migrations replayed in order | **Failed:** two independently observed blockers; full chain is not validated. |
| Phase 2.1 schema/RPC/RLS behavior exercised against database engine | **Partial pass:** stated assertions passed under bootstrap; not Supabase runtime. |
| Foreign-key violation behavior and every schema constraint | **Unverified:** foreign-key DDL applied; no direct invalid-reference test; only estimate revision uniqueness was asserted. |
| Supabase RLS, buyer isolation, staff/admin API authorization, service-role API behavior | **Unverified** as Supabase runtime behavior. |
| Live database concurrency and API idempotency | **Unverified.** |
| Supplier/storage/auth/quotation architecture audit | **Complete at source level**, with exact objects above. |
| Additive quotation schema and integration proposal | **Complete as design only.** |
| Phase 2.2 Stage 2+, Phase 3, production deployment, rate seeding | **Not started.** |

**Stop point:** Stage 0 is not accepted as production validation. Stage 1 is a proposal only. Await review and approval before any Stage 2 implementation or migration remediation.
