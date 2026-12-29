# ═══════════════════════════════════════════════════════════════════════════
# Supplier Monetization — RETIRED for Year-1
# ═══════════════════════════════════════════════════════════════════════════
# The credit system is DISABLED in Year-1.
# The authoritative commercial model is:
#   $299/year membership + 10-opportunity guarantee
#   (see app.services.payments.membership)
#
# This module preserves read-only functions for historical data access
# but DISABLES all credit consumption, debit, and gating functions.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from app.core.logging import logger
from app.db.client import insert_audit, table


# ---------------------------------------------------------------------------
# LEGACY constants — preserved for historical reference only
# These are NOT used in any active commercial path.
# ---------------------------------------------------------------------------

MEMBERSHIP_CREDITS = {
    "free": 0,
    "starter": 5,
    "professional": 20,
    "enterprise": 100,
}

RFQ_CREDIT_COST = {
    "view_details": 1,
    "submit_quote": 0,
    "unlock_full_specs": 2,
    "data_contribution_reward": 3,
}


# ---------------------------------------------------------------------------
# Year-1: Credits are DISABLED
# ---------------------------------------------------------------------------

CREDITS_DISABLED = True  # Single flag: credits are not part of Year-1


def get_supplier_membership(supplier_id: str) -> dict[str, Any] | None:
    """Get the active membership for a supplier (legacy table, read-only)."""
    resp = (
        table("supplier_memberships")
        .select("*, pricing_plans(name, description, price_cents, features)")
        .eq("supplier_id", supplier_id)
        .eq("status", "active")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_credit_balance(supplier_id: str) -> int:
    """Get current RFQ credit balance (historical, not used for gating)."""
    resp = table("suppliers").select("rfq_credit_balance").eq("id", supplier_id).execute()
    if not resp.data:
        return 0
    return resp.data[0].get("rfq_credit_balance") or 0


# ---------------------------------------------------------------------------
# DISABLED functions — these raise or no-op in Year-1
# ---------------------------------------------------------------------------


def debit_credits(supplier_id: str, amount: int, reason: str, reference_id: str | None = None, actor_id: str | None = None) -> int:
    """DISABLED in Year-1. Credits are not consumed."""
    raise HTTPException(
        status.HTTP_402_PAYMENT_REQUIRED,
        "Credit system is not available. Active membership provides unlimited access.",
    )


def credit_credits(supplier_id: str, amount: int, reason: str, reference_id: str | None = None, actor_id: str | None = None) -> int:
    """DISABLED in Year-1. Credits are not granted."""
    raise HTTPException(
        status.HTTP_400_BAD_REQUEST,
        "Credit system is not available in Year-1.",
    )


def get_credit_history(supplier_id: str, limit: int = 50, offset: int = 0) -> list[dict]:
    """Get credit transaction history (read-only, historical records)."""
    resp = (
        table("rfq_credit_transactions")
        .select("*")
        .eq("supplier_id", supplier_id)
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return resp.data


def check_rfq_access(supplier_id: str, rfq_request_id: str, action: str = "view_details") -> dict[str, Any]:
    """Check RFQ access — Year-1 model: active membership = full access."""
    from app.services.payments.membership import is_membership_active

    if is_membership_active(supplier_id):
        return {
            "allowed": True,
            "cost": 0,
            "balance": 0,
            "reason": "Active membership — unlimited access",
            "model": "membership",
        }

    return {
        "allowed": False,
        "cost": 0,
        "balance": 0,
        "reason": "No active membership. Purchase $299/year membership for access.",
        "model": "membership",
    }


def reward_data_contribution(supplier_id: str, quotation_id: str, actor_id: str | None = None) -> int:
    """DISABLED in Year-1. Data contribution rewards are not available."""
    raise HTTPException(
        status.HTTP_400_BAD_REQUEST,
        "Data contribution rewards are not available in Year-1.",
    )
