"""The project read contract and shared attendance rules now use only PM month facts."""

from datetime import date, datetime
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.urls import resolve
from ninja.testing import TestClient
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.test_attendance231_changes import month_case as _month_case

from erp_server.urls import api_not_found
from modules.annotation import models, services
from modules.annotation.attendance_clock import SHANGHAI
from modules.annotation.attendance_queries import month_date, pagination
from modules.annotation.use_cases.attendance_month_validation import normalized_values

month_case = _month_case


def test_only_clock_and_effective_project_lookup_remain_outside_month_reporting():
    prefix = "/api/v1/annotation-projects/attendance/"
    for path in (
        "capabilities",
        "projects",
        "projects/1/roster",
        "projects/1/history",
        "submissions",
        "submissions/1",
        "submissions/1/rows",
        "submissions/1/review",
        "rows/1/edit",
        "review-requests/1/rows",
        "batches",
        "batches/1",
        "batches/1/rows",
        "batches/1/preview",
        "batches/1/confirm",
    ):
        assert resolve(prefix + path).func is api_not_found
    for path in ("months/capabilities", "month-changes", "projects/1/effective", "test-clock"):
        assert resolve(prefix + path)


def test_only_pm_month_worker_is_scheduled_for_annotation_attendance(settings):
    from erp_server.celery import app
    from modules.annotation import tasks

    app.loader.import_default_modules()
    registered = {
        name
        for name in app.tasks
        if name.startswith("modules.annotation.tasks.") and "attendance" in name
    }
    assert registered == {
        tasks.read_attendance_month_change_task.name,
        tasks.recover_attendance_month_changes_task.name,
    }

    scheduled = {
        name: entry["task"]
        for name, entry in settings.CELERY_BEAT_SCHEDULE.items()
        if entry["task"].startswith("modules.annotation.") and "attendance" in entry["task"]
    }
    assert scheduled == {
        "recover-pm-month-attendance": tasks.recover_attendance_month_changes_task.name
    }
    assert (
        tasks.read_attendance_month_change_task.name
        == "modules.annotation.tasks.read_attendance_month_change_task"
    )


def reporting_project(f):
    # The project page has its own visibility gate, in addition to attendance scope.
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])


def test_project_detail_reads_only_effective_month_facts_with_existing_dto(month_case):
    from modules.annotation.attendance_api import router

    f = month_case
    reporting_project(f)
    f.person.employee_no = "MCE00001234"
    f.person.save(update_fields=["employee_no"])
    f.raw[0].update(employee_no=f.person.employee_no, wage_days="2.0000000")
    preview = f.submit()
    client = TestClient(router)
    url = f"/attendance/projects/{f.project.pk}/effective?month=2026-10"
    assert client.get(url, auth=f.actor).json() == {"items": [], "count": 0}
    change = f.confirm(preview)
    result = client.get(
        f"{url}&person_scope=internal&person_key=person:{f.person.pk}&role=ANNOTATOR", auth=f.actor
    )
    assert result.status_code == 200
    payload = result.json()
    assert payload["count"] == 1
    (row,) = payload["items"]
    assert row["person_key"] == f"person:{f.person.pk}" and row["person_category"] == "internal"
    assert row["submission_id"] == change["id"] and row["row_id"] == change["rows"][0]["id"]
    assert row["values"]["wage_days"] == "2.0000000" and row["actor_id"] == f.actor.pk
    assert row["source_snapshot"] == {} and row["can_edit"] is False
    assert client.get(url + "&offset=1", auth=f.actor).json() == {"items": [], "count": 1}
    for query in ("&person_scope=external", "&person_key=external:1", "&role=PM"):
        assert client.get(url + query, auth=f.actor).json() == {"items": [], "count": 0}
    models.AttendanceMonthEffective.objects.update(is_removed=True)
    assert client.get(url, auth=f.actor).json() == {"items": [], "count": 0}


