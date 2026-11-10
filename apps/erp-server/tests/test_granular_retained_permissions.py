from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.audit.models import AuditEvent
from modules.audit.services import visible_security_events
from modules.iam import services
from modules.iam.use_cases.authorization import require
from modules.iam.use_cases.person_links import require_link_admin

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "code,check",
    [
        ("iam.view_permission_management", require),
        ("iam.manage_person_links", require_link_admin),
    ],
)
def test_iam_exact_grant_deny_expiry_and_no_django_fallback(settings, code, check):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    app, name = code.split(".")
    actor.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=name))
    with pytest.raises(PermissionDenied):
        check(actor)
    grant = grant_operation(person, code)
    check(actor)
    with pytest.raises(PermissionDenied):
        require(actor, write=True)
    deny = grant_operation(person, code, effect="deny")
    with pytest.raises(PermissionDenied):
        check(actor)
    deny.delete()
    grant.valid_until = timezone.now() - timedelta(seconds=1)
    grant.save()
    with pytest.raises(PermissionDenied):
        check(actor)


def test_audit_combines_denies_across_codes_and_uses_actor_not_target(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    other, _ = create_ready_actor(settings, suffix="other")
    own = AuditEvent.objects.create(action="logout", actor=actor)
    foreign = AuditEvent.objects.create(action="logout", actor=other, target_user=actor)
    anonymous = AuditEvent.objects.create(action="login_failed", actor=None)
    grant_operation(person, "audit.view_auditevent", "self")
    assert set(visible_security_events(actor).values_list("pk", flat=True)) == {own.pk}
    grant_operation(person, "audit.view_all_audit_events")
    assert set(visible_security_events(actor).values_list("pk", flat=True)) == {
        own.pk,
        foreign.pk,
        anonymous.pk,
    }
    grant_operation(person, "audit.view_auditevent", "self", effect="deny")
    assert set(visible_security_events(actor).values_list("pk", flat=True)) == {
        foreign.pk,
        anonymous.pk,
    }
    grant_operation(person, "audit.view_all_audit_events", effect="deny")
    with pytest.raises(PermissionDenied):
        visible_security_events(actor)


@pytest.mark.parametrize(
    "code",
    [
        "annotation.manage_customers",
        "annotation.view_quotation",
        "annotation.change_quotation",
        "annotation.review_quotation",
    ],
)
def test_retained_project_adapter_consumes_granular_only(settings, code):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename=code.split(".")[1])
    )
    assert not services.project_has_permission(actor, code)
    grant = grant_operation(person, code)
    assert services.project_has_permission(actor, code)
    deny = grant_operation(person, code, effect="deny")
    assert not services.project_has_permission(actor, code)
    deny.delete()
    grant.is_active = False
    grant.save()
    assert not services.project_has_permission(actor, code)


@pytest.mark.parametrize(
    "purpose,read,write",
    [
        ("PROFIT", "view_quotation", "change_quotation"),
        ("EVIDENCE", "view_acceptance", "create_acceptance"),
        ("ACCEPTANCE", "view_acceptance", "edit_acceptance"),
    ],
)
def test_attachment_purpose_requires_owning_rights(settings, purpose, read, write):
    from modules.annotation.services import project_file_access

    ctx = create_settlement_context(settings)
    with pytest.raises(PermissionDenied):
        project_file_access(ctx.actor, ctx.project.pk, purpose=purpose)
    grant_operation(ctx.person, "annotation." + read)
    project_file_access(ctx.actor, ctx.project.pk, purpose=purpose)
    with pytest.raises(PermissionDenied):
        project_file_access(ctx.actor, ctx.project.pk, purpose=purpose, write=True)
    grant_operation(ctx.person, "annotation." + write)
    project_file_access(ctx.actor, ctx.project.pk, purpose=purpose, write=True)


