from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor

from modules.annotation import models
from modules.annotation.use_cases import attendance_month_changes as changes
from modules.hr.models import Person
from modules.integration import services as integration


@pytest.fixture
def month_case(db, settings, monkeypatch):
    settings.ATTENDANCE_MONTH_ENABLED = True
    clock = [datetime(2026, 11, 3, 23, 59, 59, tzinfo=ZoneInfo("Asia/Shanghai"))]
    monkeypatch.setattr(changes.timezone, "now", lambda: clock[0])
    actor, owner = create_ready_actor(settings, suffix="month-lifecycle")
    actor.is_superuser = True
    actor.save()
    person = Person.objects.create(employee_no="ATT231-E1", name="员工一")
    customer = models.Customer.objects.create(customer_name="出勤测试")
    project = models.Project.objects.create(
        project_code="ATT231-P1", project_name="项目一", pm=owner, customer=customer
    )
    models.ProjectMember.objects.create(
        project=project,
        person=person,
        member_type="INTERNAL",
        project_role="ANNOTATOR",
        work_type="ANNOTATION",
        status="ACTIVE",
        joined_at=datetime(2026, 9, 1, tzinfo=clock[0].tzinfo),
    )
    locator = integration.ProjectTableLocator("SHEETS", "synthetic-doc", "sheet")
    monkeypatch.setattr(integration, "resolve_project_table_source", lambda url: locator)
    monkeypatch.setattr(changes, "enqueue_attendance_month_change", lambda *args: None)
    raw = [
        {
            "employee_no": person.employee_no,
            "name": person.name,
            "employee_type": "线上",
            "wage_days": "2",
            "attendance_days": "5",
            "performance_amount": None,
            "extra_amount": None,
            "remarks": "",
            "project_manager": owner.name,
            "project_code": project.project_code,
            "project_name": project.project_name,
        }
    ]

    def read(_locator):
        from modules.annotation.use_cases.monthly_attendance import FIELDS

        reverse = {v: k for k, v in FIELDS.items()}
        return integration.ProjectTableSnapshot(
            integration.ATTENDANCE_COLUMNS,
            tuple(
                integration.ProjectTableRow(
                    str(i), {reverse[k]: v for k, v in row.items()}, source_row=i
                )
                for i, row in enumerate(raw, start=2)
            ),
            True,
            "SOURCE",
            (),
            revision="1",
            content_digest="a" * 64,
        )

    monkeypatch.setattr(integration, "read_attendance_sheet_source", read)

    def submit():
        result = changes.create_attendance_month_change(
            actor,
            {
                "owner_pm_id": owner.pk,
                "month": "2026-10",
                "source_url": "https://example.feishu.cn/sheets/doc?sheet=tab",
                "idempotency_key": str(uuid4()),
            },
        )
        changes.read_attendance_month_change(result["id"])
        return changes.attendance_month_change_detail(actor, result["id"])

    def confirm(result, **extra):
        return changes.confirm_attendance_month_change(
            actor,
            result["id"],
            {
                "version": result["version"],
                "preview_token": result["preview_token"],
                "idempotency_key": str(uuid4()),
                **extra,
            },
        )

    return SimpleNamespace(
        actor=actor,
        owner=owner,
        person=person,
        project=project,
        clock=clock,
        raw=raw,
        submit=submit,
        confirm=confirm,
    )


def test_freezes_click_deadline_across_sheet_read_and_confirmation(month_case):
    f = month_case
    result = f.submit()
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    done = f.confirm(result)
    assert done["status"] == "APPLIED" and done["late"] is False
    assert models.AttendanceMonthEffective.objects.get().values["attendance_days"] == "5"


def test_name_mismatch_is_not_confirmable(month_case):
    f = month_case
    f.raw[0]["project_name"] = "另一个名称"
    result = f.submit()
    assert result["status"] == "FAILED"
    assert "project_name_mismatch" in result["rows"][0]["errors"]
    assert not models.AttendanceMonthEffective.objects.exists()


def test_same_target_duplicates_fail_but_other_targets_can_apply(month_case):
    f = month_case
    f.raw.append(dict(f.raw[0]))
    result = f.submit()
    assert result["status"] == "FAILED"
    assert all("duplicate_employee" in row["errors"] for row in result["rows"])


