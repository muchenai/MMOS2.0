import json
from unittest.mock import Mock

from django.test import RequestFactory
from ninja.errors import HttpError

from modules.integration import api
from modules.integration.feishu.event_verifier import VerificationChallenge, VerificationError
from modules.integration.use_cases import outing_approval


def request(body=b"{}", headers=None):
    factory = RequestFactory()
    return factory.post(
        "/api/v1/integrations/feishu/approval/events",
        data=body,
        content_type="application/json",
        **(headers or {}),
    )


def test_approval_callback_returns_challenge(monkeypatch):
    monkeypatch.setattr(
        api.services,
        "receive_approval_request",
        lambda body, headers: VerificationChallenge("challenge-value"),
    )

    response = api.feishu_approval_event(request())

    assert response.status_code == 200
    assert json.loads(response.content) == {"challenge": "challenge-value"}


def test_approval_callback_acknowledges_verified_event(monkeypatch):
    monkeypatch.setattr(
        api.services,
        "receive_approval_request",
        lambda body, headers: object(),
    )

    response = api.feishu_approval_event(request())

    assert response.status_code == 200
    assert json.loads(response.content) == {"code": "ok"}


def test_approval_callback_rejects_invalid_signature(monkeypatch):
    monkeypatch.setattr(
        api.services,
        "receive_approval_request",
        lambda body, headers: (_ for _ in ()).throw(VerificationError()),
    )

    response = api.feishu_approval_event(request())

    assert response.status_code == 400
    assert json.loads(response.content)["code"] == "invalid_approval_event"


def test_approval_callback_exposes_configuration_blocker(monkeypatch):
    monkeypatch.setattr(
        api.services,
        "receive_approval_request",
        lambda body, headers: (_ for _ in ()).throw(
            VerificationError("approval_not_configured")
        ),
    )

    response = api.feishu_approval_event(request())

    assert response.status_code == 503
    assert json.loads(response.content)["code"] == "approval_callback_not_configured"


def test_approval_callback_exposes_idempotency_conflict(monkeypatch):
    monkeypatch.setattr(
        api.services,
        "receive_approval_request",
        lambda body, headers: (_ for _ in ()).throw(
            HttpError(409, "审批事件标识与已接收内容冲突")
        ),
    )

    response = api.feishu_approval_event(request())

    assert response.status_code == 409
    assert json.loads(response.content) == {
        "code": "approval_event_conflict",
        "message": "审批事件标识与已接收内容冲突",
    }


def test_outing_readiness_requires_enabled_erp_sync_config(monkeypatch, settings):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli-hr"
    settings.FEISHU_HR_APP_SECRET = "secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    configs = Mock()
    filtered = Mock()
    filtered.exists.return_value = False
    configs.filter.return_value = filtered
    monkeypatch.setattr(outing_approval, "outing_configs", lambda: configs)

    assert outing_approval._feishu_readiness() == "SYNC_CONFIG_NOT_READY"
    configs.filter.assert_called_once_with(
        approval_enabled=True,
        authority_mode="ERP",
        tenant__status="ACTIVE",
    )


def test_outing_readiness_is_ready_only_after_enabled_erp_sync_config(monkeypatch, settings):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli-hr"
    settings.FEISHU_HR_APP_SECRET = "secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    configs = Mock()
    filtered = Mock()
    filtered.exists.return_value = True
    configs.filter.return_value = filtered
    monkeypatch.setattr(outing_approval, "outing_configs", lambda: configs)

    assert outing_approval._feishu_readiness() == "READY"
