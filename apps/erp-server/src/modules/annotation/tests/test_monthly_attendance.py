from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.hr.models import Person
from modules.iam.models import User
from modules.integration import services as integration

_ATTENDANCE_TEMPLATE_HEADERS = (
    "员工编号",
    "成员",
    "员工类型（线上/线下）",
    "工资天数",
    "出勤总天数",
    "提成/绩效（特殊项目，非人事核算）",
    "项目负责人",
    "项目编号",
    "项目名称",
    "其他额外发放金额（如有，请在列备注）",
    "备注",
)

_ATTENDANCE_SOURCE_HEADERS = (
    "员工编号*",
    "成员*",
    "员工类型\n（线上/线下）*",
    "出勤总天数*",
    "提成/绩效\n（特殊项目，非人事核算）",
    "项目负责人*",
    "项目编号*",
    "所在项目*",
    "其他额外发放金额\n（如有，请在I列备注）",
    "备注",
)


@pytest.fixture
def attendance_fixture(db, monkeypatch):
    actor = User.objects.create_user(username="attendance", is_superuser=True)
    leader = Person.objects.create(employee_no="PM1", name="Leader")
    p = models.Project.objects.create(
        project_code="ATT-1",
        project_name="Attendance",
        customer=models.Customer.objects.create(customer_name="Attendance"),
        pm=leader,
    )
    people = []
    for number in ("E1", "E2"):
        person = Person.objects.create(employee_no=number, name=number)
        people.append(person)
        models.ProjectMember.objects.create(
            project=p,
            member_type="INTERNAL",
            person=person,
            project_role="ANNOTATOR",
            work_type="ANNOTATION",
            status="ACTIVE",
            name_snapshot=number,
            employee_no_snapshot=number,
            joined_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
        )
    models.ProjectMember.objects.create(
        project=p,
        member_type="INTERNAL",
        person=leader,
        project_role="PM",
        work_type="ANNOTATION",
        status="ACTIVE",
        name_snapshot="Leader",
        employee_no_snapshot="PM1",
        joined_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
    )
    clock = [datetime(2026, 10, 2, 12, tzinfo=ZoneInfo("Asia/Shanghai"))]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])
    locator = integration.ProjectTableLocator("SHEETS", "doc", "tab")
    monkeypatch.setattr(integration, "resolve_project_table_source", lambda url: locator)
    snapshot = [None]
    monkeypatch.setattr(integration, "read_project_table_source", lambda *a, **kw: snapshot[0])

    def row(employee_no="E1", days="20", role="ANNOTATOR", **extra):
        return {
            "employee_no": employee_no,
            "role": role,
            "employee_type": "线上",
            "wage_days": days,
            "attendance_days": days,
            **extra,
        }

    def submit(month="2026-09", rows=None, **extra):
        if rows is None and not extra.get("source_url"):
            rows = [row("PM1", role="PM"), row("E1"), row("E2")]
        return services.submit_monthly_attendance(
            actor,
            {
                "project_id": p.pk,
                "month": month,
                "rows": rows,
                "idempotency_key": str(uuid4()),
                **extra,
            },
        )

    def submit_effective(month, employee_no, role, days):
        rows = [row("PM1", role="PM"), row("E1"), row("E2")]
        next(r for r in rows if r["employee_no"] == employee_no).update(role=role, wage_days=days)
        return submit(month, rows)

    def effective_days(month, employee_no, role):
        result = services.effective_project_attendance(actor, p.pk, month, {})
        return next(
            r["values"]["wage_days"]
            for r in result["items"]
            if r["employee_no"] == employee_no and r["role"] == role
        )

    return SimpleNamespace(
        actor=actor,
        project=p,
        people=people,
        row=row,
        submit=submit,
        submit_effective=submit_effective,
        effective_days=effective_days,
        clock=clock,
        snapshot=snapshot,
    )


@pytest.fixture
def attendance_template_source(attendance_fixture, monkeypatch):
    from urllib.parse import unquote

    from modules.integration.feishu.table_client import FeishuTableClient
    from modules.integration.use_cases import project_tables

    f = attendance_fixture
    headers = list(_ATTENDANCE_SOURCE_HEADERS)
    values = [[], [], headers]

    def get_source(client, path, params=None):
        path = unquote(path)
        if path == "sheets/v3/spreadsheets/doc/sheets/query":
            return {
                "sheets": [
                    {
                        "sheet_id": "tab",
                        "grid_properties": {"column_count": 11, "row_count": len(values)},
                    }
                ]
            }
        span = f"tab!A1:K{len(values)}"
        if path == f"sheets/v2/spreadsheets/doc/values/{span}":
            assert params in (
                {"valueRenderOption": "Formula"},
                {"valueRenderOption": "UnformattedValue"},
            )
            return {"valueRange": {"range": span, "values": values, "revision": "1"}}
        if path == "sheets/v2/spreadsheets/doc/values/tab!A1:K1":
            assert params == {"valueRenderOption": "UnformattedValue"}
            return {"valueRange": {"range": "tab!A1:K1", "values": values[:1], "revision": "1"}}
        raise AssertionError(f"Unexpected Feishu table request: {path}")

    monkeypatch.setattr(FeishuTableClient, "get", get_source)
    monkeypatch.setattr(
        integration, "resolve_project_table_source", project_tables.resolve_project_table_source
    )
    monkeypatch.setattr(
        integration, "read_project_table_source", project_tables.read_project_table_source
    )

    def read(rows, *, template_headers=None):
        values[:] = [[], [], headers if template_headers is None else template_headers, *rows]
        result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
        return services.read_monthly_attendance(result["id"])

    return SimpleNamespace(attendance=f, read=read)


