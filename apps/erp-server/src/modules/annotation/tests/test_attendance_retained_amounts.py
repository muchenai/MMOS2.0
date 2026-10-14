"""Retained extra-amount/remarks invariants across source reads and HR approval."""

from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.approval import services as approvals
from modules.approval.models import ApprovalAction, ApprovalTask
from modules.hr.models import Person
from modules.integration import services as integration

from .test_attendance_reviews import review, reviewer
from .test_monthly_attendance import attendance_fixture as _attendance_fixture

attendance_fixture = _attendance_fixture


def seed_amount(f, amount="7"):
    return f.submit(
        rows=[
            f.row("PM1", role="PM"),
            f.row("E1", extra_amount=amount, remarks="old note"),
            f.row("E2"),
        ]
    )


def effective(f, employee="E1"):
    return models.EffectiveMonthlyAttendance.objects.get(
        project=f.project,
        month="2026-09-01",
        person_key=f"person:{next(p.pk for p in f.people if p.employee_no == employee)}",
        role="ANNOTATOR",
    )


def source(f, rows):
    headers = tuple(dict.fromkeys(k for row in rows for k in row))
    f.snapshot[0] = integration.ProjectTableSnapshot(
        headers,
        tuple(integration.ProjectTableRow(f"r{n}", row) for n, row in enumerate(rows)),
        True,
        "SOURCE",
        (),
    )
    queued = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    return services.read_monthly_attendance(queued["id"])


def approve(hr, submission, path):
    if path == "direct":
        return review(hr, submission)
    task = ApprovalTask.objects.get(instance__object_id=submission["id"])
    return approvals.review_todo(
        hr,
        task.pk,
        dict(
            version=submission["version"],
            decision="APPROVE",
            reason="",
            idempotency_key=str(uuid4()),
        ),
    )


@pytest.mark.parametrize("path", ["on_time", "direct", "todo"])
@pytest.mark.parametrize("amount", ["7", "0"])
def test_sparse_clear_note_isolated_and_other_row_applies(attendance_fixture, path, amount):
    f = attendance_fixture
    seed_amount(f, amount)
    old = effective(f)
    before = (old.pk, old.row_id, old.values.copy(), old.effective_at)
    if path != "on_time":
        f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = source(
        f,
        [
            {"员工编号": "E1", "工资天数": "8", "备注": ""},
            {"员工编号": "E2", "工资天数": "10", "备注": ""},
        ],
    )
    assert s["read_status"] == "PARTIAL" and s["valid_count"] == 1 and s["error_count"] == 1
    row = models.MonthlyAttendanceRow.objects.get(submission_id=s["id"], employee_no="E1")
    assert row.errors == ["amount_requires_remarks"] and row.updated is False
    assert row.values == {"wage_days": "8", "remarks": ""}
    assert "extra_amount" not in row.raw_values
    if path != "on_time":
        assert effective(f, "E2").values["wage_days"] == "20"
        assert approve(reviewer(), s, path)["approval_status"] == "APPROVED"
    old.refresh_from_db()
    assert (old.pk, old.row_id, old.values, old.effective_at) == before
    assert effective(f, "E2").values["wage_days"] == "10"
    row.refresh_from_db()
    assert row.errors == ["amount_requires_remarks"] and row.effective_at is None


@pytest.mark.parametrize("path", ["on_time", "direct", "todo"])
@pytest.mark.parametrize(
    "change,want_amount,want_note",
    [
        ({}, "7", "old note"),
        ({"其他额外发放金额（如有，请在列备注）": "", "备注": ""}, None, ""),
        ({"其他额外发放金额（如有，请在列备注）": "0"}, "0", "old note"),
        ({"提成/绩效（特殊项目，非人事核算）": "11"}, "7", "old note"),
    ],
)
def test_merged_note_semantics_preserve_sparse_candidates(
    attendance_fixture, path, change, want_amount, want_note
):
    f = attendance_fixture
    seed_amount(f)
    if path != "on_time":
        f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = source(f, [{"员工编号": "E1", "工资天数": "12", **change}])
    assert s["read_status"] == "SUCCEEDED" and s["error_count"] == 0
    row = models.MonthlyAttendanceRow.objects.get(submission_id=s["id"])
    assert ("extra_amount" in row.values) == ("其他额外发放金额（如有，请在列备注）" in change)
    assert ("remarks" in row.values) == ("备注" in change)
    if path != "on_time":
        assert approve(reviewer(), s, path)["approval_status"] == "APPROVED"
    value = effective(f).values
    assert value["extra_amount"] == want_amount and value["remarks"] == want_note
    assert value["wage_days"] == "12"
    if "提成/绩效（特殊项目，非人事核算）" in change:
        assert value["performance_amount"] == "11"


