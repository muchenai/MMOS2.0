from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from modules.annotation import services
from modules.annotation.models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthRow,
    OperatingWeeklyReport,
    ProjectWorkItem,
)
from modules.annotation.use_cases.operations.work_items import (
    operating_issues,
    sync_operating_work_item,
)
from modules.approval.services import open_business_task, todo_count
from test_operating_weekly_reports import add_actual_week_source, payload
from test_operating_weekly_reports import setup as weekly_setup

setup = weekly_setup

pytestmark = pytest.mark.django_db


def test_save_creates_one_shared_open_issue_and_count_only_real_completion_resolves(setup):
    pm, _, _, _, pmo, project, _ = setup
    add_actual_week_source(pm, project)
    created = services.create_operating_report(pm, payload(project))
    assert operating_issues(pm)["count"] == 1
    assert todo_count(pm)["count"] == 1
    services.comment_operating_report(pmo, created["id"], {"version": 0, "comment": "已查看"})
    assert operating_issues(pm)["count"] == 1
    report = OperatingWeeklyReport.objects.get(pk=created["id"])
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.result = {"issues": ["missing:price"]}
    report.save()
    sync_operating_work_item(report)
    assert operating_issues(pm)["count"] == 1
    report.result = {"issues": []}
    report.save()
    sync_operating_work_item(report)
    assert operating_issues(pm)["count"] == 1
    report.result.update(value_complete=True, cost_complete=True, profit_complete=True)
    report.save()
    sync_operating_work_item(report)
    assert operating_issues(pm)["count"] == 0
    assert todo_count(pm)["count"] == 0
    services.update_operating_report(pm, report.pk, {"version": 1, "subsidy": "1"})
    assert operating_issues(pm)["count"] == 1
    assert ProjectWorkItem.objects.filter(kind="OPERATING_RECONCILE").count() == 1


def test_history_issues_keep_actual_week_and_never_silently_create_current_week(setup):
    pm, _, other, _, pmo, project, _ = setup
    ProjectWorkItem.objects.create(
        project=project,
        kind="OPERATING_RECONCILE",
        title="历史待核对",
        source_key="operating:old",
        evidence={"week_start": "2025-01-03"},
    )
    page = operating_issues(pm)
    assert page["count"] == 1
    assert page["items"][0]["week_start"] == "2025-01-03"
    assert page["items"][0]["can_create"] is False
    assert page["items"][0]["target_url"] == f"/workbench/projects/{project.pk}/weeks/2025-01-03"
    assert operating_issues(other)["count"] == 0
    assert operating_issues(pmo)["count"] == 0
    assert operating_issues(pmo, scope="supervision")["count"] == 1


def test_friday_reminders_idempotent_and_existing_optional_plan_not_overwritten(setup):
    from modules.annotation.use_cases.operations.work_items import (
        schedule_operating_weekly_reminders,
    )

    pm, _, _, _, _, project, _ = setup
    foreign = setup[-1]
    foreign.status = "WAITING_START"
    foreign.save(update_fields=["status"])
    # Real historical imports participate; old JSON skeletons do not.
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    from modules.annotation.models import Project

    Project.objects.create(
        project_code="REMINDER-JSON",
        project_name="旧JSON骨架",
        customer=project.customer,
        pm=project.pm,
        is_legacy=True,
        status="OPERATING",
    )
    friday = datetime(2026, 10, 30, 2, 0, tzinfo=UTC)
    add_actual_week_source(pm, project, day=friday.date())
    assert schedule_operating_weekly_reminders(now=friday) == 2
    assert schedule_operating_weekly_reminders(now=friday) == 0
    assert ProjectWorkItem.objects.filter(project=project).count() == 2
    assert schedule_operating_weekly_reminders(now=datetime(2026, 10, 29, 2, 0, tzinfo=UTC)) == 0


def test_supervision_is_denied_to_pm_and_does_not_grant_approval_actions(setup):
    from modules.approval import services as approval

    pm, _, _, _, pmo, _, _ = setup
    with pytest.raises(PermissionDenied):
        approval.project_manager_todos(pm)
    assert approval.project_manager_todos(pmo) == {"count": 0, "items": []}


def pending_attendance_task(initiator, project):
    month = AttendanceMonth.objects.create(owner_pm=project.pm, month=date(2026, 9, 1))
    change = AttendanceMonthChange.objects.create(
        month=month,
        actor=initiator,
        submitted_at=timezone.now(),
        idempotency_key=uuid4(),
        late=True,
        status="PENDING_REVIEW",
        valid_count=1,
    )
    AttendanceMonthRow.objects.create(change=change, ordinal=1, project=project, person=project.pm)
    return open_business_task(
        approval_type="PM_MONTH_ATTENDANCE",
        object_type="attendance_month_change",
        object_id=change.pk,
        initiator_id=initiator.pk,
        round=1,
        snapshot={
            "month_id": month.pk,
            "owner_pm_id": month.owner_pm_id,
            "month": str(month.month),
        },
    )