def _template_attendance_row(employee_no, *, name=None, days="10", project_code="ATT-1"):
    return [
        employee_no,
        employee_no if name is None else name,
        "线上",
        days,
        "12.50",
        "Leader",
        project_code,
        "Attendance",
        "8.25",
        "已确认",
    ]


def _attendance_source_row(
    record_key,
    *,
    employee_no="E1",
    name=None,
    wage_days="10",
    attendance_days="10",
    project_code="ATT-1",
):
    """Business-boundary source double with the complete current template schema."""
    values = dict(
        zip(
            _ATTENDANCE_TEMPLATE_HEADERS,
            [
                employee_no,
                employee_no if name is None else name,
                "线上",
                wage_days,
                attendance_days,
                None,
                "Leader",
                project_code,
                "Attendance",
                None,
                None,
            ],
            strict=True,
        )
    )
    return integration.ProjectTableRow(record_key, values)


def test_online_template_headers_produce_effective_attendance(attendance_template_source):
    source = attendance_template_source
    f = source.attendance
    read = source.read([_template_attendance_row("E1")])

    assert read["read_status"] == "SUCCEEDED"
    assert read["valid_count"] == 1 and read["error_count"] == 0
    assert read["missing_columns"] == []
    effective = services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})
    assert effective["count"] == 1
    row = effective["items"][0]
    assert row["employee_no"] == "E1" and row["role"] == "ANNOTATOR"
    assert row["values"] == {
        "employee_type": "线上",
        "attendance_days": "10",
        "performance_amount": "12.50",
        "extra_amount": "8.25",
        "remarks": "已确认",
    }


@pytest.mark.parametrize("column,name", [(0, "员工工号"), (8, "项目归属"), (4, "")])
def test_legacy_or_partial_template_headers_never_write_effective_rows(
    attendance_template_source, column, name
):
    source = attendance_template_source
    f = source.attendance
    f.submit()
    headers = list(_ATTENDANCE_TEMPLATE_HEADERS)
    headers[column] = name
    read = source.read([_template_attendance_row("E1", days="99")], template_headers=headers)
    assert read["read_status"] == "QUEUED" and read["error_code"] == "source_read_failed"
    for _ in range(2):
        read = services.read_monthly_attendance(read["id"])
    assert read["read_status"] == "FAILED" and read["error_code"] == "source_read_failed"
    assert not models.MonthlyAttendanceRow.objects.filter(submission_id=read["id"]).exists()
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    assert models.EffectiveMonthlyAttendance.objects.count() == 3


def test_online_template_duplicate_employees_preserve_previous_effective_attendance(
    attendance_template_source,
):
    source = attendance_template_source
    f = source.attendance
    f.submit()
    read = source.read(
        [
            _template_attendance_row("E1", days="4"),
            _template_attendance_row("E1", days="6"),
            _template_attendance_row("E2", days="10"),
        ]
    )

    assert read["read_status"] == "PARTIAL"
    assert read["valid_count"] == 1 and read["error_count"] == 2
    detail = services.monthly_attendance_detail(f.actor, read["id"])
    assert detail["rows"][0]["errors"] == ["duplicate_employee"]
    assert detail["rows"][1]["errors"] == ["duplicate_employee"]
    assert detail["rows"][0]["updated"] is False
    assert detail["rows"][1]["updated"] is False
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    assert f.effective_days("2026-09", "E2", "ANNOTATOR") == "20"
    assert services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})["count"] == 3


def test_online_template_unknown_employee_and_wrong_project_never_become_effective(
    attendance_template_source,
):
    source = attendance_template_source
    f = source.attendance
    read = source.read(
        [
            _template_attendance_row("UNKNOWN", name="E1"),
            _template_attendance_row("E2", project_code="OTHER-PROJECT"),
            _template_attendance_row("PM1", name="Leader"),
        ]
    )

    assert read["read_status"] == "PARTIAL"
    assert read["valid_count"] == 1 and read["error_count"] == 2
    detail = services.monthly_attendance_detail(f.actor, read["id"])
    assert detail["rows"][0]["errors"] == ["unidentified_person"]
    assert detail["rows"][0]["employee_no"] == "UNKNOWN"
    assert detail["rows"][1]["errors"] == ["project_mismatch:project_code"]
    assert detail["rows"][0]["updated"] is False
    assert detail["rows"][1]["updated"] is False
    effective = services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})
    assert effective["count"] == 1
    assert effective["items"][0]["employee_no"] == "PM1"
    assert effective["items"][0]["role"] == "PM"


def test_attendance_public_service_exists():
    assert callable(getattr(services, "submit_monthly_attendance", None))


def test_new_month_does_not_replace_previous_month(attendance_fixture):
    f = attendance_fixture
    f.submit_effective(month="2026-09", employee_no="E1", role="ANNOTATOR", days="20")
    f.submit_effective(month="2026-10", employee_no="E1", role="ANNOTATOR", days="10")
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    assert f.effective_days("2026-10", "E1", "ANNOTATOR") == "10"


def test_partial_success_retains_failed_person_and_missing_values(attendance_fixture):
    f = attendance_fixture
    f.submit()
    rows = [f.row("PM1", role="PM"), f.row("E1", days="bad"), f.row("E2", days="10")]
    result = f.submit(rows=rows)
    assert result["read_status"] == "PARTIAL"
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    assert f.effective_days("2026-09", "E2", "ANNOTATOR") == "10"
    detail = services.monthly_attendance_detail(f.actor, result["id"])
    assert detail["rows"][1]["errors"] == [
        "invalid_number:wage_days",
        "invalid_number:attendance_days",
    ]
    rows = [
        f.row("PM1", role="PM"),
        {"employee_no": "E1", "role": "ANNOTATOR", "remarks": "missing"},
        f.row("E2"),
    ]
    f.submit(rows=rows)
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"


