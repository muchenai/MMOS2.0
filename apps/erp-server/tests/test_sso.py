from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.models import Permission
from django.db import IntegrityError, close_old_connections, connection
from django.test import Client
from django.utils import timezone

from modules.audit.models import AuditEvent
from modules.iam.models import FeishuIdentity, LoginGrant, OAuthAttempt, User
from modules.iam.services import (
    LoginRejected,
    consume_attempt,
    disable_access,
    provision_access,
    resolve_identity,
    safe_return_to,
    sso_configured,
)
from modules.integration.feishu.oauth_client import FeishuError, FeishuProfile

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def sso_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "test-app"
    settings.FEISHU_CLIENT_SECRET = "test-only-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-test"]
    settings.FEISHU_REDIRECT_URI = "http://localhost/api/v1/iam/feishu/callback"
    settings.FEISHU_DEV_HTTP_CALLBACK_HOSTS = []
    settings.SESSION_COOKIE_SECURE = False


@pytest.fixture
def grant():
    return provision_access(tenant_key="tenant-test", employee_no="E001", display_name="测试员工")


@pytest.fixture
def profile(mocker):
    return mocker.patch(
        "modules.iam.services.FeishuOAuthClient.fetch_profile",
        return_value=FeishuProfile("tenant-test", "open-test", "E001", "union-test", "user-test"),
    )


def begin(client, destination="/account"):
    response = client.get("/api/v1/iam/feishu/login", {"return_to": destination})
    assert response.status_code == 302
    parameters = parse_qs(urlsplit(response["Location"]).query)
    assert parameters["code_challenge_method"] == ["S256"]
    return parameters["state"][0]


def complete(client, state):
    return client.get("/api/v1/iam/feishu/callback", {"state": state, "code": "test-code"})


def test_sso_login_binds_granted_employee_without_local_password(client, grant, profile):
    before = client.get("/api/v1/iam/session")
    assert before.json()["authenticated"] is False
    state = begin(client)
    browser_session = client.cookies["erp_sessionid"].value
    response = complete(client, state)
    assert response["Location"] == "/account"
    assert client.cookies["erp_sessionid"].value != browser_session
    assert client.cookies["erp_sessionid"]["httponly"]
    assert not grant.user.has_usable_password()
    assert FeishuIdentity.objects.get().user_id == grant.user_id
    assert OAuthAttempt.objects.get().code_verifier == ""
    assert OAuthAttempt.objects.get().state_hash != state
    session = client.get("/api/v1/iam/session")
    assert session.json()["user"]["employee_no"] == "E001"
    assert "token" not in session.content.decode().lower()
    assert session["Cache-Control"] == "no-store"
    assert client.get("/api/v1/assistant/health").json()["actor_id"] == grant.user_id
    assert AuditEvent.objects.filter(action="login_succeeded", actor=grant.user).count() == 1
    assert profile.call_count == 1


@pytest.mark.parametrize(
    ("debug", "secure", "callback_hosts", "allowed_hosts", "expected"),
    [
        (True, False, ["192.168.90.10"], ["192.168.90.10"], True),
        (False, False, ["192.168.90.10"], ["192.168.90.10"], False),
        (True, True, ["192.168.90.10"], ["192.168.90.10"], False),
        (True, False, [], ["192.168.90.10"], False),
        (True, False, ["192.168.90.11"], ["192.168.90.10"], False),
        (True, False, ["192.168.90.10"], ["localhost"], False),
        (True, False, ["192.168.90.10"], ["*"], False),
    ],
)
def test_lan_http_callback_requires_explicit_development_configuration(
    settings, debug, secure, callback_hosts, allowed_hosts, expected
):
    settings.DEBUG = debug
    settings.SESSION_COOKIE_SECURE = secure
    settings.FEISHU_DEV_HTTP_CALLBACK_HOSTS = callback_hosts
    settings.ALLOWED_HOSTS = allowed_hosts
    settings.FEISHU_REDIRECT_URI = "http://192.168.90.10:4175/api/v1/iam/feishu/callback"
    assert sso_configured() is expected


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("10.20.30.40", True),
        ("172.16.0.1", True),
        ("172.31.255.254", True),
        ("192.168.90.10", True),
        ("172.32.0.1", False),
        ("198.18.0.1", False),
        ("203.0.113.5", False),
        ("8.8.8.8", False),
        ("localhost.example.test", False),
        ("0.0.0.0", False),
        ("169.254.1.1", False),
        ("[fd00::1]", False),
    ],
)
def test_development_http_callback_is_restricted_to_rfc1918_ipv4(settings, host, expected):
    settings.DEBUG = True
    settings.FEISHU_DEV_HTTP_CALLBACK_HOSTS = [host.strip("[]")]
    settings.ALLOWED_HOSTS = [host.strip("[]")]
    settings.FEISHU_REDIRECT_URI = f"http://{host}:4175/api/v1/iam/feishu/callback"
    assert sso_configured() is expected


