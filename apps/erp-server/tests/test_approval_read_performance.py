"""Approval reads share authorization per request and keep live task scopes."""

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.test_granular_acceptance import make_pmo_reviewer

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.models import (
    AcceptanceBatch,
    Customer,
    Project,
    ProjectQuote,
    ProjectRequirement,
    ProjectTrial,
    ProjectTrialResultRevision,
)
from modules.approval import services
from modules.approval.models import ApprovalInstance, ApprovalTask
from modules.iam.models import FeishuIdentity, PermissionScope

pytestmark = pytest.mark.django_db


def approval_context(settings, granular):
    actor, person = create_ready_actor(settings, suffix="approval-reader")
    initiator, other_person = create_ready_actor(settings, suffix="approval-initiator")
    customer = Customer.objects.create(customer_code="APPROVAL-PERF", customer_name="客户")
    requirement = ProjectRequirement.objects.create(
        name="审批读取",
        customer=customer,
        business_type="标注",
        pricing_method="按条",
        status="AVAILABLE",
        is_legacy=False,
    )
    project = Project.objects.create(
        project_code="APPROVAL-PERF",
        project_name="审批读取项目",
        customer=customer,
        requirement=requirement,
        pm=other_person,
        status="QUOTING",
        is_legacy=False,
        commercial_workflow_version=2,
    )
    if granular:
        activate_granular_permissions()
        for code in (
            "view_project",
            "view_quotation",
            "review_quotation",
            "view_acceptance",
            "approve_acceptance",
            "return_acceptance",
        ):
            grant_operation(person, "annotation." + code)
    else:
        actor.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="annotation",
                codename__in=[
                    "view_project",
                    "view_quotation",
                    "review_quotation",
                    "manage_all_projects",
                ],
            )
        )
        # 44107a86 (11-12): legacy acceptance review also needs a current PMO reviewer;
        # project management grants alone no longer route the acceptance task here.
        make_pmo_reviewer(person)
    trial = ProjectTrial.objects.create(project=project, status="SUCCEEDED", result="SUCCESS")
    revision = ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=1,
        result="SUCCESS",
        recorded_by=initiator,
        recorded_at=timezone.now(),
    )
    quote = ProjectQuote.objects.create(
        project=project,
        round=1,
        status="SUBMITTED",
        created_by=initiator,
        submitted_by=initiator,
        trial_result_revision=revision,
        is_legacy=False,
        unit_price="1.00",
        pricing_method="计件",
        submitted_at=timezone.now(),
    )
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="第一期",
        amount="100.00",
        workflow_version=2,
        status="SUBMITTED",
        recorded_by=initiator,
        submitted_by=initiator,
    )
    tasks = []
    for kind, obj in (("PROJECT_QUOTATION", quote), ("PROJECT_ACCEPTANCE", batch)):
        instance = ApprovalInstance.objects.create(
            approval_type=kind, object_type=kind, object_id=obj.pk, current_round=1
        )
        tasks.append(
            ApprovalTask.objects.create(
                instance=instance,
                initiator=initiator,
                round=1,
                status="PENDING",
                details={"snapshot": {"project_id": project.pk, "project_name": "审批读取项目"}},
            )
        )
    return actor, person, project, tasks


@pytest.mark.parametrize("granular", [False, True])
@pytest.mark.parametrize("read", ["list", "count", "quotation_detail", "acceptance_detail"])
def test_approval_read_query_budget(settings, granular, read):
    # Repeating full IAM evaluation in any task branch breaches this budget.
    actor, _, _, tasks = approval_context(settings, granular)
    with CaptureQueriesContext(connection) as queries:
        if read == "list":
            result = services.todos(actor)
        elif read == "count":
            result = services.todo_count(actor)
        else:
            result = services.todo_detail(actor, tasks[read == "acceptance_detail"].pk)
    if read in {"list", "count"}:
        assert result["count"] == 2
        if read == "list":
            assert {row["id"] for row in result["items"]} == {task.pk for task in tasks}
            assert all(row["can_review"] for row in result["items"])
    else:
        assert result["status"] == "PENDING"
        assert result["can_review"] is True
        assert result["submitted_snapshot"]["project_name"] == "审批读取项目"
    budget = 70 if read.endswith("detail") else 45
    assert len(queries) <= budget, (read, granular, len(queries))


