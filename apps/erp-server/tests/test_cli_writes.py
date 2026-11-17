import pytest
from tests.test_cli_auth import pair, post

from modules.annotation.models import Customer, ProjectRequirement

pytest_plugins = ["tests.test_cli_auth"]
pytestmark = pytest.mark.django_db
ROOT = "/api/v1/assistant"


@pytest.fixture
def writer(client, employee):
    user, browser = employee
    user.is_superuser = True
    user.is_staff = True
    user.save()
    customer = Customer.objects.create(
        customer_code="CLI", customer_name="CLI", project_prefix="CLI"
    )
    return (
        user,
        browser,
        None,
        {
            "name": "CLI requirement",
            "customer_id": customer.pk,
            "business_type": "标注",
        },
    )


def create(client, headers, body, key="first"):
    return post(
        client,
        ROOT + "/commands/requirement.create/invoke",
        {
            "params": body,
            "idempotency_key": key,
            "operation_revision": "1",
        },
        **headers,
    )


def test_create_replay_and_lookup(client, writer):
    _, browser, _, body = writer
    _, tokens = pair(client, browser, ["requirement:write", "requirement:read"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    first = create(client, headers, body)
    assert first.status_code == 200, first.content
    replay = create(client, headers, body)
    assert replay.status_code == 200, replay.content
    assert replay.json()["data"] == first.json()["data"]
    assert ProjectRequirement.objects.count() == 1
    found = post(
        client,
        ROOT + "/executions/lookup",
        {
            "command_id": "requirement.create",
            "idempotency_key": "first",
        },
        **headers,
    )
    assert found.status_code == 200, found.content
    assert found.json()["data"]["status"] == "SUCCEEDED"
    assert found.json()["data"]["result"] == first.json()["data"]


def headers_for(client, browser, scopes=None):
    _, tokens = pair(client, browser, scopes or ["requirement:write", "requirement:read"])
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def test_conflict_does_not_repeat_and_missing_is_not_observed(client, writer):
    _, browser, _, body = writer
    headers = headers_for(client, browser)
    assert create(client, headers, body).status_code == 200
    conflict = create(client, headers, {**body, "name": "changed"})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert ProjectRequirement.objects.count() == 1
    missing = post(
        client,
        ROOT + "/executions/lookup",
        {
            "command_id": "requirement.create",
            "idempotency_key": "absent",
        },
        **headers,
    )
    assert missing.json()["data"] == {"status": "NOT_OBSERVED"}


def test_reauthorization_retains_actor_key_and_current_projection(client, writer):
    from modules.assistant.models import CommandExecution

    _, browser, _, body = writer
    first = create(client, headers_for(client, browser), body)
    assert first.status_code == 200
    # Simulate an intervening human edit. Recovery must use current domain output.
    ProjectRequirement.objects.update(name="human edit", version=9)
    replay = create(client, headers_for(client, browser), body)
    assert replay.status_code == 200, replay.content
    assert replay.json()["data"]["name"] == "human edit"
    assert replay.json()["data"]["version"] == 9
    assert CommandExecution.objects.count() == 1
    assert CommandExecution.objects.get().result_reference == {"id": first.json()["data"]["id"]}


@pytest.mark.parametrize("key", [None, "", "bad key", "x" * 129])
def test_key_required_and_bounded(client, writer, key):
    _, browser, _, body = writer
    response = create(client, headers_for(client, browser), body, key)
    assert response.status_code == 422
    assert not ProjectRequirement.objects.exists()


def test_digest_distinguishes_absent_and_null(client, writer):
    _, browser, _, body = writer
    headers = headers_for(client, browser)
    assert create(client, headers, body).status_code == 200
    result = create(client, headers, {**body, "headcount": None})
    assert result.status_code == 409


def test_scope_rechecked_for_replay_and_lookup(client, writer):
    _, browser, _, body = writer
    assert create(client, headers_for(client, browser), body).status_code == 200
    limited = headers_for(client, browser, ["requirement:read"])
    assert create(client, limited, body).status_code == 403
    assert (
        post(
            client,
            ROOT + "/executions/lookup",
            {
                "command_id": "requirement.create",
                "idempotency_key": "first",
            },
            **limited,
        ).status_code
        == 403
    )
    assert ProjectRequirement.objects.count() == 1


def test_create_only_permission_then_result_visibility_denied(client, writer, settings):
    from django.test import Client

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam.models import FeishuIdentity

    _, _, _, body = writer
    activate_granular_permissions()
    user, person = create_ready_actor(settings, suffix="cli-write-only")
    browser = Client()
    browser.force_login(user)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    grant_operation(person, "annotation.create_requirement")
    headers = headers_for(client, browser)
    first = create(client, headers, body)
    assert first.status_code == 200, first.content
    assert create(client, headers, body).status_code in (403, 404)
    found = post(
        client,
        ROOT + "/executions/lookup",
        {
            "command_id": "requirement.create",
            "idempotency_key": "first",
        },
        **headers,
    )
    assert found.status_code in (403, 404)
    assert ProjectRequirement.objects.count() == 1
    full = grant_operation(person, "annotation.view_all_requirements")
    ProjectRequirement.objects.update(status="AVAILABLE", source_text="restricted original")
    assert create(client, headers, body).json()["data"]["source_text"] == "restricted original"
    full.delete()
    grant_operation(person, "annotation.view_available_requirements")
    replay = create(client, headers, body)
    assert replay.status_code == 200, replay.content
    assert replay.json()["data"]["source_text"] == ""
    lookup = post(
        client,
        ROOT + "/executions/lookup",
        {
            "command_id": "requirement.create",
            "idempotency_key": "first",
        },
        **headers,
    )
    assert lookup.json()["data"]["result"]["source_text"] == ""
    assert ProjectRequirement.objects.get().source_text == "restricted original"


def test_business_audit_correlates_and_context_clears(client, writer):
    from modules.assistant.models import CommandExecution
    from modules.audit.context import cli_audit_fields
    from modules.audit.models import BusinessOperation

    _, browser, _, body = writer
    assert create(client, headers_for(client, browser), body).status_code == 200
    event = BusinessOperation.objects.get(action="requirement.created")
    execution = CommandExecution.objects.get()
    assert event.command_id == "requirement.create"
    assert event.execution_id == execution.pk
    assert event.grant_id == execution.grant_id
    assert event.request_id is not None
    assert event.client_source == "cli"
    assert cli_audit_fields() == {}


def test_failure_before_commit_rolls_back_business_and_receipt(client, writer, mocker):
    from erp_server.cli import CliError
    from modules.annotation import services
    from modules.assistant.models import CommandExecution
    from modules.audit.context import cli_audit_fields

    _, browser, _, body = writer
    headers = headers_for(client, browser)
    real_write = services.cli_write

    def fail_after_write(*args):
        real_write(*args)
        raise CliError("TEST_INTERRUPTED", 503)

    patched = mocker.patch.object(services, "cli_write", side_effect=fail_after_write)
    assert create(client, headers, body).status_code == 503
    assert not ProjectRequirement.objects.exists()
    assert not CommandExecution.objects.exists()
    assert cli_audit_fields() == {}
    patched.side_effect = real_write
    assert create(client, headers, body).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_concurrent_first_execution_creates_once(client, writer):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections
    from django.test import Client

    _, browser, _, body = writer
    headers = headers_for(client, browser)
    barrier = Barrier(2)

    def invoke():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            response = create(Client(), headers, body)
            return response.status_code, response.json()
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: invoke(), range(2)))
    assert [status for status, _ in responses] == [200, 200], responses
    assert responses[0][1]["data"]["id"] == responses[1][1]["data"]["id"]
    assert ProjectRequirement.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_lock_wait_timeout_reports_unknown_then_lookup_recovers(client, writer):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import close_old_connections, transaction
    from django.test import Client

    from modules.assistant.models import CommandExecution

    _, browser, _, body = writer
    headers = headers_for(client, browser)
    assert create(client, headers, body).status_code == 200

    def blocked_request():
        close_old_connections()
        try:
            return create(Client(), headers, body)
        finally:
            close_old_connections()

    with transaction.atomic():
        CommandExecution.objects.select_for_update().get()
        with ThreadPoolExecutor(max_workers=1) as pool:
            response = pool.submit(blocked_request).result(timeout=15)
        assert response.status_code == 503, response.content
        assert response.json()["error"]["code"] == "EXECUTION_OUTCOME_UNKNOWN"
    recovered = post(
        client,
        ROOT + "/executions/lookup",
        {
            "command_id": "requirement.create",
            "idempotency_key": "first",
        },
        **headers,
    )
    assert recovered.json()["data"]["status"] == "SUCCEEDED"
    assert ProjectRequirement.objects.count() == 1