@pytest.mark.parametrize(
    "action,code,status,result",
    [
        ("PAUSE", "pause_project_execution", "OPERATING", "PAUSED"),
        ("RESUME", "resume_project_execution", "PAUSED", "OPERATING"),
        ("UPDATE_PLAN", "update_project_execution_plan", "ESTABLISHED", "ESTABLISHED"),
    ],
)
def test_independent_execution_actions(settings, action, code, status, result):
    from modules.annotation import services as annotation

    ctx = create_settlement_context(settings)
    ctx.project.commercial_workflow_version = 2
    ctx.project.status = status
    ctx.project.save()
    command = dict(
        version=ctx.project.version, action=action, reason="合成操作", project_plan="合成计划"
    )
    with pytest.raises(PermissionDenied):
        annotation.project_delivery_action(ctx.actor, ctx.project.pk, command)
    grant_operation(ctx.person, "annotation." + code)
    annotation.project_delivery_action(ctx.actor, ctx.project.pk, command)
    ctx.project.refresh_from_db()
    assert ctx.project.status == result


def test_conversion_keeps_effective_quote_sources_and_pending_iam(settings):
    from modules.iam.models import User
    from test_permission_conversion import role_source

    actor, person = create_ready_actor(settings)
    admin = User.objects.create(username="admin", is_superuser=True)
    role_source(
        person,
        {
            "annotation.view_project": "self",
            "annotation.view_quotation": "self",
            "annotation.change_quotation": "self",
            "annotation.change_project": "self",
        },
    )
    grant_operation(person, "iam.manage_person_links")
    report = services.preview_permission_conversion(admin)
    assert report["blocked_reasons"] == []
    services.apply_permission_conversion(
        admin, preview_token=report["preview_token"], reason="synthetic conversion"
    )
    assert services.business_has_permission(actor, "annotation.view_quotation")
    assert services.business_has_permission(actor, "annotation.change_quotation")
    assert not services.business_has_permission(actor, "iam.manage_person_links")


@pytest.mark.parametrize(
    "operation,status",
    [("withdraw_acceptance", "SUBMITTED"), ("retry_acceptance_billing", "PROCESSING")],
)
def test_v2_independent_withdraw_and_billing(settings, operation, status):
    from modules.annotation import services as annotation
    from modules.annotation.use_cases.acceptance_v2 import (
        acceptance_retry_billing_v2,
        acceptance_withdraw_v2,
    )

    ctx = create_settlement_context(settings)
    ctx.project.commercial_workflow_version = 2
    ctx.project.save()
    ctx.batch.workflow_version = 2
    ctx.batch.status = status
    ctx.batch.submitted_by = ctx.actor
    ctx.batch.save()
    grant_operation(ctx.person, "annotation.view_acceptance")
    fn = (
        acceptance_withdraw_v2
        if operation == "withdraw_acceptance"
        else acceptance_retry_billing_v2
    )
    command = dict(version=ctx.batch.version)
    if operation == "retry_acceptance_billing":
        from ninja.errors import HttpError

        for granted in (False, True):
            if granted:
                grant_operation(ctx.person, "annotation." + operation)
            assert not annotation.acceptance_detail(ctx.actor, ctx.batch.pk)["can_retry_billing"]
            with pytest.raises(HttpError) as retired:
                fn(ctx.actor, ctx.batch.pk, command)
            assert retired.value.status_code == 409
        return
    with pytest.raises(PermissionDenied):
        fn(ctx.actor, ctx.batch.pk, command)
    grant_operation(ctx.person, "annotation." + operation)
    detail = annotation.acceptance_detail(ctx.actor, ctx.batch.pk)
    assert detail["can_withdraw" if operation == "withdraw_acceptance" else "can_retry_billing"]
    result = fn(ctx.actor, ctx.batch.pk, command)
    assert result["status"] == ("WITHDRAWN" if operation == "withdraw_acceptance" else "PROCESSING")


