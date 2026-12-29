from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import jwt
import pytest
from fastapi import HTTPException
from jwt import InvalidTokenError

from app.core import auth
from app.core.auth import _decode_token, load_current_user


def _hs256(payload: dict, secret: str = "test-secret") -> str:
    return jwt.encode(payload, secret, algorithm="HS256")


def _settings(**overrides):
    base = dict(
        supabase_jwt_secret="test-secret",
        supabase_rest_url="https://example.supabase.co",
        supabase_service_role_key="",
        next_public_supabase_anon_key="",
        app_env="development",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_decode_accepts_hs256_secret():
    token = _hs256(
        {
            "sub": "user-1",
            "email": "buyer@example.com",
            "aud": "authenticated",
            "iss": "https://example.supabase.co/auth/v1",
            "exp": 4102444800,
        }
    )
    with patch("app.core.auth.get_settings", return_value=_settings()):
        claims = _decode_token(token)
    assert claims["sub"] == "user-1"


def test_decode_falls_back_to_auth_api_when_secret_rejects_token():
    token = _hs256(
        {
            "sub": "user-1",
            "email": "buyer@example.com",
            "aud": "authenticated",
            "iss": "https://example.supabase.co/auth/v1",
            "exp": 4102444800,
        },
        secret="other-secret",
    )
    with (
        patch("app.core.auth.get_settings", return_value=_settings(app_env="production", supabase_service_role_key="service")),
        patch("app.core.auth._decode_with_jwks", return_value=None),
        patch("app.core.auth._decode_with_auth_api", return_value={"sub": "user-1", "email": "buyer@example.com"}) as auth_api,
    ):
        claims = _decode_token(token)
    assert claims["sub"] == "user-1"
    auth_api.assert_called_once_with(token)


def test_decode_rejects_token_when_all_verifiers_fail():
    with (
        patch("app.core.auth.get_settings", return_value=_settings(app_env="production", supabase_service_role_key="service")),
        patch("app.core.auth._decode_with_secret", return_value=None),
        patch("app.core.auth._decode_with_jwks", return_value=None),
        patch("app.core.auth._decode_with_auth_api", return_value=None),
    ):
        with pytest.raises(HTTPException) as exc:
            _decode_token("not-a-token")
    assert exc.value.status_code == 401


def test_load_current_user_provisions_missing_profile():
    payload = {
        "sub": "user-1",
        "email": "buyer@example.com",
        "user_metadata": {"full_name": "Ada Buyer", "company_name": "Ada Co"},
        "app_metadata": {},
    }
    created = {
        "id": "user-1",
        "email": "buyer@example.com",
        "full_name": "Ada Buyer",
        "role": "buyer",
        "company_id": None,
        "companies": None,
        "onboarding_status": "pending_email",
        "suspended_at": None,
        "deleted_at": None,
    }

    with (
        patch("app.core.auth._select_user_row", side_effect=[None, created]),
        patch("app.core.auth._user_is_deleted", return_value=False),
        patch("app.core.auth._provision_user_row", return_value=created) as provision,
        patch("app.core.auth._locale_columns", return_value={}),
        patch("app.db.client.rpc_call") as rpc,
    ):
        user = load_current_user(payload)

    provision.assert_called_once()
    rpc.assert_not_called()
    assert user.id == "user-1"
    assert user.company_id is None
    assert user.role == "buyer"
    assert user.needs_email_verification
    assert not user.needs_profile_completion
    assert not user.is_active_buyer


def _buyer_row(**overrides):
    row = {
        "id": "user-1",
        "email": "buyer@example.com",
        "full_name": "Ada Buyer",
        "role": "buyer",
        "company_id": None,
        "companies": None,
        "onboarding_status": "email_verified",
        "suspended_at": None,
        "deleted_at": None,
    }
    row.update(overrides)
    return row


def _rpc_ok(company_id: str = "co-signup"):
    return SimpleNamespace(data={"ok": True, "company_id": company_id, "already_complete": False})


def test_verified_buyer_with_signup_metadata_skips_profile_form():
    payload = {
        "sub": "user-1",
        "email": "buyer@example.com",
        "email_confirmed_at": "2026-09-17T00:00:00Z",
        "user_metadata": {"full_name": "Ada Buyer", "company_name": "Ada Co"},
        "app_metadata": {},
    }
    with (
        patch("app.core.auth._select_user_row", return_value=_buyer_row()),
        patch("app.core.auth._locale_columns", return_value={}),
        patch("app.db.client.rpc_call", return_value=_rpc_ok()) as rpc,
    ):
        user = load_current_user(payload)

    rpc.assert_called_once()
    params = rpc.call_args.args[1]
    assert rpc.call_args.args[0] == "complete_profile_atomic"
    assert params["p_full_name"] == "Ada Buyer"
    assert params["p_company_name"] == "Ada Co"
    assert params["p_country"] is None
    assert params["p_user_country"] is None
    assert user.company_id == "co-signup"
    assert user.company_name == "Ada Co"
    assert user.onboarding_status == "active"
    assert user.is_active_buyer
    assert not user.needs_profile_completion
    assert not user.needs_email_verification


def test_verified_buyer_without_signup_company_still_needs_profile():
    payload = {
        "sub": "user-1",
        "email": "buyer@example.com",
        "email_confirmed_at": "2026-09-17T00:00:00Z",
        "user_metadata": {"full_name": "Ada Buyer"},
        "app_metadata": {},
    }
    with (
        patch("app.core.auth._select_user_row", return_value=_buyer_row()),
        patch("app.core.auth._locale_columns", return_value={}),
        patch("app.db.client.rpc_call") as rpc,
    ):
        user = load_current_user(payload)

    rpc.assert_not_called()
    assert user.company_id is None
    assert user.needs_profile_completion
    assert not user.is_active_buyer


def test_pending_email_with_confirmation_activates_from_signup_metadata():
    payload = {
        "sub": "user-1",
        "email": "buyer@example.com",
        "email_confirmed_at": "2026-09-17T00:00:00Z",
        "user_metadata": {"full_name": "Ada Buyer", "company_name": "Ada Co"},
        "app_metadata": {},
    }
    users_table = MagicMock()
    with (
        patch("app.core.auth._select_user_row", return_value=_buyer_row(onboarding_status="pending_email")),
        patch("app.core.auth._locale_columns", return_value={}),
        patch("app.core.auth.table", return_value=users_table),
        patch("app.db.client.rpc_call", return_value=_rpc_ok()) as rpc,
    ):
        user = load_current_user(payload)

    users_table.update.assert_called_once_with({"onboarding_status": "email_verified"})
    rpc.assert_called_once()
    assert user.is_active_buyer
    assert not user.needs_profile_completion


def test_signup_auto_complete_failure_keeps_profile_form():
    payload = {
        "sub": "user-1",
        "email": "buyer@example.com",
        "email_confirmed_at": "2026-09-17T00:00:00Z",
        "user_metadata": {"full_name": "Ada Buyer", "company_name": "Ada Co"},
        "app_metadata": {},
    }
    with (
        patch("app.core.auth._select_user_row", return_value=_buyer_row()),
        patch("app.core.auth._locale_columns", return_value={}),
        patch("app.db.client.rpc_call", side_effect=RuntimeError("rpc down")),
    ):
        user = load_current_user(payload)

    assert user.company_id is None
    assert user.needs_profile_completion
    assert not user.is_active_buyer


def test_supplier_signup_metadata_does_not_auto_complete():
    payload = {
        "sub": "user-1",
        "email": "supplier@example.com",
        "email_confirmed_at": "2026-09-17T00:00:00Z",
        "user_metadata": {"full_name": "Sam Supplier", "company_name": "Sam Co"},
        "app_metadata": {},
    }
    with (
        patch("app.core.auth._select_user_row", return_value=_buyer_row(role="supplier", full_name="Sam Supplier")),
        patch("app.core.auth._locale_columns", return_value={}),
        patch("app.db.client.rpc_call") as rpc,
    ):
        user = load_current_user(payload)

    rpc.assert_not_called()
    assert user.role == "supplier"
    assert user.company_id is None


def test_existing_company_buyer_does_not_reinvoke_signup_complete():
    payload = {
        "sub": "user-1",
        "email": "buyer@example.com",
        "email_confirmed_at": "2026-09-17T00:00:00Z",
        "user_metadata": {"full_name": "Ada Buyer", "company_name": "Ada Co"},
        "app_metadata": {},
    }
    with (
        patch(
            "app.core.auth._select_user_row",
            return_value=_buyer_row(
                company_id="co-existing",
                companies={"name": "Ada Co"},
                onboarding_status="active",
            ),
        ),
        patch("app.core.auth._locale_columns", return_value={}),
        patch("app.db.client.rpc_call") as rpc,
    ):
        user = load_current_user(payload)

    rpc.assert_not_called()
    assert user.company_id == "co-existing"
    assert user.is_active_buyer
    assert not user.needs_profile_completion


def test_secret_mismatch_is_invalid_token_error():
    with pytest.raises(InvalidTokenError):
        jwt.decode(
            _hs256({"sub": "x", "aud": "authenticated", "exp": 4102444800}, "a"),
            "b",
            algorithms=["HS256"],
            audience="authenticated",
        )


def test_jwks_helper_swallows_network_errors():
    with patch.object(auth, "_jwks_client", side_effect=OSError("dns")):
        assert auth._decode_with_jwks("token", "https://example.supabase.co", "https://example.supabase.co/auth/v1") is None
