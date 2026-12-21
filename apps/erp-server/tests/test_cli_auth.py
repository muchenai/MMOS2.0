import pytest
from django.core.cache import cache
from django.test import Client

from modules.iam.models import FeishuIdentity
from modules.iam.services import provision_access

pytestmark = pytest.mark.django_db
BASE = "/api/v1/iam/cli"


@pytest.fixture
def employee(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "test-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-test"]
    settings.MMOS_CLI_INSTANCE_ID = "test-instance"
    cache.clear()
    login = provision_access(tenant_key="tenant-test", employee_no="E1", display_name="Employee")
    identity = FeishuIdentity.objects.create(
        user=login.user,
        app_id="test-app",
        tenant_key="tenant-test",
        open_id="open",
        employee_no="E1",
    )
    browser = Client()
    browser.force_login(login.user)
    session = browser.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = login.user.auth_version
    session.save()
    return login.user, browser


def post(client, path, data, **headers):
    return client.post(path, data, content_type="application/json", **headers)


def pair(client, browser, scopes=None, *, confirm_high_risk=True):
    scopes = scopes if scopes is not None else ["project:read", "quotation:read"]
    created = post(
        client,
        BASE + "/device-requests",
        {"device_name": "test PC", "scopes": scopes},
    )
    assert created.status_code == 200, created.content
    device = created.json()["data"]
    approved = post(
        browser,
        f"{BASE}/device-requests/{device['id']}/consent",
        {"approved": True, "scopes": scopes, "confirm_high_risk": confirm_high_risk},
    )
    assert approved.status_code == 200, approved.content
    claimed = post(
        client,
        f"{BASE}/device-requests/{device['id']}/token",
        {"device_secret": device["device_secret"]},
    )
    assert claimed.status_code == 200, claimed.content
    return device, claimed.json()["data"]


def test_pairing_refresh_reuse_revokes_entire_grant(client, employee):
    user, browser = employee
    device, tokens = pair(client, browser)
    assert tokens["access_token"] != tokens["refresh_token"]
    response = client.get(BASE + "/session", HTTP_AUTHORIZATION="Bearer " + tokens["access_token"])
    assert response.json()["data"]["actor"]["id"] == user.pk
    rotated = post(client, BASE + "/tokens/refresh", {"refresh_token": tokens["refresh_token"]})
    assert rotated.status_code == 200
    reuse = post(client, BASE + "/tokens/refresh", {"refresh_token": tokens["refresh_token"]})
    assert reuse.json()["error"]["code"] == "REFRESH_REUSED"
    assert (
        client.get(
            BASE + "/session", HTTP_AUTHORIZATION="Bearer " + rotated.json()["data"]["access_token"]
        ).status_code
        == 401
    )
    assert (
        post(
            client,
            f"{BASE}/device-requests/{device['id']}/token",
            {"device_secret": device["device_secret"]},
        ).json()["error"]["code"]
        == "ALREADY_CLAIMED"
    )


def test_bearer_does_not_authenticate_browser_routes_and_mixed_rejected(client, employee):
    _, browser = employee
    _, tokens = pair(client, browser)
    header = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    assert client.get("/api/v1/annotation-projects/projects", **header).status_code == 401
    assert browser.get(BASE + "/session", **header).json()["error"]["code"] == "MIXED_AUTH"


def test_live_auth_version_invalidates_cli(client, employee):
    user, browser = employee
    _, tokens = pair(client, browser)
    user.auth_version += 1
    user.save(update_fields=["auth_version"])
    assert (
        client.get(
            BASE + "/session", HTTP_AUTHORIZATION="Bearer " + tokens["access_token"]
        ).status_code
        == 401
    )


def test_unknown_scopes_and_denial(client, employee):
    _, browser = employee
    assert (
        post(
            client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["unknown:write"]}
        ).status_code
        == 422
    )
    created = post(
        client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
    ).json()["data"]
    path = f"{BASE}/device-requests/{created['id']}"
    assert post(browser, path + "/consent", {"approved": False, "scopes": []}).status_code == 200
    assert (
        post(client, path + "/token", {"device_secret": created["device_secret"]}).json()["error"][
            "code"
        ]
        == "ACCESS_DENIED"
    )


