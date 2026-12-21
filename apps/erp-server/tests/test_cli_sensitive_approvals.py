import pytest
from pydantic import ValidationError

from modules.approval import services
from modules.iam.use_cases.cli_credentials import SCOPES

COMMANDS = [
    f"approval.{kind}.{decision}"
    for kind in ("application", "quotation", "acceptance")
    for decision in ("approve", "return")
]


@pytest.mark.parametrize("command", COMMANDS)
def test_six_fixed_contracts(command):
    specs = {spec.command_id: spec for spec in services.cli_operations()}
    assert command in specs
    spec = specs[command]
    assert spec.scope == command.replace(".", ":")
    assert spec.scope in SCOPES
    assert spec.confirmation_mode == "session"
    payload = {"task_id": 1, "version": 1, "reason": "确认"}
    spec.input_schema.model_validate(payload)
    for field in ("type", "decision", "idempotency_key", "aidp_project_id", "signing_file_id"):
        with pytest.raises(ValidationError) as caught:
            spec.input_schema.model_validate({**payload, field: "forged"})
        assert [(error["loc"], error["type"]) for error in caught.value.errors()] == [
            ((field,), "extra_forbidden")
        ]


@pytest.fixture
def approval_domain(settings):
    from django.contrib.auth import get_user_model
    from tests.test_project_review import _submitted_application

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    browser, owner, application_id, row = _submitted_application()
    from modules.approval.models import ApprovalTask

    task = ApprovalTask.objects.get(
        instance__object_id=application_id, instance__approval_type="PROJECT_INITIATION"
    )
    actor = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    return (
        actor,
        browser,
        owner,
        task,
        {"task_id": task.pk, "version": row["version"], "reason": "确认"},
    )


@pytest.mark.django_db
@pytest.mark.parametrize("decision", ["approve", "return"])
def test_application_preview_execute(approval_domain, decision, django_capture_on_commit_callbacks):
    from django.db import transaction

    from modules.annotation.models import ProjectInitiationRequest

    actor, _, _, task, params = approval_domain
    command = "approval.application." + decision
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        preview = services.cli_sensitive_preview(actor, command, params)
    assert callbacks == []
    assert preview.bindings["result_reference"] == {"task_id": task.pk}
    assert ProjectInitiationRequest.objects.get(pk=task.instance.object_id).status == "SUBMITTED"
    with transaction.atomic():
        services.cli_sensitive_preview(actor, command, params, lock=True)
        ref, result = services.cli_sensitive_execute(
            actor, command, params, key="outer-string", prepared=None
        )
    assert ref == {"task_id": task.pk}
    assert result["status"] in {"APPROVED", "RETURNED"}
    assert "application" not in result
    assert "amount" not in str(result)


@pytest.mark.django_db
@pytest.mark.parametrize("change", ["type", "round", "status", "version", "self", "subproject"])
def test_reject_changed_task(approval_domain, change):
    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError

    from modules.annotation.models import ProjectInitiationRequest

    actor, _, owner, task, params = approval_domain
    if change == "type":
        task.instance.approval_type = "PROJECT_OUTPUT_BACKFILL"
        task.instance.save()
    elif change == "round":
        task.instance.current_round += 1
        task.instance.save()
    elif change == "status":
        task.status = "APPROVE"
        task.save()
    elif change == "version":
        params["version"] += 1
    elif change == "self":
        from django.contrib.auth import get_user_model

        actor = get_user_model().objects.get(pk=owner.session["_auth_user_id"])
    else:
        from modules.annotation.models import Project

        application = ProjectInitiationRequest.objects.get(pk=task.instance.object_id)
        parent = Project.objects.create(
            project_name="父项目",
            project_code="CLI-PARENT",
            customer_id=application.snapshot["customer_id"],
            pm_id=application.responsible_pm_id,
        )
        ProjectInitiationRequest.objects.filter(pk=application.pk).update(
            project_type="SUBPROJECT",
            parent=parent,
            requirement=None,
            parent_version=parent.version,
        )
    with pytest.raises((HttpError, PermissionDenied)):
        services.cli_sensitive_preview(actor, "approval.application.approve", params)


