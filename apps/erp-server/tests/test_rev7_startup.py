"""Revision7 startup requires validated output and the applicable quote."""

from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.test_quotations import create, setup_quote

from modules.annotation.models import Project, ProjectStatusHistory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def waiting_project(*, signing=False):
    pmo, pm, project, _, payload = setup_quote()
    create(pmo, payload)
    Project.objects.filter(pk=project.pk).update(
        flow_revision=7, status="WAITING_START", started_on=None
    )
    project.customer.requires_quotation_signing = signing
    project.customer.save(update_fields=["requires_quotation_signing"])
    if signing:
        from modules.annotation.models import ProjectSigning

        ProjectSigning.objects.update_or_create(
            project=project, defaults={"required": True, "state": "PENDING"}
        )
    project.refresh_from_db()
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    manager = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    return user, manager, project


def submit(user, project, kind, *, key=None):
    from modules.annotation.services import submit_project_startup_link

    project.refresh_from_db()
    if kind == "OUTPUT":
        from modules.annotation import services
        from modules.annotation.models import ProjectOutputConfiguration
        from modules.integration.dto.project_tables import (
            OUTPUT_COLUMNS,
            ProjectTableLocator,
            ProjectTableSnapshot,
        )

        # Mock only Feishu IO; canonical configuration, validation, permissions and work are real.
        config = ProjectOutputConfiguration.objects.filter(project=project).first()
        if not config:
            with (
                patch(
                    "modules.integration.services.resolve_project_output_source",
                    return_value=ProjectTableLocator("SHEETS", "book", "output"),
                ),
                patch(
                    "modules.integration.services.read_project_table_source",
                    return_value=ProjectTableSnapshot(OUTPUT_COLUMNS, (), True, "SCHEMA", ()),
                ),
            ):
                services.save_output_source(
                    user,
                    project.pk,
                    dict(version=0, table_url="https://tenant.feishu.cn/sheets/book?sheet=output"),
                )
        services.recover_project_flow_events()
        return services.project_startup(user, project.pk)
    return submit_project_startup_link(
        user,
        project.pk,
        {
            "kind": kind,
            "url": f"https://example.com/{kind.lower()}",
            "version": project.version,
            "idempotency_key": key or kind,
        },
    )


@pytest.mark.parametrize("order", [("MANAGEMENT", "OUTPUT"), ("OUTPUT", "MANAGEMENT")])
def test_both_links_start_once_in_either_order(order):
    user, _, project = waiting_project()
    first = submit(user, project, order[0])
    if order[0] == "MANAGEMENT":
        assert first["project_status"] == "WAITING_START"
        assert first["missing_conditions"] == ["OUTPUT"]
        assert first["first_started_at"] is None
    else:
        assert first["project_status"] == "OPERATING"
        assert first["missing_conditions"] == []
        assert first["first_started_at"] is not None
    last = submit(user, project, order[1])
    assert last["project_status"] == "OPERATING"
    assert last["first_started_at"] is not None
    repeated = submit(user, project, order[1])
    assert repeated["first_started_at"] == last["first_started_at"]
    assert (
        ProjectStatusHistory.objects.filter(
            project=project, from_status="WAITING_START", to_status="OPERATING"
        ).count()
        == 1
    )


def test_required_pending_signing_does_not_block_complete_links():
    user, _, project = waiting_project(signing=True)
    submit(user, project, "MANAGEMENT")
    result = submit(user, project, "OUTPUT")
    assert result["project_status"] == "OPERATING"
    assert result["missing_conditions"] == []
    assert result["first_started_at"] is not None
    assert project.signing.state == "PENDING"
    from modules.annotation.models.project_flow import ProjectWorkItem
    from modules.annotation.services import evaluate_project_startup

    assert ProjectWorkItem.objects.get(project=project, kind="PROJECT_SIGNING").status == "OPEN"
    evaluate_project_startup(project.pk)
    project.refresh_from_db()
    assert project.first_started_at.isoformat() == result["first_started_at"].isoformat()
    assert (
        ProjectStatusHistory.objects.filter(
            project=project, from_status="WAITING_START", to_status="OPERATING"
        ).count()
        == 1
    )


