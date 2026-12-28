#!/usr/bin/env bash
# Safe OpenRouter diagnostics for the Hostinger VPS. Never prints secret values.
set -euo pipefail

cd /opt/muju-rocket
MODE="${1:-probe}"
ENV_PATH="${ENV_PATH:-/opt/muju-rocket/.env}"

python3 - "$MODE" "$ENV_PATH" <<'PY'
import os
import re
import sys
from pathlib import Path

mode, env_path = sys.argv[1], Path(sys.argv[2])
CANONICAL = "OPENROUTER_API_KEY"
MISNAMES = ("OPEN_ROUTER_API_KEY", "OR_API_KEY", "OPENROUTER_KEY", "OPEN_ROUTER_KEY")


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'").strip('"')
    return values


def present(value: str | None) -> str:
    return "PRESENT" if (value or "").strip() else "MISSING"


def upsert(path: Path, key: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
    found = False
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            out.append(line)
            continue
        current = line.split("=", 1)[0].strip()
        if current == key:
            out.append(f"{key}={value}")
            found = True
        else:
            out.append(line)
    if not found:
        if out and out[-1] != "":
            out.append("")
        out.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


env = load_env(env_path)
incoming = (os.environ.get(CANONICAL) or "").strip()

if mode == "upsert":
    existing = (env.get(CANONICAL) or "").strip()
    if existing:
        print("OPENROUTER_API_KEY: kept existing VPS .env value")
    elif incoming:
        upsert(env_path, CANONICAL, incoming)
        print("OPENROUTER_API_KEY: filled from GitHub Actions secret (was missing)")
    else:
        print("OPENROUTER_API_KEY: GitHub secret empty; left VPS .env unchanged")
    env = load_env(env_path)

print("ENV_FILE", env_path)
print(f"{CANONICAL}:", present(env.get(CANONICAL)))
for name in MISNAMES:
    print(f"{name}:", present(env.get(name)))
print("APP_ENV:", env.get("APP_ENV") or "UNSET")
print("AI_USE_MOCK:", env.get("AI_USE_MOCK") or "UNSET")
PY

if [ "$MODE" = "probe" ] || [ "$MODE" = "container" ] || [ "$MODE" = "reanalyze" ]; then
  if docker compose ps api >/dev/null 2>&1; then
    docker compose exec -T api python - <<'PY'
from app.core.config import get_settings

settings = get_settings()
print("CONTAINER_OPENROUTER_API_KEY:", "PRESENT" if settings.openrouter_configured else "MISSING")
print("CONTAINER_APP_ENV:", settings.app_env)
print("CONTAINER_ALLOW_MOCK_AI:", settings.allow_mock_ai)
print("CONTAINER_PROVIDER:", "openrouter" if settings.openrouter_configured and not settings.allow_mock_ai else ("mock" if settings.allow_mock_ai else "unconfigured"))
print("CONTAINER_MODEL_FAST:", settings.model_fast)
print("CONTAINER_MODEL_EXTRACTION:", settings.model_extraction)
print("CONTAINER_MODEL_VISION:", settings.model_vision)
print("CONTAINER_MODEL_FALLBACK:", settings.ai_model_fallback)
print("CONTAINER_TEMPERATURE: 0.1")
print("CONTAINER_MAX_TOKENS: 4096")
print("CONTAINER_RESPONSE_FORMAT: json_object")
try:
    import httpx
    key = (settings.openrouter_api_key or "").strip()
    resp = httpx.get(
        f"{settings.openrouter_base_url}/models",
        headers={"Authorization": f"Bearer {key}"},
        timeout=20.0,
    )
    hint = (resp.text or "")[:180]
    if key:
        hint = hint.replace(key, "[redacted]")
    print("OPENROUTER_MODELS_HTTP", resp.status_code)
    print("OPENROUTER_MODELS_HINT", hint)
    ping_models = []
    for name in (
        settings.model_fast,
        settings.ai_model_fallback,
        "meta-llama/llama-3.3-70b-instruct",
        "qwen/qwen-2.5-72b-instruct",
        "google/gemini-2.0-flash-001",
        "mistralai/mistral-small-24b-instruct-2501",
    ):
        candidate = (name or "").strip()
        if candidate and candidate not in ping_models:
            ping_models.append(candidate)
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://mojurocket.com",
        "X-Title": "MUJU ROCKET",
    }
    working = None
    for name in ping_models:
        try:
            cres = httpx.post(
                f"{settings.openrouter_base_url}/chat/completions",
                headers=headers,
                json={
                    "model": name,
                    "messages": [
                        {"role": "system", "content": "Return JSON only."},
                        {"role": "user", "content": '{"ping":true}'},
                    ],
                    "temperature": 0,
                    "max_tokens": 32,
                    "response_format": {"type": "json_object"},
                },
                timeout=30.0,
            )
            chint = (cres.text or "")[:180].replace("\n", " ")
            if key:
                chint = chint.replace(key, "[redacted]")
            print("OPENROUTER_COMPLETIONS", name, cres.status_code, chint)
            if cres.status_code == 200:
                working = name
                break
        except Exception as ping_exc:  # noqa: BLE001
            print("OPENROUTER_COMPLETIONS", name, "error", type(ping_exc).__name__)
    print("OPENROUTER_COMPLETIONS_OK", working or "none")
