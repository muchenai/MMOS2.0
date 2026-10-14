from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from ninja.errors import HttpError

from modules.annotation import models, services

from .test_attendance_reviews import review, reviewer
from .test_monthly_attendance import attendance_fixture as _attendance_fixture

attendance_fixture = _attendance_fixture


def candidate(f, s, number="E1"):
    return next(
        r
        for r in services.monthly_attendance_detail(f.actor, s["id"])["rows"]
        if r["employee_no"] == number
    )


def edit(f, row, days="18", **extra):
    return services.submit_attendance_row_edit(
        f.actor,
        row["id"],
        {
            "version": row["version"],
            "idempotency_key": str(uuid4()),
            "values": {"wage_days": days, "attendance_days": days},
            **extra,
        },
    )


def test_single_edit_only_changes_its_key_and_keeps_identity(attendance_fixture):
    f = attendance_fixture
    row = candidate(f, f.submit())
    result = edit(f, row)
    assert result["source_kind"] == "ROW_EDIT"
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "18"
    assert f.effective_days("2026-09", "E2", "ANNOTATOR") == "20"
    assert models.MonthlyAttendanceSubmission.objects.get(pk=result["id"]).rows.count() == 1
    with pytest.raises(HttpError) as error:
        edit(f, row)
    assert error.value.status_code == 409


def test_rejected_late_edit_keeps_effective_attendance(attendance_fixture):
    f = attendance_fixture
    row = candidate(f, f.submit())
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    pending = edit(f, row)
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    review(reviewer(), pending, "RETURN", "材料不足")
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    assert (
        models.MonthlyAttendanceSubmission.objects.get(pk=pending["id"]).approval_status
        == "REJECTED"
    )
    new = edit(f, row)
    assert new["id"] != pending["id"]


def test_nonoverlapping_pending_edits_coexist_overlap_whole_rejected(attendance_fixture):
    f = attendance_fixture
    s = f.submit()
    row1, row2 = candidate(f, s), candidate(f, s, "E2")
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    edit(f, row1)
    edit(f, row2)
    with pytest.raises(HttpError) as error:
        edit(f, row1)
    assert error.value.status_code == 409
    with pytest.raises(HttpError) as error:
        f.submit()
    assert error.value.status_code == 409


def test_edit_intent_replay_after_success_and_version_conflict(attendance_fixture):
    f = attendance_fixture
    row = candidate(f, f.submit())
    key = str(uuid4())
    first = edit(f, row, idempotency_key=key)
    assert edit(f, row, idempotency_key=key) == first
    with pytest.raises(HttpError) as error:
        edit(f, row, "17", idempotency_key=key)
    assert error.value.status_code == 409
    current = candidate(f, first)
    with pytest.raises(HttpError) as error:
        edit(f, current, version=2)
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "values",
    [
        {"person_key": "external:fake"},
        {"role": "PM"},
        {"project_code": "other"},
        {"extra_amount": "0"},
        {"wage_days": "NaN"},
    ],
)
def test_edit_rejects_immutable_or_invalid_values(attendance_fixture, values):
    f = attendance_fixture
    row = candidate(f, f.submit())
    with pytest.raises(HttpError) as error:
        edit(f, row, values=values)
    assert error.value.status_code == 422
    assert models.MonthlyAttendanceSubmission.objects.count() == 1


def test_known_candidate_error_can_be_filled_without_effective_row(attendance_fixture):
    f = attendance_fixture
    s = f.submit(rows=[f.row("PM1", role="PM"), f.row("E1", days="bad"), f.row("E2")])
    row = candidate(f, s)
    assert row["can_edit"] is True
    edit(f, row)
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "18"


def test_whole_pending_read_blocks_edit_target(attendance_fixture):
    f = attendance_fixture
    row = candidate(f, f.submit())
    f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    with pytest.raises(HttpError) as error:
        edit(f, row)
    assert error.value.status_code == 409


def test_stale_candidate_and_immutable_project_error_have_actionable_flags(attendance_fixture):
    f = attendance_fixture
    first = f.submit()
    old = candidate(f, first)
    f.submit_effective("2026-09", "E1", "ANNOTATOR", "12")
    stale = candidate(f, first)
    assert stale["can_edit"] is False and stale["edit_reason"] == "stale_row"
    with pytest.raises(HttpError) as error:
        edit(f, old)
    assert error.value.status_code == 409
    models.MonthlyAttendanceRow.objects.filter(pk=old["id"]).update(
        errors=["project_mismatch:project_code"]
    )
    assert candidate(f, first)["edit_reason"] == "immutable_identity_or_role_error"


def test_old_month_readable_but_new_edit_rejected(attendance_fixture):
    f = attendance_fixture
    s = f.submit()
    f.clock[0] = datetime(2026, 11, 1, tzinfo=ZoneInfo("Asia/Shanghai"))
    row = candidate(f, s)
    assert row["can_edit"] is False and row["edit_reason"] == "month_not_editable"
    with pytest.raises(HttpError) as error:
        edit(f, row)
    assert error.value.status_code == 422
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"