@pytest.fixture
def business_task(settings, request):
    from django.contrib.auth import get_user_model

    from modules.approval.models import ApprovalTask

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    kind = request.param
    if kind == "quotation":
        from tests.test_quotations import create, setup_quote

        browser, owner, project, _, payload = setup_quote()
        row = create(owner, payload)
        object_id = row["quote_id"]
        approval_type = "PROJECT_QUOTATION"
    else:
        from tests.test_acceptance_v2 import action, setup_v2

        browser, owner, project, row, _ = setup_v2(final=True)
        if kind in {"acceptance_subproject", "legacy_acceptance_subproject"}:
            from modules.annotation.models import Project

            parent = Project.objects.create(
                project_name="验收父项目",
                project_code="CLI-ACCEPTANCE-PARENT",
                customer=project.customer,
                pm=project.pm,
            )
            project.project_type = "SUBPROJECT"
            project.parent = parent
            project.requirement = None
            project.save(update_fields=["project_type", "parent", "requirement"])
            kind = "acceptance"
        project.flow_revision = 6 if request.param == "legacy_acceptance_subproject" else 7
        project.save(update_fields=["flow_revision"])
        row = action(owner, row, "submit").json()
        object_id = row["acceptance_id"]
        approval_type = "PROJECT_ACCEPTANCE"
    task = ApprovalTask.objects.get(
        instance__object_id=object_id, instance__approval_type=approval_type
    )
    actor = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    return (
        kind,
        actor,
        browser,
        owner,
        project,
        task,
        {"task_id": task.pk, "version": row["version"], "reason": "确认"},
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "business_task", ["quotation", "acceptance", "acceptance_subproject"], indirect=True
)
@pytest.mark.parametrize("decision", ["approve", "return"])
def test_business_decisions(business_task, decision, django_capture_on_commit_callbacks):
    from django.db import transaction

    kind, actor, _, _, project, task, params = business_task
    command = f"approval.{kind}.{decision}"
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        preview = services.cli_sensitive_preview(actor, command, params)
    assert callbacks == []
    if kind == "acceptance" and decision == "approve":
        assert "billing_request" in preview.impact["creates"]
        assert preview.impact["closes_project"]
    with transaction.atomic():
        services.cli_sensitive_preview(actor, command, params, lock=True)
        ref, result = services.cli_sensitive_execute(
            actor, command, params, key="not-a-uuid", prepared=None
        )
    assert result["status"] == decision.upper()
    assert ref == {"task_id": task.pk}
    assert "amount" not in str(result)
    if kind == "acceptance" and decision == "approve":
        project.refresh_from_db()
        assert project.status == "CLOSED"
        from modules.annotation.models import AcceptanceBillingRequest

        assert AcceptanceBillingRequest.objects.filter(batch_id=task.instance.object_id).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("business_task", ["legacy_acceptance_subproject"], indirect=True)
@pytest.mark.parametrize("decision", ["approve", "return"])
@pytest.mark.parametrize("lock", [False, True])
def test_acceptance_rejects_legacy_subproject_todo(business_task, decision, lock):
    from django.db import transaction
    from ninja.errors import HttpError

    from modules.annotation.models import AcceptanceBatch

    _, actor, _, _, project, task, params = business_task
    assert project.project_type == "SUBPROJECT"
    assert services.todo_detail(actor, task.pk)["can_review"]
    with (
        transaction.atomic(),
        pytest.raises(HttpError, match="该历史子项目暂不支持命令行验收审批") as caught,
    ):
        services.cli_sensitive_preview(actor, f"approval.acceptance.{decision}", params, lock=lock)
    assert caught.value.status_code == 409
    task.refresh_from_db()
    assert task.status == "PENDING"
    assert AcceptanceBatch.objects.get(pk=task.instance.object_id).status == "SUBMITTED"


@pytest.mark.django_db
@pytest.mark.parametrize("business_task", ["acceptance"], indirect=True)
@pytest.mark.parametrize("decision", ["approve", "return"])
def test_acceptance_period_projection_matches_saved_dates(business_task, decision):
    from django.db import transaction

    from modules.annotation.models import AcceptanceBatch

    _, actor, _, _, _, task, params = business_task
    batch = AcceptanceBatch.objects.get(pk=task.instance.object_id)
    original = {
        "period_start": batch.period_start.isoformat(),
        "period_end": batch.period_end.isoformat(),
    }
    changed = {"period_start": "2026-09-01", "period_end": "2026-09-08"}
    params = {**params, **changed}
    expected = changed if decision == "approve" else original
    command = f"approval.acceptance.{decision}"
    with transaction.atomic():
        for lock in (False, True):
            preview = services.cli_sensitive_preview(actor, command, params, lock=lock)
            assert {key: preview.impact[key] for key in expected} == expected
            batch.refresh_from_db()
            assert {key: getattr(batch, key).isoformat() for key in original} == original
        services.cli_sensitive_execute(
            actor, command, params, key="period-projection", prepared=None
        )
    batch.refresh_from_db()
    assert {key: getattr(batch, key).isoformat() for key in expected} == expected


