import json

import httpx
import pytest

from modules.integration.feishu.oauth_client import FeishuError


@pytest.fixture
def applications(settings):
    settings.FEISHU_CLIENT_ID = "cli_login"
    settings.FEISHU_CLIENT_SECRET = "login-test-secret"
    for domain in ("PROJECT", "FINANCE", "HR"):
        setattr(settings, f"FEISHU_{domain}_APP_ID", f"cli_{domain.lower()}")
        setattr(settings, f"FEISHU_{domain}_APP_SECRET", f"{domain}-test-secret")
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"


def test_explicit_domains_never_share_credentials_or_leak_secret(applications):
    from modules.integration.feishu.apps import approval_app, business_app, login_app

    for domain in ("project", "finance", "hr"):
        app = business_app(domain)
        assert app.app_id == f"cli_{domain}"
        assert app.app_secret == f"{domain.upper()}-test-secret"
        assert app.app_secret not in repr(app)
    assert approval_app().app_id == "cli_hr"
    assert login_app().app_id == "cli_login"


def test_missing_business_secret_does_not_fall_back_to_login(applications, settings):
    from modules.integration.feishu.apps import business_app

    settings.FEISHU_FINANCE_APP_SECRET = ""
    with pytest.raises(FeishuError, match="feishu_app_not_configured"):
        business_app("finance").require_credentials()
    with pytest.raises(FeishuError, match="feishu_app_unknown"):
        business_app("payroll")


def test_approval_contact_lookup_uses_hr_app_not_login(applications):
    from modules.integration.feishu.approval_contact_client import FeishuApprovalContactClient

    requests = []

    def respond(request):
        requests.append(request)
        body = {"code": 0, "tenant_access_token": "hr-test-token"}
        if request.method == "GET":
            body = {
                "code": 0,
                "data": {
                    "user": {
                        "user_id": "u1",
                        "open_id": "ou_hr1",
                        "employee_no": "E001",
                    }
                },
            }
        return httpx.Response(200, json=body)

    result = FeishuApprovalContactClient(httpx.MockTransport(respond)).fetch_contact("u1")
    assert result["open_id"] == "ou_hr1"
    assert json.loads(requests[0].content)["app_id"] == "cli_hr"
    assert requests[1].headers["Authorization"] == "Bearer hr-test-token"


def test_historical_approval_app_is_resolved_explicitly(applications):
    from modules.integration.feishu.apps import approval_app_for_id

    assert approval_app_for_id("cli_login").app_secret == "login-test-secret"
    assert approval_app_for_id("cli_hr").app_secret == "HR-test-secret"
    with pytest.raises(FeishuError, match="feishu_app_unknown"):
        approval_app_for_id("cli_finance")


@pytest.mark.parametrize("domain", ["project", "finance", "hr"])
def test_bot_sends_with_own_app_and_stable_message_id(applications, domain):
    from modules.integration.feishu import bot_client

    requests = []

    def respond(request):
        requests.append(request)
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": domain + "-token"})
        return httpx.Response(200, json={"code": 0, "data": {"message_id": "om_test"}})

    result = bot_client.FeishuBotClient(domain, httpx.MockTransport(respond)).send_text(
        "u_test", "ERP 测试通知", message_key="notification-123"
    )
    assert result == "om_test"
    assert json.loads(requests[0].content)["app_id"] == "cli_" + domain
    assert requests[1].headers["Authorization"] == "Bearer " + domain + "-token"
    assert requests[1].url.params["receive_id_type"] == "user_id"
    assert json.loads(requests[1].content)["uuid"]


def test_bot_rejects_cross_app_openid_before_network(applications):
    from modules.integration.feishu import bot_client

    with pytest.raises(FeishuError, match="bot_recipient_invalid"):
        bot_client.FeishuBotClient("finance").send_text(
            "ou_project", "内容", message_key="notification-1"
        )


@pytest.mark.parametrize("status_code", [400, 403])
def test_bot_4xx_feishu_rejection_is_classified_as_rejected_not_unconfirmed(
    applications, status_code
):
    from modules.integration.feishu import bot_client

    def respond(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "hr-token"})
        return httpx.Response(
            status_code,
            json={"code": 230013, "msg": "user not in bot visibility scope"},
        )

    with pytest.raises(FeishuError, match="bot_send_rejected") as exc_info:
        bot_client.FeishuBotClient("hr", httpx.MockTransport(respond)).send_text(
            "u_test", "续签提醒", message_key="notice-4xx"
        )
    assert not isinstance(exc_info.value, bot_client.MessageDeliveryUnconfirmed)


@pytest.mark.parametrize(
    ("status_code", "body", "raise_timeout"),
    [
        (500, {"code": 50000, "msg": "internal"}, False),
        (429, {"code": 99991400, "msg": "rate limited"}, False),
        (400, "not-json-html", False),
        (400, {"code": 0, "data": {"message_id": "om_fake"}}, False),
        (None, None, True),
    ],
)
def test_bot_5xx_429_timeout_and_invalid_body_remain_delivery_unconfirmed(
    applications, status_code, body, raise_timeout
):
    from modules.integration.feishu import bot_client

    def respond(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "hr-token"})
        if raise_timeout:
            raise httpx.ReadTimeout("upstream timed out", request=request)
        if isinstance(body, str):
            return httpx.Response(status_code, text=body)
        return httpx.Response(status_code, json=body)

    with pytest.raises(bot_client.MessageDeliveryUnconfirmed):
        bot_client.FeishuBotClient("hr", httpx.MockTransport(respond)).send_text(
            "u_test", "续签提醒", message_key="notice-unconfirmed"
        )


def test_batch_identity_lookup_requires_exact_coverage(applications):
    from modules.integration.feishu.apps import business_app
    from modules.integration.feishu.contact_client import FeishuContactClient

    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "hr-token"})
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [
                        {"user_id": "u1", "open_id": "ou_hr1", "employee_no": "E1"},
                    ]
                },
            },
        )

    client = FeishuContactClient(httpx.MockTransport(respond), app=business_app("hr"))
    batch = getattr(client, "fetch_contacts_by_user_ids", None)
    assert callable(batch), "缺少按稳定 ID 批量核验入口"
    assert batch(["u1"])["u1"]["open_id"] == "ou_hr1"
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        batch(["u1", "u2"])
