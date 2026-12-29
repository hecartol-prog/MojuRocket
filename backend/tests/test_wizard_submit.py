from unittest.mock import patch

from fastapi.testclient import TestClient

from pydantic import ValidationError

from app.core.auth import CurrentUser, get_current_user
from app.main import app
from app.models.specs import InjectionMoldSpecification, specification_from_payload
from app.services import workflow


WIZARD_SPEC = {
    "part_name": "Housing cover",
    "part_number": "PN-1042",
    "industry": "automotive",
    "annual_volume": 80000.0,
    "production_period": "3 years",
    "tool_completion_date": "2026-12-01",
    "destination_country": "Germany",
    "target_delivery_date": "2027-03-01",
    "project_notes": "Need a durable tool",
    "special_requirements": "Need a durable tool",
    "mold_life_band": "500k",
    "mold_life_shots": 500000,
    "mold_life": "500000",
    "mold_life_priority": "balanced",
    "cavity_count": 4,
    "cavity_requirement": "4",
    "family_mold": False,
    "family_part_count": None,
    "family_part_references": None,
    "mold_construction": "single_color",
    "runner_system": "hot",
    "hot_runner": True,
    "hot_runner_brand": "Yudo",
    "hot_runner_drop_count": 4,
    "hot_runner_gate_type": "valve",
    "cold_runner_type": None,
    "steel_preference": "p20",
    "steel_other": None,
    "mold_steel": "P20",
    "plastic_material": "ABS",
    "material_grade": None,
    "resin_brand": None,
    "filled": False,
    "glass_fiber_pct": None,
    "flame_retardant": None,
    "corrosive_material": None,
    "abrasive_material": None,
    "part_dimensions": {"length_mm": 120, "width_mm": 80, "height_mm": 40, "extra_dim": 9},
    "estimated_part_weight_g": 85,
    "surface_finish": "SPI A2",
    "texture": None,
    "cosmetic_part": True,
    "visible_surface": "yes",
    "class_a_surface": None,
    "optical_requirements": None,
    "tight_tolerances": None,
    "undercuts": None,
    "inserts": None,
    "threads": None,
    "slides": 1,
    "lifters": None,
    "unscrewing": None,
    "side_actions": None,
    "gate_type": None,
    "gate_location": None,
    "ejection_type": None,
    "appearance_level": "high",
    "weld_line_restriction": None,
    "sink_mark_restriction": None,
    "flash_tolerance": None,
    "polish_requirement": None,
    "has_supplier_quote": False,
    "quote_notes": None,
    "customer_priorities": ["balance"],
    "buyer_confirmed_review": True,
    "unknown_frontend_key": "should-be-ignored",
}


def _client_with_user() -> TestClient:
    user = CurrentUser(
        id="user-1",
        email="buyer@example.com",
        full_name="Buyer",
        role="buyer",
        company_id="company-1",
        company_name="Buyer Co",
    )
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_wizard_spec_payload_is_accepted_with_extras_and_coercion():
    spec = specification_from_payload(WIZARD_SPEC)
    assert spec.part_name == "Housing cover"
    assert spec.annual_volume == 80000
    assert spec.visible_surface is True
    assert spec.buyer_confirmed_review is True
    assert spec.part_dimensions is not None
    assert spec.part_dimensions.length_mm == 120
    dumped = spec.model_dump()
    assert "unknown_frontend_key" not in dumped
    assert "extra_dim" not in (dumped.get("part_dimensions") or {})
    InjectionMoldSpecification.model_validate(dumped)


def test_boolean_is_rejected_for_integer_spec_fields():
    try:
        specification_from_payload({"cavity_count": True})
        raise AssertionError("boolean cavity_count must not coerce to 1")
    except ValidationError:
        pass


def test_empty_confirmation_false_still_validates():
    spec = specification_from_payload({"buyer_confirmed_review": "no", "annual_volume": "50000"})
    assert spec.buyer_confirmed_review is False
    assert spec.annual_volume == 50000


