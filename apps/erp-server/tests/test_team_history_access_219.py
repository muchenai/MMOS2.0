from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from tests.granular_helpers import create_ready_actor, grant_operation
from tests.output_person_type_fixtures import ensure_output_person_type_seeds
from tests.test_project_approval_routing import routing_case as _routing_case
from tests.test_project_member_actions import delegate, member
from tests.test_project_trials import _record_result
from tests.test_rev7_trial_review import trial_setup
from tests.test_trial_failure_219 import EXTERNAL

from modules.annotation.models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthRow,
    ProjectOutputSyncJob,
    ProjectRoleAssignment,
    ProjectTrial,
    ProjectWorkItem,
)
from modules.annotation.use_cases.project_work_items import record_shared_completion
from modules.approval import services as approval
from modules.approval.models import ApprovalTask

pytestmark = pytest.mark.django_db
routing_case = _routing_case


@pytest.fixture
def history_case(routing_case):
    project = routing_case.application.parent
    project.is_legacy = False
    project.requires_trial = True
    project.flow_revision = 7
    project.save(update_fields=["is_legacy", "requires_trial", "flow_revision"])
    return routing_case


def test_pa_and_represented_pm_need_current_trial_access_for_initiated_tasks(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.TRIAL_FAILURE_FLOW = "FULL"
    admin, pm, project, trial = trial_setup()
    pa = member(admin, project)
    delegate(pm, project, "trial_fail")
    response = _record_result(pa, trial, **EXTERNAL)
    assert response.status_code == 200, response.content
    task = ApprovalTask.objects.get(instance__approval_type="TRIAL_FAILURE_CONFIRM")
    path = "/api/v1/approvals/todos"
    query = {"tab": "INITIATED", "task_type": "TRIAL_FAILURE_CONFIRM"}
    for client in (pa, pm):
        if client == pm:
            grant_operation(project.pm, "annotation.view_project", "self")
            assert not client.get(path, query).json()["items"]
            assert client.get(f"{path}/{task.pk}").status_code == 403
            grant_operation(project.pm, "annotation.view_trial", "self")
        (row,) = client.get(path, query).json()["items"]
        assert row["id"] == task.pk and row["submitted_by_name"] == "MEMBER-PA"
        detail = client.get(f"{path}/{task.pk}").json()
        assert detail["history_only"] and not detail["can_review"]
    ProjectRoleAssignment.objects.filter(project=project, role="PA").delete()
    assert not pa.get(path, query).json()["items"]
    assert pa.get(f"{path}/{task.pk}").status_code == 403


@pytest.mark.parametrize(
    "kind,object_type,permission",
    [
        ("TRIAL_FAILURE_CONFIRM", "project_trial", "view_trial"),
        ("PROJECT_OUTPUT_BACKFILL", "project_output_sync_job", "view_project_output"),
        ("PM_MONTH_ATTENDANCE", "attendance_month_change", "view_monthly_attendance"),
    ],
)
def test_team_history_requires_read_scope_and_never_grants_review(
    history_case, settings, kind, object_type, permission
):
    c = history_case
    project = c.application.parent
    actor, person = create_ready_actor(settings, suffix="history-reader")
    now = timezone.now()
    if kind == "TRIAL_FAILURE_CONFIRM":
        record = ProjectTrial.objects.create(project=project)
        grant_operation(person, "annotation.view_project")
    elif kind == "PROJECT_OUTPUT_BACKFILL":
        ensure_output_person_type_seeds()
        record = ProjectOutputSyncJob.objects.create(
            project=project,
            actor=c.initiator,
            trigger="BACKFILL",
            authority_mode="APPROVAL",
            date_from=now.date(),
            date_to=now.date(),
            source_version=1,
            logical_source_id="source",
        )
    else:
        record = AttendanceMonthChange.objects.create(
            month=AttendanceMonth.objects.create(owner_pm=c.owner, month=now.date().replace(day=1)),
            actor=c.initiator,
            submitted_at=now,
            idempotency_key=uuid4(),
        )
        AttendanceMonthRow.objects.create(change=record, project=project, ordinal=1)
        grant_operation(person, "annotation.view_attendance_month_summary")
    view = grant_operation(person, "annotation." + permission)
    task = approval.open_business_task(
        approval_type=kind,
        object_type=object_type,
        object_id=record.pk,
        round=1,
        initiator_id=c.initiator.pk,
        snapshot={"project_id": project.pk, "pm_id": project.pm_id},
    )
    assert not approval.todos(actor, tab="PENDING")["items"]
    approval.finish_business_task(
        approval_type=kind, object_id=record.pk, actor_id=c.reviewer.pk, status="RETURNED", at=now
    )
    assert not approval.todos(actor, tab="TEAM_HANDLED")["items"]
    with pytest.raises(PermissionDenied):
        approval.todo_detail(actor, task.pk)
    grant_operation(person, "approval.view_project_team_history")
    (item,) = approval.todos(actor, tab="TEAM_HANDLED")["items"]
    assert item["handled_by"] == c.reviewer.pk and not item["can_review"]
    detail = approval.todo_detail(actor, task.pk)
    assert detail["history_only"] and not detail["can_review"]
    assert detail["submitted_snapshot"] == {} and not approval.todos(actor, tab="HANDLED")["items"]
    with pytest.raises(PermissionDenied):
        approval.review_todo(
            actor,
            task.pk,
            {"version": 1, "decision": "APPROVE", "reason": "", "idempotency_key": str(uuid4())},
        )
    view.delete()
    grant_operation(person, "annotation." + permission, "self")
    assert not approval.todos(actor, tab="TEAM_HANDLED")["items"]
    with pytest.raises(PermissionDenied):
        approval.todo_detail(actor, task.pk)


def test_completed_quotation_work_needs_project_and_quote_scope_plus_team_grant(
    history_case, settings
):
    c = history_case
    actor, person = create_ready_actor(settings, suffix="quote-reader")
    project = c.application.parent
    item = ProjectWorkItem.objects.create(
        project=project,
        kind="PROJECT_QUOTATION",
        title="待报价",
        source_key="quote-history",
        audience="PMO",
        status="DONE",
        completed_at=timezone.now(),
    )
    record_shared_completion(item, c.reviewer)
    grant_operation(person, "annotation.view_project")
    view = grant_operation(person, "annotation.view_quotation")
    assert not approval.todos(actor, tab="TEAM_HANDLED")["items"]
    grant_operation(person, "approval.view_project_team_history")
    (row,) = approval.todos(actor, tab="TEAM_HANDLED")["items"]
    assert row["work_item_id"] == item.pk and row["handled_by"] == c.reviewer.pk
    assert row["history_only"] and not row["can_review"]
    assert not approval.todos(actor, tab="HANDLED")["items"]
    view.delete()
    grant_operation(person, "annotation.view_quotation", "self")
    assert not approval.todos(actor, tab="TEAM_HANDLED")["items"]


def test_frozen_attendance_candidate_keeps_readonly_link_while_all_targets_remain_readable(
    history_case, settings
):
    c = history_case
    actor, person = create_ready_actor(settings, suffix="frozen-attendance")
    review = grant_operation(person, "annotation.review_monthly_attendance")
    grant_operation(person, "annotation.view_monthly_attendance")
    summary = grant_operation(person, "annotation.view_attendance_month_summary")
    now = timezone.now()
    record = AttendanceMonthChange.objects.create(
        month=AttendanceMonth.objects.create(owner_pm=c.owner, month=now.date().replace(day=1)),
        actor=c.initiator,
        submitted_at=now,
        idempotency_key=uuid4(),
    )
    AttendanceMonthRow.objects.create(change=record, project=c.application.parent, ordinal=1)
    task = approval.open_business_task(
        approval_type="PM_MONTH_ATTENDANCE",
        object_type="attendance_month_change",
        object_id=record.pk,
        round=1,
        initiator_id=c.initiator.pk,
        snapshot={"owner_pm_id": c.owner.pk},
    )
    assert actor.pk in {candidate["user_id"] for candidate in task.progress["pending_candidates"]}
    approval.finish_business_task(
        approval_type="PM_MONTH_ATTENDANCE",
        object_id=record.pk,
        actor_id=c.reviewer.pk,
        status="RETURNED",
        at=now,
    )
    review.delete()
    (row,) = approval.todos(actor, tab="TEAM_HANDLED")["items"]
    assert row["id"] == task.pk and not row["can_review"]
    assert approval.todo_detail(actor, task.pk)["history_only"]
    summary.delete()
    assert not approval.todos(actor, tab="TEAM_HANDLED")["items"]
    with pytest.raises(PermissionDenied):
        approval.todo_detail(actor, task.pk)
