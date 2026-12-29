
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException

from app.core.auth import CurrentUser


def _make_staff_user(user_id: str = "staff-1", company_id: str = "comp-1") -> CurrentUser:
    return CurrentUser(
        id=user_id,
        email="operator@example.com",
        full_name="Moju Operator",
        role="muju_admin",
        company_id=company_id,
        company_name="Moju Operator",
    )



def _make_patch_mocks(monkeypatch, project_id: str, quote_id: str, company_id: str = "comp-1"):
    """Set up the minimal mocks needed to call patch_normalized_quote."""
    from app.services import admin_ops

    monkeypatch.setattr(
        admin_ops,
        "get_project",
        lambda pid, user: {"id": pid, "company_id": company_id},
    )

    existing_row = {
        "id": quote_id,
        "rfq_project_id": project_id,
        "reviewed": False,
        "reviewed_by": None,
        "mold_price": 10000,
        "currency": "USD",
    }

    def mock_table(name):
        m = MagicMock()
        if name == "normalized_quotes":
            # SELECT for existence check
            m.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [existing_row]
            # SELECT for final fetch
            m.select.return_value.eq.return_value.single.return_value.execute.return_value.data = existing_row
            # UPDATE call
            update_result = MagicMock()
            update_result.eq.return_value.execute.return_value.data = [existing_row]
            m.update.return_value = update_result
        return m

    monkeypatch.setattr(admin_ops, "table", mock_table)
    monkeypatch.setattr(admin_ops, "_audit", lambda user, **kwargs: None)
    return admin_ops


def test_patch_normalized_quote_field_correction_does_not_set_reviewed(monkeypatch):
    """A plain field-correction PATCH must NOT auto-set reviewed=True.

    Acceptance criteria: when ``verified`` is absent or falsy in the body,
    ``reviewed`` and ``reviewed_by`` are never added to the update dict.
    """
    from app.services import admin_ops

    staff = _make_staff_user()
    admin_ops = _make_patch_mocks(monkeypatch, "proj-1", "quote-1")

    captured_updates: list[dict] = []

    def capturing_table(name):
        m = MagicMock()
        if name == "normalized_quotes":
            # Existence check
            m.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
                {"id": "quote-1", "rfq_project_id": "proj-1", "mold_price": 10000}
            ]
            # Final fetch
            m.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {
                "id": "quote-1", "reviewed": False, "reviewed_by": None
            }

            def capture_update(update_dict):
                captured_updates.append(update_dict)
                r = MagicMock()
                r.eq.return_value.execute.return_value.data = [{}]
                return r

            m.update = capture_update
        return m

    monkeypatch.setattr(admin_ops, "table", capturing_table)
    monkeypatch.setattr(admin_ops, "_audit", lambda user, **kwargs: None)
    monkeypatch.setattr(admin_ops, "get_project", lambda pid, user: {"id": pid, "company_id": "comp-1"})

    admin_ops.patch_normalized_quote(
        user=staff,
        project_id="proj-1",
        quote_id="quote-1",
        body={"mold_price": 12000, "currency": "USD"},
    )

    assert len(captured_updates) == 1
    update = captured_updates[0]
    assert "reviewed" not in update, "reviewed must not be set for plain field correction"
    assert "reviewed_by" not in update, "reviewed_by must not be set for plain field correction"


def test_patch_normalized_quote_with_verified_true_marks_human_reviewed(monkeypatch):
    """When ``verified: true`` is in the body, reviewed and reviewed_by ARE set.

    Acceptance criteria: explicit human verification flag causes the record to be
    marked as human-reviewed; without it the flag stays unset.
    """
    from app.services import admin_ops

    staff = _make_staff_user(user_id="operator-99")
    captured_updates: list[dict] = []

    def capturing_table(name):
        m = MagicMock()
        if name == "normalized_quotes":
            m.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
                {"id": "quote-2", "rfq_project_id": "proj-2", "mold_price": 9000}
            ]
            m.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {
                "id": "quote-2", "reviewed": True, "reviewed_by": "operator-99"
            }

            def capture_update(update_dict):
                captured_updates.append(update_dict)
                r = MagicMock()
                r.eq.return_value.execute.return_value.data = [{}]
                return r

            m.update = capture_update
        return m

    monkeypatch.setattr(admin_ops, "table", capturing_table)
    monkeypatch.setattr(admin_ops, "_audit", lambda user, **kwargs: None)
    monkeypatch.setattr(admin_ops, "get_project", lambda pid, user: {"id": pid, "company_id": "comp-1"})

    result = admin_ops.patch_normalized_quote(
        user=staff,
        project_id="proj-2",
        quote_id="quote-2",
        body={"mold_price": 9500, "verified": True},
    )

    assert len(captured_updates) == 1
    update = captured_updates[0]
    assert update.get("reviewed") is True, "reviewed must be True when verified=True"
    assert update.get("reviewed_by") == "operator-99", "reviewed_by must be set to the operator's user id"
    # Also verify the final fetch result passes through
    assert result["reviewed"] is True


def test_patch_normalized_quote_route_passes_verified_flag(monkeypatch):
    """HTTP schema NormalizedQuotePatchIn must forward ``verified`` and ignore raw ``reviewed``."""
    from app.api.routes import NormalizedQuotePatchIn, admin_patch_normalized_quote
    from app.services import admin_ops

    staff = _make_staff_user(user_id="operator-http")
    captured_bodies: list[dict] = []

    def fake_patch(user, project_id, quote_id, body):
        captured_bodies.append(body)
        return {"id": quote_id, "reviewed": bool(body.get("verified"))}

    monkeypatch.setattr(admin_ops, "patch_normalized_quote", fake_patch)

    # Raw `reviewed` field must not be accepted directly into the schema dump
    spoofed = NormalizedQuotePatchIn(mold_price=11000, reviewed=True)  # type: ignore[call-arg]
    admin_patch_normalized_quote("proj-1", "quote-1", spoofed, user=staff)
    assert "reviewed" not in captured_bodies[0]
    assert "verified" not in captured_bodies[0]

    # Explicit `verified=True` must be forwarded
    explicit = NormalizedQuotePatchIn(mold_price=11000, verified=True)
    res = admin_patch_normalized_quote("proj-1", "quote-1", explicit, user=staff)
    assert captured_bodies[1].get("verified") is True
    assert res["reviewed"] is True
