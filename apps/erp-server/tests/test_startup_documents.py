from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.test_rev7_startup import waiting_project

from modules.annotation import services
from modules.annotation.models import ProjectOutputConfiguration, ProjectStatusHistory
from modules.annotation.models.project_flow import ProjectFlowCommand, ProjectStartupLink
from modules.integration.dto.project_tables import (
    OUTPUT_COLUMNS,
    ProjectTableLocator,
    ProjectTableSnapshot,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def payload(project, **changes):
    return (
        dict(
            version=project.version,
            idempotency_key="documents-1",
            management_url="https://example.com/management",
            output=dict(version=0, table_url="https://tenant.feishu.cn/sheets/book?sheet=output"),
        )
        | changes
    )


@pytest.fixture
def source():
    with (
        patch(
            "modules.integration.services.resolve_project_output_source",
            return_value=ProjectTableLocator("SHEETS", "book", "output"),
        ),
        patch(
            "modules.integration.services.read_project_table_source",
            return_value=ProjectTableSnapshot(OUTPUT_COLUMNS, (), True, "SCHEMA", ()),
        ) as read,
    ):
        yield read


def test_joint_save_publishes_both_links_and_starts_once(source):
    user, _, project = waiting_project()
    data = payload(project)
    result = services.submit_project_startup_documents(user, project.pk, data)
    assert result["project_status"] == "OPERATING"
    assert result["links"]["MANAGEMENT"]["url"] == "https://example.com/management"
    assert result["links"]["OUTPUT"]["validated"]
    assert ProjectOutputConfiguration.objects.get(project=project).version == 1
    repeated = services.submit_project_startup_documents(user, project.pk, data)
    assert repeated["first_started_at"] == result["first_started_at"]
    assert ProjectOutputConfiguration.objects.get(project=project).version == 1
    assert (
        ProjectStatusHistory.objects.filter(
            project=project, from_status="WAITING_START", to_status="OPERATING"
        ).count()
        == 1
    )


def test_external_failure_does_not_save_management_or_publish_output(source):
    user, _, project = waiting_project()
    source.side_effect = RuntimeError("external unavailable")
    with pytest.raises(HttpError):
        services.submit_project_startup_documents(user, project.pk, payload(project))
    project.refresh_from_db()
    assert project.management_document_url == ""
    assert not ProjectStartupLink.objects.filter(project=project).exists()
    assert not ProjectOutputConfiguration.objects.filter(
        project=project, source_status="CONFIGURED"
    ).exists()
    assert not ProjectFlowCommand.objects.filter(
        project=project, operation="STARTUP_DOCUMENTS"
    ).exists()


def test_final_publish_failure_rolls_back_both(source):
    user, _, project = waiting_project()
    with (
        patch(
            "modules.annotation.use_cases.output_binding.publish_output_binding",
            side_effect=RuntimeError("publication failed"),
        ),
        pytest.raises(HttpError),
    ):
        services.submit_project_startup_documents(user, project.pk, payload(project))
    project.refresh_from_db()
    assert project.management_document_url == ""
    assert not ProjectStartupLink.objects.filter(project=project).exists()
    assert not ProjectFlowCommand.objects.filter(
        project=project, operation="STARTUP_DOCUMENTS"
    ).exists()
    assert ProjectOutputConfiguration.objects.get(project=project).version == 0


def test_management_only_preserves_output_and_reports_missing():
    user, _, project = waiting_project()
    result = services.submit_project_startup_documents(
        user, project.pk, payload(project, output=None)
    )
    assert result["project_status"] == "WAITING_START"
    assert "OUTPUT" in result["missing_conditions"]
    assert not ProjectOutputConfiguration.objects.filter(project=project).exists()


def test_wrong_manager_has_no_writes_or_external_read(source):
    _, manager, project = waiting_project()
    with pytest.raises(PermissionDenied):
        services.submit_project_startup_documents(manager, project.pk, payload(project))
    assert not source.called
    assert not ProjectStartupLink.objects.filter(project=project).exists()


def test_stale_project_version_fails_before_external_read(source):
    user, _, project = waiting_project()
    with pytest.raises(HttpError) as error:
        services.submit_project_startup_documents(
            user, project.pk, payload(project, version=project.version + 1)
        )
    assert error.value.status_code == 409
    assert not source.called


def test_reused_key_with_other_payload_rejected(source):
    user, _, project = waiting_project()
    data = payload(project)
    services.submit_project_startup_documents(user, project.pk, data)
    with pytest.raises(HttpError) as error:
        services.submit_project_startup_documents(
            user, project.pk, data | {"management_url": "https://example.com/other"}
        )
    assert error.value.status_code == 409


def test_source_io_outside_own_atomic_block(source):
    # pytest wraps the case in a transaction; no additional atomic block may surround IO.
    from django.db import connection

    user, _, project = waiting_project()
    baseline = len(connection.atomic_blocks)

    def read(*args, **kwargs):
        assert len(connection.atomic_blocks) == baseline
        return ProjectTableSnapshot(OUTPUT_COLUMNS, (), True, "SCHEMA", ())

    source.side_effect = read
    services.submit_project_startup_documents(user, project.pk, payload(project))


@pytest.mark.parametrize("change", ["deactivate", "project_version", "expired_lease"])
def test_final_validation_rechecks_identity_version_and_lease(source, change):
    from datetime import timedelta

    from django.utils import timezone

    from modules.annotation.models import Project

    user, _, project = waiting_project()

    def read(*args, **kwargs):
        if change == "deactivate":
            type(user).objects.filter(pk=user.pk).update(is_active=False)
        elif change == "project_version":
            Project.objects.filter(pk=project.pk).update(version=project.version + 1)
        else:
            ProjectOutputConfiguration.objects.filter(project=project).update(
                validation_expires_at=timezone.now() - timedelta(seconds=1)
            )
        return ProjectTableSnapshot(OUTPUT_COLUMNS, (), True, "SCHEMA", ())

    source.side_effect = read
    with pytest.raises((PermissionDenied, HttpError)):
        services.submit_project_startup_documents(user, project.pk, payload(project))
    project.refresh_from_db()
    assert project.management_document_url == ""
    assert not ProjectStartupLink.objects.filter(project=project).exists()
    assert ProjectOutputConfiguration.objects.get(project=project).version == 0


def test_startup_failure_preserves_both_documents_and_replay_is_not_second_write(source):
    user, _, project = waiting_project()
    data = payload(project)
    with patch(
        "modules.annotation.use_cases.project_startup.evaluate_project_startup",
        side_effect=RuntimeError("workflow unavailable"),
    ):
        result = services.submit_project_startup_documents(user, project.pk, data)
    assert result["progression_status"] == "FAILED"
    assert result["links"]["MANAGEMENT"]["url"] == "https://example.com/management"
    assert result["links"]["OUTPUT"]["validated"]
    repeated = services.submit_project_startup_documents(user, project.pk, data)
    assert repeated["progression_status"] == "FAILED"
    assert ProjectOutputConfiguration.objects.get(project=project).version == 1


def test_output_only_does_not_clear_existing_management(source):
    user, _, project = waiting_project()
    services.submit_project_startup_documents(user, project.pk, payload(project, output=None))
    project.refresh_from_db()
    result = services.submit_project_startup_documents(
        user, project.pk, payload(project, management_url=None, idempotency_key="output-only")
    )
    assert result["project_status"] == "OPERATING"
    assert result["management_document_url"] == "https://example.com/management"


def test_file_source_keeps_real_controlled_file_binding():
    from modules.integration.models import FileObject

    user, _, project = waiting_project()
    file = FileObject.objects.create(
        status="READY",
        storage_key="output/docs.csv",
        original_name="source.csv",
        content_type="text/csv",
        size=8,
        checksum="b" * 64,
        uploader=user,
        project=project,
        purpose="OUTPUT",
    )
    with patch(
        "modules.integration.services.inspect_project_output_file",
        return_value=ProjectTableSnapshot(OUTPUT_COLUMNS, (), True, "SCHEMA", ()),
    ):
        result = services.submit_project_startup_documents(
            user,
            project.pk,
            payload(project, output={"kind": "FILE", "file_id": file.pk, "version": 0}),
        )
    assert result["links"]["OUTPUT"]["file_name"] == "source.csv"
    assert ProjectOutputConfiguration.objects.get(project=project).file_id == file.pk


def test_route_rejects_empty_change_and_serializes_saved_projection(source):
    from ninja.testing import TestClient

    from modules.annotation.startup_api import router

    user, _, project = waiting_project()
    client = TestClient(router)
    url = f"/projects/{project.pk}/startup/documents"
    response = client.post(url, json=payload(project, output=None, management_url=None), auth=user)
    assert response.status_code == 422
    response = client.post(url, json=payload(project), auth=user)
    assert response.status_code == 200
    assert response.json()["links"]["OUTPUT"]["validated"] is True


def test_concurrent_same_key_completion_between_precheck_and_lease_replays_success(source):
    from modules.annotation.use_cases import project_startup_documents as domain

    user, _, project = waiting_project()
    data = payload(project)
    original = domain.save_output_source

    def raced_save(*args, **kwargs):
        with patch.object(domain, "save_output_source", original):
            services.submit_project_startup_documents(user, project.pk, data)
        return original(*args, **kwargs)

    with patch.object(domain, "save_output_source", raced_save):
        result = services.submit_project_startup_documents(user, project.pk, data)
    assert result["project_status"] == "OPERATING"
    assert ProjectOutputConfiguration.objects.get(project=project).version == 1
    assert (
        ProjectFlowCommand.objects.filter(project=project, operation="STARTUP_DOCUMENTS").count()
        == 1
    )


def test_final_publication_locks_authority_before_project(source):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    user, _, project = waiting_project()
    after_io = []
    with CaptureQueriesContext(connection) as queries:

        def read(*args, **kwargs):
            after_io.append(len(queries.captured_queries))
            return ProjectTableSnapshot(OUTPUT_COLUMNS, (), True, "SCHEMA", ())

        source.side_effect = read
        services.submit_project_startup_documents(user, project.pk, payload(project))
    final_sql = [item["sql"] for item in queries.captured_queries[after_io[0] :]]
    project_lock = next(
        i for i, sql in enumerate(final_sql) if 'FROM "project"' in sql and "FOR UPDATE" in sql
    )
    assert any("pg_advisory_xact_lock" in sql for sql in final_sql[:project_lock])


def test_output_only_permission_does_not_grant_management_write(source, settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    _, _, project = waiting_project()
    actor, person = create_ready_actor(settings, suffix="documents-output-only")
    project.pm = person
    project.save()
    activate_granular_permissions()
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.manage_project_output_configuration", "self")
    with pytest.raises(PermissionDenied):
        services.submit_project_startup_documents(actor, project.pk, payload(project))
    result = services.submit_project_startup_documents(
        actor, project.pk, payload(project, management_url=None)
    )
    assert result["management_document_url"] == ""
    assert "MANAGEMENT" not in result["missing_conditions"]
    assert result["project_status"] == "OPERATING"
    assert result["links"]["OUTPUT"]["validated"] is True


def test_management_only_permission_does_not_grant_output_write(source, settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    _, _, project = waiting_project()
    actor, person = create_ready_actor(settings, suffix="documents-management-only")
    project.pm = person
    project.save()
    activate_granular_permissions()
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.edit_project_basics", "self")
    with pytest.raises(PermissionDenied):
        services.submit_project_startup_documents(actor, project.pk, payload(project))
    result = services.submit_project_startup_documents(
        actor, project.pk, payload(project, output=None)
    )
    assert result["management_document_url"] == "https://example.com/management"
    assert result["can_view_output"] is False
    assert result["can_manage_output"] is False
    assert "OUTPUT" in result["missing_conditions"]
    assert not ProjectOutputConfiguration.objects.filter(project=project).exists()


@pytest.mark.parametrize("role", ["PA", "QA"])
def test_project_delegation_limits_link_only_save_and_closes_one_pm_todo(settings, role, source):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )
    from tests.test_rev7_startup import submit

    from modules.annotation.models import ProjectWorkItem

    pm_actor, _, project = waiting_project()
    assert submit(pm_actor, project, "OUTPUT")["project_status"] == "OPERATING"
    project.refresh_from_db()
    task = ProjectWorkItem.objects.get(project=project, kind="STARTUP_MANAGEMENT")
    assert task.status == "OPEN"
    actor, person = create_ready_actor(settings, suffix="document-" + role)
    owner, pm = create_ready_actor(settings, suffix="document-owner")
    project.pm = pm
    project.save(update_fields=["pm"])
    row = project.role_assignments.create(role=role, person=person)
    activate_granular_permissions()
    grant_operation(pm, "annotation.view_project", "self")
    grant_operation(pm, "annotation.edit_project_basics", "self")
    grant_operation(pm, "annotation.delegate_project_member_management_link", "self")
    if role == "QA":
        with pytest.raises(PermissionDenied):
            services.submit_project_startup_documents(
                actor, project.pk, payload(project, output=None)
            )
        row.permission_overrides = {"management_link": True}
        row.save(update_fields=["permission_overrides"])
    startup = services.project_startup(actor, project.pk)
    assert startup["can_submit_management"] and not startup["can_manage_output"]
    assert "OUTPUT" not in startup["links"] and not startup["latest_attendance_url"]
    assert services.pending_startup_count(owner) == 1
    assert services.pending_startup_count(actor) == 0
    source.reset_mock()
    with pytest.raises(PermissionDenied):
        services.submit_project_startup_documents(actor, project.pk, payload(project))
    source.assert_not_called()
    with pytest.raises(HttpError, match="请填写有效管理文档链接"):
        services.submit_project_startup_documents(
            actor, project.pk, payload(project, output=None, management_url="not a URL")
        )
    task.refresh_from_db()
    assert task.status == "OPEN"
    assert not ProjectStartupLink.objects.filter(project=project, kind="MANAGEMENT").exists()
    data = payload(project, output=None)
    result = services.submit_project_startup_documents(actor, project.pk, data)
    task.refresh_from_db()
    assert task.status == "DONE" and task.completed_at
    assert services.pending_startup_count(owner) == 0
    assert result["links"]["MANAGEMENT"]["submitted_by_id"] == actor.pk
    assert result["project_status"] == "OPERATING"
    assert "OUTPUT" not in result["links"]
    row.delete()
    with pytest.raises(PermissionDenied):
        services.submit_project_startup_documents(actor, project.pk, data)


def test_output_only_qa_cannot_mix_or_reveal_management_link(settings, source):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )
    from tests.test_rev7_startup import submit

    original, _, project = waiting_project()
    submit(original, project, "MANAGEMENT")
    project.refresh_from_db()
    actor, person = create_ready_actor(settings, suffix="source-qa")
    _, pm = create_ready_actor(settings, suffix="source-pm")
    project.pm = pm
    project.save(update_fields=["pm"])
    project.role_assignments.create(
        role="QA", person=person, permission_overrides={"output_config": True}
    )
    activate_granular_permissions()
    grant_operation(pm, "annotation.delegate_project_member_output_config", "self")
    with pytest.raises(PermissionDenied):
        services.submit_project_startup_documents(actor, project.pk, payload(project))
    source.assert_not_called()
    result = services.submit_project_startup_documents(
        actor, project.pk, payload(project, management_url=None)
    )
    assert result["links"]["OUTPUT"]["validated"] and not result["can_submit_management"]
    assert "MANAGEMENT" not in result["links"] and not result["management_document_url"]
    assert result["project_status"] == "OPERATING"
    project.refresh_from_db()
    assert project.management_document_url == "https://example.com/management"


def test_removed_member_cannot_publish_link_or_source_after_external_validation(settings, source):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.annotation.models import Customer, Project, ProjectWorkItem

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="losing-editor")
    _, pm = create_ready_actor(settings, suffix="doc-pm")
    for key in ("management_link", "output_config"):
        grant_operation(pm, "annotation.delegate_project_member_" + key, "self")
    project = Project.objects.create(
        project_name="撤回资料授权",
        project_code="DOC-REVOKED",
        pm=pm,
        customer=Customer.objects.create(customer_name="资料授权客户"),
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        flow_revision=7,
        status="OPERATING",
    )
    membership = project.role_assignments.create(role="PA", person=person)
    services.evaluate_project_startup(project.pk)

    def revoke(*args, **kwargs):
        membership.delete()
        return ProjectTableSnapshot(OUTPUT_COLUMNS, (), True, "SCHEMA", ())

    source.side_effect = revoke
    with pytest.raises(PermissionDenied):
        services.submit_project_startup_documents(actor, project.pk, payload(project))
    source.assert_called_once()
    project.refresh_from_db()
    assert not project.management_document_url
    assert not ProjectStartupLink.objects.filter(project=project).exists()
    assert not ProjectOutputConfiguration.objects.filter(
        project=project, source_status="CONFIGURED"
    ).exists()
    assert ProjectWorkItem.objects.get(project=project, kind="STARTUP_MANAGEMENT").status == "OPEN"
    assert not ProjectFlowCommand.objects.filter(project=project).exists()