def test_late_submission_never_effective_and_blocks_whole_duplicate(attendance_fixture):
    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    result = f.submit()
    assert result["approval_status"] == "PENDING_REVIEW"
    assert services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})["count"] == 0
    with pytest.raises(HttpError) as error:
        f.submit()
    assert error.value.status_code == 409


def test_roster_requires_every_eligible_person_and_explicit_multi_role(attendance_fixture):
    f = attendance_fixture
    with pytest.raises(HttpError) as error:
        f.submit(rows=[f.row()])
    assert error.value.status_code == 422
    f.project.role_assignments.create(role="PA", person=f.people[0])
    f.project.save()
    rows = [f.row("PM1", role="PM"), f.row("E1", role=""), f.row("E2")]
    result = f.submit(month="2026-10", rows=rows)
    assert result["read_status"] == "PARTIAL"
    assert services.effective_project_attendance(f.actor, f.project.pk, "2026-10", {})["count"] == 2


@pytest.mark.parametrize(
    "extra,code",
    [
        ({"employee_type": "unknown"}, "invalid_employee_type"),
        ({"extra_amount": "0"}, "amount_requires_remarks"),
        ({"wage_days": ""}, "required:wage_days"),
        ({"wage_days": "NaN"}, "invalid_number:wage_days"),
    ],
)
def test_invalid_rows_are_isolated(attendance_fixture, extra, code):
    f = attendance_fixture
    result = f.submit(rows=[f.row("PM1", role="PM"), f.row("E1", **extra), f.row("E2")])
    detail = services.monthly_attendance_detail(f.actor, result["id"])
    assert code in detail["rows"][1]["errors"]
    assert detail["rows"][1]["updated"] is False


def test_same_employee_duplicates_all_isolated(attendance_fixture):
    f = attendance_fixture
    result = f.submit(rows=[f.row("PM1", role="PM"), f.row("E1"), f.row("E1"), f.row("E2")])
    detail = services.monthly_attendance_detail(f.actor, result["id"])
    assert detail["rows"][1]["errors"] == ["duplicate_employee"]
    assert detail["rows"][2]["errors"] == ["duplicate_employee"]


def test_idempotency_is_persistent_and_intent_immutable(attendance_fixture):
    f = attendance_fixture
    key = str(uuid4())
    first = f.submit(idempotency_key=key)
    assert f.submit(idempotency_key=key)["id"] == first["id"]
    with pytest.raises(HttpError) as error:
        f.submit(month="2026-10", idempotency_key=key)
    assert error.value.status_code == 409


def test_revoked_actor_cannot_read_or_submit(attendance_fixture):
    f = attendance_fixture
    f.actor.is_active = False
    f.actor.save()
    with pytest.raises(PermissionDenied):
        f.submit()
    with pytest.raises(PermissionDenied):
        services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})


def test_online_click_time_roster_and_source_frozen_before_read(attendance_fixture, monkeypatch):
    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 3, 23, 59, 59, tzinfo=ZoneInfo("Asia/Shanghai"))
    result = f.submit(rows=None, source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    assert result["late"] is False
    f.project.role_assignments.create(role="PA", person=f.people[0])
    f.project.project_name = "Changed"
    f.project.save()
    models.ProjectMember.objects.filter(person=f.people[0]).update(status="EXITED")
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    f.snapshot[0] = integration.ProjectTableSnapshot(
        _ATTENDANCE_TEMPLATE_HEADERS,
        (_attendance_source_row("r1"),),
        True,
        "SOURCE",
        (),
    )
    read = services.read_monthly_attendance(result["id"])
    assert read["approval_status"] == "NOT_REQUIRED"
    assert read["read_status"] == "SUCCEEDED"
    assert read["source_snapshot"]["project_name"] == "Attendance"
    assert read["missing_columns"] == []
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "10"


def test_source_all_failure_does_not_replace_previous_data(attendance_fixture):
    f = attendance_fixture
    f.submit()
    f.snapshot[0] = integration.ProjectTableSnapshot(
        _ATTENDANCE_TEMPLATE_HEADERS,
        (_attendance_source_row("r1", wage_days="bad", project_code="other"),),
        True,
        "SOURCE",
        (),
    )
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    read = services.read_monthly_attendance(result["id"])
    assert read["read_status"] == "FAILED"
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    detail = services.monthly_attendance_detail(f.actor, result["id"])
    assert set(detail["rows"][0]["errors"]) == {
        "invalid_number:wage_days",
        "project_mismatch:project_code",
    }


def test_external_temporary_and_unknown_are_visible_but_never_effective(attendance_fixture):
    f = attendance_fixture
    for number, kind in enumerate(
        ("PART_TIME_PERSON", "UNKNOWN_EXTERNAL_PERSON", "SUPPLIER_PERSON")
    ):
        subject = models.ExternalWorkSubject.objects.create(
            subject_code=f"ext-{number}",
            display_name=f"ext-{number}",
            subject_type=kind,
            identity_status="VERIFIED",
        )
        models.ProjectMember.objects.create(
            project=f.project,
            member_type="EXTERNAL",
            external_subject=subject,
            project_role="ANNOTATOR",
            work_type="ANNOTATION",
            status="ACTIVE",
            name_snapshot=subject.display_name,
            joined_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
        )
    roster = services.monthly_attendance_roster(f.actor, f.project.pk)["items"]
    assert (
        next(r for r in roster if r["name"] == "ext-0")["reason"] == "temporary_external_excluded"
    )
    f.snapshot[0] = integration.ProjectTableSnapshot(
        _ATTENDANCE_TEMPLATE_HEADERS,
        tuple(
            _attendance_source_row(
                f"r{n}", employee_no=None, name=f"ext-{n}", wage_days="5", attendance_days="5"
            )
            for n in range(3)
        ),
        True,
        "SOURCE",
        (),
    )
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    read = services.read_monthly_attendance(result["id"])
    assert read["valid_count"] == 1 and read["error_count"] == 2
    rows = services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})["items"]
    assert len(rows) == 1 and rows[0]["name"] == "ext-2"


