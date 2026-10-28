"""Startup work is actionable personal work, not another approval task."""

import pytest
from tests.test_rev7_startup import submit, waiting_project

from modules.annotation import services
from modules.annotation.models import Project
from modules.approval.services import todo_count

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_pending_startup_work_and_badge_follow_saved_evidence():
    user, manager, project = waiting_project(signing=True)
    services.evaluate_project_startup(project.pk)
    services.evaluate_project_startup(project.pk)
    page = services.project_work_items(user, pending_startup=True)
    assert page["count"] == 2
    assert {item["target_url"] for item in page["items"]} == {
        f"/projects/{project.pk}/startup/MANAGEMENT",
        f"/projects/{project.pk}/startup/OUTPUT",
    }
    assert {item["project_code"] for item in page["items"]} == {project.project_code}
    assert todo_count(user)["count"] == 2
    assert services.project_work_items(manager, pending_startup=True)["count"] == 0
    submit(user, project, "MANAGEMENT")
    assert todo_count(user)["count"] == 1
    remaining = services.project_work_items(user, pending_startup=True)
    assert remaining["items"][0]["kind"] == "STARTUP_OUTPUT"
    submit(user, project, "OUTPUT")
    assert todo_count(user)["count"] == 0
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert services.signing_todo_count(manager) == 1
    assert services.project_signing(manager, project.pk)["state"] == "PENDING"


def test_closed_project_does_not_leave_actionable_startup_tasks():
    user, _, project = waiting_project()
    services.evaluate_project_startup(project.pk)
    Project.objects.filter(pk=project.pk).update(status="CLOSED")
    assert services.project_work_items(user, pending_startup=True)["count"] == 0
    assert todo_count(user)["count"] == 0


def test_no_project_access_does_not_break_approval_badge():
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_user(username="no-project-access")
    assert services.pending_startup_count(user) == 0
    assert services.project_work_items(user, pending_startup=True) == {"count": 0, "items": []}


def test_reassignment_moves_personal_tasks_and_preserves_completed_evidence():
    from modules.annotation.models import ProjectWorkItem
    from modules.iam.services import active_person_id

    user, manager, project = waiting_project(signing=True)
    submit(user, project, "MANAGEMENT")
    project.refresh_from_db()
    services.reassign_project(
        manager,
        project.pk,
        {"pm_id": active_person_id(manager), "version": project.version, "reason": "移交"},
    )
    assert services.project_work_items(user, pending_startup=True)["count"] == 0
    assert services.project_work_items(manager, pending_startup=True)["count"] == 1
    assert ProjectWorkItem.objects.get(
        project=project, kind="STARTUP_OUTPUT"
    ).assignee_id == active_person_id(manager)
    assert ProjectWorkItem.objects.get(project=project, kind="STARTUP_MANAGEMENT").status == "DONE"


def test_reconcile_preview_is_read_only_and_apply_is_idempotent():
    from modules.annotation.models import ProjectWorkItem

    _, _, project = waiting_project()
    assert not ProjectWorkItem.objects.filter(project=project).exists()
    preview = services.reconcile_startup_work_items()
    assert preview["missing"] == 2
    assert not ProjectWorkItem.objects.filter(project=project).exists()
    services.reconcile_startup_work_items(apply=True)
    services.reconcile_startup_work_items(apply=True)
    assert ProjectWorkItem.objects.filter(project=project).count() == 2


def test_granular_linked_pm_requires_current_write_permission(settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    _, _, project = waiting_project()
    actor, person = create_ready_actor(settings, suffix="startup-owner")
    Project.objects.filter(pk=project.pk).update(pm=person)
    services.reconcile_startup_work_items(apply=True)
    activate_granular_permissions()
    grant_operation(person, "annotation.view_project", "self")
    assert services.project_work_items(actor, pending_startup=True)["count"] == 0
    assert todo_count(actor)["count"] == 0
    grant_operation(person, "annotation.edit_project_basics", "self")
    assert services.project_work_items(actor, pending_startup=True)["count"] == 1
    assert todo_count(actor)["count"] == 1
    grant_operation(person, "annotation.manage_project_output_configuration", "self")
    assert todo_count(actor)["count"] == 2
    grant_operation(person, "annotation.edit_project_basics", "all", effect="deny")
    assert services.project_work_items(actor, pending_startup=True)["count"] == 1
    assert todo_count(actor)["count"] == 1


def test_personal_work_http_contract_and_badge():
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    user, _, project = waiting_project()
    services.reconcile_startup_work_items(apply=True)
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    response = client.get(
        "/api/v1/annotation-projects/project-work-items",
        {"pending_startup": "true", "limit": 1},
    )
    assert response.status_code == 200
    assert response.json()["count"] == 2
    assert len(response.json()["items"]) == 1
    assert response.json()["items"][0]["project_code"] == project.project_code
    assert client.get("/api/v1/approvals/todos/count").json()["count"] == 2
