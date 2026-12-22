from datetime import timedelta

import pytest
from django.utils import timezone
from tests.test_cli_auth import pair, post

from modules.annotation.models import ProjectRequirement

pytest_plugins = ["tests.test_cli_auth", "tests.test_cli_writes"]
pytestmark = pytest.mark.django_db
ROOT = "/api/v1/assistant"
COMMAND = "requirement.unpublish"


@pytest.fixture
def planned(client, writer):
    actor, browser, _, body = writer
    row = ProjectRequirement.objects.create(
        **body, status="AVAILABLE", flow_revision=7, is_legacy=False
    )
    _, tokens = pair(client, browser, ["requirement:unpublish", "requirement:read"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    payload = {
        "command_id": COMMAND,
        "operation_revision": "1",
        "params": {"id": row.pk, "version": row.version, "reason": "下架"},
    }
    return actor, browser, row, headers, payload


def make_plan(client, planned):
    response = post(client, ROOT + "/plans", planned[4], **planned[3])
    assert response.status_code == 200, response.content
    return response.json()["data"]


def confirm(browser, plan):
    return post(browser, ROOT + f"/plans/{plan['id']}/confirmation", {})


def execute(client, headers, plan, key="once"):
    return post(client, ROOT + f"/plans/{plan['id']}/execute", {"idempotency_key": key}, **headers)


def test_invoke_requires_confirmation(client, planned):
    _, _, row, headers, payload = planned
    response = post(
        client,
        ROOT + f"/commands/{COMMAND}/invoke",
        {"params": payload["params"], "idempotency_key": "bypass"},
        **headers,
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    row.refresh_from_db()
    assert row.status == "AVAILABLE"


def test_plan_confirm_execute_replay(client, planned):
    from modules.assistant.models import CommandExecution, CommandPlan

    _, browser, row, headers, _ = planned
    plan = make_plan(client, planned)
    assert plan["confirmation_url"] == f"http://testserver/cli/plans/{plan['id']}"
    assert plan["status"] == "CONFIRMED"
    assert plan["confirmed_via_grant"] is True
    assert confirm(browser, plan).status_code == 200
    saved = CommandPlan.objects.get(pk=plan["id"])
    assert saved.expires_at.isoformat() == plan["expires_at"]
    assert saved.confirmed_via_grant is True
    first = execute(client, headers, plan)
    assert first.status_code == 200, first.content
    row.refresh_from_db()
    assert row.status == "OFFLINE"
    CommandPlan.objects.filter(pk=saved.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    replay = execute(client, headers, plan)
    assert replay.status_code == 200, replay.content
    assert replay.json()["data"] == first.json()["data"]
    assert CommandExecution.objects.count() == 1
    assert CommandPlan.objects.get(pk=saved.pk).consumed_by_execution_id


def test_plan_strict_mode_requires_web_confirmation_when_grant_not_preconfirmed(client, writer):
    from modules.assistant.models import CommandPlan

    _, browser, _, body = writer
    row = ProjectRequirement.objects.create(
        **body, status="AVAILABLE", flow_revision=7, is_legacy=False
    )
    _, tokens = pair(
        client,
        browser,
        ["requirement:unpublish", "requirement:read"],
        confirm_high_risk=False,
    )
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    payload = {
        "command_id": COMMAND,
        "operation_revision": "1",
        "params": {"id": row.pk, "version": row.version, "reason": "下架"},
    }
    plan = post(client, ROOT + "/plans", payload, **headers).json()["data"]
    assert plan["status"] == "PENDING"
    assert plan["confirmed_via_grant"] is False
    assert execute(client, headers, plan).json()["error"]["code"] == "PLAN_NOT_CONFIRMED"
    assert confirm(browser, plan).status_code == 200
    saved = CommandPlan.objects.get(pk=plan["id"])
    assert saved.confirmed_at is not None and saved.confirmed_via_grant is False
    assert execute(client, headers, plan).status_code == 200
    row.refresh_from_db()
    assert row.status == "OFFLINE"


@pytest.mark.parametrize(
    "change,code",
    [("expired", "PLAN_EXPIRED"), ("version", "PLAN_STALE"), ("consumed", "PLAN_CONSUMED")],
)
def test_first_execution_revalidates(client, planned, change, code):
    from modules.assistant.models import CommandPlan

    _, browser, row, headers, _ = planned
    plan = make_plan(client, planned)
    assert confirm(browser, plan).status_code == 200
    if change == "expired":
        CommandPlan.objects.filter(pk=plan["id"]).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
    elif change == "version":
        ProjectRequirement.objects.filter(pk=row.pk).update(version=row.version + 1)
    else:
        assert execute(client, headers, plan).status_code == 200
    response = execute(client, headers, plan, "another")
    assert response.json()["error"]["code"] == code, response.content


def test_confirmation_rejects_bearer_mixed_and_payload(client, planned):
    _, browser, _, headers, _ = planned
    plan = make_plan(client, planned)
    path = ROOT + f"/plans/{plan['id']}/confirmation"
    assert post(client, path, {}, **headers).status_code in (400, 401)
    assert post(browser, path, {}, **headers).status_code == 400
    assert post(browser, path, {"params": {"reason": "replace"}}).status_code == 422
    from django.test import Client

    csrf = Client(enforce_csrf_checks=True)
    csrf.cookies = browser.cookies
    assert post(csrf, path, {}).status_code == 403


def test_other_grant_cannot_get_or_execute_first(client, planned):
    _, browser, _, headers, _ = planned
    plan = make_plan(client, planned)
    assert confirm(browser, plan).status_code == 200
    _, tokens = pair(client, browser, ["requirement:unpublish"])
    other = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    assert client.get(ROOT + f"/plans/{plan['id']}", **other).status_code == 404
    assert execute(client, other, plan).status_code == 403
    assert execute(client, headers, plan).status_code == 200
    assert execute(client, other, plan).status_code == 200


def test_preview_is_pure_and_deadline_rejected(client, planned):
    _, _, row, _, _ = planned
    make_plan(client, planned)
    row.refresh_from_db()
    assert row.status == "AVAILABLE" and row.version == 1
    row.expires_at = timezone.now() - timedelta(seconds=1)
    row.save()
    response = post(client, ROOT + "/plans", planned[4], **planned[3])
    assert response.status_code == 409
    row.refresh_from_db()
    assert row.status == "AVAILABLE"


def test_rollback_includes_consume_receipt_and_business(client, planned, monkeypatch):
    from modules.annotation import services
    from modules.assistant.models import CommandExecution, CommandPlan

    _, browser, row, headers, _ = planned
    plan = make_plan(client, planned)
    confirm(browser, plan)
    original = services.cli_sensitive_execute

    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("after business")

    monkeypatch.setattr(services, "cli_sensitive_execute", fail)
    with pytest.raises(RuntimeError):
        execute(client, headers, plan)
    row.refresh_from_db()
    assert row.status == "AVAILABLE"
    assert not CommandExecution.objects.exists()
    assert CommandPlan.objects.get(pk=plan["id"]).consumed_at is None
    from modules.audit.models import BusinessOperation

    assert not BusinessOperation.objects.filter(action="requirement.unpublished").exists()


def test_revoked_grant_blocks_confirmation(client, planned):
    from modules.iam.models import CliGrant

    _, browser, _, _, _ = planned
    plan = make_plan(client, planned)
    CliGrant.objects.update(revoked_at=timezone.now())
    assert confirm(browser, plan).status_code == 401


def test_other_employee_cannot_read_or_confirm(client, planned):
    from django.test import Client

    _, browser, _, headers, _ = planned
    plan = make_plan(client, planned)
    # A valid ERP Session belonging to another employee must not see the stored impact.
    from modules.iam.models import FeishuIdentity
    from modules.iam.services import provision_access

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
    assert confirm(other_browser, plan).status_code == 404
    _, tokens = pair(client, other_browser, ["requirement:unpublish"])
    other_headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    assert client.get(ROOT + f"/plans/{plan['id']}", **other_headers).status_code == 404
    assert execute(client, other_headers, plan).status_code == 404


def test_confirm_is_idempotent_and_does_not_renew(client, planned):
    from modules.assistant.models import CommandPlan

    _, browser, row, _, _ = planned
    plan = make_plan(client, planned)
    assert confirm(browser, plan).status_code == 200
    first = CommandPlan.objects.get(pk=plan["id"])
    assert confirm(browser, plan).status_code == 200
    second = CommandPlan.objects.get(pk=plan["id"])
    assert (first.confirmed_at, first.expires_at) == (second.confirmed_at, second.expires_at)
    row.refresh_from_db()
    assert row.status == "AVAILABLE"


def test_claim_relation_and_legacy_reason_are_checked(client, planned):
    from modules.annotation.models import ProjectInitiationRequest

    _, _, row, _, payload = planned
    row.flow_revision = 1
    row.save()
    payload["params"]["reason"] = " "
    assert post(client, ROOT + "/plans", payload, **planned[3]).status_code == 422
    payload["params"]["reason"] = "old flow reason"
    assert post(client, ROOT + "/plans", payload, **planned[3]).status_code == 200
    ProjectInitiationRequest.objects.create(requirement=row, status="EDITING")
    assert post(client, ROOT + "/plans", payload, **planned[3]).status_code == 409


def test_new_plan_same_params_key_replays_and_changed_params_conflict(client, planned):
    _, browser, row, headers, payload = planned
    first = make_plan(client, planned)
    second = make_plan(client, planned)
    payload["params"]["reason"] = "changed"
    changed = make_plan(client, planned)
    assert confirm(browser, first).status_code == 200
    assert execute(client, headers, first).status_code == 200
    # New plan need not be confirmed once this exact digest has already succeeded.
    assert execute(client, headers, second).status_code == 200
    assert execute(client, headers, changed).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_history_revision_receipt_replays_without_preparing(client, planned, monkeypatch):
    from dataclasses import replace

    from modules.annotation import services as annotation
    from modules.assistant import services

    _, browser, _, headers, _ = planned
    plan = make_plan(client, planned)
    confirm(browser, plan)
    assert execute(client, headers, plan).status_code == 200
    specs = services.command_specs()
    specs[COMMAND] = replace(specs[COMMAND], operation_revision="2")
    monkeypatch.setattr(services, "command_specs", lambda: specs)

    def forbidden(*args, **kwargs):
        raise AssertionError("replay must not prepare")

    monkeypatch.setattr(annotation, "cli_sensitive_prepare", forbidden)
    assert execute(client, headers, plan).status_code == 200
    found = post(
        client,
        ROOT + "/executions/lookup",
        {"command_id": COMMAND, "idempotency_key": "once"},
        **headers,
    )
    assert found.status_code == 200, found.content


def test_replay_current_read_permission_is_required(client, planned):
    actor, browser, row, headers, _ = planned
    plan = make_plan(client, planned)
    confirm(browser, plan)
    assert execute(client, headers, plan).status_code == 200
    actor.is_superuser = False
    actor.save()
    assert execute(client, headers, plan).status_code in (403, 404)
    response = post(
        client,
        ROOT + "/executions/lookup",
        {"command_id": COMMAND, "idempotency_key": "once"},
        **headers,
    )
    assert response.status_code in (403, 404)
    row.refresh_from_db()
    assert row.version == 2


def test_changed_association_without_version_invalidates_plan(client, planned):
    from modules.annotation.models import ProjectInitiationRequest

    _, browser, row, headers, _ = planned
    plan = make_plan(client, planned)
    confirm(browser, plan)
    ProjectInitiationRequest.objects.create(requirement=row, status="EDITING")
    assert execute(client, headers, plan).json()["error"]["code"] == "PLAN_STALE"


def test_scope_and_execution_body_are_bounded(client, planned):
    _, browser, _, _, _ = planned
    plan = make_plan(client, planned)
    _, tokens = pair(client, browser, ["requirement:read"])
    limited = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    assert execute(client, limited, plan).status_code == 403
    assert (
        post(
            client,
            ROOT + f"/plans/{plan['id']}/execute",
            {"idempotency_key": "once", "params": {}},
            **planned[3],
        ).status_code
        == 422
    )


def test_expiry_is_rechecked_after_domain_lock(client, planned, monkeypatch):
    from modules.annotation import services
    from modules.assistant.models import CommandPlan

    _, browser, _, headers, _ = planned
    plan = make_plan(client, planned)
    confirm(browser, plan)
    expiry = timezone.now() + timedelta(minutes=1)
    CommandPlan.objects.filter(pk=plan["id"]).update(expires_at=expiry)
    original = services.cli_sensitive_preview

    def preview(*args, **kwargs):
        result = original(*args, **kwargs)
        if kwargs.get("lock"):
            monkeypatch.setattr(timezone, "now", lambda: expiry + timedelta(seconds=1))
        return result

    monkeypatch.setattr(services, "cli_sensitive_preview", preview)
    assert execute(client, headers, plan).json()["error"]["code"] == "PLAN_EXPIRED"


def test_plan_and_audit_keep_only_safe_metadata(client, planned):
    from modules.assistant.models import CommandPlan
    from modules.audit.models import AuditEvent, BusinessOperation

    _, browser, _, headers, _ = planned
    plan = make_plan(client, planned)
    confirm(browser, plan)
    assert execute(client, headers, plan).status_code == 200
    saved = CommandPlan.objects.get(pk=plan["id"])
    events = AuditEvent.objects.filter(action__in=["cli_plan_created", "cli_plan_confirmed"])
    assert events.count() == 2
    assert {event.outcome for event in events} == {plan["id"]}
    assert events.filter(action="cli_plan_confirmed", actor_id=planned[0].pk).exists()
    operation = BusinessOperation.objects.get(action="requirement.unpublished")
    assert operation.execution_id == saved.consumed_by_execution_id
    assert operation.grant_id == saved.grant_id


@pytest.mark.parametrize("window", ["validation", "preparation"])
def test_receipt_wins_when_concurrent_success_follows_initial_read(
    client, planned, monkeypatch, window
):
    from modules.annotation import services
    from modules.assistant import plans

    _, browser, _, headers, _ = planned
    plan = make_plan(client, planned)
    confirm(browser, plan)
    if window == "validation":
        original = plans.first_execution

        def during_validation(*args, **kwargs):
            monkeypatch.setattr(plans, "first_execution", original)
            assert execute(client, headers, plan).status_code == 200
            # Match the just-committed plan state observed by another request.
            args[1].refresh_from_db()
            return original(*args, **kwargs)

        monkeypatch.setattr(plans, "first_execution", during_validation)
    else:
        original = services.cli_sensitive_prepare

        def during_preparation(*args, **kwargs):
            monkeypatch.setattr(services, "cli_sensitive_prepare", original)
            assert execute(client, headers, plan).status_code == 200
            raise RuntimeError("proof no longer prepares after concurrent success")

        monkeypatch.setattr(services, "cli_sensitive_prepare", during_preparation)
    response = execute(client, headers, plan)
    assert response.status_code == 200, response.content


def test_sensitive_action_metadata_and_effective_actions():
    from modules.annotation.cli import with_effective_actions
    from modules.assistant.services import command_specs

    spec = command_specs()[COMMAND]
    assert spec.manifest()["confirmation_mode"] == "session"
    assert spec.manifest()["idempotency_key_schema"]["maxLength"] == 128
    assert (
        COMMAND
        in with_effective_actions("requirement", {"can_unpublish": True})["effective_actions"]
    )


def test_direct_project_association_rejects_preview(client, planned):
    from modules.annotation.models import Project

    _, _, row, headers, payload = planned
    Project.objects.create(
        requirement=row, project_code="claimed", project_name="claimed", customer_id=row.customer_id
    )
    assert post(client, ROOT + "/plans", payload, **headers).status_code == 409
