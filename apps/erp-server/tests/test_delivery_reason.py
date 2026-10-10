import pytest
from pydantic import ValidationError

from modules.annotation.delivery_schemas import DeliveryAction


@pytest.mark.parametrize(
    "action", ["START", "FINAL_REVIEW", "REOPEN", "SETTLE", "CLOSE", "UPDATE_PLAN", "ESTABLISH"]
)
@pytest.mark.parametrize("reason", ["", " "])
def test_other_delivery_actions_still_require_reason(action, reason):
    with pytest.raises(ValidationError):
        DeliveryAction(version=1, action=action, reason=reason)
