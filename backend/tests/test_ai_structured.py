from app.models.specs import InjectionMoldSpecification
from app.services.ai.ai_client import mock_completion
from app.services.ai.heuristic import heuristic_spec_from_text, provenance_for_spec
from app.services.ai.structured_output import parse_json_object, validate_structured
from app.services.ai.task_router import TASK_SCHEMAS, run_task


def test_mock_spec_extraction_uses_document_content():
    raw = mock_completion("spec_extraction", "ABS housing, P20 steel, 2-cavity hot runner, 50,000 per year")
    payload = parse_json_object(raw)
    spec = validate_structured(InjectionMoldSpecification, payload)
    assert spec.plastic_material == "ABS"
    assert spec.mold_steel == "P20"
    assert spec.cavity_count == 2
    assert spec.hot_runner is True


def test_mock_does_not_invent_missing_fields():
    raw = mock_completion("spec_extraction", "Please quote this tooling project.")
    spec = validate_structured(InjectionMoldSpecification, parse_json_object(raw))
    assert spec.cavity_count is None
    assert spec.mold_steel is None
    assert spec.hot_runner is None


def test_all_ai_tasks_return_valid_structured_output():
    for task in TASK_SCHEMAS:
        result = run_task(task, "ABS housing P20 2-cavity hot runner")
        assert result.data is not None
        TASK_SCHEMAS[task].model_validate(result.data.model_dump())


def test_malformed_json_raises():
    try:
        parse_json_object("not json at all")
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_empty_and_fenced_json():
    try:
        parse_json_object("   ")
        empty_ok = False
    except ValueError:
        empty_ok = True
    assert empty_ok
    parsed = parse_json_object("```json\n{\"category\": \"injection_mold\", \"confidence\": 0.5, \"rationale\": \"x\"}\n```")
    assert parsed["category"] == "injection_mold"


def test_llama_classification_aliases_and_defaults():
    parsed = validate_structured(
        TASK_SCHEMAS["rfq_classification"],
        {"classification": "injection_molding", "process": "injection moulding"},
    )
    assert parsed.process_code == "injection_mold"
    assert parsed.category == "injection_mold"
    assert parsed.confidence == 0.7
    assert "injection_mold" in parsed.rationale


def test_drawing_interpretation_defaults_confidence():
    parsed = validate_structured(
        TASK_SCHEMAS["drawing_interpretation"],
        {"part_name": "Housing cover", "unreadable_areas": ["CAD file geometry"]},
    )
    assert parsed.confidence == 0.2
    assert parsed.unreadable_areas == ["CAD file geometry"]


def test_spec_extraction_strips_unknown_keys():
    spec = validate_structured(
        InjectionMoldSpecification,
        {"part_name": "Housing cover", "unknown_frontend_key": "drop", "annual_volume": "80000"},
    )
    assert spec.part_name == "Housing cover"
    assert spec.annual_volume == 80000


def test_complexity_coerces_missing_label():
    parsed = validate_structured(TASK_SCHEMAS["complexity_analysis"], {"score": "4"})
    assert parsed.score == 4
    assert parsed.label == "high"


def test_missing_fields_are_rejected_by_provenance_guard():
    spec = heuristic_spec_from_text("quote this please")
    spec["cavity_count"] = 2
    spec["mold_steel"] = "P20"
    provenance = provenance_for_spec(spec, "quote this please", {})
    assert spec["cavity_count"] is None
    assert spec["mold_steel"] is None
    assert provenance["cavity_count"]["extraction_method"] == "rejected_unverified"


def test_timeout_is_not_retried():
    from app.services.ai.retry_handler import with_retry

    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise TimeoutError("OpenRouter timeout")

    try:
        with_retry(boom, attempts=3)
        raised = False
    except TimeoutError:
        raised = True
    assert raised
    assert calls["n"] == 1


def test_api_failure_does_not_silently_become_mock(monkeypatch):
    from app.core.config import get_settings
    from app.services.ai.ai_client import AIClient
    from app.services.ai.errors import AITaskError

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    get_settings.cache_clear()
    monkeypatch.setattr(AIClient, "enabled", True, raising=False)

    def boom(self, **kwargs):
        raise TimeoutError("OpenRouter timeout")

    monkeypatch.setattr(AIClient, "complete_json", boom)
    try:
        run_task("rfq_classification", "ABS housing mold")
        raised = False
        kind = None
    except AITaskError as exc:
        raised = True
        kind = exc.kind
    finally:
        get_settings.cache_clear()
    assert raised
    assert kind in {"timeout", "both_models_failed"}