@pytest.mark.parametrize(
    "operation,retry",
    [("request_execution_recruitment", False), ("retry_execution_recruitment", True)],
)
def test_execution_recruitment_checks_separate_action_and_owner(settings, operation, retry):
    from modules.annotation.use_cases.execution_recruitment import _editable_project

    ctx = create_settlement_context(settings)
    kwargs = {"retry": True} if retry else {}
    with pytest.raises(PermissionDenied):
        _editable_project(ctx.actor, ctx.project.pk, **kwargs)
    grant_operation(ctx.person, "annotation." + operation, "self")
    assert _editable_project(ctx.actor, ctx.project.pk, **kwargs).pk == ctx.project.pk
    ctx.project.pm = ctx.other_person
    ctx.project.save()
    with pytest.raises(PermissionDenied):
        _editable_project(ctx.actor, ctx.project.pk, **kwargs)


def test_project_action_projection_is_object_scoped(settings):
    from modules.annotation import services as annotation

    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.create_acceptance", "self")
    grant_operation(ctx.person, "annotation.request_execution_recruitment", "self")
    own = annotation.project_detail(ctx.actor, ctx.project.pk)
    assert own["can_create_acceptance"] and own["can_request_execution_recruitment"]
    ctx.project.pm = ctx.other_person
    ctx.project.save()
    foreign = annotation.project_detail(ctx.actor, ctx.project.pk)
    assert not foreign["can_create_acceptance"] and not foreign["can_request_execution_recruitment"]


def test_output_configuration_independent_edit_and_notifications_scope(settings):
    from django.contrib.contenttypes.models import ContentType

    from modules.annotation.models.notifications import ProjectNotification
    from modules.annotation.use_cases.project_notifications import (
        notification_list,
        notification_read,
        output_configuration,
        update_output_configuration,
    )

    ctx = create_settlement_context(settings)
    ct = ContentType.objects.get(app_label="annotation", model="project")
    for code in ("manage_project_output_configuration", "view_project_notifications"):
        Permission.objects.get_or_create(content_type=ct, codename=code, defaults={"name": code})
    grant_operation(ctx.person, "annotation.view_project_output_configuration", "all")
    assert not output_configuration(ctx.actor, ctx.project.pk)["can_edit"]
    with pytest.raises(PermissionDenied):
        update_output_configuration(ctx.actor, ctx.project.pk, dict(version=0, table_url=""))
    grant_operation(ctx.person, "annotation.manage_project_output_configuration", "self")
    assert update_output_configuration(ctx.actor, ctx.project.pk, dict(version=0, table_url=""))[
        "can_edit"
    ]
    row = ProjectNotification.objects.create(project=ctx.project, actor=ctx.other, event="PAUSE")
    with pytest.raises(PermissionDenied):
        notification_list(ctx.actor)
    grant_operation(ctx.person, "annotation.view_project_notifications", "self")
    assert notification_list(ctx.actor)["count"] == 1
    notification_read(ctx.actor, row.pk)
    assert notification_list(ctx.actor)["unread_count"] == 0
    ctx.project.pm = ctx.other_person
    ctx.project.save()
    assert notification_list(ctx.actor)["count"] == 0
    assert not output_configuration(ctx.actor, ctx.project.pk)["can_edit"]


@pytest.mark.parametrize(
    "base,full,scope",
    [(False, False, "none"), (True, False, "self"), (True, True, "all"), (False, True, "none")],
)
def test_audit_legacy_conversion_preserves_actual_base_prerequisite(settings, base, full, scope):
    from modules.iam.models import User

    actor, person = create_ready_actor(settings)
    admin = User.objects.create(username="admin", is_superuser=True)
    for enabled, name in ((base, "view_auditevent"), (full, "view_all_audit_events")):
        if enabled:
            actor.user_permissions.add(
                Permission.objects.get(content_type__app_label="audit", codename=name)
            )
    grant_operation(person, "audit.view_all_audit_events")
    report = services.preview_permission_conversion(admin)
    assert report["blocked_reasons"] == []
    services.apply_permission_conversion(
        admin, preview_token=report["preview_token"], reason="synthetic"
    )
    assert services.audit_permission_scope(actor) == scope


