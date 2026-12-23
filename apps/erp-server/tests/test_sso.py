from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.sessions.models import Session
from django.core.checks import run_checks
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
    from granular_helpers import grant_operation, link_ready_person

    complete(client, begin(client))
    assert client.get("/api/v1/audit/security-events").status_code == 403
    # The SSO login created the identity; GRANULAR grants are made to the linked person.
    person = link_ready_person(
        grant.user, suffix="audit", tenant_key="tenant-test", app_id="test-app"
    )
    grant_operation(person, "audit.view_auditevent", "self")
    another = provision_access(
        tenant_key="tenant-test", employee_no="E002", display_name="其他员工"
    )
    own_count = AuditEvent.objects.filter(actor=grant.user).count()
    response = client.get("/api/v1/audit/security-events", {"user_id": another.user_id})
    assert response.json()["total"] == own_count
    assert all(row["actor_id"] == grant.user_id for row in response.json()["items"])
    grant_operation(person, "audit.view_all_audit_events")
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


def test_sliding_session_initializes_timestamps_and_throttles_active_renewals(
    client, grant, profile, monkeypatch
):
    now = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)

    complete(client, begin(client))
    session_key = client.cookies["erp_sessionid"].value
    row = Session.objects.get(session_key=session_key)
    assert row.expire_date == now + timedelta(hours=24)
    assert client.session["iam_session_started_at"] == now.isoformat()
    assert client.session["iam_session_renewed_at"] == now.isoformat()

    # Inside the 15-minute throttle window: active request does not rewrite session or cookie.
    now = now + timedelta(minutes=14, seconds=59)
    throttled = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1")
    assert throttled.status_code == 200
    assert "erp_sessionid" not in throttled.cookies
    row.refresh_from_db()
    assert row.expire_date == datetime(2026, 12, 5, 9, 0, tzinfo=UTC)

    # Past the 15-minute throttle window: active request extends DB expiry and refreshes cookie.
    now = now + timedelta(seconds=1)
    renewed = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1")
    assert renewed.status_code == 200
    assert renewed.cookies["erp_sessionid"].value == session_key
    assert int(renewed.cookies["erp_sessionid"]["max-age"]) == 24 * 60 * 60
    row.refresh_from_db()
    assert row.expire_date == now + timedelta(hours=24)
    assert client.session["iam_session_started_at"] == "2026-12-04T09:00:00+00:00"
    assert client.session["iam_session_renewed_at"] == now.isoformat()


def test_passive_requests_do_not_renew_and_idle_session_expires_after_24_hours(
    client, grant, profile, monkeypatch
):
    start = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    now = start
    monkeypatch.setattr(timezone, "now", lambda: now)

    complete(client, begin(client))
    session_key = client.cookies["erp_sessionid"].value
    initial_expiry = start + timedelta(hours=24)

    now = start + timedelta(hours=1)
    passive_active_api = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="0")
    assert passive_active_api.status_code == 200
    assert "erp_sessionid" not in passive_active_api.cookies

    session_check = client.get("/api/v1/iam/session", HTTP_X_MMOS_USER_ACTIVE="1")
    assert session_check.status_code == 200
    assert session_check.json()["authenticated"] is True
    assert "erp_sessionid" not in session_check.cookies

    for path in (
        "/api/v1/annotation-projects/notifications/unread-count",
        "/api/v1/approvals/todos/count",
        "/api/v1/integrations/runtime-status",
    ):
        response = client.get(path)
        assert response.status_code != 401
        assert "erp_sessionid" not in response.cookies

    assert Session.objects.get(session_key=session_key).expire_date == initial_expiry

    now = initial_expiry + timedelta(seconds=1)
    assert client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1").status_code == 401
    assert client.get("/api/v1/iam/session").json()["authenticated"] is False
    assert AuditEvent.objects.filter(action="session_revoked").count() == 0


def test_active_session_clamps_to_7_day_absolute_cap_and_requires_relogin(
    client, grant, profile, monkeypatch
):
    start = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    now = start
    monkeypatch.setattr(timezone, "now", lambda: now)

    complete(client, begin(client))
    session_key = client.cookies["erp_sessionid"].value
    absolute_deadline = start + timedelta(days=7)

    # Active once every 20 hours slides smoothly past the initial 24-hour window up to day 5+20h.
    for step in range(1, 8):
        now = start + timedelta(hours=20 * step)
        response = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1")
        assert response.status_code == 200
        assert Session.objects.get(session_key=session_key).expire_date == now + timedelta(hours=24)

    # At day 6 + 1h (145h, only 5h after 140h), expiry clamps to the exact 7-day ceiling (168h).
    now = start + timedelta(days=6, hours=1)
    clamped = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1")
    assert clamped.status_code == 200
    assert "erp_sessionid" in clamped.cookies
    assert int(clamped.cookies["erp_sessionid"]["max-age"]) == 23 * 60 * 60
    assert Session.objects.get(session_key=session_key).expire_date == absolute_deadline

    # Further active requests already at the 7-day ceiling do not rewrite the session row.
    now = start + timedelta(days=6, hours=12)
    at_cap = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1")
    assert at_cap.status_code == 200
    assert "erp_sessionid" not in at_cap.cookies
    assert Session.objects.get(session_key=session_key).expire_date == absolute_deadline

    # Reaching the 7-day ceiling forces re-login without logging an admin revocation.
    now = absolute_deadline
    assert client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1").status_code == 401
    assert client.get("/api/v1/iam/session").json()["authenticated"] is False
    assert AuditEvent.objects.filter(action="session_revoked").count() == 0


