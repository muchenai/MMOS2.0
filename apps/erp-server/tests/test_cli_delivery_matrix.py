import pytest

from modules.annotation.cli_sensitive import operations


def test_retired_delivery_cli_commands_are_not_registered():
    specs = {spec.command_id for spec in operations()}
    for action in (
        "establish",
        "start",
        "final-review",
        "reopen",
        "settle",
        "close",
        "update-plan",
        "stage-deliver",
        "final-deliver",
    ):
        assert "project.delivery." + action not in specs
    assert {
        "project.delivery.pause",
        "project.delivery.resume",
        "project.delivery.confirm-operating",
    } <= specs


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action,status,workflow,target",
    [
        ("pause", "OPERATING", 1, "PAUSED"),
        ("resume", "PAUSED", 1, "OPERATING"),
        ("pause", "OPERATING", 2, "PAUSED"),
        ("resume", "PAUSED", 2, "OPERATING"),
    ],
)
def test_delivery_preview_and_execution(
    action, status, workflow, target, settings, django_capture_on_commit_callbacks
):
    from django.contrib.auth import get_user_model
    from tests.test_project_trials import _approved_trial

    from modules.annotation import services
    from modules.annotation.cli_sensitive import INPUTS
    from modules.annotation.models import ProjectStatusHistory, ProjectWorkItem
    from modules.audit.models import BusinessOperation

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    pmo, pm, project, _ = _approved_trial(commercial_workflow_version=workflow)
    project.status = status
    project.save(update_fields=["status"])
    actor_client = pm if action == "resume" else pmo
    actor = get_user_model().objects.get(pk=actor_client.session["_auth_user_id"])
    command = "project.delivery." + action
    params = (
        INPUTS[command]
        .model_validate({"id": project.pk, "version": project.version, "reason": "业务确认"})
        .model_dump(mode="json")
    )
    counts = [m.objects.count() for m in (ProjectStatusHistory, ProjectWorkItem, BusinessOperation)]
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        preview = services.cli_sensitive_preview(actor, command, params)
    assert callbacks == []
    assert counts == [
        m.objects.count() for m in (ProjectStatusHistory, ProjectWorkItem, BusinessOperation)
    ]
    project.refresh_from_db()
    assert project.status == status
    assert preview.impact["to_status"] == target
    reference, result = services.cli_sensitive_execute(
        actor, command, preview.canonical_params, key="test", prepared=None
    )
    assert reference["id"] == project.pk
    assert isinstance(reference.get("notification_event_id"), int)
    assert result["project_status"] == target


@pytest.mark.django_db
@pytest.mark.parametrize("action", ["pause", "resume", "confirm-operating"])
def test_revision7_maintenance_uses_mapped_key(action, settings):
    import hashlib

    from tests.test_rev7_maintenance import operating

    from modules.annotation import services
    from modules.annotation.models import ProjectFlowCommand

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    user, manager, project = operating()
    if action == "resume":
        project.status = "PAUSED"
        project.save(update_fields=["status"])
    command = "project.delivery." + action
    params = {"id": project.pk, "version": project.version, "reason": "维护确认"}
    preview = services.cli_sensitive_preview(user, command, params)
    _, output = services.cli_sensitive_execute(
        user, command, preview.canonical_params, key="outer", prepared=None
    )
    assert output["project_status"] == ("PAUSED" if action == "pause" else "OPERATING")
    assert ProjectFlowCommand.objects.filter(
        key=hashlib.sha256((command + ":outer").encode()).hexdigest()
    ).exists()
    if action in {"resume", "confirm-operating"}:
        from django.core.exceptions import PermissionDenied

        params["version"] = output["project_version"]
        with pytest.raises(PermissionDenied):
            services.cli_sensitive_preview(manager, command, params)


@pytest.mark.django_db
def test_notification_failure_preserves_maintenance_business_result(
    settings, django_capture_on_commit_callbacks
):
    from unittest.mock import patch

    from tests.test_rev7_maintenance import operating

    from modules.annotation import services

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    user, _, project = operating()
    preview = services.cli_sensitive_preview(
        user,
        "project.delivery.pause",
        {"id": project.pk, "version": project.version, "reason": "暂停"},
    )
    with (
        patch(
            "modules.annotation.tasks.process_project_maintenance_event_task.delay",
            side_effect=RuntimeError("offline"),
        ),
        django_capture_on_commit_callbacks(execute=True),
    ):
        reference, _ = services.cli_sensitive_execute(
            user,
            "project.delivery.pause",
            preview.canonical_params,
            key="notification",
            prepared=None,
        )
    result = services.cli_sensitive_result(user, "project.delivery.pause", reference)
    assert result["project_status"] == "PAUSED"
    assert result["notification_status"] == "FAILED"

    from modules.annotation.models import ProjectFlowEvent, ProjectNotification
    from modules.annotation.use_cases.project_maintenance import process_project_maintenance_event

    project.refresh_from_db()
    resume = services.cli_sensitive_preview(
        user,
        "project.delivery.resume",
        {"id": project.pk, "version": project.version, "reason": "恢复"},
    )
    with (
        patch(
            "modules.annotation.tasks.process_project_maintenance_event_task.delay",
            side_effect=process_project_maintenance_event,
        ),
        django_capture_on_commit_callbacks(execute=True),
    ):
        resume_reference, _ = services.cli_sensitive_execute(
            user, "project.delivery.resume", resume.canonical_params, key="resume", prepared=None
        )
    assert (
        services.cli_sensitive_result(user, "project.delivery.resume", resume_reference)[
            "notification_status"
        ]
        == "COMPLETE"
    )
    assert ProjectNotification.objects.filter(project=project, event="RESUME").count() == 1
    recovered = services.cli_sensitive_result(user, "project.delivery.pause", reference)
    assert recovered["project_status"] == "OPERATING"
    assert recovered["notification_status"] == "FAILED"
    replay_reference, replay = services.cli_sensitive_execute(
        user, "project.delivery.pause", preview.canonical_params, key="notification", prepared=None
    )
    assert replay_reference == reference
    assert replay["notification_status"] == "FAILED"

    project.refresh_from_db()
    confirm = services.cli_sensitive_preview(
        user,
        "project.delivery.confirm-operating",
        {"id": project.pk, "version": project.version, "reason": "确认"},
    )
    confirm_reference, confirm_output = services.cli_sensitive_execute(
        user,
        "project.delivery.confirm-operating",
        confirm.canonical_params,
        key="confirm",
        prepared=None,
    )
    assert confirm_output["notification_status"] == "NOT_APPLICABLE"
    assert (
        services.cli_sensitive_result(
            user, "project.delivery.confirm-operating", confirm_reference
        )["notification_status"]
        == "NOT_APPLICABLE"
    )
    assert ProjectFlowEvent.objects.filter(project=project, kind="MAINTENANCE_NOTICE").count() == 2