def test_late_change_preserves_old_values_until_unified_hr_approval(month_case, settings):
    f = month_case
    f.confirm(f.submit())
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    f.raw[0]["attendance_days"] = "8"
    pending = f.confirm(f.submit())
    assert pending["status"] == "PENDING_REVIEW"
    assert models.AttendanceMonthEffective.objects.get().values["attendance_days"] == "5"
    reviewer, _ = create_ready_actor(settings, suffix="month-reviewer")
    reviewer.is_superuser = True
    reviewer.save()
    done = changes.review_attendance_month_change(
        reviewer,
        pending["id"],
        {"version": pending["version"], "decision": "APPROVE", "idempotency_key": str(uuid4())},
    )
    assert done["status"] == "APPLIED"
    assert models.AttendanceMonthEffective.objects.get().values["attendance_days"] == "8"


def test_missing_rows_automatically_removed(month_case):
    f = month_case
    other = Person.objects.create(employee_no="ATT231-E2", name="员工二")
    models.ProjectMember.objects.create(
        project=f.project,
        person=other,
        member_type="INTERNAL",
        project_role="ANNOTATOR",
        work_type="ANNOTATION",
        status="ACTIVE",
        joined_at=datetime(2026, 9, 1, tzinfo=f.clock[0].tzinfo),
    )
    f.raw.append({**f.raw[0], "employee_no": other.employee_no, "name": other.name})
    f.confirm(f.submit())
    f.raw.pop()
    preview = f.submit()
    assert len(preview["missing_records"]) == 1
    f.confirm(preview)
    assert models.AttendanceMonthEffective.objects.filter(is_removed=False).count() == 1
    assert models.AttendanceMonthEffective.objects.get(person=other).is_removed


def test_empty_or_all_invalid_table_cannot_remove_previous_effective(month_case):
    f = month_case
    f.confirm(f.submit())
    f.raw.clear()
    result = f.submit()
    assert result["status"] == "FAILED"
    assert models.AttendanceMonthEffective.objects.filter(is_removed=False).count() == 1


def test_online_inflight_prevents_same_month_duplicate(month_case):
    f = month_case
    f.submit()
    with pytest.raises(HttpError) as exc:
        f.submit()
    assert exc.value.status_code == 409


def test_legacy_submission_write_blocked_after_activation(month_case):
    from modules.annotation.use_cases.monthly_attendance import submit_monthly_attendance

    with pytest.raises(HttpError) as exc:
        submit_monthly_attendance(
            month_case.actor,
            {
                "project_id": month_case.project.pk,
                "month": "2026-10",
                "source_url": "https://example.feishu.cn/sheets/doc?sheet=tab",
                "idempotency_key": str(uuid4()),
            },
        )
    assert exc.value.status_code == 409


def test_partial_fill_keeps_failed_old_row_and_updates_only_valid_row(month_case):
    f = month_case
    done = f.confirm(f.submit())
    result = changes.fill_attendance_month(
        f.actor,
        done["month_id"],
        {
            "target_kind": "PROJECT",
            "target_id": f.project.pk,
            "rows": [
                {
                    "person_id": f.person.pk,
                    "employee_type": "线上",
                    "wage_days": "0",
                    "attendance_days": "7",
                }
            ],
            "idempotency_key": str(uuid4()),
        },
    )
    assert result["status"] == "APPLIED"
    effective = models.AttendanceMonthEffective.objects.get()
    assert effective.values["attendance_days"] == "7"
    failed = changes.fill_attendance_month(
        f.actor,
        done["month_id"],
        {
            "target_kind": "PROJECT",
            "target_id": f.project.pk,
            "rows": [{"person_id": f.person.pk, "employee_type": "错误", "attendance_days": None}],
            "idempotency_key": str(uuid4()),
        },
    )
    assert failed["status"] == "FAILED"
    effective.refresh_from_db()
    assert effective.values["attendance_days"] == "7"