def test_tokens_persist_only_hashes_and_cancel_recovers_response_loss(client, employee):
    from modules.iam.models import CliCredential, CliDeviceRequest

    _, browser = employee
    device, tokens = pair(client, browser)
    assert not CliCredential.objects.filter(token_hash=tokens["access_token"]).exists()
    assert CliDeviceRequest.objects.get(pk=device["id"]).secret_hash != device["device_secret"]
    path = f"{BASE}/device-requests/{device['id']}"
    assert (
        post(client, path + "/cancel", {"device_secret": device["device_secret"]}).status_code
        == 200
    )
    assert (
        client.get(
            BASE + "/session", HTTP_AUTHORIZATION="Bearer " + tokens["access_token"]
        ).status_code
        == 401
    )


def test_consent_requires_csrf(employee):
    from django.test import Client

    _, browser = employee
    raw = Client()
    device = post(
        raw, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
    ).json()["data"]
    browser.enforce_csrf_checks = True
    browser.handler.enforce_csrf_checks = True
    assert (
        post(
            browser,
            f"{BASE}/device-requests/{device['id']}/consent",
            {"approved": True, "scopes": ["project:read"]},
        ).status_code
        == 403
    )


def test_expired_request_and_access_refresh_logout(client, employee):
    from datetime import timedelta

    from django.utils import timezone

    from modules.iam.models import CliCredential, CliDeviceRequest

    _, browser = employee
    device, tokens = pair(client, browser)
    CliCredential.objects.filter(kind="access").update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert (
        post(client, BASE + "/logout", {"refresh_token": tokens["refresh_token"]}).status_code
        == 200
    )
    CliDeviceRequest.objects.filter(pk=device["id"]).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert (
        post(
            client,
            f"{BASE}/device-requests/{device['id']}/token",
            {"device_secret": device["device_secret"]},
        ).json()["error"]["code"]
        == "EXPIRED_REQUEST"
    )


def test_logout_only_revokes_presented_grant(client, employee):
    _, browser = employee
    _, first = pair(client, browser)
    _, second = pair(client, browser)
    assert (
        post(
            client, BASE + "/logout", {}, HTTP_AUTHORIZATION="Bearer " + first["access_token"]
        ).status_code
        == 200
    )
    assert (
        client.get(
            BASE + "/session", HTTP_AUTHORIZATION="Bearer " + second["access_token"]
        ).status_code
        == 200
    )


def test_pairing_rate_limit_and_poll_interval(client, employee):
    _, _browser = employee
    device = post(
        client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
    ).json()["data"]
    path = f"{BASE}/device-requests/{device['id']}/token"
    assert (
        post(client, path, {"device_secret": device["device_secret"]}).json()["error"]["code"]
        == "AUTHORIZATION_PENDING"
    )
    assert (
        post(client, path, {"device_secret": device["device_secret"]}).json()["error"]["code"]
        == "SLOW_DOWN"
    )
    for _ in range(9):
        assert (
            post(
                client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
            ).status_code
            == 200
        )
    assert (
        post(
            client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
        ).status_code
        == 429
    )


@pytest.mark.parametrize("change", ["inactive", "identity", "login_grant", "tenant"])
def test_live_identity_changes_reject_token(client, employee, settings, change):
    from modules.iam.models import LoginGrant

    user, browser = employee
    _, tokens = pair(client, browser)
    if change == "inactive":
        user.is_active = False
        user.save(update_fields=["is_active"])
    elif change == "identity":
        FeishuIdentity.objects.filter(user=user).update(is_active=False)
    elif change == "login_grant":
        LoginGrant.objects.filter(user=user).update(is_active=False)
    else:
        settings.FEISHU_ALLOWED_TENANT_KEYS = ["different"]
    assert (
        client.get(
            BASE + "/session", HTTP_AUTHORIZATION="Bearer " + tokens["access_token"]
        ).status_code
        == 401
    )