def test_effective_history_links_replaced_row_and_amounts_absent_from_audit(attendance_fixture):
    from modules.audit.models import BusinessOperation

    f = attendance_fixture
    first = f.submit()
    second = f.submit(
        rows=[
            f.row("PM1", role="PM"),
            f.row("E1", extra_amount="123.45", remarks="test"),
            f.row("E2"),
        ]
    )
    detail = services.monthly_attendance_detail(f.actor, second["id"])
    old = services.monthly_attendance_detail(f.actor, first["id"])
    assert detail["rows"][1]["replaces_id"] == old["rows"][1]["id"]
    assert (
        services.monthly_attendance_history(f.actor, f.project.pk, "2026-09", {"limit": 1})["count"]
        == 2
    )
    import json

    assert "123.45" not in json.dumps(list(BusinessOperation.objects.values()), default=str)


def test_online_whole_submission_replaces_omitted_effective_people(attendance_fixture):
    f = attendance_fixture

    def submit_online(rows):
        f.snapshot[0] = integration.ProjectTableSnapshot(
            _ATTENDANCE_TEMPLATE_HEADERS,
            tuple(rows),
            True,
            "SOURCE",
            (),
        )
        result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
        return services.read_monthly_attendance(result["id"])

    first = submit_online(
        [
            _attendance_source_row("pm", employee_no="PM1"),
            _attendance_source_row("e1", employee_no="E1"),
            _attendance_source_row("e2", employee_no="E2"),
        ]
    )
    assert first["read_status"] == "SUCCEEDED"

    second = submit_online(
        [
            _attendance_source_row("pm-2", employee_no="PM1"),
            _attendance_source_row("e2-2", employee_no="E2"),
        ]
    )
    assert second["read_status"] == "SUCCEEDED"
    current = services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})

    assert {row["employee_no"] for row in current["items"]} == {"PM1", "E2"}


def test_independent_permissions_self_pm_pa_and_no_pmo_fallback(attendance_fixture, settings):
    from django.contrib.auth.models import Permission
    from tests.granular_helpers import create_ready_actor, grant_operation

    f = attendance_fixture
    actor, person = create_ready_actor(settings, suffix="attendance-scope")
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="manage_all_projects")
    )
    with pytest.raises(PermissionDenied):
        services.effective_project_attendance(actor, f.project.pk, "2026-09", {})
    grant_operation(person, "annotation.view_monthly_attendance", "self")
    f.project.role_assignments.create(role="PA", person=person)
    f.project.save()
    assert services.monthly_attendance_projects(actor, {})["count"] == 1
    assert services.monthly_attendance_roster(actor, f.project.pk)["can_submit"] is False
    f.project.role_assignments.filter(role="PA").delete()
    f.project.save()
    with pytest.raises(PermissionDenied):
        services.effective_project_attendance(actor, f.project.pk, "2026-09", {})


def test_source_retries_are_bounded_and_pending_slot_is_retained(attendance_fixture, monkeypatch):
    f = attendance_fixture
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")

    def fail(*a, **kw):
        raise integration.ProjectTableSourceError("token=never-persist-this")

    monkeypatch.setattr(integration, "read_project_table_source", fail)
    for _n in range(2):
        assert services.read_monthly_attendance(result["id"])["read_status"] == "QUEUED"
        with pytest.raises(HttpError):
            f.submit()
    final = services.read_monthly_attendance(result["id"])
    assert final["read_status"] == "FAILED" and final["error_code"] == "source_read_failed"
    assert services.monthly_attendance_detail(f.actor, result["id"])["rows"] == []
    assert f.submit()["read_status"] == "SUCCEEDED"


@pytest.mark.django_db(transaction=True)
def test_concurrent_project_month_submissions_have_one_active_winner(attendance_fixture):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    f = attendance_fixture
    barrier = Barrier(2)

    def submit():
        connections.close_all()
        barrier.wait(timeout=10)
        try:
            return f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")[
                "read_status"
            ]
        except HttpError as error:
            return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda n: submit(), range(2)))
    assert sorted(map(str, results)) == ["409", "QUEUED"]
    assert models.MonthlyAttendanceSubmission.objects.count() == 1


def test_submit_only_permission_can_open_roster_and_project_list(attendance_fixture, settings):
    from django.contrib.auth.models import Permission
    from tests.granular_helpers import create_ready_actor

    f = attendance_fixture
    actor, person = create_ready_actor(settings, suffix="attendance-submit-only")
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="submit_monthly_attendance"
        )
    )
    f.project.role_assignments.create(role="PA", person=person)
    f.project.save()
    assert services.monthly_attendance_projects(actor, {})["count"] == 1
    assert services.monthly_attendance_roster(actor, f.project.pk)["can_submit"] is True
    with pytest.raises(PermissionDenied):
        services.effective_project_attendance(actor, f.project.pk, "2026-09", {})