def test_post_read_whole_only_reserves_valid_candidate_keys(attendance_fixture):
    from modules.integration import services as integration

    f = attendance_fixture
    original = f.submit()
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    online = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    f.snapshot[0] = integration.ProjectTableSnapshot(
        ("员工编号", "工资天数"),
        (integration.ProjectTableRow("r1", {"员工编号": "E1", "工资天数": "10"}),),
        True,
        "SOURCE",
        (),
    )
    services.read_monthly_attendance(online["id"])
    edit(f, candidate(f, original, "E2"))
    with pytest.raises(HttpError) as error:
        edit(f, candidate(f, original))
    assert error.value.status_code == 409


def test_row_edit_flags_have_no_per_row_query_growth(attendance_fixture):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.hr.models import Person

    f = attendance_fixture
    source_rows = [f.row("PM1", role="PM"), f.row("E1"), f.row("E2")]
    for n in range(3, 20):
        person = Person.objects.create(employee_no=f"E{n}", name=f"E{n}")
        models.ProjectMember.objects.create(
            project=f.project,
            member_type="INTERNAL",
            person=person,
            project_role="ANNOTATOR",
            work_type="ANNOTATION",
            status="ACTIVE",
            name_snapshot=person.name,
            employee_no_snapshot=person.employee_no,
            joined_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
        )
        source_rows.append(f.row(f"E{n}"))
    s = f.submit(rows=source_rows)
    with CaptureQueriesContext(connection) as small:
        services.monthly_attendance_rows(f.actor, s["id"], {"limit": 1})
    with CaptureQueriesContext(connection) as large:
        services.monthly_attendance_rows(f.actor, s["id"], {"limit": 20})
    assert len(large) == len(small)
    with CaptureQueriesContext(connection) as small:
        services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {"limit": 1})
    with CaptureQueriesContext(connection) as large:
        services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {"limit": 20})
    assert len(large) == len(small)
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    pending = f.submit(rows=source_rows)
    hr = reviewer()
    with CaptureQueriesContext(connection) as small:
        services.attendance_review_request_rows(hr, pending["id"], {"limit": 1})
    with CaptureQueriesContext(connection) as large:
        services.attendance_review_request_rows(hr, pending["id"], {"limit": 20})
    assert len(large) == len(small)


def test_edit_preserves_effective_retained_business_fields(attendance_fixture):
    f = attendance_fixture
    f.submit(
        rows=[
            f.row("PM1", role="PM"),
            f.row("E1", extra_amount="123.45", remarks="materials"),
            f.row("E2"),
        ]
    )
    sparse = f.submit(
        rows=[
            f.row("PM1", role="PM"),
            {"employee_no": "E1", "role": "ANNOTATOR", "wage_days": "15"},
            f.row("E2"),
        ]
    )
    row = candidate(f, sparse)
    changed = edit(f, row, values={"extra_amount": "456.78"})
    effective = services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})
    values = next(i["values"] for i in effective["items"] if i["employee_no"] == "E1")
    assert values["extra_amount"] == "456.78" and values["remarks"] == "materials"
    assert values["attendance_days"] == "20"
    assert changed["read_status"] == "SUCCEEDED"


@pytest.mark.django_db(transaction=True)
def test_cross_project_edit_idempotency_race_returns_conflict(attendance_fixture, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import IntegrityError, connections

    f = attendance_fixture
    source = f.submit()
    first = candidate(f, source)
    s1 = models.MonthlyAttendanceSubmission.objects.get(pk=source["id"])
    project2 = models.Project.objects.create(
        project_code="ATT-2", project_name="Second", customer=f.project.customer, pm=f.project.pm
    )
    s2 = models.MonthlyAttendanceSubmission.objects.create(
        project=project2,
        month=s1.month,
        actor=f.actor,
        submitted_at=s1.submitted_at,
        source_kind="ROSTER",
        source_snapshot={**s1.source_snapshot, "project_code": "ATT-2", "project_name": "Second"},
        roster_snapshot=s1.roster_snapshot,
        read_status="SUCCEEDED",
        intent={},
        idempotency_key=uuid4(),
    )
    r1 = models.MonthlyAttendanceRow.objects.get(pk=first["id"])
    r2 = models.MonthlyAttendanceRow.objects.create(
        submission=s2,
        ordinal=1,
        person_key=r1.person_key,
        employee_no=r1.employee_no,
        name=r1.name,
        role=r1.role,
        values=r1.values,
    )
    second = {"id": r2.pk, "version": 1}
    key = str(uuid4())
    barrier = Barrier(2)
    original_save = models.MonthlyAttendanceSubmission.save

    def synchronized_save(instance, *args, **kwargs):
        if instance.kind == "ROW_EDIT" and not instance.pk:
            barrier.wait(timeout=10)
        return original_save(instance, *args, **kwargs)

    monkeypatch.setattr(models.MonthlyAttendanceSubmission, "save", synchronized_save)

    def perform(row):
        connections.close_all()
        try:
            return edit(f, row, idempotency_key=key)["read_status"]
        except HttpError as error:
            return str(error.status_code)
        except IntegrityError:
            return "IntegrityError"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(perform, [first, second]))
    assert sorted(results) == ["409", "SUCCEEDED"]
    assert models.MonthlyAttendanceSubmission.objects.filter(idempotency_key=key).count() == 1
