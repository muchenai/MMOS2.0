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
    from modules.annotation.models import ProjectWorkItem

    user, manager, project = waiting_project(signing=True)
    management = ProjectWorkItem.objects.filter(project=project, kind="STARTUP_MANAGEMENT")
    services.evaluate_project_startup(project.pk)
    assert not management.exists()
    page = services.project_work_items(user, pending_startup=True)
    assert [item["kind"] for item in page["items"]] == ["OUTPUT_REPAIR"]
    assert todo_count(user)["count"] == 1
    assert services.project_work_items(manager, pending_startup=True)["count"] == 0

    assert submit(user, project, "OUTPUT")["project_status"] == "OPERATING"
    services.evaluate_project_startup(project.pk)
    page = services.project_work_items(user, pending_startup=True)
    assert [item["target_url"] for item in page["items"]] == [
        f"/projects/{project.pk}/startup/MANAGEMENT"
    ]
    assert todo_count(user)["count"] == 1
    item = management.get()
    assert item.status == "OPEN" and item.assignee_id == project.pm_id
    submit(user, project, "MANAGEMENT")
    assert todo_count(user)["count"] == 0
    item.refresh_from_db()
    assert item.status == "DONE" and item.completed_at
    completed = item.completed_at
    submit(user, project, "MANAGEMENT", key="resave")
    assert management.get().completed_at == completed
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert services.signing_todo_count(manager) == 1
    assert services.project_signing(manager, project.pk)["state"] == "PENDING"


@pytest.mark.parametrize("historical", [False, True])
def test_early_or_inherited_valid_link_does_not_create_a_management_task(historical):
    from modules.annotation.models import ProjectWorkItem

    user, _, project = waiting_project()
    if historical:
        Project.objects.filter(pk=project.pk).update(
            management_document_url="https://example.com/inherited"
        )
    else:
        submit(user, project, "MANAGEMENT")
    assert submit(user, project, "OUTPUT")["project_status"] == "OPERATING"
    assert not ProjectWorkItem.objects.filter(project=project, kind="STARTUP_MANAGEMENT").exists()
    assert todo_count(user)["count"] == 0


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
    services.evaluate_project_startup(project.pk)
    submit(user, project, "OUTPUT")
    project.refresh_from_db()
    services.reassign_project(
        manager,
        project.pk,
        {"pm_id": active_person_id(manager), "version": project.version, "reason": "移交"},
    )
    assert services.project_work_items(user, pending_startup=True)["count"] == 0
    assert services.project_work_items(manager, pending_startup=True)["count"] == 1
    assert ProjectWorkItem.objects.get(
        project=project, kind="STARTUP_MANAGEMENT"
    ).assignee_id == active_person_id(manager)
    assert ProjectWorkItem.objects.get(project=project, kind="OUTPUT_REPAIR").status == "DONE"


def test_reconcile_preview_is_read_only_and_apply_is_idempotent():
    from modules.annotation.models import ProjectWorkItem

    _, _, project = waiting_project()
    assert not ProjectWorkItem.objects.filter(project=project).exists()
    preview = services.reconcile_startup_work_items()
    assert preview["missing"] == 0
    assert not ProjectWorkItem.objects.filter(project=project).exists()
    services.reconcile_startup_work_items(apply=True)
    services.reconcile_startup_work_items(apply=True)
    assert ProjectWorkItem.objects.filter(project=project).count() == 1
    Project.objects.filter(pk=project.pk).update(status="OPERATING")
    assert services.reconcile_startup_work_items()["missing"] == 1
    services.reconcile_startup_work_items(apply=True)
    assert services.reconcile_startup_work_items()["missing"] == 0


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
    assert services.project_work_items(actor, pending_startup=True)["count"] == 0
    assert todo_count(actor)["count"] == 0
    grant_operation(person, "annotation.manage_project_output_configuration", "self")
    assert todo_count(actor)["count"] == 1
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
    assert response.json()["count"] == 1
    assert len(response.json()["items"]) == 1
    assert response.json()["items"][0]["project_code"] == project.project_code
    assert client.get("/api/v1/approvals/todos/count").json()["count"] == 1


def test_project_pending_category_matches_summary_and_excludes_acceptance_on_server():
    from modules.annotation.models import ProjectWorkItem
    from modules.approval.services import todo_count_summary

    user, _, project = waiting_project()
    services.reconcile_startup_work_items(apply=True)
    # Historical DONE item and an acceptance item should not inflate PROJECT_PENDING count.
    ProjectWorkItem.objects.create(
        project=project,
        kind="STARTUP_MANAGEMENT",
        title="历史已完成项",
        status="DONE",
        source_key="hist-done-1",
    )
    ProjectWorkItem.objects.create(
        project=project,
        kind="ACCEPTANCE_GROUP_EXCEPTION",
        title="验收异常任务",
        status="OPEN",
        source_key="acc-exc-1",
    )
    summary = todo_count_summary(user)
    pending_page = services.project_work_items(
        user, category="PROJECT_PENDING", exclude_acceptance_task=True
    )
    assert summary["project_work"] == 1
    assert pending_page["count"] == summary["project_work"]
    assert all(not item["acceptance_task"] for item in pending_page["items"])
    # Search and kind filtering work on PROJECT_PENDING.
    filtered = services.project_work_items(
        user, category="PROJECT_PENDING", kind="OUTPUT_REPAIR", search="产出"
    )
    assert filtered["count"] == 1
    assert filtered["items"][0]["kind"] == "OUTPUT_REPAIR"


def test_todo_count_summary_includes_invoice_todos_and_member_project_id(settings):
    from django.contrib.auth import get_user_model
    from tests.test_acceptance_v2 import post
    from tests.test_billing_applications import BASE, accepted_pair, application_payload
    from tests.test_project_review import _actor

    from modules.approval.services import todo_count, todo_count_summary

    pmo, _, project, other, rows = accepted_pair()
    response = post(pmo, BASE, application_payload(rows))
    assert response.status_code == 200, response.content
    finance_client = _actor(
        "INVOICE-BADGE-FINANCE",
        permissions=(
            "annotation.view_project",
            "annotation.manage_all_projects",
            "annotation.view_settlement",
            "annotation.manage_settlement",
        ),
    )
    finance_user = get_user_model().objects.get(pk=finance_client.session["_auth_user_id"])

    summary = todo_count_summary(finance_user)
    assert summary["invoice"] == 1
    assert summary["count"] == (
        summary["approval"]
        + summary["operating"]
        + summary["project_work"]
        + summary["signing"]
        + summary["invoice"]
    )
    assert todo_count(finance_user)["count"] == summary["count"]
    invoice_page = services.project_work_items(finance_user, category="INVOICE_PENDING")
    assert invoice_page["count"] == 1
    member_project_ids = {m["project_id"] for m in invoice_page["items"][0]["members"]}
    assert member_project_ids == {project.pk, other.pk}
