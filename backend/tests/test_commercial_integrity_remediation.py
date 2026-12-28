from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException


def test_hidden_match_has_no_supplier_identifier():
    from app.services.workflow import _serialize_match

    hidden = _serialize_match(
        {"id": "match-1", "supplier_id": "secret-supplier", "total_score": 80},
        {"company_name": "Secret Factory"},
        revealed=False,
    )
    assert "supplier_id" not in hidden
    assert "company_name" not in hidden
    assert hidden["identity_revealed"] is False


def test_capability_matcher_unwraps_nested_specification_relation():
    from app.services.capability_matching import _extract_rfq_spec

    spec = {"mold_length_mm": 450, "cavity_count": 4}
    assert _extract_rfq_spec([{"spec": spec}]) == spec
    assert _extract_rfq_spec({"spec": spec}) == spec


def test_buyer_pro_gate_is_read_only_and_requires_existing_ledger():
    from app.services.disclosure_gating import can_disclose_rfq_to_buyer

    responses = {
        "rfq_projects": [{"id": "p1", "company_id": "c1"}],
        "buyer_pro_disclosure_ledger": [],
        "disclosure_payments": [],
    }

    class Query:
        def __init__(self, name):
            self.name = name

        def select(self, *args, **kwargs):
            return self

        def eq(self, *args, **kwargs):
            return self

        def order(self, *args, **kwargs):
            return self

        def limit(self, *args, **kwargs):
            return self

        def execute(self):
            return SimpleNamespace(data=responses.get(self.name, []))

    with (
        patch("app.services.disclosure_gating.table", side_effect=lambda name: Query(name)),
        patch("app.services.disclosure_gating.is_buyer_pro_active", return_value=True),
        patch(
            "app.services.disclosure_gating.get_buyer_pro_allowance",
            return_value={"allowance": 50, "consumed": 0, "remaining": 50},
        ),
        patch(
            "app.services.payments.buyer_subscription.get_active_subscription",
            return_value={"id": "sub1"},
        ),
        patch(
            "app.services.payments.buyer_subscription.consume_buyer_pro_disclosure"
        ) as consume,
    ):
        result = can_disclose_rfq_to_buyer(rfq_project_id="p1", buyer_company_id="c1")

    assert result.can_disclose is False
    consume.assert_not_called()


def test_disclosure_status_reflects_explicit_buyer_pro_unlock():
    from app.services.payments.disclosure import get_disclosure_status
    from app.services.payments.pricing import DisclosureFeeResult

    query = MagicMock()
    query.select.return_value = query
    query.eq.return_value = query
    query.limit.return_value = query
    query.execute.side_effect = [
        SimpleNamespace(data=[{"id": "p1"}]),
        SimpleNamespace(data=[]),
    ]
    gate = SimpleNamespace(
        can_disclose=True,
        via_buyer_pro=True,
        via_quote_access=False,
        buyer_pro_active=True,
        buyer_pro_remaining=49,
    )
    fee = DisclosureFeeResult(
        fee_cents=500,
        raw_fee_cents=350,
        reference_cost_cents=500_000,
        currency="USD",
        min_applied=True,
        max_applied=False,
    )
    with (
        patch("app.services.payments.disclosure.table", return_value=query),
        patch("app.services.payments.disclosure.compute_disclosure_fee_for_project", return_value=fee),
        patch("app.services.disclosure_gating.can_disclose_rfq_to_buyer", return_value=gate),
    ):
        status = get_disclosure_status(rfq_project_id="p1", company_id="c1")

    assert status["is_unlocked"] is True
    assert status["unlock_source"] == "buyer_pro"
    assert status["buyer_pro_eligible"] is False


def test_buyer_pro_unlock_rejects_cross_company_before_consumption():
    from app.api.routes import buyer_pro_unlock

    with (
        patch(
            "app.services.payments.disclosure._verify_project_ownership",
            side_effect=HTTPException(status_code=403, detail="Access denied."),
        ),
        patch("app.services.payments.buyer_subscription.consume_buyer_pro_disclosure") as consume,
        pytest.raises(HTTPException) as exc_info,
    ):
        buyer_pro_unlock(
            "company-b-project",
            user=SimpleNamespace(company_id="company-a", id="buyer-a"),
        )

    assert exc_info.value.status_code == 403
    consume.assert_not_called()


def test_fx_aware_recommendation_does_not_rank_raw_nominal_amounts():
    from app.engines.recommendation import build_recommendation

    result = build_recommendation(
        matches=[
            {"supplier_id": "usd", "total_score": 80},
            {"supplier_id": "cny", "total_score": 80},
        ],
        quotes=[
            {"supplier_id": "usd", "mold_price": 9000, "currency": "USD", "anomalies": []},
            {"supplier_id": "cny", "mold_price": 50000, "currency": "CNY", "anomalies": []},
        ],
        suppliers_by_id={
            "usd": {"company_name": "USD Factory"},
            "cny": {"company_name": "CNY Factory"},
        },
        reference={"low_amount": 6000, "target_amount": 8000, "high_amount": 10000, "currency": "USD"},
        spec={},
    )
    assert result["lowest_price_supplier_id"] == "cny"
    assert result["scoring_factors"]["fx_aware"] is True


