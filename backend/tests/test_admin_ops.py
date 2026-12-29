from app.services.admin_ops import ALLOWED_TRANSITIONS, _next_action


def test_allowed_transitions_block_completed_to_draft():
    assert "draft" not in ALLOWED_TRANSITIONS["completed"]
    assert "recommended" in ALLOWED_TRANSITIONS["completed"]


def test_allowed_transitions_cancel_from_quotes():
    assert "cancelled" in ALLOWED_TRANSITIONS["quotes_received"]


def test_next_action_blocked_wins():
    assert "Unblock" in _next_action({"status": "normalized", "blocked_reason": "waiting on buyer"})


def test_next_action_for_pending_review():
    assert "Human review" in _next_action({"status": "pending_review"})
