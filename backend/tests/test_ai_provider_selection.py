from pathlib import Path

import httpx
import pytest

from app.core.config import get_settings
from app.services.ai.ai_client import (
    AIClient,
    completion_models,
    is_provider_tos_block,
)
from app.services.ai.errors import AITaskError, classify_ai_exception, kind_from_http_status
from app.services.ai.retry_handler import with_retry
from app.services.ai.task_router import run_task
from app.services.analysis_diagnostics import can_retry_analysis


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_missing_openrouter_uses_mock_in_development(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("AI_USE_MOCK", "false")
    get_settings.cache_clear()
    result = run_task("rfq_classification", "ABS housing mold")
    assert result.used_mock is True
    assert result.model == "mock"


def test_production_without_key_fails_closed(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("AI_USE_MOCK", "true")
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.allow_mock_ai is False
    with pytest.raises(AITaskError) as caught:
        run_task("rfq_classification", "ABS housing mold")
    assert caught.value.kind == "not_configured"
    assert caught.value.public_code == "AI_PROVIDER_NOT_CONFIGURED"


def test_explicit_mock_flag_is_ignored_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("AI_USE_MOCK", "true")
    get_settings.cache_clear()
    assert get_settings().allow_mock_ai is False


def test_whitespace_key_is_not_configured(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENROUTER_API_KEY", "   ")
    get_settings.cache_clear()
    assert get_settings().openrouter_configured is False


def test_ai_provider_failure_does_not_silently_mock(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    get_settings.cache_clear()
    monkeypatch.setattr(AIClient, "enabled", True, raising=False)

    def boom(self, **kwargs):
        raise TimeoutError("OpenRouter timeout")

    monkeypatch.setattr(AIClient, "complete_json", boom)
    with pytest.raises(AITaskError) as caught:
        run_task("rfq_classification", "ABS housing mold")
    assert caught.value.kind in {"timeout", "both_models_failed"}
    assert caught.value.kind != "not_configured"


def test_auth_failure_is_not_retried():
    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise AITaskError("auth_failed", http_status=401, internal="unauthorized")

    with pytest.raises(AITaskError) as caught:
        with_retry(boom, attempts=3)
    assert caught.value.kind == "auth_failed"
    assert calls["n"] == 1


def test_rate_limit_is_retried_once():
    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise AITaskError("rate_limited", http_status=429, internal="rate limited")

    with pytest.raises(AITaskError):
        with_retry(boom, attempts=2)
    assert calls["n"] == 2


def test_completion_models_dedupes_and_keeps_tos_fallbacks():
    models = completion_models("openai/gpt-4o-mini", "openai/gpt-4o-mini")
    assert models[0] == "openai/gpt-4o-mini"
    assert "meta-llama/llama-3.3-70b-instruct" in models
    assert models.count("openai/gpt-4o-mini") == 1


def test_provider_tos_block_detects_openrouter_body():
    body = '{"error":{"message":"The request is prohibited due to a violation of provider Terms Of Service.","code":403}}'
    assert is_provider_tos_block(403, body) is True
    assert is_provider_tos_block(401, body) is False
    assert is_provider_tos_block(403, '{"error":"User not found"}') is False


def test_tos_403_falls_back_to_non_openai_model(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    get_settings.cache_clear()
    calls: list[str] = []

    class FakeClient:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            model = (json or {}).get("model")
            calls.append(model)
            request = httpx.Request("POST", url)
            if model == "openai/gpt-4o-mini":
                return httpx.Response(
                    403,
                    request=request,
                    json={
                        "error": {
                            "message": "The request is prohibited due to a violation of provider Terms Of Service.",
                            "code": 403,
                        }
                    },
                )
            return httpx.Response(
                200,
                request=request,
                json={
                    "id": "gen-fallback",
                    "choices": [{"message": {"content": '{"ok":true}'}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                },
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)
    content, usage = AIClient().complete_json(model="openai/gpt-4o-mini", system="sys", user="user")
    assert content == '{"ok":true}'
    assert usage.get("prompt_tokens") == 1
    assert calls[0] == "openai/gpt-4o-mini"
    assert "meta-llama/llama-3.3-70b-instruct" in calls


def test_http_401_does_not_tos_fallback(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    get_settings.cache_clear()
    calls: list[str] = []

    class FakeClient:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            calls.append((json or {}).get("model"))
            request = httpx.Request("POST", url)
            return httpx.Response(401, request=request, json={"error": {"message": "User not found", "code": 401}})

    monkeypatch.setattr(httpx, "Client", FakeClient)
    with pytest.raises(AITaskError) as caught:
        AIClient().complete_json(model="openai/gpt-4o-mini", system="sys", user="user")
    assert caught.value.kind == "auth_failed"
    assert calls == ["openai/gpt-4o-mini"]


def test_http_401_maps_to_auth_failed():
    request = httpx.Request("POST", "https://example.invalid/chat/completions")
    response = httpx.Response(401, request=request)
    assert kind_from_http_status(401) == "auth_failed"
    err = classify_ai_exception(
        httpx.HTTPStatusError("Unauthorized", request=request, response=response),
        task="spec_extraction",
    )
    assert err.kind == "auth_failed"
    assert err.public_code == "AI_PROVIDER_AUTH_FAILED"


def test_can_retry_mock_pending_review_but_not_approved():
    assert can_retry_analysis({"status": "analysis_failed"})
    assert can_retry_analysis({"status": "pending_review"}, {"used_mock": True})
    assert not can_retry_analysis({"status": "pending_review"}, {"used_mock": False})
    assert not can_retry_analysis({"status": "specs_approved"}, {"used_mock": True})


def test_docker_compose_passes_env_file_and_does_not_embed_key():
    root = Path(__file__).resolve().parents[2]
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    dockerfile = (root / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "env_file:" in compose
    assert "- .env" in compose
    assert "sk-or-" not in compose
    assert "OPENROUTER_API_KEY=" not in compose
    assert "OPENROUTER_API_KEY" not in dockerfile
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    assert "OPENROUTER_API_KEY=" in env_example