def test_granular_tabs_intersect_read_and_action_scopes_and_refresh(settings):
    actor, person, project, tasks = approval_context(settings, True)
    project.pm = person
    project.save(update_fields=["pm"])
    grant_operation(person, "annotation.view_quotation", "self", effect="deny")
    assert {row["id"] for row in services.todos(actor)["items"]} == {tasks[1].pk}
    tasks[1].status = "RETURN"
    tasks[1].handled_by = actor
    tasks[1].handled_at = timezone.now()
    tasks[1].save()
    assert services.todo_count(actor)["count"] == 0
    handled = services.todos(actor, tab="HANDLED")
    assert [row["id"] for row in handled["items"]] == [tasks[1].pk]
    assert handled["items"][0]["can_review"] is False
    assert services.todo_detail(actor, tasks[1].pk)["can_review"] is False
    grant_operation(person, "annotation.view_acceptance", "all", effect="deny")
    assert services.todos(actor, tab="HANDLED")["count"] == 0
    with pytest.raises(PermissionDenied):
        services.todo_detail(actor, tasks[1].pk)


@pytest.mark.parametrize("granular", [False, True])
def test_self_initiated_tasks_stay_visible_but_cannot_be_reviewed(settings, granular):
    actor, _, _, tasks = approval_context(settings, granular)
    for task in tasks:
        task.initiator = actor
        task.save(update_fields=["initiator"])
    assert services.todo_count(actor)["count"] == 0
    initiated = services.todos(actor, tab="INITIATED")
    assert {row["id"] for row in initiated["items"]} == {task.pk for task in tasks}
    assert all(row["can_review"] is False for row in initiated["items"])
    assert services.todo_detail(actor, tasks[0].pk)["can_review"] is False


def test_read_requests_refresh_identity_and_http_auth_codes(settings):
    actor, _, _, tasks = approval_context(settings, True)
    assert services.todo_count(actor)["count"] == 2
    FeishuIdentity.objects.filter(user=actor).delete()
    assert services.todo_count(actor)["count"] == 0
    with pytest.raises(PermissionDenied):
        services.todo_detail(actor, tasks[0].pk)
    client = Client()
    assert client.get("/api/v1/approvals/todos").status_code == 401
    client.force_login(actor)
    actor.is_active = False
    actor.save(update_fields=["is_active"])
    assert client.get("/api/v1/approvals/todos").status_code == 401


@pytest.mark.parametrize(
    "own,scope,deny_self,want",
    [
        (True, "self", False, 2),
        (False, "self", False, 0),
        (True, "all", True, 0),
        (False, "all", True, 2),
    ],
)
def test_task_scopes_preserve_self_and_except_self(settings, own, scope, deny_self, want):
    actor, person, project, tasks = approval_context(settings, True)
    if own:
        project.pm = person
        project.save(update_fields=["pm"])
    for code in ("view_quotation", "view_acceptance"):
        PermissionScope.objects.filter(person=person, permission__codename=code).delete()
        grant_operation(person, "annotation." + code, scope)
        if deny_self:
            grant_operation(person, "annotation." + code, "self", effect="deny")
    listing = services.todos(actor)
    assert listing["count"] == services.todo_count(actor)["count"] == want
    assert {row["id"] for row in listing["items"]} == (
        {task.pk for task in tasks} if want else set()
    )


def test_legacy_revocation_does_not_reuse_a_previous_read_snapshot(settings):
    actor, _, _, _ = approval_context(settings, False)
    assert services.todo_count(actor)["count"] == 2
    actor.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        services.todo_count(actor)