def test_lowered_absolute_cap_clamps_and_expires_existing_session(
    client, grant, profile, settings, monkeypatch
):
    start = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    now = start
    monkeypatch.setattr(timezone, "now", lambda: now)

    complete(client, begin(client))
    session_key = client.cookies["erp_sessionid"].value

    # Lowering absolute cap below the stored DB expire_date clamps it immediately.
    settings.SESSION_ABSOLUTE_MAX_AGE = 12 * 60 * 60
    now = start + timedelta(hours=10)
    clamped = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="0")
    assert clamped.status_code == 200
    assert Session.objects.get(session_key=session_key).expire_date == start + timedelta(hours=12)

    # Even if DB expire_date were still ahead, current_actor enforces the absolute cap.
    Session.objects.filter(session_key=session_key).update(expire_date=start + timedelta(hours=24))
    now = start + timedelta(hours=12)
    expired = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1")
    assert expired.status_code == 401
    assert not Session.objects.filter(session_key=session_key).exists()
    assert AuditEvent.objects.filter(action="session_revoked").count() == 0


def test_legacy_synthetic_session_without_started_at_is_preserved_without_renewal(
    client, grant, monkeypatch
):
    start = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    now = start
    monkeypatch.setattr(timezone, "now", lambda: now)

    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id="test-app",
        tenant_key="tenant-test",
        open_id="open-legacy",
        employee_no="E001",
    )
    client.force_login(grant.user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.set_expiry(3 * 24 * 60 * 60)
    session.save()
    session_key = client.cookies["erp_sessionid"].value
    original_expiry = Session.objects.get(session_key=session_key).expire_date

    now = start + timedelta(days=2)
    response = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1")
    assert response.status_code == 200
    assert "erp_sessionid" not in response.cookies
    assert Session.objects.get(session_key=session_key).expire_date == original_expiry


def test_admin_navigation_renews_session_and_logout_paths_never_renew(client, profile, monkeypatch):
    admin_grant = provision_access(
        tenant_key="tenant-test", employee_no="E001", display_name="管理员", administrator=True
    )
    start = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    now = start
    monkeypatch.setattr(timezone, "now", lambda: now)

    complete(client, begin(client, destination="/admin/"))
    session_key = client.cookies["erp_sessionid"].value

    now = start + timedelta(hours=1)
    admin_page = client.get("/admin/")
    assert admin_page.status_code == 200
    assert Session.objects.get(session_key=session_key).expire_date == now + timedelta(hours=24)

    now = start + timedelta(hours=2)
    assert client.post("/api/v1/iam/logout").status_code == 200
    assert not Session.objects.filter(session_key=session_key).exists()
    assert AuditEvent.objects.filter(action="logout", actor=admin_grant.user).count() == 1


def test_revocation_takes_effect_immediately_after_sliding_renewal(
    client, grant, profile, monkeypatch
):
    admin = provision_access(
        tenant_key="tenant-test", employee_no="ADMIN", display_name="管理员", administrator=True
    ).user
    start = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    now = start
    monkeypatch.setattr(timezone, "now", lambda: now)

    complete(client, begin(client))
    now = start + timedelta(hours=1)
    assert client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1").status_code == 200

    # Auth version bump while active triggers current_actor revocation & session_revoked audit.
    User.objects.filter(pk=grant.user_id).update(auth_version=grant.user.auth_version + 1)
    assert client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1").status_code == 401
    assert AuditEvent.objects.filter(action="session_revoked", actor=grant.user).count() == 1

    # Re-login and slide once, then disable_access revokes immediately on next request.
    complete(client, begin(client))
    now = start + timedelta(hours=2)
    assert client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1").status_code == 200
    disable_access(user_id=grant.user_id, actor=admin)
    assert client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1").status_code == 401
    assert AuditEvent.objects.filter(action="access_disabled", target_user=grant.user).count() == 1


@pytest.mark.parametrize(
    ("idle", "absolute", "interval", "expected_errors"),
    [
        (86400, 604800, 900, set()),
        (86400, 86400, 0, set()),
        (0, 604800, 900, {"iam.E003"}),
        (86400, 43200, 900, {"iam.E003"}),
        (86400, 604800, -1, {"iam.E003"}),
        (86400, 604800, 86400, {"iam.E003"}),
        (True, 604800, 0, {"iam.E003"}),
    ],
)
def test_session_lifetime_system_check_validates_bounds(
    settings, idle, absolute, interval, expected_errors
):
    settings.SESSION_COOKIE_AGE = idle
    settings.SESSION_ABSOLUTE_MAX_AGE = absolute
    settings.SESSION_RENEW_INTERVAL = interval
    found = {issue.id for issue in run_checks(tags=["mmos_runtime"])}
    assert found == expected_errors


def test_sliding_renewal_does_not_invalidate_request_read_scope(
    client, grant, profile, monkeypatch
):
    from modules.iam import read_scope as iam_read_scope

    start = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    now = start
    monkeypatch.setattr(timezone, "now", lambda: now)
    complete(client, begin(client))

    generations = []
    original_invalidate = iam_read_scope._Scope.invalidate

    def spy_invalidate(self):
        generations.append(self.generation)
        return original_invalidate(self)

    monkeypatch.setattr(iam_read_scope._Scope, "invalidate", spy_invalidate)
    now = start + timedelta(minutes=20)
    response = client.get("/api/v1/assistant/health", HTTP_X_MMOS_USER_ACTIVE="1")
    assert response.status_code == 200
    assert "erp_sessionid" in response.cookies
    assert generations == []