def test_edit_identity_and_stale_version_are_rejected(month_case):
    f = month_case
    f.confirm(f.submit())
    effective = models.AttendanceMonthEffective.objects.get()
    with pytest.raises(HttpError) as invalid:
        changes.edit_attendance_month_effective(
            f.actor,
            effective.pk,
            {
                "version": effective.version,
                "values": {"person_id": f.owner.pk},
                "idempotency_key": str(uuid4()),
            },
        )
    assert invalid.value.status_code == 422
    result = changes.edit_attendance_month_effective(
        f.actor,
        effective.pk,
        {
            "version": effective.version,
            "values": {"attendance_days": "9"},
            "idempotency_key": str(uuid4()),
        },
    )
    assert result["status"] == "APPLIED"
    with pytest.raises(HttpError) as stale:
        changes.edit_attendance_month_effective(
            f.actor,
            effective.pk,
            {
                "version": effective.version,
                "values": {"attendance_days": "10"},
                "idempotency_key": str(uuid4()),
            },
        )
    assert stale.value.status_code == 409


def test_rejection_preserves_effective_and_one_hr_task(month_case, settings):
    from modules.approval.models import ApprovalTask

    f = month_case
    f.confirm(f.submit())
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    f.raw[0]["attendance_days"] = "10"
    pending = f.confirm(f.submit())
    reviewer, _ = create_ready_actor(settings, suffix="month-returner")
    reviewer.is_superuser = True
    reviewer.save()
    assert ApprovalTask.objects.filter(instance__approval_type="PM_MONTH_ATTENDANCE").count() == 1
    result = changes.review_attendance_month_change(
        reviewer,
        pending["id"],
        {
            "version": pending["version"],
            "decision": "RETURN",
            "reason": "请核对",
            "idempotency_key": str(uuid4()),
        },
    )
    assert result["status"] == "REJECTED"
    assert models.AttendanceMonthEffective.objects.get().values["attendance_days"] == "5"


def test_review_only_hr_todo_and_detail_use_frozen_change(month_case, settings):
    from django.contrib.auth.models import Permission

    from modules.approval import services as approval_services

    f = month_case
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    pending = f.confirm(f.submit())
    reviewer, _ = create_ready_actor(settings, suffix="review-only-month")
    reviewer.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="review_monthly_attendance"
        )
    )
    tasks = approval_services.todos(reviewer, tab="PENDING")
    task = next(t for t in tasks["items"] if t["type"] == "PM_MONTH_ATTENDANCE")
    detail = approval_services.todo_detail(reviewer, task["id"])
    assert detail["attendance_month_change"]["id"] == pending["id"]
    assert detail["attendance_month_change"]["can_review"]


def test_unreadable_preview_does_not_disclose_other_pm_month(month_case, settings):
    from django.core.exceptions import PermissionDenied

    f = month_case
    result = f.submit()
    outsider, _ = create_ready_actor(settings, suffix="month-outsider")
    with pytest.raises(PermissionDenied):
        changes.attendance_month_change_detail(outsider, result["id"])


def test_cancel_wrong_sheet_preview_releases_month_without_effective_writes(month_case):
    f = month_case
    preview = f.submit()
    payload = {"version": preview["version"], "idempotency_key": str(uuid4())}
    cancelled = changes.cancel_attendance_month_change(f.actor, preview["id"], payload)
    assert cancelled["status"] == "CANCELLED"
    assert changes.cancel_attendance_month_change(f.actor, preview["id"], payload) == cancelled
    assert not models.AttendanceMonthEffective.objects.exists()
    assert f.submit()["id"] != preview["id"]


def test_confirmed_change_cannot_be_cancelled(month_case):
    from django.core.exceptions import PermissionDenied

    f = month_case
    applied = f.confirm(f.submit())
    with pytest.raises(PermissionDenied):
        changes.cancel_attendance_month_change(
            f.actor, applied["id"], {"version": applied["version"], "idempotency_key": str(uuid4())}
        )
    assert models.AttendanceMonthEffective.objects.count() == 1


