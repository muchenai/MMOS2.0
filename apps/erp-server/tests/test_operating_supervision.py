"""Supervision is a read-only projection of existing business ownership."""

import pytest
from django.core.exceptions import PermissionDenied

from granular_helpers import create_ready_actor
from modules.annotation import services as annotation
from modules.annotation.models import ProjectInitiationRequest, ProjectWorkItem
from modules.approval import services as approval
from test_operating_weekly_reports import http_client
from test_operating_weekly_reports import setup as weekly_setup

setup = weekly_setup
pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("status", ["EDITING", "RETURNED", "SUBMITTED", "WITHDRAWN"])
def test_original_creator_without_project_is_included_and_cannot_become_reviewer(
    setup, settings, status
):
    pm, _, _, other_person, pmo, project, _ = setup
    creator, person = create_ready_actor(settings, suffix="only-application")
    application = ProjectInitiationRequest.objects.create(
        actor=creator,
        responsible_pm=other_person,
        status=status,
        project_type="SUBPROJECT" if status == "WITHDRAWN" else "ORDINARY",
        parent=project if status == "WITHDRAWN" else None,
        parent_version=project.version if status == "WITHDRAWN" else None,
        flow_revision=7,
        snapshot={"project_name": "原创建人申请"},
    )
    if status == "SUBMITTED":
        approval.open_business_task(
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=application.pk,
            initiator_id=pm.pk,
            round=1,
            snapshot={"project_name": "提交人不是原创建人"},
        )
    managers = annotation.operating_supervision_managers(pmo)
    assert person.pk in {row["pm_id"] for row in managers}
    result = approval.project_manager_todos(pmo, pm_id=person.pk)
    assert result["count"] == 1
    row = result["items"][0]
    assert row["id"] == f"application:{application.pk}"
    assert row["pm_id"] == person.pk
    assert row["owner_basis"] == "ORIGINAL_CREATOR"
    assert row["status"] == status
    assert row["can_review"] is False
    assert row["task_id"] is None
    with pytest.raises(PermissionDenied):
        approval.todos(creator)
    assert approval.project_manager_todos(pmo, pm_id=other_person.pk)["count"] == 0
    with pytest.raises(PermissionDenied):
        approval.project_manager_todos(pm)
    response = http_client(pmo).get(f"/api/v1/approvals/project-manager-todos?pm_id={person.pk}")
    assert response.status_code == 200, response.content
    assert response.json()["items"][0]["source"] == "APPLICATION"
    application.status = "APPROVED"
    application.project = project
    application.save()
    assert approval.project_manager_todos(pmo, pm_id=person.pk)["count"] == 0


def test_business_items_preserve_assignee_and_exclude_done_finance_operating_and_legacy(setup):
    _, person, _, other_person, pmo, project, _ = setup
    work = ProjectWorkItem.objects.create(
        project=project,
        assignee=person,
        kind="STARTUP_OUTPUT",
        title="提交产出表链接",
        source_key="supervision:startup",
    )
    project.pm = other_person
    project.save(update_fields=["pm"])
    for kind, audience, status in [
        ("OPERATING_RECONCILE", "PM", "OPEN"),
        ("STARTUP_MANAGEMENT", "PM", "DONE"),
        ("ACCEPTANCE_GROUP_FINANCE", "FINANCE", "OPEN"),
        ("ACCEPTANCE_GROUP_EXCEPTION", "PMO", "OPEN"),
    ]:
        ProjectWorkItem.objects.create(
            project=project,
            assignee=person,
            kind=kind,
            audience=audience,
            status=status,
            title=kind,
            source_key=f"supervision:{kind}",
        )
    page = approval.project_manager_todos(pmo, pm_id=person.pk)
    assert page["count"] == 1
    assert page["items"][0]["id"] == f"work-item:{work.pk}"
    assert page["items"][0]["owner_basis"] == "ASSIGNEE"
    assert page["items"][0]["source"] == "WORK_ITEM"
    assert approval.project_manager_todos(pmo, pm_id=other_person.pk)["count"] == 0
    project.is_legacy = True
    project.project_origin = "NATIVE"
    project.save(update_fields=["is_legacy", "project_origin"])
    assert approval.project_manager_todos(pmo, pm_id=person.pk)["count"] == 0


def test_inactive_creator_and_legacy_application_skeleton_are_not_candidates(setup, settings):
    _, _, _, other_person, pmo, _, _ = setup
    creator, person = create_ready_actor(settings, suffix="inactive-creator")
    ProjectInitiationRequest.objects.create(
        actor=creator, responsible_pm=other_person, status="ACTIVE"
    )
    assert person.pk not in {row["pm_id"] for row in annotation.operating_supervision_managers(pmo)}
    ProjectInitiationRequest.objects.create(
        actor=creator, responsible_pm=other_person, status="EDITING"
    )
    creator.is_active = False
    creator.save(update_fields=["is_active"])
    assert approval.project_manager_todos(pmo, pm_id=person.pk)["count"] == 0


def test_mixed_business_projection_has_stable_pagination_and_total(setup):
    from modules.approval.models import ApprovalInstance, ApprovalTask

    pm, person, _, _, pmo, project, _ = setup
    private = ApprovalInstance.objects.create(
        approval_type="HR_PRIVATE", object_id=1, object_type="private"
    )
    ApprovalTask.objects.create(instance=private, initiator=pm, status="PENDING")
    application = ProjectInitiationRequest.objects.create(
        actor=pm,
        responsible_pm=person,
        status="RETURNED",
        snapshot={"project_name": "退回立项"},
    )
    work = ProjectWorkItem.objects.create(
        project=project,
        assignee=person,
        kind="STARTUP_OUTPUT",
        title="补链接",
        source_key="supervision:paging",
    )
    first = approval.project_manager_todos(pmo, pm_id=person.pk, offset=0, limit=1)
    second = approval.project_manager_todos(pmo, pm_id=person.pk, offset=1, limit=1)
    assert first["count"] == second["count"] == 2
    assert first["items"][0]["id"] == f"application:{application.pk}"
    assert second["items"][0]["id"] == f"work-item:{work.pk}"
    assert first["items"][0]["target_url"] == f"/applications/{application.pk}"
    assert second["items"][0]["target_url"] == f"/projects/{project.pk}/startup/OUTPUT"


def test_supervision_distinguishes_subproject_type_and_returns_target_urls(setup):
    pm, person, _, _, pmo, project, _ = setup
    sub_app = ProjectInitiationRequest.objects.create(
        actor=pm,
        responsible_pm=person,
        status="EDITING",
        project_type="SUBPROJECT",
        parent=project,
        parent_version=project.version,
        flow_revision=7,
        snapshot={"project_name": "督办子项目"},
    )
    page = approval.project_manager_todos(pmo, pm_id=person.pk)
    row = next(item for item in page["items"] if item["id"] == f"application:{sub_app.pk}")
    assert row["type"] == "PROJECT_SUBPROJECT"
    assert row["target_url"] == f"/applications/{sub_app.pk}"