@pytest.mark.parametrize("path", ["direct", "todo"])
def test_defensive_merge_conflict_rolls_back_entire_review(attendance_fixture, path):
    f = attendance_fixture
    f.submit(rows=[f.row("PM1", role="PM"), f.row("E1", remarks="old note"), f.row("E2")])
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = source(
        f,
        [
            {"员工编号": "E2", "工资天数": "10", "备注": ""},
            {"员工编号": "E1", "工资天数": "8", "备注": ""},
        ],
    )
    assert s["read_status"] == "SUCCEEDED"
    # Controlled unexpected state change after candidate freeze; no public overlap bypass added.
    current = effective(f)
    current.values = {**current.values, "extra_amount": "0", "remarks": "changed note"}
    current.save(update_fields=["values"])
    candidate_before = list(
        models.MonthlyAttendanceRow.objects.filter(submission_id=s["id"]).order_by("pk").values()
    )
    submission_before = models.MonthlyAttendanceSubmission.objects.filter(pk=s["id"]).values().get()
    effective_before = list(
        models.EffectiveMonthlyAttendance.objects.filter(project=f.project).order_by("pk").values()
    )
    task = ApprovalTask.objects.get(instance__object_id=s["id"])
    task_before = ApprovalTask.objects.filter(pk=task.pk).values().get()
    hr = reviewer()
    with pytest.raises(HttpError) as conflict:
        approve(hr, s, path)
    assert conflict.value.status_code == 409
    assert (
        models.MonthlyAttendanceSubmission.objects.filter(pk=s["id"]).values().get()
        == submission_before
    )
    assert (
        list(
            models.MonthlyAttendanceRow.objects.filter(submission_id=s["id"])
            .order_by("pk")
            .values()
        )
        == candidate_before
    )
    assert (
        list(
            models.EffectiveMonthlyAttendance.objects.filter(project=f.project)
            .order_by("pk")
            .values()
        )
        == effective_before
    )
    assert ApprovalTask.objects.filter(pk=task.pk).values().get() == task_before
    assert not ApprovalAction.objects.exists()
    assert review(hr, s, "RETURN", "correct retained values")["approval_status"] == "REJECTED"
    assert f.submit()["id"] != s["id"]


def test_retained_validation_effective_lookup_is_batched(attendance_fixture):
    f = attendance_fixture
    for number in ("E3", "E4", "E5", "E6"):
        p = Person.objects.create(employee_no=number, name=number)
        f.people.append(p)
        models.ProjectMember.objects.create(
            project=f.project,
            person=p,
            member_type="INTERNAL",
            project_role="ANNOTATOR",
            work_type="ANNOTATION",
            status="ACTIVE",
            name_snapshot=number,
            joined_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
        )
    f.submit(
        rows=[f.row("PM1", role="PM")]
        + [f.row(p.employee_no, extra_amount="0", remarks="old note") for p in f.people]
    )
    for size in (1, 6):
        rows = [{"员工编号": p.employee_no, "备注": ""} for p in f.people[:size]]
        headers = ("员工编号", "备注")
        f.snapshot[0] = integration.ProjectTableSnapshot(
            headers,
            tuple(integration.ProjectTableRow(str(i), r) for i, r in enumerate(rows)),
            True,
            "SOURCE",
            (),
        )
        queued = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
        with CaptureQueriesContext(connection) as queries:
            result = services.read_monthly_attendance(queued["id"])
        assert result["read_status"] == "FAILED" and result["error_count"] == size
        table = models.EffectiveMonthlyAttendance._meta.db_table
        reads = [
            q
            for q in queries
            if q["sql"].lstrip().startswith("SELECT") and f'"{table}"' in q["sql"]
        ]
        assert len(reads) == 1


def test_performance_without_extra_amount_needs_no_note(attendance_fixture):
    f = attendance_fixture
    f.submit()
    result = source(f, [{"员工编号": "E1", "提成/绩效（特殊项目，非人事核算）": "11", "备注": ""}])
    assert result["read_status"] == "SUCCEEDED"
    value = effective(f).values
    assert (
        value.get("extra_amount") is None
        and value["performance_amount"] == "11"
        and value["remarks"] == ""
    )


def test_stable_newer_winner_is_skipped_before_defensive_note_check(attendance_fixture):
    f = attendance_fixture
    f.submit()
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    pending = source(f, [{"员工编号": "E1", "备注": ""}])
    at = datetime(2026, 10, 5, tzinfo=ZoneInfo("Asia/Shanghai"))
    prior = models.MonthlyAttendanceSubmission.objects.get(pk=pending["id"])
    newer = models.MonthlyAttendanceSubmission.objects.create(
        project=f.project,
        month=prior.month,
        actor=f.actor,
        submitted_at=at,
        source_kind="ROSTER",
        source_snapshot=prior.source_snapshot,
        roster_snapshot=prior.roster_snapshot,
        intent={"role_choices": {}},
        idempotency_key=uuid4(),
        read_status="SUCCEEDED",
        approval_status="NOT_REQUIRED",
    )
    current = effective(f)
    row = models.MonthlyAttendanceRow.objects.create(
        submission=newer,
        ordinal=1,
        person_key=current.person_key,
        employee_no="E1",
        name="E1",
        role="ANNOTATOR",
        values={"extra_amount": "0", "remarks": "newer note"},
        updated=True,
        effective_at=at,
    )
    current.row = row
    current.values = row.values
    current.effective_at = at
    current.save(update_fields=["row", "values", "effective_at"])
    assert review(reviewer(), pending)["approval_status"] == "APPROVED"
    current.refresh_from_db()
    assert current.row_id == row.pk and current.values["remarks"] == "newer note"
    older = models.MonthlyAttendanceRow.objects.get(submission_id=pending["id"])
    assert older.values == {"remarks": ""} and older.updated is False and older.effective_at is None
