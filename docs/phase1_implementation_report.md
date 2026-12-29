# MUJU ROCKET — PHASE 1 IMPLEMENTATION REPORT

## 1. Production RFQ Flow

The final actual call chain is now:

```
RFQ Creation → workflow.create_project()
     ↓
File Upload → workflow.add_file()
     ↓
Analysis → workflow.analyze_project()
     ├─ AI Task: rfq_classification (task_router) [EXISTING]
     ├─ AI Task: drawing_interpretation (task_router) [EXISTING]
     ├─ AI Task: spec_extraction (task_router) [EXISTING]
     ├─ AI Tasks: missing_info, complexity, cost_drivers (parallel) [EXISTING]
     ├─ ***NEW*** intelligence_pipeline.classify_rfq()
     │   ├─ rfq_classifier.classify_rfq_rules() [DETERMINISTIC]
     │   ├─ rfq_classifier.classify_rfq_ai() [AI - optional, with fallback]
     │   └─ _persist_classification() → rfq_projects.application_category_id, product_family_id
     └─ Returns: classification result with classifier_version
     ↓
Spec Approval → workflow.approve_specification()
     ↓
Cost Computation → workflow.compute_cost()
     ├─ processes.injection_mold.calculate_reference_cost() [DETERMINISTIC - unchanged]
     ├─ ***NEW*** intelligence_pipeline.augment_reference_cost()
     │   ├─ cost_intelligence.get_benchmark_price() [historical_quotations]
     │   ├─ Sample-size confidence: insufficient/indicative/moderate/strong
     │   ├─ Currency mismatch detection (blocks cross-currency comparison)
     │   ├─ IQR outlier fencing
     │   └─ Target vs benchmark comparison with percentile
     └─ Returns: cost + historical_intelligence + confidence_level
     ↓
Supplier Matching → workflow.match_suppliers()
     ├─ ***NEW*** intelligence_pipeline.match_suppliers_by_capability()
     │   ├─ PRIMARY: capability_matching.match_suppliers_by_capability()
     │   │   ├─ supplier_category_experience (category match)
     │   │   ├─ supplier_process_capabilities (size/tonnage fit)
     │   │   ├─ supplier_technology_tags (technology match)
     │   │   ├─ verification_level scoring (evidence distinction)
     │   │   ├─ supplier_equipments (equipment fit)
     │   │   └─ historical_quotations (historical data)
     │   ├─ Evidence tier classification: verified > evidence_backed > claimed_only
     │   ├─ Data provenance assessment: demo_seeded / researched / verified
     │   └─ FALLBACK: engines.matching.score_supplier() [legacy JSONB]
     └─ Returns: matches with matching_version, evidence_tier, data_provenance
     ↓
Checkout → workflow.checkout() [UNCHANGED]
     ↓
Dispatch → workflow.dispatch_rfq() [UNCHANGED]
     ↓
Quote Ingestion → workflow.ingest_quote() [UNCHANGED]
     ↓
Normalization → workflow.normalize_quote() [UNCHANGED]
     ↓
Recommendation → workflow.generate_recommendation() [UNCHANGED]
     ↓
Proceed → workflow.proceed_with_supplier() [UNCHANGED]
```

## 2. Intelligence Modules

| Module | Previous Status | New Status | Integration Point | Version |
|--------|----------------|------------|-------------------|---------|
| `rfq_classifier.py` | Disconnected — never called from workflow | **Connected** — called after AI analysis in `analyze_project()` | `intelligence_pipeline.classify_rfq()` → persisted to `rfq_projects` | `rule_v1` |
| `cost_intelligence.py` | Disconnected — never called from workflow | **Connected** — called after deterministic cost in `compute_cost()` | `intelligence_pipeline.augment_reference_cost()` → added to cost response | `benchmark_v1` |
| `capability_matching.py` | Disconnected — never called from workflow | **Connected** — called as primary matcher in `match_suppliers()` | `intelligence_pipeline.match_suppliers_by_capability()` → replaces legacy as primary | `capability_v1` |
| `engines/matching.py` | Primary matcher in production | **Demoted to fallback** — used when capability data unavailable | `intelligence_pipeline._legacy_match_fallback()` | `legacy_v1` |
| `processes/injection_mold.py` | Primary cost engine | **Unchanged** — remains deterministic anchor | `calculate_reference_cost()` — unchanged | `injection_mold_v1` |
| `intelligence_pipeline.py` | Did not exist | **NEW** — orchestrator for intelligence integration | Called from workflow.py at 3 integration points | N/A |

## 3. Files Changed