@pytest.mark.parametrize("extra", [{"submit": True}, {"expires_at": "2026-12-01T00:00:00"}])
def test_write_schema_rejects_unapproved_fields_and_naive_time(client, writer, extra):
    _, browser, _, body = writer
    assert create(client, headers_for(client, browser), {**body, **extra}).status_code == 422
    assert not ProjectRequirement.objects.exists()


def test_revision_mismatch_has_no_side_effect(client, writer):
    _, browser, _, body = writer
    response = post(
        client,
        ROOT + "/commands/requirement.create/invoke",
        {
            "params": body,
            "operation_revision": "unsupported",
            "idempotency_key": "first",
        },
        **headers_for(client, browser),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONTRACT_MISMATCH"
    assert not ProjectRequirement.objects.exists()


def test_all_registered_scopes_fit_device_and_consent_dtos():
    from modules.iam.cli_api import ConsentInput, DeviceInput
    from modules.iam.use_cases.cli_credentials import SCOPES

    assert len(DeviceInput(device_name="test", scopes=sorted(SCOPES)).scopes) == len(SCOPES)
    assert len(ConsentInput(approved=True, scopes=sorted(SCOPES)).scopes) == len(SCOPES)


def test_options_are_explicit_customer_projection_and_audited(client, writer):
    from modules.audit.models import AuditEvent

    user, browser, _, body = writer
    headers = headers_for(client, browser, ["requirement:read"])
    response = post(
        client,
        ROOT + "/commands/requirement.options/invoke",
        {"params": {"search": "CLI", "offset": 0, "limit": 1}, "operation_revision": "1"},
        **headers,
    )
    assert response.status_code == 200, response.content
    assert response.json()["data"]["items"] == [{"id": body["customer_id"], "label": "CLI · CLI"}]
    event = AuditEvent.objects.get(action="cli_command", outcome="requirement.options")
    assert event.grant_id is not None
    assert event.command_id == "requirement.options"
    assert event.client_source == "cli"
    assert event.request_id is not None
    assert event.execution_id is None
    assert event.actor_id == user.pk


def test_cli_security_audits_keep_trusted_grant_for_issue_refresh_revoke(client, writer):
    from tests.test_cli_auth import BASE

    from modules.audit.models import AuditEvent

    user, browser, _, _ = writer
    _, tokens = pair(client, browser, ["requirement:read"])
    refreshed = post(client, BASE + "/tokens/refresh", {"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    revoked = post(browser, BASE + "/grants/" + tokens["grant_id"] + "/revoke", {})
    assert revoked.status_code == 200
    for action in ("cli_consent", "cli_tokens_issued", "cli_refreshed", "cli_revoked"):
        event = AuditEvent.objects.get(action=action, actor=user)
        assert str(event.grant_id) == tokens["grant_id"]
        assert event.client_source == "cli"
        assert event.request_id is not None
        assert event.command_id is None
        assert event.execution_id is None


def test_customer_options_keep_domain_permission_and_reject_arbitrary_kind(client, writer):
    user, browser, _, _ = writer
    headers = headers_for(client, browser, ["requirement:read"])
    user.is_superuser = False
    user.is_staff = False
    user.save()
    response = post(
        client,
        ROOT + "/commands/requirement.options/invoke",
        {"params": {}, "operation_revision": "1"},
        **headers,
    )
    assert response.status_code == 403
    response = post(
        client,
        ROOT + "/commands/requirement.options/invoke",
        {"params": {"kind": "people"}, "operation_revision": "1"},
        **headers,
    )
    assert response.status_code == 422