@pytest.mark.parametrize(
    "uri",
    [
        "http://user@192.168.90.10:4175/api/v1/iam/feishu/callback",
        "http://192.168.90.10:4175/api/v1/iam/feishu/callback?extra=value",
        "http://192.168.90.10:4175/api/v1/iam/feishu/callback#fragment",
        "http://192.168.90.10:4175/admin/",
        "http://192.168.90.10:invalid/api/v1/iam/feishu/callback",
    ],
)
def test_development_http_callback_keeps_uri_validation(settings, uri):
    settings.DEBUG = True
    settings.FEISHU_DEV_HTTP_CALLBACK_HOSTS = ["192.168.90.10"]
    settings.ALLOWED_HOSTS = ["192.168.90.10"]
    settings.FEISHU_REDIRECT_URI = uri
    assert not sso_configured()


def test_production_https_callback_does_not_need_development_allowlist(settings):
    settings.DEBUG = False
    settings.SESSION_COOKIE_SECURE = True
    settings.FEISHU_REDIRECT_URI = "https://erp.example.test/api/v1/iam/feishu/callback"
    assert sso_configured()


def test_lan_sso_keeps_callback_and_session_on_the_same_origin(client, settings, grant, profile):
    settings.DEBUG = True
    settings.FEISHU_DEV_HTTP_CALLBACK_HOSTS = ["192.168.90.10"]
    settings.ALLOWED_HOSTS = ["192.168.90.10"]
    callback = "http://192.168.90.10:4175/api/v1/iam/feishu/callback"
    settings.FEISHU_REDIRECT_URI = callback
    response = client.get("/api/v1/iam/feishu/login", HTTP_HOST="192.168.90.10:4175")
    assert response["Location"].startswith("https://accounts.feishu.cn/")
    parameters = parse_qs(urlsplit(response["Location"]).query)
    assert parameters["redirect_uri"] == [callback]
    assert parameters["code_challenge_method"] == ["S256"]
    assert client.cookies["erp_sessionid"]["httponly"]
    assert not client.cookies["erp_sessionid"]["secure"]
    response = client.get(
        "/api/v1/iam/feishu/callback",
        {"state": parameters["state"][0], "code": "test-code"},
        HTTP_HOST="192.168.90.10:4175",
    )
    assert response["Location"] == "/"
    result = client.get("/api/v1/iam/session", HTTP_HOST="192.168.90.10:4175").json()
    assert result["authenticated"]
    assert result["user"]["id"] == grant.user_id
    profile.assert_called_once()


def test_callback_is_bound_to_browser_and_single_use(client, grant, profile):
    state = begin(client)
    assert complete(Client(), state)["Location"] == "/login?error=state_invalid"
    assert not profile.called
    assert complete(client, state)["Location"] == "/account"
    assert complete(client, state)["Location"] == "/login?error=state_invalid"
    assert profile.call_count == 1


def test_expired_attempt_does_not_call_provider(client, profile):
    state = begin(client)
    OAuthAttempt.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert complete(client, state)["Location"] == "/login?error=state_invalid"
    profile.assert_not_called()


def test_failed_exchange_consumes_attempt_and_redacts_error(client, profile):
    profile.side_effect = FeishuError("feishu_unavailable")
    state = begin(client)
    assert complete(client, state)["Location"] == "/login?error=feishu_unavailable"
    assert complete(client, state)["Location"] == "/login?error=state_invalid"
    assert profile.call_count == 1
    assert not FeishuIdentity.objects.exists()


def test_no_automatic_account_creation(client, profile):
    response = complete(client, begin(client))
    assert response["Location"] == "/login?error=employee_not_provisioned"
    assert User.objects.count() == 0


def test_employee_number_cannot_rebind_to_different_open_id(client, grant, profile):
    complete(client, begin(client))
    profile.return_value = FeishuProfile("tenant-test", "open-other", "E001")
    assert complete(client, begin(client))["Location"] == "/login?error=identity_conflict"
    assert FeishuIdentity.objects.get().open_id == "open-test"


def test_cross_tenant_identity_denied(client, grant, profile):
    profile.return_value = FeishuProfile("tenant-other", "open-test", "E001")
    assert complete(client, begin(client))["Location"] == "/login?error=tenant_denied"
    assert not FeishuIdentity.objects.exists()


def test_duplicate_provision_is_atomic(grant):
    with pytest.raises(IntegrityError):
        provision_access(tenant_key="tenant-test", employee_no="E001", display_name="重复人员")
    assert User.objects.count() == 1
    assert LoginGrant.objects.count() == 1