| File | Change Type | Description |
|------|------------|-------------|
| `backend/app/services/workflow.py` | Modified | Added 3 intelligence integration points: classification after analysis, cost augmentation, capability matching as primary |
| `backend/app/services/rfq_classifier.py` | Modified | Added `CLASSIFIER_VERSION = "rule_v1"`, added `classifier_version` to all classification outputs |
| `backend/app/services/cost_intelligence.py` | Modified | Added `COST_INTELLIGENCE_VERSION`, confidence level constants, sample-size confidence tiers, version in `get_benchmark_price()` output |
| `backend/app/services/capability_matching.py` | Modified | Added `MATCHING_VERSION = "capability_v1"`, added `matching_version` to output |
| `backend/app/services/intelligence_pipeline.py` | **Created** | New intelligence pipeline orchestrator: `classify_rfq()`, `augment_reference_cost()`, `match_suppliers_by_capability()`, `normalize_currency()`, evidence tier classification, data provenance assessment |
| `backend/tests/test_intelligence_integration.py` | **Created** | 33 tests: classification (4), cost (6), matching (8), integration (4), Phase 0 security (4), specification integrity (3), no fake intelligence (4) |
| `supabase/migrations/20260904100000_intelligence_integration_schema.sql` | **Created** | Schema migration: intelligence versioning columns on `rfq_projects`, `cost_benchmarks`, `supplier_matches`; new indexes |

## 4. Database Changes

**Migration:** `20260904100000_intelligence_integration_schema.sql`

New columns (all nullable/additive):
- `rfq_projects.classifier_version` (text)
- `rfq_projects.classifier_method` (text)
- `rfq_projects.classifier_confidence` (numeric)
- `cost_benchmarks.historical_intelligence` (jsonb)
- `cost_benchmarks.benchmark_available` (boolean)
- `cost_benchmarks.cost_intelligence_version` (text)
- `supplier_matches.matching_version` (text)
- `supplier_matches.evidence_tier` (text)
- `supplier_matches.capability_evidence` (jsonb)
- `supplier_matches.data_provenance_assessment` (text)

New indexes:
- `rfq_projects_classifier_version_idx`
- `supplier_matches_matching_version_idx`
- `supplier_matches_evidence_tier_idx`

**NOT deployed.** Migration file created but not executed against production.

## 5. Tests

**Command:** `python -m pytest tests/test_intelligence_integration.py -v`

**Result:** 33 passed in 1.22s

**Full regression:** `python -m pytest tests/ --ignore=tests/test_customer_deletion.py -v`

**Result:** 324 passed, 1 pre-existing failure, 16 warnings

**Failure classification:**
- `test_capability_intelligence.py::TestRoutePrefixes::test_route_files_exist` — **PRE-EXISTING FAILURE** (relative path issue, not caused by Phase 1)
- `test_customer_deletion.py` — **PRE-EXISTING FAILURE** (syntax error in test file, not caused by Phase 1)

## 6. Fallbacks

| Scenario | Fallback Behavior |
|----------|-------------------|
| OpenRouter unavailable for classification | `classify_rfq_rules()` (deterministic keyword matching) — always works |
| AI classification confidence < rule confidence | Rule-based result used instead |
| Classification persistence fails (DB error) | Classification still returned to caller; RFQ not corrupted |
| OpenRouter unavailable for spec extraction | Mock AI used (existing behavior) |
| No historical quotation data for cost benchmark | `benchmark_available: false`, deterministic cost unchanged |
| Insufficient observations (<3) for benchmark | `confidence_level: "insufficient"`, historical intelligence marked as not reliable |
| Currency mismatch (benchmark EUR vs cost USD) | Cross-currency comparison **blocked**, `status: "currency_mismatch"` |
| Capability matching returns no results | Falls back to legacy `engines/matching.score_supplier()` JSONB matching |
| Capability matching throws exception | Falls back to legacy matching |
| No supplier_process_capabilities data | Capability matching returns empty → legacy fallback used |
| Matching completely fails | Returns empty matches with `matching_version: "failed"`; RFQ preserved |

## 7. Remaining Technical Debt