def test_supervision_reads_actual_manager_approval_queue_without_enabling_review(setup):
    from django.contrib.auth.models import Permission

    from modules.approval import services as approvals
    from test_operating_weekly_reports import http_client

    pm, person, other, _, pmo, _, foreign = setup
    pm.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="review_monthly_attendance"
        )
    )
    foreign.role_assignments.create(role="PA", person=person)
    task = pending_attendance_task(other, foreign)
    own = approvals.todos(pm)
    assert own["count"] == 1
    assert own["items"][0]["id"] == task.pk
    supervised = approvals.project_manager_todos(pmo, pm_id=person.pk)
    assert supervised["count"] == 1
    assert supervised["items"][0]["can_review"] is False
    assert approvals.todos(pmo)["count"] == 0
    response = http_client(pmo).post(
        f"/api/v1/approvals/todos/{task.pk}/review",
        {
            "version": 1,
            "decision": "APPROVE",
            "reason": "督办不可代审",
            "idempotency_key": str(uuid4()),
        },
        content_type="application/json",
    )
    assert response.status_code in (403, 404)
    assert approvals.todos(pm)["count"] == 1
    response = http_client(pmo).get(f"/api/v1/approvals/project-manager-todos?pm_id={person.pk}")
    assert response.status_code == 200, response.content
    assert response.json()["items"][0]["can_review"] is False


def test_valid_zero_amounts_finish_once_even_when_margin_is_undefined(setup):
    pm, _, _, _, _, project, _ = setup
    add_actual_week_source(pm, project)
    created = services.create_operating_report(
        pm, payload(project, checked_quantity="0", extra_cost="0")
    )
    report = OperatingWeeklyReport.objects.get(pk=created["id"])
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.result = {
        "output_value": "0",
        "total_cost": "0",
        "profit": "0",
        "profit_margin": None,
        "value_complete": True,
        "cost_complete": True,
        "profit_complete": True,
        "issues": [],
        "details": {"margin": {"value": None, "issues": ["zero:value"]}},
    }
    report.save()
    first = sync_operating_work_item(report)
    assert first.status == "DONE"
    repeated = sync_operating_work_item(report)
    assert repeated.pk == first.pk
    assert repeated.completed_at == first.completed_at
    assert operating_issues(pm)["count"] == 0


def test_failed_calculation_reason_is_shared_by_report_pm_and_pmo(setup, monkeypatch):
    from modules.annotation.use_cases.operations import recalculation

    pm, _, _, _, pmo, project, _ = setup
    add_actual_week_source(pm, project)
    created = services.create_operating_report(pm, payload(project))

    def fail(_report):
        raise ValueError("private calculation payload must not surface")

    monkeypatch.setattr(recalculation, "calculate_report", fail)
    assert recalculation.recalculate_operating_report(created["id"], 1) == "FAILED"
    detail = services.operating_report_detail(pm, created["id"])
    assert detail["calculation_status"] == "FAILED"
    for actor in (pm, pmo):
        item = operating_issues(actor, scope="supervision" if actor == pmo else "mine")["items"][0]
        assert any(issue["code"] == "CALCULATION_FAILED" for issue in item["issues"])
        assert not any(issue["code"] == "CALCULATION_PENDING" for issue in item["issues"])
        assert "private calculation" not in str(item)


@pytest.mark.parametrize("granular", [False, True])
def test_generic_work_queue_obeys_operating_deny_without_hiding_other_project_work(setup, granular):
    from granular_helpers import activate_granular_permissions, grant_operation

    pm, person, _, _, _, project, _ = setup
    add_actual_week_source(pm, project)
    if granular:
        activate_granular_permissions()
        for code in ("view_project", "view_operating_reports", "submit_operating_reports"):
            grant_operation(person, "annotation." + code, "self")
    services.create_operating_report(pm, payload(project))
    startup = ProjectWorkItem.objects.create(
        project=project,
        kind="STARTUP_OUTPUT",
        title="维护产出链接",
        source_key="scope-startup",
        assignee=person,
    )
    before = services.project_work_items(pm)
    assert {item["kind"] for item in before["items"]} == {"OPERATING_RECONCILE", "STARTUP_OUTPUT"}
    grant_operation(person, "annotation.view_operating_reports", "all", effect="deny")
    after = services.project_work_items(pm)
    assert after["count"] == 1
    assert [item["id"] for item in after["items"]] == [startup.pk]


def test_generic_queue_hides_operating_metadata_for_finance_read_only(setup):
    from django.contrib.auth.models import Permission

    pm, _, _, _, _, project, _ = setup
    add_actual_week_source(pm, project)
    services.create_operating_report(pm, payload(project))
    pm.user_permissions.remove(
        Permission.objects.get(content_type__app_label="annotation", codename="change_project")
    )
    pm.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="view_operating_finance"
        )
    )
    assert services.operating_report_page(pm)["total"] == 1
    assert services.operating_issues(pm)["count"] == 0
    assert services.project_work_items(pm)["count"] == 0
