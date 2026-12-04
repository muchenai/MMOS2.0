import pytest
from pydantic import ValidationError

from modules.annotation.delivery_schemas import DeliveryAction


@pytest.mark.parametrize(
    "action",
    [
        "START",
        "FINAL_REVIEW",
        "REOPEN",
        "SETTLE",
        "CLOSE",
        "UPDATE_PLAN",
        "ESTABLISH",
        "STAGE_DELIVER",
        "FINAL_DELIVER",
    ],
)
def test_retired_delivery_actions_are_rejected_at_schema_boundary(action):
    with pytest.raises(ValidationError):
        DeliveryAction(version=1, action=action, reason="测试业务证据")


@pytest.mark.parametrize("action", ["PAUSE", "RESUME", "CONFIRM_OPERATING"])
@pytest.mark.parametrize("reason", ["", " "])
def test_active_delivery_actions_accept_optional_reason(action, reason):
    parsed = DeliveryAction(version=1, action=action, reason=reason)
    assert parsed.action == action
    assert parsed.reason == ""
