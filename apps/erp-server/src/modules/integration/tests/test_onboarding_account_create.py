import json
from datetime import timedelta
from email.utils import format_datetime
from uuid import uuid4

import httpx
import pytest
from django.utils import timezone

from modules.integration.feishu.apps import FeishuApp
from modules.integration.feishu.oauth_client import FeishuError
from modules.integration.use_cases import onboarding_provisioning as provider


@pytest.mark.parametrize(
    "variant",
    ["success", "no_date", "wrong_identity", "timeout", "phone_used", "denied", "foreign_date"],
)
def test_official_create_contract_uses_one_reference_and_validated_receipt(
    settings, monkeypatch, variant
):
    settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED = True
    monkeypatch.setattr(provider, "_app", lambda *_: FeishuApp("test-app", "fixture-only"))
    monkeypatch.setattr(provider, "_write_config", lambda *_: True)
    ref = uuid4()
    seen = []

    def handle(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        seen.append(request)
        assert request.method == "POST" and request.url.path == "/open-apis/contact/v3/users"
        assert request.url.params["client_token"] == str(ref)
        assert request.url.params["department_id_type"] == "open_department_id"
        body = json.loads(request.content)
        assert body["user_id"] == "mmos" + ref.hex
        assert body["employee_no"] == "MCE82" and body["department_ids"] == ["od-test"]
        assert body["employee_type"] == 1
        if variant == "timeout":
            raise httpx.ReadTimeout("test")
        if variant in ("phone_used", "denied"):
            return httpx.Response(
                400 if variant == "phone_used" else 403,
                json={"code": 41001 if variant == "phone_used" else 40004},
            )
        date = timezone.now() - (timedelta(days=6) if variant == "foreign_date" else timedelta())
        return httpx.Response(
            200,
            headers={} if variant == "no_date" else {"Date": format_datetime(date, usegmt=True)},
            json={
                "code": 0,
                "data": {
                    "user": {
                        "user_id": body["user_id"],
                        "open_id": "ou_match",
                        "employee_no": "MCE-other" if variant == "wrong_identity" else "MCE82",
                        "join_time": 1,
                    }
                },
            },
        )

    payload = dict(
        app_id="test-app",
        tenant_key="test",
        employee_no="MCE82",
        reference=ref,
        name="隔离用户",
        phone="13000000001",
        department_id="od-test",
        transport=httpx.MockTransport(handle),
    )
    if variant in {"success", "no_date", "foreign_date"}:
        open_id, created = provider.create_onboarding_company_account(**payload)
        assert open_id == "ou_match"
        assert (created is not None) == (variant == "success")
    else:
        expected = {
            "wrong_identity": "create_unknown",
            "timeout": "create_unknown",
            "phone_used": "create_conflict",
            "denied": "create_rejected",
        }[variant]
        with pytest.raises(FeishuError, match=expected):
            provider.create_onboarding_company_account(**payload)
    assert len(seen) == 1


def test_read_by_original_external_id_never_falls_back_to_name_or_number(monkeypatch):
    from unittest.mock import Mock

    adapter = Mock()
    monkeypatch.setattr(provider, "_app", lambda *_: None)
    monkeypatch.setattr(provider, "FeishuContactClient", lambda **_: adapter)
    adapter.fetch_contact.return_value = {"employee_no": "MCE-other", "open_id": "ou_else"}
    with pytest.raises(FeishuError, match="identity_conflict"):
        provider.find_onboarding_company_account(
            app_id="app", tenant_key="tenant", employee_no="MCE82", expected_user_id="mmosrequest"
        )
    adapter.list_directory_users.assert_not_called()
    adapter.list_directory_users.return_value = [
        {"employee_no": "MCE82", "open_id": "ou_a"},
        {"employee_no": "MCE82", "open_id": "ou_b"},
    ]
    with pytest.raises(FeishuError, match="identity_conflict"):
        provider.find_onboarding_company_account(
            app_id="app", tenant_key="tenant", employee_no="MCE82"
        )


@pytest.mark.parametrize(
    ("raw_type", "expected"),
    [
        (None, 1),
        ("全职", 1),
        ("FULL_TIME", 1),
        ("实习转全职", 1),
        ("在校实习生", 2),
        ("往届实习生", 2),
        ("外包", 3),
        ("兼职劳务", 4),
        ("顾问", 5),
        (2, 2),
    ],
)
def test_create_sends_mapped_feishu_employee_type(settings, monkeypatch, raw_type, expected):
    settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED = True
    monkeypatch.setattr(provider, "_app", lambda *_: FeishuApp("test-app", "fixture-only"))
    monkeypatch.setattr(provider, "_write_config", lambda *_: True)
    ref = uuid4()
    bodies = []

    def handle(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(
            200,
            headers={"Date": format_datetime(timezone.now(), usegmt=True)},
            json={
                "code": 0,
                "data": {
                    "user": {
                        "user_id": body["user_id"],
                        "open_id": "ou_typed",
                        "employee_no": "MCE83",
                    }
                },
            },
        )

    open_id, _ = provider.create_onboarding_company_account(
        app_id="test-app",
        tenant_key="test",
        employee_no="MCE83",
        reference=ref,
        name="类型测试",
        phone="13000000002",
        department_id="od-test",
        employee_type=raw_type,
        transport=httpx.MockTransport(handle),
    )
    assert open_id == "ou_typed"
    assert len(bodies) == 1
    assert bodies[0]["employee_type"] == expected