except Exception as exc:  # noqa: BLE001
    print("OPENROUTER_MODELS_HTTP", "error", type(exc).__name__)
PY
  else
    echo "CONTAINER_OPENROUTER_API_KEY: UNKNOWN (api container not running)"
  fi
fi

if [ "$MODE" != "reanalyze" ]; then
  exit 0
fi

docker compose exec -T api python - <<'PY'
import time

from app.core.auth import CurrentUser
from app.core.config import get_settings
from app.db.client import table
from app.services.ai.errors import AITaskError
from app.services.workflow import analyze_project, latest

TARGET = "contenedor redondo chico.step"
settings = get_settings()
if not settings.openrouter_configured:
    print("SKIP_REANALYZE reason=OPENROUTER_API_KEY_MISSING")
    raise SystemExit(0)

files = table("rfq_files").select("rfq_project_id,file_name,created_at").order("created_at", desc=True).execute().data or []
matches = [row for row in files if TARGET in (row.get("file_name") or "").lower()]
if not matches:
    print("SKIP_REANALYZE reason=RFQ_FILE_NOT_FOUND")
    raise SystemExit(0)

seen: list[str] = []
for row in matches:
    pid = row.get("rfq_project_id")
    if pid and pid not in seen:
        seen.append(pid)

for pid in seen:
    analysis = latest("rfq_analysis", pid)
    project = table("rfq_projects").select("*").eq("id", pid).single().execute().data
    used_mock = bool(analysis and analysis.get("used_mock"))
    print(
        "RFQ",
        pid,
        "status",
        project.get("status"),
        "used_mock",
        used_mock,
        "ai_model",
        (analysis or {}).get("ai_model") or "none",
    )
    if not used_mock:
        print("SKIP_REANALYZE", pid, "reason=already_real_provider")
        continue
    user_row = table("users").select("*").eq("id", project["created_by"]).single().execute().data
    user = CurrentUser(
        id=user_row["id"],
        email=user_row.get("email") or "",
        full_name=user_row.get("full_name"),
        role=user_row.get("role") or "buyer",
        company_id=user_row.get("company_id") or project.get("company_id"),
        company_name=None,
        preferred_language=user_row.get("preferred_language") or "en",
    )
    intake = project.get("analysis_intake") or {}
    started = time.monotonic()
    try:
        result = analyze_project(
            user,
            pid,
            extra_text=intake.get("notes") or "",
            locale=intake.get("locale") or "en",
            buyer_spec=intake.get("buyer_spec"),
            buyer_confirmed=bool(intake.get("buyer_confirmed")),
        )
        latency_ms = int((time.monotonic() - started) * 1000)
        analysis = result.get("analysis") or {}
        print(
            "REANALYZE_OK",
            pid,
            "provider",
            "mock" if result.get("used_mock") else "openrouter",
            "model",
            analysis.get("ai_model"),
            "used_mock",
            result.get("used_mock"),
            "latency_ms",
            latency_ms,
        )
    except AITaskError as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        print(
            "REANALYZE_FAIL",
            pid,
            "code",
            exc.public_code,
            "kind",
            exc.kind,
            "model",
            exc.model,
            "http_status",
            exc.http_status,
            "latency_ms",
            latency_ms,
        )
    except Exception as exc:  # noqa: BLE001
        latency_ms = int((time.monotonic() - started) * 1000)
        print("REANALYZE_FAIL", pid, "error_type", type(exc).__name__, "latency_ms", latency_ms)
PY