@pytest.mark.parametrize("dispatch_fails", [False, True])
def test_signing_after_start_does_not_start_again(
    settings, tmp_path, django_capture_on_commit_callbacks, dispatch_fails
):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG

    from modules.annotation import services
    from modules.integration import services as files

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    user, manager, project = waiting_project(signing=True)
    submit(user, project, "MANAGEMENT")
    submit(user, project, "OUTPUT")
    project.refresh_from_db()
    assert project.status == "OPERATING"
    uploaded = files.upload_file(
        manager, project.pk, "SIGNING", SimpleUploadedFile("signed.png", PNG)
    )
    data = {
        "version": project.signing.version,
        "idempotency_key": "startup-signing-last",
        "signing_confirmed_at": "2026-11-10T10:00:00+08:00",
        "signing_file_id": uploaded.pk,
    }
    if dispatch_fails:
        from modules.annotation.models.project_flow import ProjectFlowEvent

        with (
            patch(
                "modules.annotation.tasks.advance_project_startup_task.delay",
                side_effect=RuntimeError("broker unavailable"),
            ),
            django_capture_on_commit_callbacks(execute=True),
        ):
            services.update_project_signing(manager, project.pk, data)
        project.refresh_from_db()
        assert project.status == "OPERATING"
        assert project.signing.state == "CONFIRMED"
        assert ProjectFlowEvent.objects.get(source_key=f"startup:{project.pk}").status == "COMPLETE"
        services.recover_project_flow_events()
        project.refresh_from_db()
        assert project.status == "OPERATING"
    with django_capture_on_commit_callbacks(execute=True):
        services.update_project_signing(manager, project.pk, data)
    project.refresh_from_db()
    assert project.status == "OPERATING"
    with django_capture_on_commit_callbacks(execute=True):
        services.update_project_signing(manager, project.pk, data)
    assert (
        ProjectStatusHistory.objects.filter(
            project=project, from_status="WAITING_START", to_status="OPERATING"
        ).count()
        == 1
    )
    assert project.signing.revisions.count() == 1


def test_missing_signing_record_does_not_block_startup():
    from modules.annotation import services
    from modules.annotation.models import ProjectSigning

    user, _, project = waiting_project(signing=True)
    ProjectSigning.objects.filter(project=project).delete()
    submit(user, project, "MANAGEMENT")
    result = submit(user, project, "OUTPUT")
    assert result["project_status"] == "OPERATING"
    assert services.project_startup(user, project.pk)["missing_conditions"] == []


@pytest.mark.parametrize("status", ["WAITING_START", "STAGE_DELIVERED"])
def test_manager_cannot_submit_links_for_project_pm(status):
    _, manager, project = waiting_project()
    Project.objects.filter(pk=project.pk).update(status=status)
    with pytest.raises(PermissionDenied):
        submit(manager, project, "MANAGEMENT")
    project.refresh_from_db()
    assert project.management_document_url == ""


def test_ended_project_is_not_reopened_by_saved_links():
    from modules.annotation.services import evaluate_project_startup, project_startup

    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT")
    Project.objects.filter(pk=project.pk).update(status="CLOSED")
    evaluate_project_startup(project.pk)
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert not project_startup(user, project.pk)["can_submit_management"]
    with pytest.raises(HttpError) as error:
        submit(user, project, "MANAGEMENT", key="closed-document")
    assert error.value.status_code == 409


def test_link_survives_startup_failure_and_replay_repairs_it():
    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT")
    with patch(
        "modules.annotation.use_cases.project_startup.evaluate_project_startup",
        side_effect=RuntimeError("injected transition failure"),
    ):
        failed = submit(user, project, "OUTPUT")
    assert failed["project_status"] == "WAITING_START"
    assert failed["progression_status"] == "FAILED"
    assert failed["links"]["OUTPUT"]["url"] == "https://tenant.feishu.cn/sheets/book?sheet=output"
    repaired = submit(user, project, "OUTPUT")
    assert repaired["project_status"] == "OPERATING"
    assert repaired["progression_status"] == "COMPLETE"


def test_changed_payload_cannot_reuse_link_command_key():
    from modules.annotation.services import submit_project_startup_link

    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT", key="same-command")
    project.refresh_from_db()
    with pytest.raises(HttpError) as conflict:
        submit_project_startup_link(
            user,
            project.pk,
            {
                "kind": "MANAGEMENT",
                "url": "https://example.com/different",
                "version": project.version,
                "idempotency_key": "same-command",
            },
        )
    assert conflict.value.status_code == 409