def test_analyze_route_accepts_wizard_payload_and_starts_analysis():
    client = _client_with_user()
    try:
        with (
            patch(
                "app.services.workflow.get_project",
                return_value={"id": "project-1", "company_id": "company-1", "status": "draft", "analysis_attempt": 0},
            ),
            patch("app.services.workflow.claim_analysis_attempt", return_value=1) as claim,
            patch("app.services.workflow.persist_analysis_intake") as persist,
            patch("app.services.workflow.set_status") as set_status,
            patch("app.services.workflow.analyze_project_safe"),
            patch("app.services.workflow.latest", return_value=None),
        ):
            response = client.post(
                "/api/v1/projects/project-1/analyze",
                json={
                    "notes": "ABS housing",
                    "spec": WIZARD_SPEC,
                    "buyer_confirmed": True,
                    "scenarios": [],
                },
                headers={"Authorization": "Bearer test-token", "X-Muju-Locale": "en"},
            )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "extracting"
        assert body["project_id"] == "project-1"
        claim.assert_called_once_with("project-1", 0)
        persist.assert_called_once()
        set_status.assert_not_called()
        saved_spec = persist.call_args.kwargs["buyer_spec"]
        assert saved_spec["part_name"] == "Housing cover"
        assert "unknown_frontend_key" not in saved_spec
    finally:
        app.dependency_overrides.clear()


def test_analyze_conflict_is_409_not_silent():
    client = _client_with_user()
    try:
        with (
            patch(
                "app.services.workflow.get_project",
                return_value={"id": "project-1", "company_id": "company-1", "status": "pending_review", "analysis_attempt": 1},
            ),
            patch("app.services.workflow.latest", return_value={"used_mock": False}),
        ):
            response = client.post(
                "/api/v1/projects/project-1/analyze",
                json={"notes": "", "spec": {"part_name": "Cover"}, "buyer_confirmed": True},
                headers={"Authorization": "Bearer test-token"},
            )
        assert response.status_code == 409
        assert response.json()["error_code"] == "analyze_conflict"
        assert response.json()["details"]["status"] == "pending_review"
    finally:
        app.dependency_overrides.clear()


def test_correct_specification_strips_unknown_keys():
    stored = {"spec": {"part_name": "Cover", "plastic_material": "ABS", "stale_ai_key": "drop-me"}}

    class Query:
        def select(self, *args, **kwargs):
            return self

        def eq(self, *args, **kwargs):
            return self

        def single(self):
            return self

        def execute(self):
            class Result:
                data = stored

            return Result()

        def update(self, payload):
            stored["spec"] = payload["spec"]
            return self

        def insert(self, payload):
            return self

    user = CurrentUser(
        id="user-1",
        email="buyer@example.com",
        full_name="Buyer",
        role="buyer",
        company_id="company-1",
        company_name="Buyer Co",
    )
    with (
        patch.object(workflow, "get_project", return_value={"id": "p1", "company_id": "company-1"}),
        patch.object(workflow, "table", return_value=Query()),
        patch.object(workflow, "insert_audit", lambda **kwargs: None),
    ):
        result = workflow.correct_specification(user, "p1", {"cavity_count": 4})
    assert result["cavity_count"] == 4
    assert result["part_name"] == "Cover"
    assert "stale_ai_key" not in result


def test_wizard_submit_smoke_script_posts_analyze_with_confirmation():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    smoke = (root / "scripts" / "prod_rfq_wizard_submit_smoke.py").read_text(encoding="utf-8")
    assert "POST" in smoke
    assert "/api/v1/projects" in smoke
    assert "/api/v1/auth/complete-profile" in smoke
    assert "/analyze" in smoke
    assert "/files" in smoke
    assert '"buyer_confirmed": True' in smoke
    assert "analyze_conflict" in smoke
    assert "used_mock" in smoke
    assert "SMOKE_PASS wizard create, upload, analyze, persist, openrouter, retry 409" in smoke


def test_wizard_submit_button_is_clickable_and_shows_success():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    wizard = (root / "frontend" / "components" / "rfq" / "rfq-wizard.tsx").read_text(encoding="utf-8")
    draft = (root / "frontend" / "lib" / "rfq-draft.ts").read_text(encoding="utf-8")
    assert 'data-testid="rfq-wizard-submit"' in wizard
    assert "disabled={!ready || submitting || !form.buyer_confirmed_review}" not in wizard
    assert "disabled={!ready || submitting}" in wizard
    assert "markSubmitted" in wizard
    assert "submitSuccessTitle" in wizard
    assert "createdProjectId" in wizard
    assert "showError" in wizard
    assert "submitFailed" in wizard
    mark_submitted = wizard.split("function markSubmitted", 1)[1].split("async function authToken", 1)[0]
    assert "router.push" not in mark_submitted
    assert "openSubmittedRfq" in wizard
    assert "lastModified" in draft
    assert "sessionStorage.setItem" in draft
    assert "muju.rfq.wizard.submitted" in draft
    assert "muju.rfq.wizard.draft" in draft


