from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.errors import APIError
from app.main import app
from app.services import registration


class _AlreadyRegistered(Exception):
    def __init__(self, message: str = "User already registered", code: str = "email_exists"):
        super().__init__(message)
        self.code = code
        self.status = 422


def _admin(*, create=None, users=None, update=None):
    admin = MagicMock()
    if isinstance(create, BaseException):
        admin.create_user.side_effect = create
    elif create is not None:
        admin.create_user.return_value = create
    if users is not None:
        admin.list_users.return_value = users
    if isinstance(update, BaseException):
        admin.update_user_by_id.side_effect = update
    elif update is not None:
        admin.update_user_by_id.return_value = update
    return admin


def _supabase(admin):
    return SimpleNamespace(auth=SimpleNamespace(admin=admin))


def test_register_buyer_creates_unconfirmed_user():
    admin = _admin(create=SimpleNamespace(user=SimpleNamespace(id="user-1")))
    resend = MagicMock()
    supabase = SimpleNamespace(auth=SimpleNamespace(admin=admin, resend=resend))
    with patch("app.services.registration.get_supabase", return_value=supabase):
        result = registration.register_buyer(
            email="ada@example.com",
            password="password1",
            full_name="Ada Buyer",
            company_name="Ada Co",
        )
    assert result == {"ok": True, "needs_verification": True}
    admin.create_user.assert_called_once()
    payload = admin.create_user.call_args.args[0]
    assert payload["email"] == "ada@example.com"
    assert payload["password"] == "password1"
    assert payload["email_confirm"] is False
    assert payload["user_metadata"] == {"full_name": "Ada Buyer", "company_name": "Ada Co"}
    assert payload["app_metadata"] == {"role": "buyer"}
    admin.update_user_by_id.assert_not_called()
    resend.assert_called()


def test_register_buyer_heals_unconfirmed_duplicate():
    existing = SimpleNamespace(id="user-9", email="ada@example.com", email_confirmed_at=None, confirmed_at=None)
    admin = _admin(create=_AlreadyRegistered(), users=[existing], update=SimpleNamespace(user=existing))
    resend = MagicMock()
    supabase = SimpleNamespace(auth=SimpleNamespace(admin=admin, resend=resend))
    with patch("app.services.registration.get_supabase", return_value=supabase):
        result = registration.register_buyer(
            email="ada@example.com",
            password="new-pass-99",
            full_name="Ada Buyer",
            company_name="Ada Co",
        )
    assert result == {"ok": True, "needs_verification": True}
    admin.update_user_by_id.assert_called_once()
    user_id, attrs = admin.update_user_by_id.call_args.args
    assert user_id == "user-9"
    assert attrs["password"] == "new-pass-99"
    assert "email_confirm" not in attrs
    resend.assert_called()


def test_register_buyer_rejects_confirmed_duplicate():
    existing = SimpleNamespace(
        id="user-9",
        email="ada@example.com",
        email_confirmed_at="2026-01-01T00:00:00Z",
        confirmed_at="2026-01-01T00:00:00Z",
    )
    admin = _admin(create=_AlreadyRegistered(), users=[existing])
    with patch("app.services.registration.get_supabase", return_value=_supabase(admin)):
        with pytest.raises(APIError) as exc:
            registration.register_buyer(
                email="ada@example.com",
                password="password1",
                full_name="Ada Buyer",
                company_name="Ada Co",
            )
    assert exc.value.status_code == 409
    assert exc.value.error_code == "already_registered"
    admin.update_user_by_id.assert_not_called()


def test_register_buyer_returns_503_without_service_role():
    with patch("app.services.registration.get_supabase", side_effect=RuntimeError("Supabase is not configured.")):
        with pytest.raises(APIError) as exc:
            registration.register_buyer(
                email="ada@example.com",
                password="password1",
                full_name="Ada Buyer",
                company_name="Ada Co",
            )
    assert exc.value.status_code == 503
    assert exc.value.error_code == "auth_unavailable"


def test_register_route_creates_user():
    admin = _admin(create=SimpleNamespace(user=SimpleNamespace(id="user-1")))
    resend = MagicMock()
    supabase = SimpleNamespace(auth=SimpleNamespace(admin=admin, resend=resend))
    with patch("app.services.registration.get_supabase", return_value=supabase):
        response = TestClient(app).post(
            "/api/v1/auth/register",
            json={
                "email": "Ada@Example.com",
                "password": "password1",
                "full_name": "Ada Buyer",
                "company_name": "Ada Co",
            },
        )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "needs_verification": True}
    assert admin.create_user.call_args.args[0]["email"] == "ada@example.com"
    assert admin.create_user.call_args.args[0]["email_confirm"] is False