def test_source_invalid_value_retained_and_rows_are_paginated(attendance_fixture):
    f = attendance_fixture
    f.snapshot[0] = integration.ProjectTableSnapshot(
        _ATTENDANCE_TEMPLATE_HEADERS,
        (
            _attendance_source_row("r1", wage_days="bad"),
            _attendance_source_row("r2", employee_no="E2"),
        ),
        True,
        "SOURCE",
        (),
    )
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    services.read_monthly_attendance(result["id"])
    detail = services.monthly_attendance_detail(f.actor, result["id"])
    assert detail["rows"][0]["raw_values"]["wage_days"] == "bad"
    page = services.monthly_attendance_rows(f.actor, result["id"], {"offset": 1, "limit": 1})
    assert page["count"] == 2 and len(page["items"]) == 1
    assert page["items"][0]["employee_no"] == "E2"


def test_detail_contract_and_rows_paginate_real_payload(attendance_fixture):
    from ninja.testing import TestClient

    from modules.annotation.attendance_api import router

    f = attendance_fixture
    result = f.submit()
    client = TestClient(router)
    response = client.get(f"/attendance/submissions/{result['id']}", auth=f.actor)
    assert response.status_code == 200
    assert response.json()["row_count"] == 3
    page = client.get(f"/attendance/submissions/{result['id']}/rows?limit=1&offset=1", auth=f.actor)
    assert page.status_code == 200
    assert page.json()["items"][0]["employee_no"] == "E1"


@pytest.mark.parametrize(
    "now,month,late",
    [
        (datetime(2026, 10, 3, 23, 59, 59, tzinfo=ZoneInfo("Asia/Shanghai")), "2026-09", False),
        (datetime(2026, 10, 4, 0, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai")), "2026-09", True),
        (datetime(2027, 1, 2, 0, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai")), "2026-12", False),
    ],
)
def test_shanghai_cutoff_and_year_rollover(attendance_fixture, now, month, late):
    f = attendance_fixture
    f.clock[0] = now
    result = f.submit(month=month)
    assert result["late"] == late
    assert result["submitted_at"] == now


def test_month_outside_current_previous_rejected_without_side_effect(attendance_fixture):
    f = attendance_fixture
    with pytest.raises(HttpError) as error:
        f.submit(month="2026-08")
    assert error.value.status_code == 422
    assert not models.MonthlyAttendanceSubmission.objects.exists()


def test_same_person_different_project_roles_have_separate_effective_keys(attendance_fixture):
    f = attendance_fixture
    f.submit(month="2026-10")
    f.project.role_assignments.create(role="PA", person=f.people[0])
    f.project.save()
    f.submit(
        month="2026-10",
        rows=[f.row("PM1", role="PM"), f.row("E1", role="PA", days="5"), f.row("E2")],
    )
    assert f.effective_days("2026-10", "E1", "ANNOTATOR") == "20"
    assert f.effective_days("2026-10", "E1", "PA") == "5"


def test_decimal_source_precision_is_preserved(attendance_fixture):
    f = attendance_fixture
    f.submit(
        rows=[
            f.row("PM1", role="PM"),
            f.row("E1", days="20.0000000", performance_amount="1.2345678"),
            f.row("E2"),
        ]
    )
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20.0000000"


def test_expired_read_lease_stale_worker_cannot_overwrite_new_worker(
    attendance_fixture, monkeypatch
):
    f = attendance_fixture
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    new = integration.ProjectTableSnapshot(
        _ATTENDANCE_TEMPLATE_HEADERS,
        (_attendance_source_row("new", wage_days="10"),),
        True,
        "SOURCE",
        (),
    )
    old = integration.ProjectTableSnapshot(
        _ATTENDANCE_TEMPLATE_HEADERS,
        (_attendance_source_row("old", wage_days="99"),),
        True,
        "SOURCE",
        (),
    )

    def stale_read(*args, **kwargs):
        f.clock[0] += timedelta(minutes=6)
        monkeypatch.setattr(integration, "read_project_table_source", lambda *a, **kw: new)
        recovered = services.read_monthly_attendance(result["id"])
        assert recovered["read_status"] == "SUCCEEDED"
        return old

    monkeypatch.setattr(integration, "read_project_table_source", stale_read)
    services.read_monthly_attendance(result["id"])
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "10"
    assert models.MonthlyAttendanceRow.objects.filter(submission_id=result["id"]).count() == 1


def test_read_rechecks_authorization_after_external_read(attendance_fixture, monkeypatch):
    f = attendance_fixture
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")

    def revoke(*args, **kwargs):
        User.objects.filter(pk=f.actor.pk).update(is_active=False)
        return integration.ProjectTableSnapshot(
            _ATTENDANCE_TEMPLATE_HEADERS,
            (_attendance_source_row("r1", wage_days="10"),),
            True,
            "SOURCE",
            (),
        )

    monkeypatch.setattr(integration, "read_project_table_source", revoke)
    read = services.read_monthly_attendance(result["id"])
    assert read["read_status"] == "FAILED" and read["error_code"] == "authorization_revoked"
    assert not models.EffectiveMonthlyAttendance.objects.exists()


def test_submission_actor_names_and_project_names_are_explicit(attendance_fixture):
    from modules.iam.models import UserPersonLink

    f = attendance_fixture
    UserPersonLink.objects.create(user=f.actor, person=f.people[0], created_by=f.actor)
    result = f.submit()
    assert result["actor_name"] == "E1"
    assert result["source_snapshot"]["pm_name"] == "Leader"
    assert services.monthly_attendance_roster(f.actor, f.project.pk)["pm_name"] == "Leader"
    effective = services.effective_project_attendance(f.actor, f.project.pk, "2026-09", {})
    assert effective["items"][0]["actor_name"] == "E1"


def test_recovery_bounds_broker_failure_without_dropping_active_slot(
    attendance_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.tasks import read_monthly_attendance_task

    f = attendance_fixture

    def broker_failure(*args, **kwargs):
        raise RuntimeError("secret-wage-123.45")

    monkeypatch.setattr(read_monthly_attendance_task, "delay", broker_failure)
    with django_capture_on_commit_callbacks(execute=True):
        result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    for expected in (2, 3):
        f.clock[0] += timedelta(minutes=6)
        with django_capture_on_commit_callbacks(execute=True):
            assert services.recover_monthly_attendance(limit=1) == 1
        s = models.MonthlyAttendanceSubmission.objects.get(pk=result["id"])
        assert s.dispatch_attempt == expected and s.read_status == "QUEUED"
        with pytest.raises(HttpError):
            f.submit()
    f.clock[0] += timedelta(minutes=6)
    with django_capture_on_commit_callbacks(execute=True):
        services.recover_monthly_attendance(limit=1)
    s.refresh_from_db()
    assert s.read_status == "FAILED" and s.error_code == "dispatch_exhausted"
    assert f.submit()["read_status"] == "SUCCEEDED"


def test_history_actor_names_are_batched_without_row_query_growth(attendance_fixture):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    f = attendance_fixture
    for _ in range(5):
        f.submit()
    with CaptureQueriesContext(connection) as small:
        services.monthly_attendance_history(f.actor, f.project.pk, "2026-09", {"limit": 1})
    with CaptureQueriesContext(connection) as large:
        services.monthly_attendance_history(f.actor, f.project.pk, "2026-09", {"limit": 5})
    assert len(large) == len(small)


def test_missing_source_column_cannot_overwrite_with_unadvertised_field(
    attendance_fixture, monkeypatch
):
    from modules.integration.use_cases.project_tables import _snapshot

    f = attendance_fixture
    f.submit()
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *args, **kwargs: _snapshot(
            [["员工编号"], ["E1", "99"]], "SOURCE", header_profile="ATTENDANCE"
        ),
    )
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    for _ in range(3):
        read = services.read_monthly_attendance(result["id"])
    assert read["read_status"] == "FAILED" and read["error_code"] == "source_read_failed"
    assert not models.MonthlyAttendanceRow.objects.filter(submission_id=result["id"]).exists()
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"


def test_global_capabilities_expose_explicit_attendance_without_pmo_fallback(
    attendance_fixture, settings
):
    from django.contrib.auth.models import Permission
    from tests.granular_helpers import create_ready_actor

    actor, _ = create_ready_actor(settings, suffix="attendance-global")
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="manage_all_projects")
    )
    assert services.capabilities(actor)["operations"]["annotation.view_monthly_attendance"] is False
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="submit_monthly_attendance"
        )
    )
    caps = services.capabilities(actor)
    assert caps["operations"]["annotation.submit_monthly_attendance"] is True
    assert caps["operations"]["annotation.view_monthly_attendance"] is False
    assert caps["operations"]["annotation.review_monthly_attendance"] is False