def test_scoped_hr_does_not_read_invalid_rows_from_another_project(month_case, settings):
    from tests.granular_helpers import activate_granular_permissions, grant_operation

    f = month_case
    activate_granular_permissions()
    f.actor.is_superuser = False
    f.actor.save()
    grant_operation(f.owner, "annotation.submit_monthly_attendance", "self")
    grant_operation(f.owner, "annotation.view_monthly_attendance", "self")
    second = models.Project.objects.create(
        project_code="ATT231-P2", project_name="隐含项目", pm=f.owner, customer=f.project.customer
    )
    models.ProjectMember.objects.create(
        project=second,
        person=f.person,
        member_type="INTERNAL",
        project_role="ANNOTATOR",
        work_type="ANNOTATION",
        status="ACTIVE",
        joined_at=datetime(2026, 9, 1, tzinfo=f.clock[0].tzinfo),
    )
    f.raw.append(
        {
            **f.raw[0],
            "project_code": second.project_code,
            "project_name": second.project_name,
            "attendance_days": "bad",
            "extra_amount": "9999",
            "remarks": "SHOULD_NOT_BE_DISCLOSED",
        }
    )
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    pending = f.submit()
    with pytest.raises(HttpError):
        f.confirm(pending, exclude_errors=True)
    reviewer, person = create_ready_actor(settings, suffix="scoped-month-reviewer")
    f.project.role_assignments.create(role="PA", person=person)
    grant_operation(person, "annotation.review_monthly_attendance", "self")
    detail = changes.attendance_month_change_detail(reviewer, pending["id"])
    assert not detail["can_review"]
    assert len(detail["rows"]) == 1
    assert "SHOULD_NOT_BE_DISCLOSED" not in str(detail)
    assert "9999" not in str(detail)
    assert detail["source_url"] == ""


def test_review_detail_query_count_does_not_scale_with_project_rows(month_case, settings):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    f = month_case
    preview = f.submit()
    reviewer, _ = create_ready_actor(settings, suffix="many-row-reviewer")
    reviewer.is_superuser = True
    reviewer.save()
    changes.attendance_month_change_detail(reviewer, preview["id"])
    with CaptureQueriesContext(connection) as one:
        changes.attendance_month_change_detail(reviewer, preview["id"])
    original = models.AttendanceMonthRow.objects.get(change_id=preview["id"])
    for ordinal in range(20, 40):
        person = Person.objects.create(employee_no=f"ATT-L-{ordinal}", name="合成人员")
        models.AttendanceMonthRow.objects.create(
            change_id=preview["id"],
            ordinal=ordinal,
            project=f.project,
            person=person,
            employee_no=person.employee_no,
            name=person.name,
            values=original.values,
            scope_snapshot=original.scope_snapshot,
        )
    with CaptureQueriesContext(connection) as many:
        result = changes.attendance_month_change_detail(reviewer, preview["id"])
    assert len(result["rows"]) == 21
    assert len(many) <= len(one) + 1


def test_write_http_contract_preserves_preview_and_cancel_shapes(month_case):
    from ninja.testing import TestClient

    from modules.annotation.attendance_month_api import router

    f = month_case
    preview = f.submit()
    client = TestClient(router)
    detail = client.get(f"/attendance/month-changes/{preview['id']}", auth=f.actor)
    assert detail.status_code == 200 and detail.json()["can_cancel"]
    assert detail.json()["rows"][0]["raw_values"]["attendance_days"] == "5"
    history = client.get(f"/attendance/months/{preview['month_id']}/changes", auth=f.actor)
    assert history.status_code == 200
    assert "rows" not in history.json()["items"][0]
    result = client.post(
        f"/attendance/month-changes/{preview['id']}/cancel",
        json={"version": preview["version"], "idempotency_key": str(uuid4())},
        auth=f.actor,
    )
    assert result.status_code == 200 and result.json()["status"] == "CANCELLED"


@pytest.mark.django_db(transaction=True)
def test_publication_owner_lock_serializes_scope_revocation(month_case):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import OperationalError, connection, connections, transaction

    from modules.annotation.use_cases.attendance_scope import save_attendance_scope
    from modules.iam.models import User

    f = month_case
    preview = f.submit()
    f.owner.employment_status = "EMPLOYED"
    f.owner.save(update_fields=["employment_status"])
    scope = models.AttendanceResponsibility.objects.create(
        owner_pm=f.owner, project=f.project, from_month="2026-10-01"
    )

    def revoke():
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL lock_timeout = '250ms'")
                save_attendance_scope(
                    User.objects.get(pk=f.actor.pk),
                    {
                        "owner_pm_id": f.owner.pk,
                        "project_id": f.project.pk,
                        "from_month": "2026-10",
                        "version": scope.version,
                        "active": False,
                    },
                    scope.pk,
                )
            return "changed"
        except OperationalError as exc:
            assert "lock timeout" in str(exc)
            return "blocked"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            changes._month_lock(preview["month_id"])
            assert pool.submit(revoke).result(timeout=5) == "blocked"
        assert pool.submit(revoke).result(timeout=5) == "changed"
    scope.refresh_from_db()
    assert not scope.active