def test_project_effective_read_intersects_project_attendance_and_owner_scope(month_case, settings):
    f = month_case
    reporting_project(f)
    f.confirm(f.submit())
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="effective-reader")

    def read():
        return services.effective_project_attendance(actor, f.project.pk, "2026-10", {})

    grant_operation(person, "annotation.view_project", "all")
    with pytest.raises(PermissionDenied):
        read()
    grant_operation(person, "annotation.view_monthly_attendance", "self")
    assert read() == {"count": 0, "items": []}
    assignment = f.project.role_assignments.create(role="PA", person=person)
    assert read()["count"] == 1
    assignment.delete()
    assert read()["items"] == []
    f.project.role_assignments.create(role="PA", person=person)
    grant_operation(person, "annotation.view_project", "all", effect="deny")
    with pytest.raises(PermissionDenied):
        read()


@pytest.mark.parametrize("role", ("PA", "QA"))
def test_member_attendance_is_effective_project_month_only(month_case, settings, role):
    from modules.annotation.attendance_api import router
    from modules.annotation.use_cases.attendance_month_changes import attendance_month_change_detail

    f = month_case
    reporting_project(f)
    preview = f.submit()
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="member-" + role)
    assignment = f.project.role_assignments.create(role=role, person=person)
    client = TestClient(router)
    url = f"/projects/{f.project.pk}/member-attendance?month=2026-10"
    assert client.get(url, auth=actor).json()["items"] == []
    change = f.confirm(preview)
    row = models.AttendanceMonthEffective.objects.get()
    other = models.Project.objects.create(
        project_code="OTHER",
        project_name="其他项目",
        customer=f.project.customer,
        pm=f.owner,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    row.pk = None
    row.project = other
    row.values = {"attendance_days": "31"}
    row.save()
    data = client.get(url, auth=actor).json()
    assert data["count"] == 1 and data["total_days"] == "5"
    assert data["items"][0]["attendance_days"] == "5"
    assert set(data["items"][0]) == {"id", "name", "role", "attendance_days", "effective_at"}
    assert client.get(url.replace("2026-10", "2026-11"), auth=actor).json()["count"] == 0
    assert client.get(url + "&offset=1", auth=actor).json()["total_days"] == "5"
    assert not services.attendance_month_capabilities(actor)["can_submit"]
    with pytest.raises(PermissionDenied):
        attendance_month_change_detail(actor, change["id"])
    with pytest.raises(Http404):
        services.project_member_attendance(actor, other.pk, "2026-10")
    models.AttendanceMonthEffective.objects.filter(project=f.project).update(is_removed=True)
    assert client.get(url, auth=actor).json()["count"] == 0
    assignment.permission_overrides = {"monthly_attendance_read": False}
    assignment.save(update_fields=["permission_overrides"])
    with pytest.raises(PermissionDenied):
        services.project_member_attendance(actor, f.project.pk, "2026-10")


def test_legacy_iam_grants_are_still_independent_without_project_reporting(db, settings):
    actor, _ = create_ready_actor(settings, suffix="attendance-grants")
    permissions = Permission.objects.filter(content_type__app_label="annotation")
    actor.user_permissions.add(permissions.get(codename="manage_all_projects"))
    assert not services.attendance_month_capabilities(actor)["can_read"]
    code = "submit_monthly_attendance"
    actor.user_permissions.add(
        permissions.get(codename=code, content_type__model="attendancemonth")
    )
    caps = services.attendance_month_capabilities(actor)
    assert caps["can_submit"] and not caps["can_read"] and not caps["can_manage_scope"]
    ops = services.capabilities(actor)["operations"]
    assert ops["annotation." + code] and not ops["annotation.review_monthly_attendance"]


def test_global_capabilities_use_one_complete_iam_snapshot(month_case, monkeypatch):
    from modules.annotation.use_cases import access

    calls = []
    original = access.project_authorization_summary

    def summary(*args, **kwargs):
        calls.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(access, "project_authorization_summary", summary)
    operations = services.capabilities(month_case.actor)["operations"]
    assert operations["annotation.submit_monthly_attendance"]
    assert len(calls) == 1


def test_fill_in_next_month_preserves_previous_month(month_case):
    f = month_case
    first = f.confirm(f.submit())
    second = services.ensure_attendance_month(
        f.actor, {"owner_pm_id": f.owner.pk, "month": "2026-11"}
    )
    services.fill_attendance_month(
        f.actor,
        second["id"],
        dict(
            target_kind="PROJECT",
            target_id=f.project.pk,
            idempotency_key=uuid4(),
            rows=[
                dict(
                    person_id=f.person.pk, employee_type="线上", attendance_days="2", wage_days="2"
                )
            ],
        ),
    )
    for month_id, days in ((first["month_id"], "5"), (second["id"], "2")):
        page = services.attendance_month_effective(f.actor, month_id, {})
        assert page["total"] == 1 and page["items"][0]["values"]["attendance_days"] == days


@pytest.mark.parametrize(
    "joined,exited,status,present",
    [
        (date(2026, 9, 1), date(2026, 10, 31), "EXITED", True),
        (date(2026, 9, 1), date(2026, 10, 1), "EXITED", False),
        (date(2026, 9, 1), None, "EXITED", False),
        (date(2026, 10, 31), None, "ACTIVE", True),
        (date(2026, 11, 1), None, "ACTIVE", False),
    ],
)
def test_project_roster_uses_evidenced_membership_in_selected_month(
    month_case, joined, exited, status, present
):
    f = month_case

    def start(day):
        return datetime.combine(day, datetime.min.time(), tzinfo=SHANGHAI)

    models.ProjectMember.objects.filter(project=f.project, person=f.person).update(
        joined_at=start(joined), exited_at=start(exited) if exited else None, status=status
    )
    params = {"owner_pm_id": f.owner.pk, "target_type": "PROJECT", "target_id": f.project.pk}
    past = services.attendance_month_roster(f.actor, {**params, "month": "2026-10"})["items"]
    assert (f.person.pk in {p["person_id"] for p in past}) is present
    # Today's owner alone is not evidence of a role in a previous month.
    assert f.owner.pk not in {p["person_id"] for p in past}
    current = services.attendance_month_roster(f.actor, {**params, "month": "2026-11"})["items"]
    assert f.owner.pk in {p["person_id"] for p in current}


@pytest.mark.parametrize(
    "field,value,error",
    [
        ("employee_type", [{"type": "person", "text": "线上"}], "invalid_text:employee_type"),
        ("employee_type", "unknown", "invalid_employee_type"),
        ("extra_amount", "0", "amount_requires_remarks"),
        ("wage_days", "", "required:wage_days"),
        ("attendance_days", "NaN", "invalid_number:attendance_days"),
        ("wage_days", "-1", "invalid_number:wage_days"),
        ("wage_days", True, "invalid_number:wage_days"),
        ("wage_days", "1e999", "invalid_number:wage_days"),
    ],
)
def test_month_value_normalization_rejects_invalid_cells(field, value, error):
    raw = {"employee_type": "线上", "attendance_days": "1", "wage_days": "1", field: value}
    assert error in normalized_values(raw)[1]


def test_edit_retains_extra_amount_and_requires_remarks_even_when_zero(month_case):
    f = month_case
    f.raw[0].update(extra_amount="0", remarks=[{"type": "text", "text": "说明"}])
    f.confirm(f.submit())
    row = models.AttendanceMonthEffective.objects.get()
    result = services.edit_attendance_month_effective(
        f.actor, row.pk, dict(idempotency_key=uuid4(), version=row.version, values={"remarks": ""})
    )
    assert result["status"] == "FAILED" and "amount_requires_remarks" in result["rows"][0]["errors"]
    row.refresh_from_db()
    assert row.values["extra_amount"] == "0" and row.values["remarks"] == "说明"


def test_month_and_pagination_validation_still_apply_to_project_queries():
    from ninja.errors import HttpError

    assert month_date("2026-01") == date(2026, 1, 1)
    for bad in ("2026-1", "2026-00", None):
        with pytest.raises(HttpError) as error:
            month_date(bad)
        assert error.value.status_code == 422
    assert pagination({}) == (0, 20)
    for query in ({"offset": -1}, {"limit": True}, {"limit": 101}):
        with pytest.raises(HttpError) as error:
            pagination(query)
        assert error.value.status_code == 422