def test_granular_attendance_scope_deny_is_fresh_and_independent(attendance_fixture, settings):
    from tests.granular_helpers import attach_company_fixture, create_ready_actor, grant_operation

    from modules.iam.models import BusinessPermissionCutover

    f = attendance_fixture
    actor, person = create_ready_actor(settings, suffix="attendance-granular")
    attach_company_fixture(person)
    f.project.role_assignments.create(role="PA", person=person)
    f.project.save()
    grant_operation(person, "annotation.view_monthly_attendance", "self")
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    assert services.monthly_attendance_projects(actor, {})["count"] == 1
    assert services.capabilities(actor)["operations"]["annotation.view_monthly_attendance"] is True
    assert (
        services.capabilities(actor)["operations"]["annotation.submit_monthly_attendance"] is False
    )
    grant_operation(person, "annotation.view_monthly_attendance", "all", effect="deny")
    with pytest.raises(PermissionDenied):
        services.effective_project_attendance(actor, f.project.pk, "2026-09", {})
    assert services.capabilities(actor)["operations"]["annotation.view_monthly_attendance"] is False


def test_global_capabilities_use_one_complete_iam_snapshot(attendance_fixture, monkeypatch):
    from modules.annotation.use_cases import access

    f = attendance_fixture
    original = access.project_authorization_summary
    calls = []

    def summary(*args, **kwargs):
        calls.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(access, "project_authorization_summary", summary)
    result = services.capabilities(f.actor)
    assert result["operations"]["annotation.submit_monthly_attendance"] is True
    assert len(calls) == 1