def test_instance_change_invalidates_credentials(client, employee, settings):
    _, browser = employee
    _, tokens = pair(client, browser)
    settings.MMOS_CLI_INSTANCE_ID = "replacement-instance"
    assert (
        client.get(
            BASE + "/session", HTTP_AUTHORIZATION="Bearer " + tokens["access_token"]
        ).status_code
        == 401
    )
    assert (
        post(
            client, BASE + "/tokens/refresh", {"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 401
    )


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("operation", ["claim", "refresh"])
def test_concurrent_credentials_are_consumed_once(client, employee, operation):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    _, browser = employee
    device, tokens = pair(client, browser)
    if operation == "claim":
        from modules.iam.models import CliDeviceRequest

        # A fresh approved request allows both threads to race for the first claim.
        device = post(
            client, BASE + "/device-requests", {"device_name": "race", "scopes": ["project:read"]}
        ).json()["data"]
        post(
            browser,
            f"{BASE}/device-requests/{device['id']}/consent",
            {"approved": True, "scopes": ["project:read"]},
        )
        assert CliDeviceRequest.objects.get(pk=device["id"]).status == "APPROVED"
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            if operation == "claim":
                response = post(
                    Client(),
                    f"{BASE}/device-requests/{device['id']}/token",
                    {"device_secret": device["device_secret"]},
                )
            else:
                response = post(
                    Client(), BASE + "/tokens/refresh", {"refresh_token": tokens["refresh_token"]}
                )
            return response.status_code, response.json()
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert sum(status == 200 for status, _ in results) == 1
    assert {body["error"]["code"] for status, body in results if status != 200} == {
        "ALREADY_CLAIMED" if operation == "claim" else "REFRESH_REUSED"
    }


def test_device_management_cannot_revoke_another_employee(client, employee):
    from modules.iam.models import CliGrant

    user, browser = employee
    _, tokens = pair(client, browser)
    other = provision_access(tenant_key="tenant-test", employee_no="E2", display_name="Other")
    identity = FeishuIdentity.objects.create(
        user=other.user,
        app_id="test-app",
        tenant_key="tenant-test",
        open_id="other",
        employee_no="E2",
    )
    other_browser = Client()
    other_browser.force_login(other.user)
    session = other_browser.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = other.user.auth_version
    session.save()
    assert other_browser.get(BASE + "/grants").json()["data"]["items"] == []
    response = post(other_browser, f"{BASE}/grants/{tokens['grant_id']}/revoke", {})
    assert response.status_code == 404
    assert CliGrant.objects.get(pk=tokens["grant_id"]).revoked_at is None
    assert post(other_browser, BASE + "/grants/revoke-all", {}).status_code == 200
    assert (
        client.get(
            BASE + "/session", HTTP_AUTHORIZATION="Bearer " + tokens["access_token"]
        ).status_code
        == 200
    )


def test_configuration_unavailable_prevents_pairing(client, settings):
    settings.MMOS_CLI_INSTANCE_ID = ""
    response = post(
        client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CLI_UNAVAILABLE"
    assert response["Cache-Control"] == "no-store"


@pytest.mark.parametrize("trusted", [True, False])
def test_creation_only_trusts_forwarded_client_from_configured_proxy(
    client, employee, settings, trusted
):
    settings.MMOS_CLI_TRUSTED_PROXY_CIDRS = ["10.0.0.0/24"]
    peer = "10.0.0.5" if trusted else "198.51.100.1"
    for _ in range(10):
        response = post(
            client,
            BASE + "/device-requests",
            {"device_name": "PC", "scopes": ["project:read"]},
            REMOTE_ADDR=peer,
            HTTP_X_REAL_IP="203.0.113.1",
        )
        assert response.status_code == 200
    response = post(
        client,
        BASE + "/device-requests",
        {"device_name": "PC", "scopes": ["project:read"]},
        REMOTE_ADDR=peer,
        HTTP_X_REAL_IP="203.0.113.2",
    )
    assert response.status_code == (200 if trusted else 429)


@pytest.mark.parametrize("forwarded", ["invalid", "203.0.113.1, 203.0.113.2", ""])
def test_invalid_forwarded_ip_shares_proxy_bucket(client, employee, settings, forwarded):
    settings.MMOS_CLI_TRUSTED_PROXY_CIDRS = ["10.0.0.0/24"]
    for _ in range(10):
        assert (
            post(
                client,
                BASE + "/device-requests",
                {"device_name": "PC", "scopes": ["project:read"]},
                REMOTE_ADDR="10.0.0.5",
                HTTP_X_REAL_IP=forwarded,
            ).status_code
            == 200
        )
    assert (
        post(
            client,
            BASE + "/device-requests",
            {"device_name": "PC", "scopes": ["project:read"]},
            REMOTE_ADDR="10.0.0.5",
            HTTP_X_REAL_IP="invalid",
        ).status_code
        == 429
    )


def test_poll_and_refresh_budgets_are_independent_behind_shared_proxy(client, employee):
    from modules.iam.use_cases.cli_credentials import digest

    _, browser = employee
    # Exhausting the old peer-wide bucket must not block unrelated credentials.
    cache.set("cli-rate:" + digest("exchange:127.0.0.1"), 150, 60)
    cache.set("cli-rate:" + digest("refresh:127.0.0.1"), 60, 60)
    device, tokens = pair(client, browser)
    response = post(client, BASE + "/tokens/refresh", {"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 200, response.content
    assert (
        browser.get(f"{BASE}/device-requests/{device['id']}/consent").json()["data"]["instance_id"]
        == "test-instance"
    )


def test_invalid_pairing_secret_does_not_consume_valid_device_budget(client, employee, mocker):
    from modules.iam.use_cases import cli_credentials

    device = post(
        client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
    ).json()["data"]
    limiter = mocker.spy(cli_credentials, "rate_limit")
    response = post(
        client, f"{BASE}/device-requests/{device['id']}/token", {"device_secret": "wrong-secret"}
    )
    assert response.status_code == 401
    limiter.assert_not_called()


def test_consent_exposes_stored_deployment_identity(client, employee, settings):
    _, browser = employee
    device = post(
        client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
    ).json()["data"]
    settings.MMOS_CLI_INSTANCE_ID = "changed-deployment"
    response = browser.get(f"{BASE}/device-requests/{device['id']}/consent")
    assert response.json()["data"]["instance_id"] == "test-instance"


def test_verified_device_and_grant_limits_do_not_block_other_devices(client, employee):
    from modules.iam.use_cases.cli_credentials import digest

    _, browser = employee
    first_device, first_tokens = pair(client, browser)
    cache.set("cli-rate:" + digest("exchange:" + first_device["id"]), 150, 60)
    cache.set("cli-rate:" + digest("refresh:" + first_tokens["grant_id"]), 60, 60)
    assert (
        post(
            client,
            f"{BASE}/device-requests/{first_device['id']}/token",
            {"device_secret": first_device["device_secret"]},
        ).status_code
        == 429
    )
    assert (
        post(
            client, BASE + "/tokens/refresh", {"refresh_token": first_tokens["refresh_token"]}
        ).status_code
        == 429
    )
    _, second_tokens = pair(client, browser)
    assert (
        post(
            client, BASE + "/tokens/refresh", {"refresh_token": second_tokens["refresh_token"]}
        ).status_code
        == 200
    )


def test_unconfigured_proxy_trust_ignores_forged_header(client, employee, settings):
    settings.MMOS_CLI_TRUSTED_PROXY_CIDRS = []
    for _ in range(10):
        assert (
            post(
                client,
                BASE + "/device-requests",
                {"device_name": "PC", "scopes": ["project:read"]},
                REMOTE_ADDR="10.0.0.5",
                HTTP_X_REAL_IP="203.0.113.1",
            ).status_code
            == 200
        )
    assert (
        post(
            client,
            BASE + "/device-requests",
            {"device_name": "PC", "scopes": ["project:read"]},
            REMOTE_ADDR="10.0.0.5",
            HTTP_X_REAL_IP="203.0.113.2",
        ).status_code
        == 429
    )


def test_consent_records_high_risk_confirmation_only_when_enabled_with_session_scope(
    client, employee
):
    from modules.iam.models import CliGrant

    _, browser = employee

    # 1. Read-only grant never marks high_risk_confirmed_at even with confirm_high_risk=True
    _, read_tokens = pair(client, browser, ["project:read"], confirm_high_risk=True)
    read_grant = CliGrant.objects.get(pk=read_tokens["grant_id"])
    assert read_grant.high_risk_confirmed_at is None
    read_session = client.get(
        BASE + "/session", HTTP_AUTHORIZATION="Bearer " + read_tokens["access_token"]
    ).json()["data"]
    assert read_session["grant"]["high_risk_confirmed_at"] is None

    # 2. High-risk grant with default confirm_high_risk=True records high_risk_confirmed_at
    _, high_tokens = pair(client, browser, ["iam:authorization:write"])
    high_grant = CliGrant.objects.get(pk=high_tokens["grant_id"])
    assert high_grant.high_risk_confirmed_at is not None
    high_session = client.get(
        BASE + "/session", HTTP_AUTHORIZATION="Bearer " + high_tokens["access_token"]
    ).json()["data"]
    assert high_session["grant"]["high_risk_confirmed_at"] is not None

    # 3. High-risk grant with explicit confirm_high_risk=False stays in strict per-plan mode
    _, strict_tokens = pair(client, browser, ["iam:authorization:write"], confirm_high_risk=False)
    strict_grant = CliGrant.objects.get(pk=strict_tokens["grant_id"])
    assert strict_grant.high_risk_confirmed_at is None

    grants_list = browser.get(BASE + "/grants").json()["data"]["items"]
    by_id = {item["id"]: item for item in grants_list}
    assert by_id[str(high_grant.pk)]["high_risk_confirmed_at"] is not None
    assert by_id[str(strict_grant.pk)]["high_risk_confirmed_at"] is None