@pytest.mark.parametrize("change", ["grant", "identity", "version", "user"])
def test_revocation_takes_effect_on_next_request(client, grant, profile, change):
    complete(client, begin(client))
    if change == "grant":
        LoginGrant.objects.update(is_active=False)
    elif change == "identity":
        FeishuIdentity.objects.update(is_active=False)
    elif change == "version":
        User.objects.update(auth_version=2)
    else:
        User.objects.update(is_active=False)
    assert client.get("/api/v1/assistant/health").status_code == 401
    assert not client.get("/api/v1/iam/session").json()["authenticated"]


def test_disable_service_revokes_access(client, grant, profile):
    admin = provision_access(
        tenant_key="tenant-test", employee_no="ADMIN", display_name="管理员", administrator=True
    ).user
    complete(client, begin(client))
    disable_access(user_id=grant.user_id, actor=admin)
    assert client.get("/api/v1/assistant/health").status_code == 401
    grant.user.refresh_from_db()
    assert grant.user.auth_version == 2
    assert not grant.user.is_active
    assert AuditEvent.objects.get(action="access_disabled").target_user_id == grant.user_id


def test_password_session_is_not_authentication_bypass(client, grant):
    client.force_login(grant.user)
    assert client.get("/api/v1/assistant/health").status_code == 401
    response = client.post("/admin/login/", {"username": "anything", "password": "anything"})
    assert response.status_code == 302
    assert response["Location"].startswith("/api/v1/iam/feishu/login?")


def test_logout_requires_csrf_and_invalidates_session(grant, profile):
    client = Client(enforce_csrf_checks=True)
    complete(client, begin(client))
    client.get("/api/v1/iam/session")
    assert client.post("/api/v1/iam/logout").status_code == 403
    csrf = client.cookies["erp_csrftoken"].value
    assert client.post("/api/v1/iam/logout", HTTP_X_CSRFTOKEN=csrf).status_code == 200
    assert client.get("/api/v1/assistant/health").status_code == 401
    assert AuditEvent.objects.filter(action="logout").count() == 1


def test_audit_requires_permission_and_filters_before_pagination(client, grant, profile):
    complete(client, begin(client))
    assert client.get("/api/v1/audit/security-events").status_code == 403
    grant.user.user_permissions.add(Permission.objects.get(codename="view_auditevent"))
    another = provision_access(
        tenant_key="tenant-test", employee_no="E002", display_name="其他员工"
    )
    own_count = AuditEvent.objects.filter(actor=grant.user).count()
    response = client.get("/api/v1/audit/security-events", {"user_id": another.user_id})
    assert response.json()["total"] == own_count
    assert all(row["actor_id"] == grant.user_id for row in response.json()["items"])
    grant.user.user_permissions.add(Permission.objects.get(codename="view_all_audit_events"))
    assert client.get("/api/v1/audit/security-events").json()["total"] == AuditEvent.objects.count()
    assert client.get("/api/v1/audit/security-events", {"page": 0}).status_code == 422


@pytest.mark.parametrize(
    "path", ["https://evil.test", "//evil.test", "/\\evil", "/api/v1/", "/login", "/\nredirect"]
)
def test_return_to_rejects_unsafe_destinations(path):
    assert safe_return_to(path) == "/"


def test_invalid_configuration_is_reported_not_raised(settings, client):
    settings.FEISHU_REDIRECT_URI = "https://[invalid"
    assert not sso_configured()
    assert client.get("/api/v1/iam/session").json()["configured"] is False
    assert client.get("/api/v1/iam/feishu/login")["Location"] == "/login?error=sso_unavailable"


@pytest.mark.django_db(transaction=True)
def test_concurrent_callbacks_consume_state_only_once(client):
    state = begin(client)
    nonce = client.session["sso_browser"]
    barrier = Barrier(2)

    def consume():
        close_old_connections()
        try:
            barrier.wait(timeout=5)
            consume_attempt(SimpleNamespace(session={"sso_browser": nonce}), state)
            return "ok"
        except LoginRejected as error:
            return str(error)
        finally:
            connection.close()
            assert connection.connection is None or connection.connection.closed

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: consume(), range(2)))
    assert sorted(results) == ["ok", "state_invalid"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_first_logins_create_one_binding(grant):
    barrier = Barrier(2)

    def bind():
        close_old_connections()
        try:
            barrier.wait(timeout=5)
            _, identity = resolve_identity(FeishuProfile("tenant-test", "open-test", "E001"))
            return identity.pk
        finally:
            connection.close()
            assert connection.connection is None or connection.connection.closed

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: bind(), range(2)))
    assert len(set(results)) == 1
    assert FeishuIdentity.objects.count() == 1