def test_register_route_creates_supplier_role_in_app_metadata():
    admin = _admin(create=SimpleNamespace(user=SimpleNamespace(id="supplier-1")))
    resend = MagicMock()
    supabase = SimpleNamespace(auth=SimpleNamespace(admin=admin, resend=resend))
    with patch("app.services.registration.get_supabase", return_value=supabase):
        response = TestClient(app).post(
            "/api/v1/auth/register",
            json={
                "email": "factory@example.com",
                "password": "password1",
                "full_name": "Factory Owner",
                "company_name": "Precision Mold Co",
                "role": "supplier",
            },
        )
    assert response.status_code == 200
    payload = admin.create_user.call_args.args[0]
    assert payload["app_metadata"] == {"role": "supplier"}
    assert payload["user_metadata"]["company_name"] == "Precision Mold Co"


def test_register_route_rejects_unapproved_role():
    response = TestClient(app).post(
        "/api/v1/auth/register",
        json={
            "email": "admin@example.com",
            "password": "password1",
            "full_name": "Not Admin",
            "company_name": "Bad Co",
            "role": "muju_admin",
        },
    )
    assert response.status_code == 422


def test_supplier_profile_is_initialized_separately_from_qualification():
    from app.api.routes import _ensure_supplier_profile
    from app.core.auth import CurrentUser

    calls: list[tuple[str, object]] = []

    class Query:
        def __init__(self, table_name):
            self.table_name = table_name
            self.operation = "select"
            self.payload = None

        def select(self, *args, **kwargs):
            return self

        def eq(self, *args, **kwargs):
            return self

        def limit(self, *args, **kwargs):
            return self

        def insert(self, payload):
            self.operation = "insert"
            self.payload = payload
            return self

        def execute(self):
            calls.append((self.operation, self.payload))
            data = [] if self.operation == "select" else [{"id": "supplier-1"}]
            return SimpleNamespace(data=data)

    supplier_user = CurrentUser(
        id="user-1",
        email="factory@example.com",
        full_name="Factory Owner",
        role="supplier",
        company_id="company-1",
        company_name="Precision Mold Co",
        onboarding_status="active",
    )
    with patch("app.api.routes.table", side_effect=Query):
        _ensure_supplier_profile(supplier_user, "company-1", "Precision Mold Co")

    insert = next(payload for operation, payload in calls if operation == "insert")
    assert insert == {
        "company_id": "company-1",
        "company_name": "Precision Mold Co",
        "manufacturing_processes": ["injection_mold"],
    }


def test_supplier_profile_provisioning_is_idempotent():
    from app.api.routes import _ensure_supplier_profile
    from app.core.auth import CurrentUser

    query = MagicMock()
    query.select.return_value = query
    query.eq.return_value = query
    query.limit.return_value = query
    query.execute.return_value = SimpleNamespace(data=[{"id": "supplier-1"}])
    supplier_user = CurrentUser(
        id="user-1",
        email="factory@example.com",
        full_name="Factory Owner",
        role="supplier",
        company_id="company-1",
        company_name="Precision Mold Co",
        onboarding_status="active",
    )
    with patch("app.api.routes.table", return_value=query) as table_fn:
        _ensure_supplier_profile(supplier_user, "company-1", "Precision Mold Co")

    table_fn.assert_called_once_with("suppliers")
    query.insert.assert_not_called()


def test_register_route_conflict_for_confirmed_user():
    existing = SimpleNamespace(
        id="user-9",
        email="ada@example.com",
        email_confirmed_at="2026-01-01T00:00:00Z",
        confirmed_at="2026-01-01T00:00:00Z",
    )
    admin = _admin(create=_AlreadyRegistered(), users=[existing])
    with patch("app.services.registration.get_supabase", return_value=_supabase(admin)):
        response = TestClient(app).post(
            "/api/v1/auth/register",
            json={
                "email": "ada@example.com",
                "password": "password1",
                "full_name": "Ada Buyer",
                "company_name": "Ada Co",
            },
        )
    assert response.status_code == 409
    body = response.json()
    assert body["error_code"] == "already_registered"
    assert "already exists" in body["message"].lower() or "sign in" in body["message"].lower()