def test_wizard_loads_and_saves_cad_on_first_step():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    wizard = (root / "frontend" / "components" / "rfq" / "rfq-wizard.tsx").read_text(encoding="utf-8")
    picker = (root / "frontend" / "components" / "rfq" / "rfq-file-picker.tsx").read_text(encoding="utf-8")
    draft = (root / "frontend" / "lib" / "rfq-draft.ts").read_text(encoding="utf-8")
    assert '["files", "project", "life", "config", "runner", "materials", "part", "options", "review"]' in wizard
    assert "persistSelectedFiles" in wizard
    assert "ensureDraftProject" in wizard
    assert "writeRfqDraft" in wizard
    assert "prepareRfqFile" in wizard
    assert "RfqFilePicker" in wizard
    assert 'accept={RFQ_CAD_ACCEPT}' in wizard
    assert 'data-testid="rfq-wizard-file-input"' in picker
    assert 'data-testid="rfq-wizard-file-input-all"' in picker
    assert 'data-testid="rfq-file-dropzone"' in picker
    assert 'data-testid="rfq-saved-file"' in wizard
    assert "filesFirstBody" in wizard
    assert "filesSavedNote" in wizard
    assert "analyzeFromFiles" in wizard
    assert 'data-testid="rfq-wizard-analyze-upload"' in wizard
    assert "currentStep === \"files\"" in wizard
    assert "setStep((value) => value - 1)" in wizard
    assert "provisionalRfqTitle" in draft
    assert "persistableAttachments" in draft
    assert "draftEditableStatus" in wizard


def test_step_picker_is_cad_first_with_all_files_fallback():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    files = (root / "frontend" / "lib" / "rfq-files.ts").read_text(encoding="utf-8")
    picker = (root / "frontend" / "components" / "rfq" / "rfq-file-picker.tsx").read_text(encoding="utf-8")
    wizard = (root / "frontend" / "components" / "rfq" / "rfq-wizard.tsx").read_text(encoding="utf-8")
    assert 'export const RFQ_CAD_ACCEPT' in files
    assert '".STEP"' in files
    assert '".p21"' in files
    assert "prepareRfqFile" in files
    assert "looksLikeStep" in files
    assert 'data-testid="rfq-browse-all-files"' in picker
    assert "filesChoose" in wizard
    assert "filesBrowseAll" in wizard
    assert "filesDropHint" in wizard


def test_patch_project_requires_auth():
    client = TestClient(app)
    response = client.patch("/api/v1/projects/project-1", json={"title": "Housing cover mold"})
    assert response.status_code == 401
    client = _client_with_user()
    stored = {"id": "project-1", "company_id": "company-1", "status": "uploaded", "title": "Housing cover"}
    try:
        with (
            patch("app.services.workflow.get_project", return_value=stored),
            patch("app.services.workflow.table") as table_fn,
            patch("app.services.workflow.insert_audit"),
        ):
            chain = table_fn.return_value
            chain.update.return_value.eq.return_value.execute.return_value = None
            response = client.patch(
                "/api/v1/projects/project-1",
                json={"title": "P0 Submit Test Housing Mold"},
                headers={"Authorization": "Bearer test-token", "X-Muju-Locale": "en"},
            )
        assert response.status_code == 200, response.text
        assert response.json()["title"] == "P0 Submit Test Housing Mold"
    finally:
        app.dependency_overrides.clear()


def test_patch_project_rejects_title_after_analysis_started():
    client = _client_with_user()
    try:
        with patch(
            "app.services.workflow.get_project",
            return_value={"id": "project-1", "company_id": "company-1", "status": "extracting", "title": "Housing"},
        ):
            response = client.patch(
                "/api/v1/projects/project-1",
                json={"title": "New title here"},
                headers={"Authorization": "Bearer test-token", "X-Muju-Locale": "en"},
            )
        assert response.status_code == 400
        assert response.json()["error_code"] == "project_not_editable"
    finally:
        app.dependency_overrides.clear()