def test_background_repair_starts_from_saved_links_without_resubmission():
    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT")
    with patch(
        "modules.annotation.use_cases.project_startup.evaluate_project_startup",
        side_effect=RuntimeError("injected transition failure"),
    ):
        submit(user, project, "OUTPUT")
    from modules.annotation import services

    assert services.recover_project_flow_events() == 1
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert services.recover_project_flow_events() == 0


def test_recovery_rechecks_completed_startup_waiting_only_for_old_management_gate():
    from modules.annotation import services
    from modules.annotation.models import ProjectOutputConfiguration
    from modules.annotation.models.project_flow import ProjectFlowEvent, ProjectWorkItem

    user, _, project = waiting_project()
    task = ProjectWorkItem.objects.create(
        project=project,
        kind="STARTUP_MANAGEMENT",
        source_key=f"startup:{project.pk}:MANAGEMENT",
        assignee_id=project.pm_id,
        title="提交项目管理表链接",
    )
    # The old management-link gate completed the check without starting the project.
    with patch(
        "modules.annotation.use_cases.project_startup._missing", return_value=["MANAGEMENT"]
    ):
        assert submit(user, project, "OUTPUT")["project_status"] == "WAITING_START"
    event = ProjectFlowEvent.objects.get(source_key=f"startup:{project.pk}")
    assert event.status == "COMPLETE"
    config = ProjectOutputConfiguration.objects.get(project=project)
    ProjectOutputConfiguration.objects.filter(pk=config.pk).update(validated_at=None)
    assert services.recover_project_flow_events() == 0
    ProjectOutputConfiguration.objects.filter(pk=config.pk).update(validated_at=config.validated_at)
    assert services.recover_project_flow_events() == 1
    assert services.recover_project_flow_events() == 0
    project.refresh_from_db()
    task.refresh_from_db()
    assert project.status == "OPERATING"
    assert task.status == "OPEN" and task.title == "补齐项目管理表"
    assert (
        ProjectStatusHistory.objects.filter(
            project=project, from_status="WAITING_START", to_status="OPERATING"
        ).count()
        == 1
    )


