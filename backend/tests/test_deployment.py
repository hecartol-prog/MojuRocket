from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.deployment import short_commit, version_payload
from app.main import app


def test_version_payload_uses_build_sha_and_omits_secrets():
    payload = version_payload(
        environment="production",
        commit="5f8805cfecabf51c73b5d64eb7b598bf65c3e65d",
        build_time="2026-08-24T08:00:00Z",
        deployment_target="hostinger-vps",
    )
    assert payload == {
        "app": "muju-rocket",
        "environment": "production",
        "commit": "5f8805cfecabf51c73b5d64eb7b598bf65c3e65d",
        "short_commit": "5f8805c",
        "build_time": "2026-08-24T08:00:00Z",
        "deployment_target": "hostinger-vps",
        "openrouter_configured": False,
    }
    serialized = str(payload).lower()
    assert "service_role" not in serialized
    assert "secret" not in serialized
    assert "password" not in serialized


def test_short_commit_handles_missing_sha():
    assert short_commit("") == "unknown"
    assert short_commit("unknown") == "unknown"


def test_homepage_source_is_landing_not_app_shell():
    root = Path(__file__).resolve().parents[2] / "frontend" / "app"
    assert not (root / "page.tsx").exists()
    homepage = root / "(marketing)" / "page.tsx"
    text = homepage.read_text(encoding="utf-8")
    assert "LandingPage" in text
    assert "AppShell" not in text


