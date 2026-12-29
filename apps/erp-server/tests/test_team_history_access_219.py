from uuid import uuid4

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from tests.granular_helpers import create_ready_actor, grant_operation
from tests.output_person_type_fixtures import ensure_output_person_type_seeds
from tests.test_project_approval_routing import routing_case as _routing_case
from tests.test_project_member_actions import delegate, member
from tests.test_rev7_trial_review import trial_setup
from tests.trial_history_helpers import legacy_trial_task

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
from modules.approval.models import ApprovalAction
from modules.iam.models import AuthorizationBinding, ProjectAuthorizationPolicy, RoleProfile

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


def test_retired_trial_tasks_cannot_be_opened_or_handled(history_case):
    c = history_case
    trial = ProjectTrial.objects.create(project=c.application.parent)
    with pytest.raises(ValueError, match="Unsupported fixed approval type"):
        approval.open_business_task(
            approval_type="TRIAL_FAILURE_CONFIRM",
            object_type="project_trial",
            object_id=trial.pk,
            round=1,
            initiator_id=c.initiator.pk,
            snapshot={},
        )
    first = legacy_trial_task(
        trial, initiator_id=c.initiator.pk, status="RETURNED", handled_by_id=c.reviewer.pk
    )
    task = legacy_trial_task(trial, initiator_id=c.initiator.pk, round_number=2)
    assert list(approval.pending_trial_failure_ids()) == [trial.pk]
    for actor, tab in ((c.reviewer, "PENDING"), (c.initiator, "INITIATED")):
        rows = approval.todos(actor, tab=tab, task_type="TRIAL_FAILURE_CONFIRM")["items"]
        assert all(item["id"] != task.pk for item in rows)
        with pytest.raises(Http404):
            approval.todo_detail(actor, task.pk)
    with pytest.raises(Http404):
        approval.review_todo(c.reviewer, task.pk, {"decision": "APPROVE"})
    at = timezone.now()
    approval.retire_trial_failure_confirmation(
        trial_id=trial.pk,
        project_id=trial.project_id,
        round_number=2,
        version=trial.version,
        returned=False,
        actor_id=c.reviewer.pk,
        at=at,
        apply=True,
    )
    first.refresh_from_db()
    task.refresh_from_db()
    assert first.status == "RETURNED" and first.handled_by_id == c.reviewer.pk
    assert task.status == task.instance.status == "CANCELLED"
    assert task.handled_at == at and task.handled_by_id == c.reviewer.pk
    assert not approval.pending_trial_failure_ids().exists()
    assert not ApprovalAction.objects.filter(instance=task.instance).exists()


def test_retired_trial_cancellation_rejects_inconsistent_round(history_case):
    c = history_case
    trial = ProjectTrial.objects.create(project=c.application.parent)
    task = legacy_trial_task(trial, initiator_id=c.initiator.pk)
    task.instance.current_round = 2
    task.instance.save(update_fields=["current_round"])
    with pytest.raises(approval.TrialConfirmationConflict):
        approval.retire_trial_failure_confirmation(
            trial_id=trial.pk,
            project_id=trial.project_id,
            round_number=1,
            version=trial.version,
            returned=False,
            actor_id=c.reviewer.pk,
            at=timezone.now(),
            apply=True,
        )
    task.refresh_from_db()
    assert task.status == task.instance.status == "PENDING"


def test_handled_trial_history_requires_current_reviewer_access_and_non_owner(
    history_case, settings
):
    c = history_case
    actor, person = create_ready_actor(settings, suffix="previous-handler")
    project = c.application.parent
    trial = ProjectTrial.objects.create(project=project)
    task = legacy_trial_task(
        trial, initiator_id=c.initiator.pk, status="RETURNED", handled_by_id=actor.pk
    )
    grant_operation(person, "annotation.view_project")
    grant_operation(person, "annotation.view_trial")
    permission = grant_operation(person, "annotation.approve_application")
    assert not approval.todos(actor, tab="HANDLED", task_type="TRIAL_FAILURE_CONFIRM")["items"]
    role = RoleProfile.objects.create(group=Group.objects.create(name="trial-reviewer"))
    ProjectAuthorizationPolicy.objects.create(pk=1, department=person.organization, role=role)
    AuthorizationBinding.objects.create(
        role=role, person=person, target_type="person", reason="test"
    )
    (row,) = approval.todos(actor, tab="HANDLED", task_type="TRIAL_FAILURE_CONFIRM")["items"]
    assert row["id"] == task.pk and row["history_only"] and not row["can_review"]
    assert approval.todo_detail(actor, task.pk)["history_only"]
    progress = {"kind": "TRIAL_FAILURE_CONFIRM", "object_id": trial.pk}
    (entry,) = approval.approval_progress(actor, **progress)["items"]
    assert entry["id"] == task.pk and entry["history_only"] and not entry["can_review"]
    permission.delete()
    assert not approval.todos(actor, tab="HANDLED", task_type="TRIAL_FAILURE_CONFIRM")["items"]
    with pytest.raises(PermissionDenied):
        approval.todo_detail(actor, task.pk)
    assert approval.approval_progress(actor, **progress) == {"count": 0, "items": []}
    grant_operation(person, "annotation.approve_application")
    project.pm = person
    project.save(update_fields=["pm"])
    assert not approval.todos(actor, tab="HANDLED", task_type="TRIAL_FAILURE_CONFIRM")["items"]
    with pytest.raises(PermissionDenied):
        approval.todo_detail(actor, task.pk)
    assert approval.approval_progress(actor, **progress) == {"count": 0, "items": []}


def test_pa_and_represented_pm_need_current_trial_access_for_initiated_tasks(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    admin, pm, project, trial = trial_setup()
    pa = member(admin, project)
    delegate(pm, project, "trial_fail")
    task = legacy_trial_task(
        trial,
        initiator_id=int(pa.session["_auth_user_id"]),
        status="CANCELLED",
        handled_by_id=int(admin.session["_auth_user_id"]),
        progress={"submitted_by_name": "MEMBER-PA", "represented_pm_id": project.pm_id},
    )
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
        progress = client.get(
            "/api/v1/approvals/progress", {"kind": "TRIAL_FAILURE_CONFIRM", "object_id": trial.pk}
        )
        assert [item["id"] for item in progress.json()["items"]] == [task.pk]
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
    if kind == "TRIAL_FAILURE_CONFIRM":
        task = legacy_trial_task(
            record, initiator_id=c.initiator.pk, status="RETURNED", handled_by_id=c.reviewer.pk
        )
    else:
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
            approval_type=kind,
            object_id=record.pk,
            actor_id=c.reviewer.pk,
            status="RETURNED",
            at=now,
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
    if kind == "TRIAL_FAILURE_CONFIRM":
        (entry,) = approval.approval_progress(actor, kind=kind, object_id=record.pk)["items"]
        assert entry["id"] == task.pk and entry["history_only"] and not entry["can_review"]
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