def test_v2_acceptance_does_not_expose_ungranted_financial_status(settings):
    from modules.annotation import services as annotation

    ctx = create_settlement_context(settings)
    ctx.batch.workflow_version = 2
    ctx.batch.save()
    grant_operation(ctx.person, "annotation.view_acceptance")
    detail = annotation.acceptance_detail(ctx.actor, ctx.batch.pk)
    assert detail["invoice_status"] == "HIDDEN"
    assert detail["receipt_status"] == "HIDDEN"
    assert detail["billing_request_status"] is None


def test_quote_review_consumes_independent_right_without_old_management(settings):
    from modules.annotation import services as annotation
    from modules.annotation.models import ProjectTrial, ProjectTrialResultRevision
    from modules.approval import services as approvals

    ctx = create_settlement_context(settings)
    ctx.project.commercial_workflow_version = 2
    ctx.project.status = "WAITING_QUOTE"
    ctx.project.save()
    trial = ProjectTrial.objects.create(project=ctx.project, status="SUCCEEDED", result="SUCCESS")
    ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=ctx.actor, recorded_at=timezone.now()
    )
    grant_operation(ctx.person, "annotation.view_quotation")
    grant_operation(ctx.person, "annotation.change_quotation")
    # Candidates must actually be eligible when the submission freezes its pool.
    for code in ("view_project", "view_quotation", "review_quotation"):
        grant_operation(ctx.other_person, "annotation." + code)
    assert not services.business_has_permission(ctx.other, "annotation.manage_all_projects")
    row = annotation.quotation_create(
        ctx.actor,
        dict(
            project_id=ctx.project.pk,
            pricing_method="计件",
            unit_price="1.00",
            project_plan="计划",
            submit=True,
            idempotency_key="q",
        ),
    )
    assert annotation.quotation_detail(ctx.other, row["quote_id"])["capabilities"]["can_review"]
    assert approvals.todo_count(ctx.other)["count"] >= 1
    result = annotation.quotation_review(
        ctx.other, row["quote_id"], dict(version=row["version"], decision="RETURN", reason="修订")
    )
    assert result["status"] == "RETURNED"
    assert not result["capabilities"]["can_edit"]


def test_quote_conversion_preserves_windows_and_denies(settings):
    from modules.iam.models import PermissionScope, User
    from test_permission_conversion import role_source

    actor, person = create_ready_actor(settings)
    admin = User.objects.create(username="admin", is_superuser=True)
    until = timezone.now() + timedelta(days=1)
    role_source(
        person,
        {
            "annotation.view_project": "all",
            "annotation.view_quotation": "all",
            "annotation.change_quotation": "all",
            "annotation.change_project": "all",
        },
        until=until,
    )
    grant_operation(person, "annotation.change_quotation", "self", effect="deny")
    grant_operation(person, "annotation.change_project", "self", effect="deny")
    report = services.preview_permission_conversion(admin)
    assert report["blocked_reasons"] == []
    services.apply_permission_conversion(
        admin, preview_token=report["preview_token"], reason="synthetic"
    )
    assert (
        services.business_permission_scope(actor, "annotation.change_quotation")
        == "all_except_self"
    )
    copied = PermissionScope.objects.filter(
        is_legacy_source=False, binding__isnull=False, permission__codename="change_quotation"
    ).get()
    assert copied.binding.valid_until == until
    copied.binding.valid_until = timezone.now() - timedelta(seconds=1)
    copied.binding.save()
    assert not services.business_has_permission(actor, "annotation.change_quotation")


def test_quotation_without_project_read_does_not_break_unrelated_todos(settings):
    from modules.approval.services import todo_count

    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    grant_operation(person, "annotation.view_quotation")
    assert todo_count(actor)["count"] == 0