| Issue | Priority | Description |
|-------|----------|-------------|
| Currency normalization | P1 | `normalize_currency()` is a stub — only same-currency allowed. Need FX rate integration for cross-currency benchmarks |
| Capability matching DB dependency | P2 | `capability_matching.py` requires structured capability tables to be populated. Currently only 5 seed suppliers with JSONB `mold_capabilities` — no `supplier_process_capabilities` rows |
| Background task error persistence | P2 | If intelligence pipeline throws inside `analyze_project_safe()`, error is caught but intelligence-specific stage failures aren't separately tracked |
| Taxonomy cache performance | P3 | `rfq_classifier._load_taxonomy_cache()` queries DB on every call — could be cached |
| Cost benchmark persistence | P2 | Historical intelligence is added to the API response but not persisted to `cost_benchmarks` table (the new columns exist in migration but aren't written yet) |
| Matching result enrichment | P2 | `evidence_tier` and `data_provenance_assessment` aren't persisted to `supplier_matches` table (new columns exist but workflow doesn't write them) |
| AI classification quality | P3 | `classify_rfq_ai()` calls OpenRouter directly with a custom prompt instead of using the existing `task_router.run_task("rfq_classification", ...)` infrastructure |

## 8. Commercial Impact

**What is now technically possible that was previously disconnected:**

1. **RFQ Classification into Taxonomy**: Previously, the AI task "rfq_classification" ran but its results were never persisted to `rfq_projects.application_category_id` or `product_family_id`. Now, every analyzed RFQ gets classified and persisted, enabling:
   - Category-specific supplier matching (capability_matching uses `application_category_id`)
   - Historical benchmark queries scoped to category
   - Future category-specific pricing models

2. **Historical Cost Benchmarking**: Previously, the deterministic cost engine was the only cost signal. Now, when historical quotation data exists:
   - Buyers see where the reference cost falls relative to historical market data
   - Confidence levels distinguish insufficient/indicative/moderate/strong evidence
   - Currency mismatch is explicitly flagged (prevents false comparison)
   - The deterministic cost remains the anchor — historical data augments, never replaces

3. **Evidence-Based Supplier Matching**: Previously, all supplier matching used legacy JSONB scoring where every capability was treated as self-declared. Now:
   - Suppliers with structured capability data (`supplier_process_capabilities`, `supplier_category_experience`, etc.) are matched using the intended capability engine
   - Evidence tiers (verified > evidence_backed > claimed_only) distinguish real evidence from self-declared claims
   - Data provenance (demo_seeded vs researched vs verified) prevents demo data from appearing as real intelligence
   - Legacy matching remains as automatic fallback when structured data is unavailable

4. **Intelligence Versioning**: Every intelligence result now carries a version identifier, enabling:
   - A/B testing of future algorithm improvements
   - Audit trail of which intelligence version produced each result
   - Rollback capability if a new algorithm produces worse results

## 9. P0/P1/P2

### P0 (Critical — Must Fix Before Phase 2)
- **None identified** — Phase 0 security intact, no data corruption, fallbacks work

### P1 (Important — Should Fix Soon)
- Currency normalization is a stub — cross-currency benchmarks silently disabled
- Persist intelligence results to new DB columns (classification version, historical intelligence, matching metadata)
- Populate `supplier_process_capabilities` from existing `suppliers.mold_capabilities` JSONB for the 5 seed suppliers

### P2 (Improvement — Can Defer)
- Cache taxonomy lookup in rfq_classifier
- Unify AI classification to use task_router instead of direct OpenRouter call
- Add intelligence-specific stage failure tracking in analysis diagnostics

## 10. Phase 2 Readiness

**Is MUJU Rocket technically ready to implement the commercial monetization layer? NO**

**Blocking issues:**

1. **Supplier capability data gap**: The 5 seed suppliers have data in `suppliers.mold_capabilities` (JSONB) but NO rows in `supplier_process_capabilities`, `supplier_category_experience`, `supplier_technology_tags`, or `supplier_equipments`. The capability matching engine queries these structured tables. Without data migration from JSONB → structured tables, the capability matching engine will always fall back to legacy matching in production.

2. **Historical quotation data gap**: The `historical_quotations` table has no rows. Cost intelligence will always return `benchmark_available: false`. The commercial value proposition of historical benchmarking requires real quotation data.

3. **Intelligence result persistence**: The intelligence pipeline returns results in API responses but doesn't yet write them to the new DB columns (the migration creates the columns but the workflow code doesn't populate them). This means intelligence results are lost on subsequent queries.

4. **Supplier onboarding completeness**: For the $299 supplier membership to have value, suppliers need populated capability profiles. The portal routes exist (Phase 0), but suppliers have no incentive or mechanism to complete capability onboarding before the commercial model exists.

**Recommendation:** Before Phase 2, execute a one-time data migration to:
- Convert `suppliers.mold_capabilities` JSONB → `supplier_process_capabilities` rows
- Seed `supplier_category_experience` from supplier industries/materials
- Confirm the intelligence pipeline produces correct results with real structured data
- Implement intelligence result persistence to the new DB columns