def test_vps_release_script_and_workflow_keep_landing_guards():
    root = Path(__file__).resolve().parents[2]
    workflow = (root / ".github/workflows/hostinger-vps.yml").read_text(encoding="utf-8")
    script = (root / "scripts/remote-vps-release.sh").read_text(encoding="utf-8")
    ci = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "timeout: 2m" in workflow
    assert "protocol: tcp4" in workflow
    assert "scripts/remote-vps-release.sh" in workflow
    assert "envs: OPENROUTER_API_KEY" in workflow
    assert "envs: OPENROUTER_API_KEY,GIT_SHA" in workflow
    assert "workflow_dispatch:" in workflow
    assert "git_ref:" in workflow
    assert "branches: [main]" not in workflow
    assert "pre-deploy-tests" not in workflow
    assert "GIT_SHA is required" in script
    assert "git checkout -f --detach" in script
    assert "git reset --hard origin/main" not in script
    assert "GIT_SHA: ${{ github.sha }}" in ci
    assert "envs: OPENROUTER_API_KEY,GIT_SHA" in ci
    assert "script_path: scripts/remote-vps-release.sh" in ci
    assert "appleboy/ssh-action@v1.2.2" in ci
    assert "deploy-gate" not in ci
    assert "Tests passed — deployment approved" not in ci
    assert "github.ref == 'refs/heads/main' && github.event_name == 'push'" in ci
    assert "scripts/remote-vps-openrouter-verify.sh" in script
    verify = (root / "scripts" / "remote-vps-openrouter-verify.sh").read_text(encoding="utf-8")
    assert "PRESENT" in verify and "MISSING" in verify
    assert "sk-or-v1" not in verify
    assert "Bearer sk-" not in verify
    assert "return <LandingPage />" in script
    assert "(marketing)/page.tsx" in script
    assert 'data-muju-surface="landing"' in script
    assert 'data-muju-surface="app"' in script
    assert "git rev-parse HEAD" in script
    assert "GIT_SHA=unknown" not in script
    assert "python3 scripts/prod_rfq_step_smoke.py" in script
    assert "python3 scripts/prod_rfq_wizard_submit_smoke.py" in script
    step_smoke = (root / "scripts" / "prod_rfq_step_smoke.py").read_text(encoding="utf-8")
    wizard_smoke = (root / "scripts" / "prod_rfq_wizard_submit_smoke.py").read_text(encoding="utf-8")
    assert "/api/v1/auth/complete-profile" in step_smoke
    assert "/api/v1/auth/complete-profile" in wizard_smoke
    assert "SMOKE_FAIL complete_profile" in step_smoke
    assert "SMOKE_FAIL complete_profile" in wizard_smoke
    assert "rollback_images" in script
    assert "health/ready" in script
    assert "muju-rocket-${svc}:previous" in script
    assert "OPENROUTER_API_KEY missing from VPS .env after GIT_SHA rewrite" in script
    assert "kept existing VPS .env value" in verify
    assert "updated from GitHub Actions secret" not in verify
    assert "GitHub secret will be injected into api container" in script
    assert "do not rewrite the VPS .env file" in script
    assert "OPENROUTER_MODELS_HTTP" in verify
    assert "OPENROUTER_COMPLETIONS" in verify
    assert "OPENROUTER_COMPLETIONS_OK" in verify
    client = (root / "backend" / "app" / "services" / "ai" / "ai_client.py").read_text(encoding="utf-8")
    assert "meta-llama/llama-3.3-70b-instruct" in client
    assert "openrouter_tos_fallback" in client
    assert "violation of provider" in client
    assert 'HTTP-Referer": "https://mojurocket.com"' in client
    assert "body=%s" in client
    assert "scripts/ensure-tls-sans.sh" in script
    i18n_request = (root / "frontend" / "i18n" / "request.ts").read_text(encoding="utf-8")
    assert "await connection()" in i18n_request
    assert "from \"next/server\"" in i18n_request
    assert "catch {\n    // next build prerenders" not in i18n_request
    layout = (root / "frontend" / "app" / "layout.tsx").read_text(encoding="utf-8")
    assert "getTimeZone" in layout
    assert "timeZone={timeZone}" in layout
    assert 'from "@/components/intl-provider"' in layout
    assert 'data-muju-root="intl-provider"' in layout
    intl_provider = (root / "frontend" / "components" / "intl-provider.tsx").read_text(encoding="utf-8")
    assert '"use client"' in intl_provider
    assert "NextIntlClientProvider" in intl_provider
    client_only = (root / "frontend" / "components" / "client-only.tsx").read_text(encoding="utf-8")
    assert "useSyncExternalStore" in client_only
    landing = (root / "frontend" / "components" / "landing" / "landing-page.tsx").read_text(encoding="utf-8")
    assert "ClientOnly" in landing
    assert "LandingPageInner" in landing
    probe = (root / "frontend" / "app" / "api" / "i18n-probe" / "route.ts").read_text(encoding="utf-8")
    assert "getMessages" in probe
    assert "namespaces" in probe
    assert "docker builder prune -af" in script
    tls = (root / "scripts" / "ensure-tls-sans.sh").read_text(encoding="utf-8")
    assert "www.mojurocket.com" in tls
    assert "--expand" in tls
    certbot_cmd = "\n".join(
        line for line in tls.splitlines() if line.lstrip() and not line.lstrip().startswith("#")
    )
    assert "--keep-until-expiring" not in certbot_cmd
    assert "certbot certonly" in tls
    nginx = (root / "deploy" / "hostinger" / "nginx.conf").read_text(encoding="utf-8")
    assert "server_name www.mojurocket.com" in nginx
    assert nginx.count("ssl_certificate /etc/letsencrypt/live/mojurocket.com/fullchain.pem") == 2
    assert "web root layout client chunk missing IntlProvider" in script
    assert "AppOnboardingGuard" in script
    assert "git clean -fdx" in script
    assert "--no-skip-worktree --no-assume-unchanged -z --stdin" in script
    dockerfile = (root / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "rm -rf .next pages src" in dockerfile
    assert "app/(marketing)/page.tsx" in dockerfile
    assert "app/(buyer)/app/page.tsx" in dockerfile
    assert "IntlProvider" in dockerfile
    assert "AppOnboardingGuard" in dockerfile
    assert "LandingPage" in dockerfile
    assert not (root / "frontend" / "app" / "app").exists()
    assert (root / "frontend" / "app" / "(buyer)" / "app" / "page.tsx").is_file()


def test_api_version_and_health_routes_report_commit():
    fake = SimpleNamespace(
        app_env="production",
        git_sha="5f8805cfecabf51c73b5d64eb7b598bf65c3e65d",
        build_time="2026-08-24T08:00:00Z",
        deployment_target="hostinger-vps",
        supabase_rest_url="https://example.supabase.co",
        supabase_service_role_key="service",
        openrouter_configured=False,
        cors_allow_origins=["http://localhost:3000"],
    )
    with patch("app.main.settings", fake):
        client = TestClient(app)
        version = client.get("/api/version")
        health = client.get("/health")
    assert version.status_code == 200
    assert version.json()["commit"] == "5f8805cfecabf51c73b5d64eb7b598bf65c3e65d"
    assert version.json()["deployment_target"] == "hostinger-vps"
    assert health.status_code == 200
    assert health.json()["ok"] is True
    assert health.json()["commit"] == "5f8805cfecabf51c73b5d64eb7b598bf65c3e65d"
    assert version.json()["openrouter_configured"] is False
    assert health.json()["openrouter"] is False