def test_startup_and_business_work_are_available_through_session_api():
    from django.test import Client

    user, _, project = waiting_project()
    client = Client()
    client.force_login(user)
    from modules.iam.models import FeishuIdentity

    identity = FeishuIdentity.objects.get(user=user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    root = f"/api/v1/annotation-projects/projects/{project.pk}/startup"
    response = client.get(root)
    assert response.status_code == 200, response.content
    assert response.json()["can_submit"] is True
    response = client.post(
        root + "/links",
        {
            "kind": "MANAGEMENT",
            "url": "https://example.com/table",
            "version": project.version,
            "idempotency_key": "api-link",
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    page = client.get("/api/v1/annotation-projects/project-work-items").json()
    assert {item["kind"]: item["status"] for item in page["items"]} == {
        "OUTPUT_REPAIR": "OPEN",
    }


def test_explicit_repair_after_retry_limit_uses_saved_submission():
    from modules.annotation import services
    from modules.annotation.models import ProjectFlowEvent

    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT")
    with patch(
        "modules.annotation.use_cases.project_startup.evaluate_project_startup",
        side_effect=RuntimeError("injected transition failure"),
    ):
        submit(user, project, "OUTPUT")
    ProjectFlowEvent.objects.filter(project=project).update(attempts=3)
    assert services.recover_project_flow_events() == 0
    result = services.retry_project_startup(user, project.pk)
    assert result["project_status"] == "OPERATING"
    assert result["links"]["OUTPUT"]["url"] == "https://tenant.feishu.cn/sheets/book?sheet=output"


def test_successful_edits_do_not_exhaust_later_failure_repair_budget():
    from modules.annotation import services

    user, _, project = waiting_project(signing=True)
    for number in range(4):
        submit(user, project, "MANAGEMENT", key=f"edit-{number}")
    with patch(
        "modules.annotation.use_cases.project_startup.evaluate_project_startup",
        side_effect=RuntimeError("first temporary failure"),
    ):
        submit(user, project, "OUTPUT")
    assert services.recover_project_flow_events() == 1


def test_failed_post_commit_dispatch_preserves_links_and_can_be_repaired(
    django_capture_on_commit_callbacks,
):
    from modules.annotation import services
    from modules.annotation.models import ProjectFlowEvent, ProjectStartupLink

    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT")
    with (
        patch(
            "modules.annotation.use_cases.project_startup.evaluate_project_startup",
            side_effect=RuntimeError("state unavailable"),
        ),
        patch(
            "modules.annotation.tasks.advance_project_startup_task.delay",
            side_effect=RuntimeError("broker unavailable"),
        ),
        django_capture_on_commit_callbacks(execute=True),
    ):
        submit(user, project, "OUTPUT")
    project.refresh_from_db()
    assert ProjectStartupLink.objects.filter(project=project).count() == 2
    assert project.status == "WAITING_START"
    assert ProjectFlowEvent.objects.get(project=project).error_code == "STARTUP_DISPATCH_FAILED"
    assert services.recover_project_flow_events() == 1
    project.refresh_from_db()
    assert project.status == "OPERATING"


def test_transition_write_failure_does_not_commit_a_false_first_start_time():
    from modules.annotation import services

    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT")
    with patch(
        "modules.annotation.use_cases.delivery._transition",
        side_effect=RuntimeError("state write failed"),
    ):
        response = submit(user, project, "OUTPUT")
    project.refresh_from_db()
    assert project.first_started_at is None
    assert response["links"]["OUTPUT"]["url"] == "https://tenant.feishu.cn/sheets/book?sheet=output"
    assert response["project_status"] == "WAITING_START"
    services.recover_project_flow_events()
    project.refresh_from_db()
    assert project.first_started_at is not None
    assert project.status == "OPERATING"


def test_replayed_command_does_not_reset_failed_background_budget():
    from modules.annotation import services
    from modules.annotation.models import ProjectFlowEvent

    user, _, project = waiting_project(signing=True)
    with patch(
        "modules.annotation.use_cases.project_startup.evaluate_project_startup",
        side_effect=RuntimeError("unavailable"),
    ):
        for _ in range(3):
            submit(user, project, "MANAGEMENT", key="one-command")
    assert ProjectFlowEvent.objects.get(project=project).attempts == 3
    assert services.recover_project_flow_events() == 0


@pytest.mark.parametrize("status", ["OPERATING", "PAUSED", "STAGE_DELIVERED"])
@pytest.mark.parametrize("entry", ["link", "documents"])
def test_management_document_can_be_updated_after_start(status, entry):
    from modules.annotation import services

    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT")
    submit(user, project, "OUTPUT")
    Project.objects.filter(pk=project.pk).update(status=status)
    project.refresh_from_db()
    first_started = project.first_started_at
    assert services.project_startup(user, project.pk)["can_submit_management"]
    save = (
        services.submit_project_startup_link
        if entry == "link"
        else services.submit_project_startup_documents
    )
    fields = (
        {"kind": "MANAGEMENT", "url": "https://example.com/updated"}
        if entry == "link"
        else {"management_url": "https://example.com/updated"}
    )
    with patch("modules.annotation.use_cases.project_startup.evaluate_project_startup") as advance:
        result = save(
            user,
            project.pk,
            {
                **fields,
                "version": project.version,
                "idempotency_key": "update-document",
            },
        )
        advance.assert_not_called()
    assert result["links"]["MANAGEMENT"]["url"] == "https://example.com/updated"
    assert result["project_status"] == status
    assert result["first_started_at"] == first_started


def test_output_configuration_starts_project_without_separate_link_submission(
    monkeypatch, django_capture_on_commit_callbacks
):
    from types import SimpleNamespace

    from modules.annotation import services
    from modules.integration import services as integration

    user, _, project = waiting_project()
    submit(user, project, "MANAGEMENT")
    monkeypatch.setattr(
        integration,
        "resolve_project_output_source",
        lambda url: SimpleNamespace(kind="SHEETS", document_id="doc", table_id="sheet", view_id=""),
    )
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *args, **kwargs: SimpleNamespace(
            headers=integration.OUTPUT_COLUMNS, complete=True, errors=()
        ),
    )
    with django_capture_on_commit_callbacks(execute=True):
        services.save_output_source(
            user,
            project.pk,
            dict(
                version=0, kind="FEISHU", table_url="https://test.feishu.cn/sheets/doc?sheet=sheet"
            ),
        )
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert project.first_started_at is not None


def test_latest_attendance_link_requires_a_project_source_row_and_whole_sheet_access():
    from datetime import date
    from uuid import uuid4

    from django.contrib.auth.models import Permission
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from django.utils import timezone

    from modules.annotation import services
    from modules.annotation.models import AttendanceMonth, AttendanceMonthChange, AttendanceMonthRow
    from modules.annotation.use_cases.project_attendance_evidence import attendance_sheet_reused
    from modules.hr.models import Person
    from modules.organization.models import Organization

    user, reviewer, project = waiting_project()
    month = AttendanceMonth.objects.create(owner_pm=project.pm, month=date(2026, 10, 1))
    foreign = Project.objects.create(
        customer=project.customer, project_code="DOC-OTHER", project_name="Other"
    )
    department = Organization.objects.create(
        organization_code="DOC-DEP", organization_name="Other dept"
    )

    def online(key, targets, *, actor=user, record=month, locator=None):
        snapshot = {"url": f"https://example.com/{key}"}
        if locator is not None:
            snapshot["locator"] = locator
        change = AttendanceMonthChange.objects.create(
            month=record,
            actor=actor,
            status="APPLIED",
            submitted_at=timezone.now(),
            source_snapshot=snapshot,
            idempotency_key=uuid4(),
        )
        for ordinal, target in enumerate(targets, start=1):
            AttendanceMonthRow.objects.create(change=change, ordinal=ordinal, **target)
        return change

    def link(actor=user):
        return services.project_startup(actor, project.pk)["latest_attendance_url"]

    first = online("first", [{"project": project}])
    assert link() == ""
    user.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="submit_monthly_attendance"
        )
    )
    # A submitter may see row metadata without being able to read its underlying sheet.
    assert link() == ""
    user.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="view_monthly_attendance"
        )
    )
    assert link() == first.source_snapshot["url"]
    current = online("current", [{"project": project}])
    online("unrelated", [{"project": foreign}, {"project": project, "action": "REMOVE"}])
    assert link() == current.source_snapshot["url"]
    another_pm_month = AttendanceMonth.objects.create(
        owner_pm=Person.objects.create(name="Other PM"), month=date(2026, 11, 1)
    )
    # The live URL is reused by another PM for an unrelated project. No prior version is safe.
    online("current", [{"project": foreign}], record=another_pm_month, actor=reviewer)
    assert attendance_sheet_reused(current) and link() == ""
    locator = {"kind": "SHEETS", "document_id": "book", "table_id": "sheet", "view_id": ""}
    source = online("original-alias", [{"project": project}], locator=locator)
    online("different-sheet", [{"project": foreign}], locator={**locator, "table_id": "other"})
    assert not attendance_sheet_reused(source) and link() == source.source_snapshot["url"]
    # A different URL/view for the same document and sheet is not a separate source. There
    # need not be any parsed rows yet; submission timestamp ties are ordered by change ID.
    alias = online(
        "another-alias",
        [],
        record=another_pm_month,
        actor=reviewer,
        locator={**locator, "view_id": "view"},
    )
    AttendanceMonthChange.objects.filter(pk=alias.pk).update(
        status="QUEUED", submitted_at=source.submitted_at
    )
    assert attendance_sheet_reused(source) and not attendance_sheet_reused(alias)
    assert link() == ""
    mixed = online("mixed-project", [{"project": project}, {"project": foreign}])
    assert link() == ""
    # A full-scope independent reviewer can see the same source as change detail.
    assert (
        link(reviewer)
        == services.attendance_month_change_detail(reviewer, mixed.pk)["source_url"]
        == mixed.source_snapshot["url"]
    )
    mixed_targets = [{"project": project}, {"department": department}]
    online("mixed-department", mixed_targets)
    with CaptureQueriesContext(connection) as before:
        assert link() == ""
    for i in range(8):
        online(f"hidden-{i}", mixed_targets)
    with CaptureQueriesContext(connection) as after:
        assert link() == ""
    assert len(after) <= len(before) + 1
    # Current project read access alone does not reveal someone else's source document.
    online("other-submitter", [{"project": project}], actor=reviewer)
    assert link() == ""