def test_atomic_opportunity_decrement_uses_rpc_only():
    from app.services.payments.membership import decrement_opportunity

    db = MagicMock()
    db.rpc.return_value.execute.return_value = SimpleNamespace(
        data=[{"decremented": True, "opportunity_id": "opp1", "new_count": 3}]
    )
    with patch("app.db.client.get_supabase", return_value=db):
        result = decrement_opportunity(opportunity_id="opp1")
    db.rpc.assert_called_once_with(
        "atomic_decrement_opportunity_count",
        {"p_opportunity_id": "opp1", "p_reason": "invalidated"},
    )
    assert result["new_count"] == 3


def test_analysis_attempt_claim_is_compare_and_swap():
    from app.services.workflow import claim_analysis_attempt

    db = MagicMock()
    db.rpc.return_value.execute.return_value = SimpleNamespace(data=[{"claimed": True, "attempt": 2}])
    with patch("app.db.client.get_supabase", return_value=db):
        assert claim_analysis_attempt("p1", 1) == 2
    db.rpc.assert_called_once_with(
        "claim_analysis_attempt",
        {"p_project_id": "p1", "p_expected_attempt": 1},
    )


def test_recognized_checkout_missing_entitlement_fails_closed():
    from app.services.payments.stripe_service import _handle_checkout_completed

    with patch(
        "app.services.payments.membership.get_membership_by_checkout_session",
        return_value=None,
    ):
        with pytest.raises(RuntimeError, match="pending supplier membership"):
            _handle_checkout_completed(
                {
                    "id": "cs1",
                    "payment_status": "paid",
                    "metadata": {"payment_type": "supplier_membership"},
                }
            )


def test_unknown_checkout_payment_type_fails_closed():
    from app.services.payments.stripe_service import _handle_checkout_completed

    with pytest.raises(RuntimeError, match="not managed"):
        _handle_checkout_completed(
            {
                "id": "cs_unknown",
                "payment_status": "paid",
                "metadata": {"payment_type": "future_product"},
            }
        )


def test_membership_checkout_requires_active_business_effect():
    from app.services.payments.stripe_service import _handle_checkout_completed

    with (
        patch(
            "app.services.payments.membership.get_membership_by_checkout_session",
            return_value={"id": "membership-1"},
        ),
        patch(
            "app.services.payments.membership.activate_membership",
            return_value={"id": "membership-1", "status": "payment_failed"},
        ),
    ):
        with pytest.raises(RuntimeError, match="activation effect was not completed"):
            _handle_checkout_completed(
                {
                    "id": "cs1",
                    "payment_status": "paid",
                    "metadata": {"payment_type": "supplier_membership"},
                }
            )


def test_admin_dispatch_uses_canonical_specification_relation():
    import inspect
    from app.api.routes import dispatch_opportunities, list_project_opportunities

    dispatch_source = inspect.getsource(dispatch_opportunities)
    opportunities_source = inspect.getsource(list_project_opportunities)
    assert "rfq_specifications(spec)" in dispatch_source
    assert '.get("specifications")' not in dispatch_source
    assert "suppliers(id, company_name, verification_level)" in opportunities_source


def test_admin_matching_uses_production_entrypoint():
    from app.api.admin_extended_routes import get_capability_matches

    query = MagicMock()
    query.select.return_value = query
    query.eq.return_value = query
    query.limit.return_value = query
    query.execute.return_value = SimpleNamespace(
        data=[{
            "id": "p1",
            "company_id": "c1",
            "rfq_specifications": [{"spec": {"cavity_count": 4}}],
        }]
    )
    expected = {"matches": [{"supplier_id": "s1"}], "matching_engine": "capability"}
    with (
        patch("app.api.admin_extended_routes.table", return_value=query),
        patch("app.services.intelligence_pipeline.run_supplier_matching", return_value=expected) as run,
    ):
        result = get_capability_matches("p1", user=MagicMock())

    assert result == expected
    run.assert_called_once_with(
        rfq_project_id="p1",
        spec={"cavity_count": 4},
        user_company_id="c1",
    )


def test_production_cors_excludes_localhost():
    from app.core.config import Settings

    origins = Settings(app_env="production", app_url="https://mojurocket.com").cors_allow_origins
    assert "http://localhost:3000" not in origins
    assert "http://127.0.0.1:3000" not in origins
    assert "http://localhost:3000" not in Settings(app_env="production").cors_allow_origins


def test_integrity_migration_contains_atomic_and_quote_bridge_contracts():
    migration = (
        Path(__file__).resolve().parents[2]
        / "supabase"
        / "migrations"
        / "20260922000000_commercial_integrity_remediation.sql"
    ).read_text()
    for contract in (
        "atomic_consume_buyer_pro_disclosure",
        "atomic_decrement_opportunity_count",
        "claim_analysis_attempt",
        "sync_supplier_portal_quotation",
        "ct_buyer_pro_checkout_uniq",
        "billing_period_start, sequence_number",
    ):
        assert contract in migration