def test_quote_review_only_historical_grant_cannot_expand_at_cutover(settings):
    from ninja.errors import HttpError

    from modules.iam.models import BusinessPermissionCutover, User
    from test_permission_conversion import role_source

    actor, person = create_ready_actor(settings)
    admin = User.objects.create(username="admin", is_superuser=True)
    role_source(
        person,
        {
            "annotation.view_project": "all",
            "annotation.view_quotation": "all",
            "annotation.review_quotation": "all",
        },
    )
    report = services.preview_permission_conversion(admin)
    assert any(
        row.get("permission_code") == "annotation.review_quotation"
        for row in report["blocked_reasons"]
    )
    with pytest.raises(HttpError):
        services.apply_permission_conversion(
            admin, preview_token=report["preview_token"], reason="synthetic"
        )
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"


def test_conversion_reports_project_only_profit_file_narrowing(settings):
    from modules.iam.models import User
    from test_permission_conversion import role_source

    actor, person = create_ready_actor(settings)
    admin = User.objects.create(username="admin", is_superuser=True)
    role_source(person, {"annotation.view_project": "self", "annotation.change_project": "self"})
    report = services.preview_permission_conversion(admin)
    differences = {row.get("permission_code"): row for row in report["differences"]}
    assert differences["files.PROFIT.read"]["before"] == "self"
    assert differences["files.PROFIT.read"]["after"] == "none"
    assert "files.PROFIT.write" not in differences
    row = next(item for item in report["comparisons"] if item["user_id"] == actor.pk)
    assert row["before"]["files.PROFIT.write"] == row["after"]["files.PROFIT.write"] == "none"
    assert report["blocked_reasons"]


@pytest.mark.parametrize("purpose", ["PROFIT", "EVIDENCE", "ACCEPTANCE"])
def test_real_controlled_file_routes_and_references_enforce_purpose(
    settings, tmp_path, client, purpose
):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from ninja.errors import HttpError

    from modules.iam.models import FeishuIdentity
    from modules.integration import services as files
    from test_controlled_files import PNG

    ctx = create_settlement_context(settings)
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_SSO_ENABLED = True
    client.force_login(ctx.actor)
    session = client.session
    session["iam_auth_version"] = ctx.actor.auth_version
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session.save()

    def upload():
        return client.post(
            "/api/v1/integrations/files",
            {
                "project_id": ctx.project.pk,
                "purpose": purpose,
                "file": SimpleUploadedFile("proof.png", PNG),
            },
        )

    assert upload().status_code == 403
    if purpose == "PROFIT":
        grant_operation(ctx.person, "annotation.view_quotation", "self")
        assert upload().status_code == 403
        write = "annotation.change_quotation"
    else:
        write = "annotation.create_acceptance"
    grant_operation(ctx.person, write, "self")
    response = upload()
    assert response.status_code == 200, response.content
    file_id = response.json()["file_id"]
    files.validate_file_reference(ctx.actor, file_id, project_id=ctx.project.pk, purpose=purpose)
    with pytest.raises(HttpError):
        files.validate_file_reference(
            ctx.actor, file_id, project_id=ctx.project.pk + 1, purpose=purpose
        )
    url = f"/api/v1/integrations/files/{file_id}/download"
    if purpose != "PROFIT":
        assert client.get(url).status_code == 403  # create-only may upload, not read
        grant_operation(ctx.person, "annotation.view_acceptance", "self")
    response = client.get(url)
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == PNG
    deny = grant_operation(ctx.person, write, "all", effect="deny")
    with pytest.raises(PermissionDenied):
        files.validate_file_reference(
            ctx.actor, file_id, project_id=ctx.project.pk, purpose=purpose
        )
    assert upload().status_code == 403
    deny.delete()
    ctx.project.pm = ctx.other_person
    ctx.project.save()
    assert client.get(url).status_code == 403
    assert upload().status_code == 403