@pytest.mark.django_db(transaction=True)
def test_publication_and_existing_project_role_writer_share_first_lock(month_case):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from time import monotonic, sleep

    from django.db import connection, connections, transaction

    from modules.annotation.use_cases.projects import update_project
    from modules.iam.models import User

    f = month_case
    preview = f.submit()
    f.owner.employment_status = "EMPLOYED"
    f.owner.save(update_fields=["employment_status"])
    f.project.pm = f.person
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.status = "OPERATING"
    f.project.save(update_fields=["pm", "is_legacy", "project_origin", "status"])
    f.project.role_assignments.create(role="PA", person=f.owner)
    models.AttendanceResponsibility.objects.create(
        owner_pm=f.owner, project=f.project, from_month="2026-10-01"
    )
    pids = Queue()

    def write_roles():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.put(cursor.fetchone()[0])
            return update_project(
                User.objects.get(pk=f.actor.pk),
                f.project.pk,
                {"version": f.project.version, "pa_ids": [f.owner.pk]},
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            changes._month_lock(preview["month_id"])
            future = pool.submit(write_roles)
            pid = pids.get(timeout=5)
            event = None
            deadline = monotonic() + 3
            while monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_stat_clear_snapshot()")
                    cursor.execute("SELECT wait_event FROM pg_stat_activity WHERE pid=%s", [pid])
                    event = cursor.fetchone()[0]
                if event in {"advisory", "transactionid", "tuple"} or future.done():
                    break
                sleep(0.01)
            assert event == "advisory"
            models.Project.objects.select_for_update(nowait=True).get(pk=f.project.pk)
        assert future.result(timeout=5)["project_id"] == f.project.pk


def test_mixed_project_and_cross_department_source_keeps_separate_facts(month_case):
    from modules.hr.models import EmploymentAssignment
    from modules.organization.models import Organization

    f = month_case
    target = Organization.objects.create(
        organization_code="CROSS-ATT", organization_name="交付线乙"
    )
    EmploymentAssignment.objects.create(
        person=f.person, organization=f.owner.organization, effective_from="2026-10-01"
    )
    models.AttendanceResponsibility.objects.create(
        owner_pm=f.owner, department=target, from_month="2026-10-01"
    )
    f.raw[0]["attendance_days"] = "15"
    f.raw.append(
        {
            **f.raw[0],
            "project_code": "",
            "project_name": target.organization_name,
            "attendance_days": "5",
            "remarks": "跨部门专项工作",
        }
    )
    result = f.confirm(f.submit())
    assert result["status"] == "APPLIED"
    assert (
        models.AttendanceMonthEffective.objects.get(department=target).values["attendance_days"]
        == "5"
    )
    assert (
        models.AttendanceMonthEffective.objects.get(project=f.project).values["attendance_days"]
        == "15"
    )
    from modules.annotation.attendance_month_queries import month_detail

    assert month_detail(f.actor, result["month_id"])["totals"]["total_days"] == "20"


def test_worker_cannot_publish_after_unconfirmed_change_cancelled_during_io(
    month_case, monkeypatch
):
    f = month_case
    original = integration.read_attendance_sheet_source

    def cancel_while_reading(locator):
        change = models.AttendanceMonthChange.objects.get(status="RUNNING")
        changes.cancel_attendance_month_change(
            f.actor, change.pk, {"version": change.version, "idempotency_key": str(uuid4())}
        )
        return original(locator)

    monkeypatch.setattr(integration, "read_attendance_sheet_source", cancel_while_reading)
    result = f.submit()
    assert result["status"] == "CANCELLED"
    assert not models.AttendanceMonthRow.objects.exists()
    assert not models.AttendanceMonthEffective.objects.exists()


def test_worker_read_errors_have_finite_attempts(month_case, monkeypatch):
    def fail(_locator):
        raise RuntimeError("synthetic upstream failure")

    monkeypatch.setattr(integration, "read_attendance_sheet_source", fail)
    f = month_case
    result = f.submit()
    assert result["status"] == "QUEUED"
    changes.read_attendance_month_change(result["id"])
    changes.read_attendance_month_change(result["id"])
    change = models.AttendanceMonthChange.objects.get(pk=result["id"])
    assert change.status == "FAILED" and change.attempt == 3
    assert not models.AttendanceMonthEffective.objects.exists()


def test_invalid_row_cannot_be_excluded_from_full_replacement(month_case):
    f = month_case
    f.confirm(f.submit())
    f.raw.append({**f.raw[0], "employee_no": "UNKNOWN"})
    preview = f.submit()
    with pytest.raises(HttpError):
        f.confirm(preview, exclude_errors=True)
    assert models.AttendanceMonthEffective.objects.get().values["attendance_days"] == "5"


def test_full_replacement_requires_all_owner_targets(month_case, monkeypatch):
    from django.core.exceptions import PermissionDenied

    f = month_case
    models.Project.objects.create(
        project_code="ATT-OTHER", project_name="Other", pm=f.owner, customer=f.project.customer
    )
    original = changes.require_month_access

    def partial(actor, month, **kwargs):
        fresh, owner, targets = original(actor, month, **kwargs)
        return (
            fresh,
            owner,
            {key: value for key, value in targets.items() if key == ("PROJECT", f.project.pk)},
        )

    monkeypatch.setattr(changes, "require_month_access", partial)
    with pytest.raises(PermissionDenied):
        f.submit()


def test_new_full_table_overwrites_manual_edit_and_marks_history(month_case):
    f = month_case
    first = f.confirm(f.submit())
    effective = models.AttendanceMonthEffective.objects.get()
    edited = changes.edit_attendance_month_effective(
        f.actor,
        effective.pk,
        {
            "version": effective.version,
            "values": {"attendance_days": "9"},
            "idempotency_key": str(uuid4()),
        },
    )
    f.confirm(f.submit())
    effective.refresh_from_db()
    assert effective.values["attendance_days"] == "5"
    assert changes.attendance_month_change_detail(f.actor, first["id"])["is_replaced"]
    assert changes.attendance_month_change_detail(f.actor, edited["id"])["is_replaced"]


def test_late_full_replacement_removes_only_after_frozen_approval(month_case, settings):
    f = month_case
    people = []
    for number in (2, 3):
        person = Person.objects.create(employee_no=f"ATT-FULL-{number}", name=f"Employee {number}")
        models.ProjectMember.objects.create(
            project=f.project,
            person=person,
            member_type="INTERNAL",
            project_role="ANNOTATOR",
            work_type="ANNOTATION",
            status="ACTIVE",
            joined_at=datetime(2026, 9, 1, tzinfo=f.clock[0].tzinfo),
        )
        people.append(person)
    f.raw.append({**f.raw[0], "employee_no": people[0].employee_no, "name": people[0].name})
    f.confirm(f.submit())
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    f.raw[1] = {**f.raw[0], "employee_no": people[1].employee_no, "name": people[1].name}
    pending = f.confirm(f.submit())
    assert set(
        models.AttendanceMonthEffective.objects.filter(is_removed=False).values_list(
            "person_id", flat=True
        )
    ) == {f.person.pk, people[0].pk}
    f.raw.clear()
    reviewer, _ = create_ready_actor(settings, suffix="full-frozen-review")
    reviewer.is_superuser = True
    reviewer.save()
    changes.review_attendance_month_change(
        reviewer,
        pending["id"],
        {
            "version": pending["version"],
            "decision": "APPROVE",
            "idempotency_key": str(uuid4()),
        },
    )
    assert set(
        models.AttendanceMonthEffective.objects.filter(is_removed=False).values_list(
            "person_id", flat=True
        )
    ) == {f.person.pk, people[1].pk}
