from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.auth import (
    CurrentUser,
    _decode_token,
    get_current_user,
    load_current_user,
    require_active_buyer,
    require_admin,
)
from app.main import app
from app.services.admin_extended import update_staff_role
from app.services.payments.stripe_service import create_checkout_session
from app.services.registration import resend_verification_email
from app.services.workflow import assert_legal_status_transition, _replace_supplier_matches


def _hs256(payload: dict, secret: str = "test-secret") -> str:
    return jwt.encode(payload, secret, algorithm="HS256")


def _valid_claims(**extra):
    now = int(time.time())
    claims = {
        "sub": "user-1",
        "email": "buyer@example.com",
        "aud": "authenticated",
        "iss": "https://example.supabase.co/auth/v1",
        "exp": now + 3600,
        "iat": now,
        **extra,
    }
    return claims


def _settings(**overrides):
    base = dict(
        supabase_jwt_secret="test-secret",
        supabase_rest_url="https://example.supabase.co",
        supabase_service_role_key="service",
        next_public_supabase_anon_key="",
        app_env="production",
        is_dev=False,
        is_production=True,
        allow_dev_payments=False,
        allow_simulated_payments=False,
        stripe_secret_key="",
        stripe_webhook_secret="",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_decode_accepts_hs256_with_aud_iss_exp():
    token = _hs256(_valid_claims())
    with patch("app.core.auth.get_settings", return_value=_settings()):
        claims = _decode_token(token)
    assert claims["sub"] == "user-1"


def test_decode_rejects_wrong_audience():
    token = _hs256(_valid_claims(aud="anon"))
    with patch("app.core.auth.get_settings", return_value=_settings()):
        with pytest.raises(HTTPException) as exc:
            _decode_token(token)
    assert exc.value.status_code == 401


def test_decode_rejects_wrong_issuer():
    token = _hs256(_valid_claims(iss="https://evil.example/auth/v1"))
    with patch("app.core.auth.get_settings", return_value=_settings()):
        with pytest.raises(HTTPException) as exc:
            _decode_token(token)
    assert exc.value.status_code == 401


def test_decode_rejects_expired_jwt():
    token = _hs256(_valid_claims(exp=int(time.time()) - 10))
    with patch("app.core.auth.get_settings", return_value=_settings()):
        with pytest.raises(HTTPException) as exc:
            _decode_token(token)
    assert exc.value.status_code == 401


def test_decode_does_not_skip_signature_in_production():
    token = _hs256(_valid_claims(), secret="other")
    with (
        patch("app.core.auth.get_settings", return_value=_settings()),
        patch("app.core.auth._decode_with_jwks", return_value=None),
        patch("app.core.auth._decode_with_auth_api", return_value=None),
    ):
        with pytest.raises(HTTPException) as exc:
            _decode_token(token)
    assert exc.value.status_code == 401


def test_load_current_user_rejects_deleted_without_reprovisioning():
    payload = _valid_claims()
    with (
        patch("app.core.auth._select_user_row", return_value=None),
        patch("app.core.auth._user_is_deleted", return_value=True),
        patch("app.core.auth._provision_user_row") as provision,
    ):
        with pytest.raises(HTTPException) as exc:
            load_current_user(payload)
    assert exc.value.status_code == 403
    provision.assert_not_called()


def test_require_active_buyer_blocks_unverified_incomplete_suspended():
    unverified = CurrentUser(
        id="u1", email="a@b.c", full_name="A", role="buyer",
        company_id=None, company_name=None, onboarding_status="pending_email",
    )
    with pytest.raises(HTTPException) as exc:
        require_active_buyer(unverified)
    assert exc.value.status_code == 403
    assert "verify" in str(exc.value.detail).lower()

    incomplete = CurrentUser(
        id="u1", email="a@b.c", full_name="A", role="buyer",
        company_id=None, company_name=None, onboarding_status="email_verified",
        _email_confirmed_at="2026-01-01",
    )
    with pytest.raises(HTTPException) as exc:
        require_active_buyer(incomplete)
    assert "profile" in str(exc.value.detail).lower()

    suspended = CurrentUser(
        id="u1", email="a@b.c", full_name="A", role="buyer",
        company_id="c1", company_name="Co", onboarding_status="active",
        is_suspended=True, _email_confirmed_at="2026-01-01",
    )
    with pytest.raises(HTTPException) as exc:
        require_active_buyer(suspended)
    assert "suspended" in str(exc.value.detail).lower()


def test_buyer_cannot_read_other_company_rfq():
    from app.services.workflow import get_project

    buyer = CurrentUser(
        id="u1", email="a@b.c", full_name="A", role="buyer",
        company_id="company-a", company_name="A", onboarding_status="active",
        _email_confirmed_at="2026-01-01",
    )
    other = {"id": "p1", "company_id": "company-b", "title": "Secret"}
    with patch("app.services.workflow.table") as table:
        table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value = SimpleNamespace(
            data=other
        )
        with pytest.raises(HTTPException) as exc:
            get_project("p1", buyer)
    assert exc.value.status_code == 403


def test_operator_cannot_call_admin_only_dependency():
    operator = CurrentUser(
        id="op", email="op@x.com", full_name="Op", role="muju_operator",
        company_id=None, company_name=None,
    )
    with pytest.raises(HTTPException) as exc:
        require_admin(operator)
    assert exc.value.status_code == 403


def test_last_admin_cannot_be_demoted():
    users = MagicMock()
    with patch("app.services.admin_extended.table", return_value=users), patch(
        "app.services.admin_extended._count_admins", return_value=1
    ):
        users.select.return_value.eq.return_value.limit.return_value.execute.return_value = SimpleNamespace(
            data=[{"id": "admin-1", "role": "muju_admin"}]
        )
        result = update_staff_role("admin-1", "muju_operator", actor_id="admin-1")
    assert "error" in result
    assert "last administrator" in result["error"].lower()


def test_proceed_rejects_draft_to_completed():
    with pytest.raises(HTTPException) as exc:
        assert_legal_status_transition("draft", "completed")
    assert exc.value.status_code == 400


def test_production_missing_stripe_does_not_mark_paid():
    with patch("app.services.payments.stripe_service.get_settings", return_value=_settings()):
        with pytest.raises(HTTPException) as exc:
            create_checkout_session(
                plan={"code": "buyer_disclosure", "name": "Buyer Disclosure", "amount_cents": 700, "currency": "USD"},
                success_url="https://example/ok",
                cancel_url="https://example/cancel",
                metadata={"project_id": "p1"},
            )
    assert exc.value.status_code == 503


def test_dev_explicit_test_mode_allows_simulated_payment():
    settings = _settings(
        app_env="development",
        is_dev=True,
        is_production=False,
        allow_dev_payments=True,
        allow_simulated_payments=True,
    )
    with patch("app.services.payments.stripe_service.get_settings", return_value=settings):
        session = create_checkout_session(
            plan={"code": "buyer_disclosure", "name": "Buyer Disclosure", "amount_cents": 700, "currency": "USD"},
            success_url="https://example/ok",
            cancel_url="https://example/cancel",
            metadata={"project_id": "p1"},
        )
    assert session["mode"] == "dev"


def test_resend_does_not_claim_sent_without_mailer():
    admin = MagicMock()
    admin.list_users.return_value = [
        SimpleNamespace(id="u1", email="ada@example.com", email_confirmed_at=None, confirmed_at=None)
    ]
    supabase = SimpleNamespace(auth=SimpleNamespace(admin=admin, resend=MagicMock(side_effect=RuntimeError("mailer down"))))
    with patch("app.services.registration.get_supabase", return_value=supabase):
        from app.core.errors import APIError

        with pytest.raises(APIError) as exc:
            resend_verification_email("ada@example.com")
    assert exc.value.status_code == 502
    assert exc.value.error_code == "resend_failed"


def test_matching_upsert_fallback_does_not_delete_first():
    payloads = [
        {
            "rfq_project_id": "p1",
            "company_id": "c1",
            "supplier_id": "s1",
            "scores": {},
            "total_score": 80,
            "match_reasons": [],
            "unknowns": [],
        }
    ]
    rpc = MagicMock(side_effect=RuntimeError("missing function"))
    upsert_table = MagicMock()
    upsert_table.upsert.return_value.execute.return_value = SimpleNamespace(data=[{}])
    upsert_table.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(
        data=[{"id": "m1", "supplier_id": "s1"}]
    )

    with (
        patch("app.db.client.get_supabase", return_value=SimpleNamespace(rpc=lambda *a, **k: SimpleNamespace(execute=rpc))),
        patch("app.services.workflow.table", return_value=upsert_table),
    ):
        _replace_supplier_matches("p1", payloads)

    upsert_table.upsert.assert_called()


def test_protected_project_routes_use_active_buyer():
    incomplete = CurrentUser(
        id="u1", email="a@b.c", full_name="A", role="buyer",
        company_id=None, company_name=None, onboarding_status="profile_incomplete",
        _email_confirmed_at="2026-01-01",
    )
    app.dependency_overrides[get_current_user] = lambda: incomplete
    try:
        client = TestClient(app)
        listed = client.get("/api/v1/projects")
        detail = client.get("/api/v1/projects/p1")
        matches = client.get("/api/v1/projects/p1/matches")
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert listed.status_code == 403
    assert detail.status_code == 403
    assert matches.status_code == 403


def test_hotfix_deploy_has_no_password_auth():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "scripts" / "hotfix_deploy.py").read_text()
    assert "password=" not in text
    assert "VPS_PASS" not in text
    assert "BatchMode=yes" in text


def test_env_production_example_has_no_privileged_secret_values():
    from pathlib import Path

    example = Path(__file__).resolve().parents[2] / ".env.production.example"
    assert example.exists()
    example_text = example.read_text()
    assert "eyJ" not in example_text
    assert "SERVICE_ROLE_KEY=" in example_text


def test_delete_rfq_source_has_no_silent_cascade_fallback():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "app" / "api" / "admin_extended_routes.py").read_text()
    assert "delete_rfq_cascade" in text
    assert 'table(tbl).delete().eq("rfq_project_id"' not in text
    assert "require_admin" in text


def test_permanent_delete_rpc_is_transactional_sql():
    from pathlib import Path

    sql = (
        Path(__file__).resolve().parents[2]
        / "supabase"
        / "migrations"
        / "20260828180000_security_integrity.sql"
    ).read_text()
    assert "CREATE OR REPLACE FUNCTION private.delete_rfq_cascade" in sql
    assert "DELETE FROM public.rfq_projects" in sql
    assert "rfq_permanently_deleted" in sql
    assert "replace_supplier_matches" in sql
