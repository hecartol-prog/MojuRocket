from app.services.service_cases import customer_status_for


def test_service_case_status_mapping_does_not_expose_extracting():
    assert customer_status_for("extracting") == "under_review"
    assert customer_status_for("rfq_dispatched") == "sourcing"
    assert customer_status_for("normalized") == "quote_comparison"
