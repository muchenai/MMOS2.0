import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from modules.integration.feishu import project_incentive_websocket as channel
from modules.integration.feishu.event_verifier import VerificationError


def test_project_chat_open_is_acknowledged_without_creating_approval_work(monkeypatch):
    monkeypatch.setattr(
        channel,
        "check_observation_config",
        lambda: (
            SimpleNamespace(app_id="app"),
            SimpleNamespace(tenant_key="tenant", approval_code="a"),
        ),
    )
    receiver = Mock()
    dispatcher = channel.build_dispatcher(receiver, parser=channel._parse_dispatch)
    header = {
        "event_type": "im.chat.access_event.bot_p2p_chat_entered_v1",
        "app_id": "app",
        "tenant_key": "tenant",
        "event_id": "e1",
    }
    chat = {"chat_id": "oc_test", "operator_id": {"open_id": "ou_test"}}
    event = {"schema": "2.0", "header": header, "event": chat}
    body = json.dumps(event).encode()
    dispatcher._do_without_validation(body)
    receiver.handle_sdk_event.assert_not_called()
    with pytest.raises(VerificationError):
        channel._parse(body)
    for invalid in [
        {"schema": "1.0"},
        {"type": "event_callback"},
        {"header": {**header, "event_type": "approval.instance.status_changed_v4"}},
        {"header": {**header, "tenant_key": "wrong"}},
        {"header": {**header, "app_id": "wrong"}},
        {"header": {**header, "event_id": ""}},
        {"event": {**chat, "approval_code": "a"}},
        {"event": {**chat, "operator_id": {}}},
        {"event": {"chat_id": "oc_test"}},
    ]:
        with pytest.raises(VerificationError):
            dispatcher._do_without_validation(json.dumps(event | invalid).encode())
    with pytest.raises(VerificationError):
        dispatcher._do_without_validation(body.replace(b'"schema":', b'"schema": "2.0", "schema":'))
    receiver.handle_sdk_event.assert_not_called()
    approval = {
        "type": "event_callback",
        "ts": "1735012800",
        "uuid": "e2",
        "event": {
            "type": "approval_instance",
            "app_id": "app",
            "tenant_key": "tenant",
            "status": "APPROVED",
            "approval_code": "a",
            "instance_code": "instance",
            "operate_time": 1735012800000,
        },
    }
    dispatcher._do_without_validation(json.dumps(approval).encode())
    receiver.handle_sdk_event.assert_called_once()
