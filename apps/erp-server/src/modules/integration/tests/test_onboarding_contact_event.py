import json
from unittest.mock import Mock

import pytest

from modules.integration.feishu import approval_websocket as websocket
from modules.integration.feishu.event_verifier import VerificationError


def test_hr_contact_event_is_routed_on_existing_sdk_connection(monkeypatch, settings):
    settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED = True
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-a"]
    enqueue = Mock()
    monkeypatch.setattr(
        "modules.integration.feishu.onboarding_contact_event.close_old_connections", Mock()
    )
    monkeypatch.setattr("modules.hr.services.enqueue_activation_for_feishu_event", enqueue)
    dispatcher = websocket.build_dispatcher(Mock())
    event = {
        "schema": "2.0",
        "header": {
            "event_id": "event-1",
            "event_type": "contact.user.updated_v3",
            "app_id": "cli_hr",
            "tenant_key": "tenant-a",
        },
        "event": {"object": {"open_id": "ou_employee", "status": {"is_activated": True}}},
    }
    dispatcher._do_without_validation(json.dumps(event).encode())
    enqueue.assert_called_once_with(app_id="cli_hr", tenant_key="tenant-a", open_id="ou_employee")

    for key in ("app_id", "tenant_key"):
        invalid_event = {**event, "header": {**event["header"], key: "unexpected"}}
        with pytest.raises(VerificationError):
            dispatcher._do_without_validation(json.dumps(invalid_event).encode())
    assert enqueue.call_count == 1


@pytest.mark.parametrize(
    ("employee_no", "flags", "expected"),
    [
        ("MCE100", {"is_activated": True}, "activated"),
        ("MCE100", {"is_activated": False}, "waiting"),
        ("MCE100", {"is_activated": True, "is_unjoin": True}, "waiting"),
        ("MCE100", {"is_activated": True, "is_frozen": True}, "review"),
        ("MCE999", {"is_activated": True}, "review"),
    ],
)
def test_activation_requires_the_bound_employee_number(monkeypatch, employee_no, flags, expected):
    from modules.integration.feishu.apps import FeishuApp
    from modules.integration.use_cases import onboarding_activation

    monkeypatch.setattr(
        onboarding_activation, "onboarding_directory_app", lambda _: FeishuApp("cli_hr", "test")
    )
    status = dict.fromkeys(
        ("is_activated", "is_frozen", "is_exited", "is_resigned", "is_unjoin"), False
    )
    lookup = Mock(
        return_value={"ou_employee": {"employee_no": employee_no, "status": status | flags}}
    )
    monkeypatch.setattr(
        onboarding_activation.FeishuContactClient, "fetch_employment_states", lookup
    )
    assert (
        onboarding_activation.read_onboarding_account_activation(
            app_id="cli_hr", tenant_key="tenant-a", open_id="ou_employee", employee_no="MCE100"
        )
        == expected
    )
    lookup.assert_called_once_with(["ou_employee"])