def test_project_list_row_read_capability_handles_mixed_scopes(attendance_fixture, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    f = attendance_fixture
    actor, person = create_ready_actor(settings, suffix="attendance-mixed")
    grant_operation(person, "annotation.view_monthly_attendance", "self")
    grant_operation(person, "annotation.submit_monthly_attendance", "all")
    own = models.Project.objects.create(
        project_code="OWN-ATT", project_name="Own", customer=f.project.customer
    )
    own.role_assignments.create(role="PA", person=person)
    rows = {
        row["project_id"]: row for row in services.monthly_attendance_projects(actor, {})["items"]
    }
    assert rows[f.project.pk]["can_submit"] is True
    assert rows[f.project.pk]["can_read"] is False
    assert rows[own.pk]["can_read"] is True


@pytest.mark.parametrize(
    "month,exit_at,join_at,included",
    [
        (
            "2026-09",
            datetime(2026, 9, 30, tzinfo=ZoneInfo("Asia/Shanghai")),
            datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
            True,
        ),
        (
            "2026-10",
            datetime(2026, 10, 1, 12, tzinfo=ZoneInfo("Asia/Shanghai")),
            datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
            True,
        ),
        ("2026-09", None, datetime(2026, 10, 1, tzinfo=ZoneInfo("Asia/Shanghai")), False),
        ("2026-10", None, datetime(2026, 10, 3, tzinfo=ZoneInfo("Asia/Shanghai")), False),
    ],
)
def test_statistics_month_roster_uses_evidenced_interval(
    attendance_fixture, month, exit_at, join_at, included
):
    f = attendance_fixture
    models.ProjectMember.objects.filter(person=f.people[0]).update(
        joined_at=join_at, exited_at=exit_at, status="EXITED" if exit_at else "ACTIVE"
    )
    roster = services.monthly_attendance_roster(f.actor, f.project.pk, month)["items"]
    assert any(r["employee_no"] == "E1" for r in roster) is included
    rows = [f.row("PM1", role="PM"), f.row("E2")] + ([f.row("E1")] if included else [])
    result = f.submit(month=month, rows=rows)
    assert result["read_status"] == "SUCCEEDED"
    detail = services.monthly_attendance_detail(f.actor, result["id"])
    assert any(r["employee_no"] == "E1" for r in detail["roster_snapshot"]) is included


def test_inactive_member_without_exit_evidence_is_not_guessed(attendance_fixture):
    f = attendance_fixture
    models.ProjectMember.objects.filter(person=f.people[0]).update(status="EXITED")
    roster = services.monthly_attendance_roster(f.actor, f.project.pk, "2026-09")["items"]
    assert not any(r["employee_no"] == "E1" for r in roster)


def test_base_proved_text_segments_are_normalized_without_contact_identity_guess(
    attendance_fixture,
):
    f = attendance_fixture

    def segment(text):
        return [{"text": text, "type": "text"}]

    fields = {
        "员工编号": segment("E1"),
        "成员": segment("E1"),
        "员工类型（线上/线下）": segment("线上"),
        "工资天数": "20",
        "出勤总天数": "20",
        "提成/绩效（特殊项目，非人事核算）": None,
        "项目负责人": None,
        "项目编号": segment("ATT-1"),
        "项目名称": segment("Attendance"),
        "其他额外发放金额（如有，请在列备注）": "0",
        "备注": segment("已确认"),
    }
    f.snapshot[0] = integration.ProjectTableSnapshot(
        tuple(fields),
        (
            integration.ProjectTableRow("base-r1", fields),
            integration.ProjectTableRow(
                "base-r2", {"员工编号": [{"text": "E2", "type": "person"}], "工资天数": "9"}
            ),
        ),
        True,
        "SOURCE",
        (),
    )
    result = f.submit(source_url="https://tenant.feishu.cn/base/doc?table=tab&view=view")
    read = services.read_monthly_attendance(result["id"])
    assert read["valid_count"] == 1 and read["error_count"] == 1
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    detail = services.monthly_attendance_detail(f.actor, result["id"])
    assert detail["rows"][0]["values"]["remarks"] == "已确认"
    assert detail["rows"][0]["raw_values"]["remarks"] == [{"text": "已确认", "type": "text"}]
    assert detail["rows"][1]["errors"] == ["unidentified_person"]


def test_sparse_header_read_fails_structure_without_persisting_identity_row(
    attendance_fixture, monkeypatch
):
    from modules.integration.use_cases.project_tables import _snapshot

    f = attendance_fixture
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *args, **kwargs: _snapshot(
            [["工资天数"], ["20"]], "SOURCE", header_profile="ATTENDANCE"
        ),
    )
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    for _ in range(3):
        read = services.read_monthly_attendance(result["id"])
    assert read["read_status"] == "FAILED" and read["error_code"] == "source_read_failed"
    assert read["valid_count"] == 0 and read["error_count"] == 0
    assert not models.MonthlyAttendanceRow.objects.filter(submission_id=result["id"]).exists()
    assert not models.EffectiveMonthlyAttendance.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_recovery_reserves_last_dispatch_before_deferred_callback(
    attendance_fixture, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import connection, connections

    from modules.annotation.tasks import read_monthly_attendance_task
    from modules.annotation.use_cases import monthly_attendance as domain

    f = attendance_fixture
    delivered = []

    def broker_send(submission_id):
        assert not connection.in_atomic_block
        delivered.append(submission_id)

    monkeypatch.setattr(read_monthly_attendance_task, "delay", broker_send)
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    delivered.clear()
    models.MonthlyAttendanceSubmission.objects.filter(pk=result["id"]).update(
        dispatch_attempt=2, dispatched_at=f.clock[0] - timedelta(minutes=10)
    )
    entered = Event()
    release = Event()
    original = domain.enqueue_monthly_attendance

    def defer_first(*args, **kwargs):
        if not entered.is_set():
            entered.set()
            assert release.wait(timeout=10)
        return original(*args, **kwargs)

    monkeypatch.setattr(domain, "enqueue_monthly_attendance", defer_first)

    def recover_a():
        connections.close_all()
        try:
            return services.recover_monthly_attendance()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(recover_a)
        try:
            assert entered.wait(timeout=10)
            recovered_b = services.recover_monthly_attendance()
        finally:
            release.set()
        assert future.result(timeout=10) == 1
    s = models.MonthlyAttendanceSubmission.objects.get(pk=result["id"])
    assert s.read_status == "QUEUED" and s.dispatch_attempt == 3
    assert recovered_b == 0
    assert delivered == [result["id"]]
    with pytest.raises(HttpError):
        f.submit()


def test_stale_and_duplicate_dispatch_callbacks_do_not_consume_budget(
    attendance_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.tasks import read_monthly_attendance_task
    from modules.annotation.use_cases import monthly_attendance as domain

    f = attendance_fixture
    callbacks = []
    original = domain.enqueue_monthly_attendance
    monkeypatch.setattr(domain, "enqueue_monthly_attendance", lambda *args: callbacks.append(args))
    with django_capture_on_commit_callbacks(execute=True):
        result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    f.clock[0] += timedelta(minutes=6)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.recover_monthly_attendance() == 1
    delivered = []
    monkeypatch.setattr(read_monthly_attendance_task, "delay", lambda pk: delivered.append(pk))
    assert original(*callbacks[0]) is False
    assert original(*callbacks[1]) is True
    assert original(*callbacks[1]) is False
    s = models.MonthlyAttendanceSubmission.objects.get(pk=result["id"])
    assert s.dispatch_attempt == 2 and s.read_status == "QUEUED"
    assert delivered == [result["id"]]


def test_successfully_delivered_last_budget_slot_remains_active(
    attendance_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.tasks import read_monthly_attendance_task

    f = attendance_fixture
    monkeypatch.setattr(read_monthly_attendance_task, "delay", lambda pk: None)
    with django_capture_on_commit_callbacks(execute=True):
        result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    for _ in range(2):
        f.clock[0] += timedelta(minutes=6)
        with django_capture_on_commit_callbacks(execute=True):
            assert services.recover_monthly_attendance() == 1
    with django_capture_on_commit_callbacks(execute=True):
        assert services.recover_monthly_attendance() == 0
    s = models.MonthlyAttendanceSubmission.objects.get(pk=result["id"])
    assert s.read_status == "QUEUED" and s.dispatch_attempt == 3 and s.dispatch_status == "SENT"
    with pytest.raises(HttpError):
        f.submit()


def test_roster_http_contract_selected_month_returns_evidenced_departed_person(attendance_fixture):
    from ninja.testing import TestClient

    from modules.annotation.attendance_api import router

    f = attendance_fixture
    models.ProjectMember.objects.filter(person=f.people[0]).update(
        status="EXITED", exited_at=datetime(2026, 9, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    )
    response = TestClient(router).get(
        f"/attendance/projects/{f.project.pk}/roster?month=2026-09", auth=f.actor
    )
    assert response.status_code == 200
    assert response.json()["month"] == "2026-09"
    assert any(row["employee_no"] == "E1" for row in response.json()["items"])


def test_historical_owner_needs_participation_evidence_but_keeps_current_owner_metadata(
    attendance_fixture,
):
    f = attendance_fixture
    models.ProjectMember.objects.filter(project=f.project, person=f.project.pm).delete()
    previous = services.monthly_attendance_roster(f.actor, f.project.pk, "2026-09")
    assert previous["pm_name"] == "Leader"
    assert not any(row["employee_no"] == "PM1" for row in previous["items"])
    current = services.monthly_attendance_roster(f.actor, f.project.pk, "2026-10")
    assert any(row["employee_no"] == "PM1" for row in current["items"])
    result = f.submit(rows=[f.row("E1"), f.row("E2")])
    assert result["read_status"] == "SUCCEEDED"
    assert result["source_snapshot"]["pm_name"] == "Leader"


def test_stale_last_dispatch_orphan_terminates_and_late_message_is_fenced(
    attendance_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.tasks import read_monthly_attendance_task

    f = attendance_fixture
    f.submit()
    monkeypatch.setattr(read_monthly_attendance_task, "delay", lambda pk: None)
    with django_capture_on_commit_callbacks(execute=True):
        result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")
    models.MonthlyAttendanceSubmission.objects.filter(pk=result["id"]).update(
        dispatch_attempt=3, dispatch_status="SENDING"
    )
    assert services.recover_monthly_attendance() == 0
    with pytest.raises(HttpError):
        f.submit()
    f.clock[0] += timedelta(seconds=301)
    with django_capture_on_commit_callbacks(execute=True):
        services.recover_monthly_attendance()
    s = models.MonthlyAttendanceSubmission.objects.get(pk=result["id"])
    assert s.read_status == "FAILED" and s.error_code == "dispatch_timeout"
    assert services.read_monthly_attendance(result["id"])["read_status"] == "FAILED"
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    assert f.submit()["read_status"] == "SUCCEEDED"


def test_task_source_retry_uses_public_service_and_new_dispatch_generation(
    attendance_fixture, monkeypatch
):
    from modules.annotation.tasks import read_monthly_attendance_task
    from modules.annotation.use_cases import monthly_attendance as domain

    f = attendance_fixture
    result = f.submit(source_url="https://tenant.feishu.cn/sheets/doc?sheet=tab")

    def upstream_failure(*args, **kwargs):
        raise integration.ProjectTableSourceError("upstream_unavailable")

    monkeypatch.setattr(integration, "read_project_table_source", upstream_failure)
    calls = []

    def public_enqueue(pk):
        calls.append(pk)
        return domain.enqueue_monthly_attendance(pk)

    monkeypatch.setattr(services, "enqueue_monthly_attendance", public_enqueue, raising=False)
    delivered = []
    monkeypatch.setattr(read_monthly_attendance_task, "delay", lambda pk: delivered.append(pk))
    outcome = read_monthly_attendance_task.run(result["id"])
    s = models.MonthlyAttendanceSubmission.objects.get(pk=result["id"])
    assert outcome["read_status"] == "QUEUED"
    assert s.attempt == 1 and s.dispatch_attempt == 2 and s.dispatch_status == "SENT"
    assert delivered == [result["id"]]
    assert calls == [result["id"]]
