INTERNAL_TO_CUSTOMER = {
    "draft": "submitted",
    "uploaded": "submitted",
    "extracting": "under_review",
    "analysis_failed": "analysis_failed",
    "pending_review": "under_review",
    "specs_approved": "rfq_ready",
    "cost_ready": "rfq_ready",
    "matching": "sourcing",
    "discovery_unlocked": "sourcing",
    "rfq_dispatched": "sourcing",
    "quotes_received": "supplier_responses",
    "normalized": "quote_comparison",
    "recommended": "recommendation_ready",
    "completed": "completed",
    "cancelled": "cancelled",
}


def customer_status_for(internal_status: str | None) -> str:
    return INTERNAL_TO_CUSTOMER.get(internal_status or "draft", "submitted")