@pytest.mark.django_db
@pytest.mark.parametrize("business_task", ["quotation", "acceptance"], indirect=True)
@pytest.mark.parametrize("change", ["version", "round", "type", "status", "self"])
def test_business_reject_changed(business_task, change):
    from django.contrib.auth import get_user_model
    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError

    kind, actor, _, owner, _, task, params = business_task
    if change == "version":
        params["version"] += 1
    elif change == "round":
        task.instance.current_round += 1
        task.instance.save()
    elif change == "type":
        task.instance.object_type = "unrelated"
        task.instance.save()
    elif change == "status":
        task.status = "RETURN"
        task.save()
    else:
        actor = get_user_model().objects.get(pk=owner.session["_auth_user_id"])
    with pytest.raises((PermissionDenied, HttpError)):
        services.cli_sensitive_preview(actor, f"approval.{kind}.approve", params)


@pytest.mark.django_db
def test_result_revoked_reader(approval_domain):
    from django.core.exceptions import PermissionDenied

    actor, _, _, task, params = approval_domain
    services.cli_sensitive_execute(
        actor, "approval.application.return", params, key="receipt", prepared=None
    )
    actor.is_active = False
    actor.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_result(actor, "approval.application.return", {"task_id": task.pk})


@pytest.fixture
def planned_approval(client, approval_domain, settings):
    from django.core.cache import cache
    from tests.test_cli_auth import pair

    settings.MMOS_CLI_INSTANCE_ID = "test-instance"
    cache.clear()
    actor, browser, _, task, params = approval_domain
    _, tokens = pair(client, browser, ["approval:application:approve"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    return actor, browser, task, params, headers


@pytest.mark.django_db
@pytest.mark.parametrize("change", ["assignment", "policy", "snapshot", "requirement"])
def test_plan_stale_bound_facts(client, planned_approval, change):
    from tests.test_cli_auth import post

    from modules.annotation.models import ProjectInitiationRequest, ProjectRequirement
    from modules.approval.models import QuotationApprovalPolicy

    _, browser, task, params, headers = planned_approval
    command = "approval.application.approve"
    planned = post(
        client,
        "/api/v1/assistant/plans",
        {"command_id": command, "operation_revision": "1", "params": params},
        **headers,
    )
    assert planned.status_code == 200, planned.content
    plan = planned.json()["data"]
    confirmed = post(browser, f"/api/v1/assistant/plans/{plan['id']}/confirmation", {})
    assert confirmed.status_code == 200, confirmed.content
    if change == "assignment":
        task.assignment_version += 1
        task.save()
    elif change == "policy":
        QuotationApprovalPolicy.objects.create(kind="ORDINARY_QUOTATION", version=1)
    else:
        row = ProjectInitiationRequest.objects.get(pk=task.instance.object_id)
        if change == "snapshot":
            row.snapshot["purpose"] = "政策确认后变化"
            row.save()
        else:
            ProjectRequirement.objects.filter(pk=row.requirement_id).update(version=999)
    executed = post(
        client,
        f"/api/v1/assistant/plans/{plan['id']}/execute",
        {"idempotency_key": "stale"},
        **headers,
    )
    assert executed.status_code == 409, executed.content
    assert executed.json()["error"]["code"] == "PLAN_STALE"


@pytest.mark.django_db
@pytest.mark.parametrize("command", COMMANDS)
def test_command_scope_is_independent(client, approval_domain, command, settings):
    from django.core.cache import cache
    from tests.test_cli_auth import pair, post

    settings.MMOS_CLI_INSTANCE_ID = "test-instance"
    cache.clear()
    _, browser, _, _, params = approval_domain
    other = COMMANDS[(COMMANDS.index(command) + 1) % len(COMMANDS)]
    _, tokens = pair(client, browser, [other.replace(".", ":")])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    response = post(
        client,
        "/api/v1/assistant/plans",
        {"command_id": command, "operation_revision": "1", "params": params},
        **headers,
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "SCOPE_DENIED"


@pytest.mark.django_db
def test_completed_null_application_projection(approval_domain):
    from unittest.mock import patch

    actor, _, _, task, params = approval_domain
    services.cli_sensitive_execute(
        actor, "approval.application.return", params, key="done", prepared=None
    )
    detail = services.todo_detail(actor, task.pk)
    with patch.object(services, "todo_detail", return_value={**detail, "application": None}):
        result = services.cli_sensitive_result(
            actor, "approval.application.return", {"task_id": task.pk}
        )
    assert result["status"] == "RETURNED"
    assert "application" not in result


@pytest.mark.django_db
def test_notification_failure_independent(approval_domain, django_capture_on_commit_callbacks):
    from unittest.mock import patch

    actor, _, _, task, params = approval_domain
    with (
        patch(
            "modules.annotation.services.publish_project_group_approval",
            side_effect=RuntimeError("notification"),
        ) as publish,
        django_capture_on_commit_callbacks(execute=True),
    ):
        _, result = services.cli_sensitive_execute(
            actor, "approval.application.approve", params, key="notify", prepared=None
        )
    assert publish.called
    assert result["status"] == "APPROVED"
    assert result["notification_status"] == "INDEPENDENT"


@pytest.mark.django_db
@pytest.mark.parametrize("command", ["approval.quotation.approve", "approval.acceptance.return"])
def test_requested_type_cannot_replace_real_task(approval_domain, command):
    from ninja.errors import HttpError

    actor, _, _, _, params = approval_domain
    with pytest.raises(HttpError, match="真实类型"):
        services.cli_sensitive_preview(actor, command, params)


@pytest.mark.parametrize(
    "project_type,expected",
    [("ORDINARY", ["application.direct-initiate"]), ("SUBPROJECT", []), (None, [])],
)
def test_direct_initiate_action_requires_real_ordinary_type(project_type, expected):
    from modules.annotation.cli import with_effective_actions

    result = with_effective_actions(
        "application", {"project_type": project_type, "can_direct_initiate": True}
    )
    assert result["effective_actions"] == expected


def test_other_review_commands_stay_unregistered():
    expected_writes = {
        f"approval.{kind}.{decision}"
        for kind in (
            "application",
            "quotation",
            "acceptance",
            "subproject",
            "output-backfill",
            "attendance-month",
            "quotation-amendment",
            "contract-renewal",
            "recruitment-request",
        )
        for decision in ("approve", "return")
    } | {
        "approval.routing.save",
        "approval.reassignment.save",
        "approval.quotation-policy.save",
    }
    write_specs = [spec for spec in services.cli_operations() if spec.risk == "write"]
    commands = {spec.command_id for spec in write_specs}
    assert commands == expected_writes
    assert all(spec.confirmation_mode == "session" for spec in write_specs)
    assert "approval.review" not in commands


@pytest.mark.django_db
def test_http_confirm_execute_replay_and_lookup(client, planned_approval):
    from tests.test_cli_auth import post

    from modules.assistant.models import CommandExecution

    _, browser, task, params, headers = planned_approval
    root = "/api/v1/assistant"
    command = "approval.application.approve"
    planned = post(
        client,
        root + "/plans",
        {"command_id": command, "operation_revision": "1", "params": params},
        **headers,
    )
    assert planned.status_code == 200, planned.content
    plan_id = planned.json()["data"]["id"]
    assert post(browser, f"{root}/plans/{plan_id}/confirmation", {}).status_code == 200
    first = post(
        client, f"{root}/plans/{plan_id}/execute", {"idempotency_key": "outer:non-uuid"}, **headers
    )
    assert first.status_code == 200, first.content
    second = post(
        client, f"{root}/plans/{plan_id}/execute", {"idempotency_key": "outer:non-uuid"}, **headers
    )
    assert second.status_code == 200, second.content
    assert second.json()["data"] == first.json()["data"]
    recovered = post(
        client,
        root + "/executions/lookup",
        {"command_id": command, "idempotency_key": "outer:non-uuid"},
        **headers,
    )
    assert recovered.status_code == 200, recovered.content
    assert CommandExecution.objects.get(command_id=command).result_reference == {"task_id": task.pk}
    assert "amount" not in str(first.json()["data"])
