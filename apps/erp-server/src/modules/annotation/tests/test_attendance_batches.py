from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.integration import services as integration

from .test_monthly_attendance import attendance_fixture as _attendance_fixture

attendance_fixture = _attendance_fixture


def test_batch_public_entry_point_is_available():
    assert callable(getattr(services, "create_attendance_batch", None))


def test_batch_person_count_deduplicates_same_person_across_project_groups(batch_fixture):
    batch = batch_fixture.create()
    assert batch["row_count"] == 2
    assert batch["person_count"] == 1
    assert [p["person_count"] for p in batch["projects"]] == [1, 1]


def test_confirmed_parent_scope_loss_hides_other_project_review_state(batch_fixture, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.iam.models import User

    f = batch_fixture
    actor, person = create_ready_actor(settings, suffix="batch-restricted")
    grant_operation(person, "annotation.submit_monthly_attendance", "self")
    grant_operation(person, "annotation.view_monthly_attendance", "self")
    for project in (f.project, f.second):
        project.role_assignments.create(role="PA", person=person)
        project.save()
    batch = f.create(actor=actor)
    f.clock[0] = datetime(2026, 10, 4, tzinfo=f.clock[0].tzinfo)
    f.confirm(batch, actor=actor)
    children = list(models.MonthlyAttendanceSubmission.objects.order_by("project_id"))
    reviewer = User.objects.create_user(username="restricted-reviewer", is_superuser=True)
    services.review_monthly_attendance(
        reviewer,
        children[0].pk,
        {
            "version": 1,
            "idempotency_key": str(uuid4()),
            "decision": "APPROVE",
        },
    )
    f.second.role_assignments.filter(role="PA").delete()
    f.second.save()

    def safe_detail():
        detail = services.attendance_batch_detail(actor, batch["id"])
        assert detail["status"] == "RESTRICTED"
        assert [child["project_id"] for child in detail["submissions"]] == [f.project.pk]
        assert services.list_attendance_batches(actor, {})["items"][0] == detail
        return detail

    before = safe_detail()
    services.review_monthly_attendance(
        reviewer,
        children[1].pk,
        {
            "version": 1,
            "idempotency_key": str(uuid4()),
            "decision": "RETURN",
            "reason": "核查",
        },
    )
    assert safe_detail() == before
    f.project.role_assignments.filter(role="PA").delete()
    f.project.save()
    no_access = services.attendance_batch_detail(actor, batch["id"])
    assert no_access["status"] == "RESTRICTED" and no_access["submissions"] == []


@pytest.fixture
def batch_fixture(attendance_fixture, monkeypatch):
    f = attendance_fixture
    second = models.Project.objects.create(
        project_code="ATT-2", project_name="Second", customer=f.project.customer, pm=f.project.pm
    )
    models.ProjectMember.objects.create(
        project=second,
        person=f.people[0],
        member_type="INTERNAL",
        project_role="ANNOTATOR",
        work_type="ANNOTATION",
        status="ACTIVE",
        name_snapshot="E1",
        employee_no_snapshot="E1",
        joined_at=datetime(2026, 1, 1, tzinfo=f.clock[0].tzinfo),
    )

    def raw(project=None, employee="E1", source_row=4, **extra):
        project = project or f.project
        values = {
            "员工编号": employee,
            "成员": employee,
            "员工类型（线上/线下）": "线上",
            "工资天数": "20",
            "出勤总天数": "20",
            "项目编号": project.project_code,
            "项目名称": project.project_name,
            **extra,
        }
        return integration.ProjectTableRow("", values, source_row=source_row)

    snapshot = [
        integration.ProjectTableSnapshot(
            integration.ATTENDANCE_COLUMNS,
            (raw(), raw(second, source_row=8)),
            True,
            "SOURCE",
            (),
            revision="802",
            content_digest="a" * 64,
        )
    ]
    monkeypatch.setattr(integration, "read_attendance_sheet_source", lambda *a: snapshot[0])

    def create(actor=None, **extra):
        result = services.create_attendance_batch(
            actor or f.actor,
            {
                "month": "2026-09",
                "source_url": "https://tenant.feishu.cn/sheets/doc?sheet=tab",
                "idempotency_key": str(uuid4()),
                **extra,
            },
        )
        services.read_attendance_batch(result["id"])
        return services.attendance_batch_detail(actor or f.actor, result["id"])

    def confirm(batch, actor=None, **extra):
        return services.confirm_attendance_batch(
            actor or f.actor,
            batch["id"],
            {
                "version": batch["version"],
                "idempotency_key": str(uuid4()),
                **extra,
            },
        )

    return SimpleNamespace(
        **vars(f), second=second, raw=raw, source=snapshot, create=create, confirm=confirm
    )


def test_preview_is_frozen_and_confirm_creates_two_project_facts(batch_fixture, monkeypatch):
    f = batch_fixture
    batch = f.create()
    assert batch["valid_count"] == 2
    assert models.EffectiveMonthlyAttendance.objects.count() == 0
    monkeypatch.setattr(
        integration, "read_attendance_sheet_source", lambda *_: pytest.fail("reread")
    )
    result = f.confirm(batch)
    assert len(result["submissions"]) == 2
    assert models.EffectiveMonthlyAttendance.objects.count() == 2
    assert set(models.MonthlyAttendanceSubmission.objects.values_list("kind", "source_kind")) == {
        ("WHOLE", "ONLINE")
    }
    assert (
        len(set(models.MonthlyAttendanceSubmission.objects.values_list("submitted_at", flat=True)))
        == 1
    )


def test_same_project_duplicate_rows_all_fail_before_role_choices(batch_fixture):
    f = batch_fixture
    f.source[0] = integration.ProjectTableSnapshot(
        integration.ATTENDANCE_COLUMNS,
        (f.raw(source_row=4), f.raw(source_row=5), f.raw(f.second, source_row=8)),
        True,
        "SOURCE",
        (),
        revision="802",
        content_digest="b" * 64,
    )
    batch = f.create()
    rows = services.attendance_batch_rows(f.actor, batch["id"], {})["items"]
    assert rows[0]["errors"] == rows[1]["errors"] == ["duplicate_employee"]
    assert batch["error_count"] == 2
    with pytest.raises(HttpError) as error:
        f.confirm(batch)
    assert error.value.status_code == 422
    result = f.confirm(batch, exclude_errors=True)
    assert len(result["submissions"]) == 1
    assert models.EffectiveMonthlyAttendance.objects.get().project_id == f.second.pk


def test_no_valid_rows_cannot_confirm(batch_fixture):
    f = batch_fixture
    f.source[0] = integration.ProjectTableSnapshot(
        integration.ATTENDANCE_COLUMNS,
        (f.raw(employee="UNKNOWN"),),
        True,
        "SOURCE",
        (),
        revision="802",
        content_digest="c" * 64,
    )
    batch = f.create()
    with pytest.raises(HttpError) as error:
        f.confirm(batch, exclude_errors=True)
    assert batch["read_status"] == "FAILED"
    assert error.value.status_code == 409
    assert models.MonthlyAttendanceSubmission.objects.count() == 0


def test_name_difference_is_skipped_without_name_confirmation(batch_fixture):
    f = batch_fixture
    f.source[0] = integration.ProjectTableSnapshot(
        integration.ATTENDANCE_COLUMNS,
        (f.raw(**{"项目名称": "Source name"}),),
        True,
        "SOURCE",
        (),
        revision="802",
        content_digest="d" * 64,
    )
    batch = f.create()
    assert batch["projects"][0]["name_mismatch"] is True
    with pytest.raises(HttpError) as error:
        f.confirm(batch, exclude_errors=True)
    assert error.value.status_code == 409
    assert not models.MonthlyAttendanceSubmission.objects.exists()
    assert not models.EffectiveMonthlyAttendance.objects.exists()


def test_name_difference_does_not_block_other_valid_projects(batch_fixture):
    f = batch_fixture
    f.source[0] = integration.ProjectTableSnapshot(
        integration.ATTENDANCE_COLUMNS,
        (
            f.raw(**{"项目名称": "Source name"}),
            f.raw(f.second, source_row=8),
        ),
        True,
        "SOURCE",
        (),
        revision="802",
        content_digest="d" * 64,
    )
    batch = f.create()
    rows = services.attendance_batch_rows(f.actor, batch["id"], {})["items"]
    assert rows[0]["errors"] == ["project_mismatch:project_name"]
    assert batch["valid_count"] == 1 and batch["error_count"] == 1

    result = f.confirm(batch, exclude_errors=True, confirmed_name_project_ids=[f.project.pk])

    assert [item["project_id"] for item in result["submissions"]] == [f.second.pk]
    assert models.EffectiveMonthlyAttendance.objects.filter(project=f.second).count() == 1
    assert not models.EffectiveMonthlyAttendance.objects.filter(project=f.project).exists()


def test_preview_multi_role_requires_source_row_choice_and_increments_version(batch_fixture):
    f = batch_fixture
    models.ProjectMember.objects.filter(project=f.project, person=f.people[0]).update(
        status="EXITED",
        exited_at=datetime(2026, 9, 30, tzinfo=f.clock[0].tzinfo),
    )
    models.ProjectMember.objects.create(
        project=f.project,
        person=f.people[0],
        member_type="INTERNAL",
        project_role="QA",
        work_type="ANNOTATION",
        status="ACTIVE",
        name_snapshot="E1",
        employee_no_snapshot="E1",
        joined_at=datetime(2026, 1, 1, tzinfo=f.clock[0].tzinfo),
    )
    batch = f.create()
    assert batch["error_count"] == 1
    preview = services.preview_attendance_batch(
        f.actor,
        batch["id"],
        {
            "version": batch["version"],
            "role_choices": {"4": "QA"},
        },
    )
    assert preview["version"] == batch["version"] + 1
    assert preview["valid_count"] == 2
    assert models.EffectiveMonthlyAttendance.objects.count() == 0
    with pytest.raises(HttpError) as error:
        f.confirm(batch)
    assert error.value.status_code == 409
    f.confirm(preview)
    assert models.EffectiveMonthlyAttendance.objects.filter(role="QA").count() == 1


def test_submit_only_and_revoked_project_rows_never_return_wage_payload(batch_fixture, settings):
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import create_ready_actor, grant_operation

    f = batch_fixture
    actor, person = create_ready_actor(settings, suffix="batch-submit")
    grant_operation(person, "annotation.submit_monthly_attendance", "self")
    f.project.role_assignments.create(role="PA", person=person)
    f.project.save()
    batch = f.create(actor=actor)
    projects = {p["project_code"]: p for p in batch["projects"]}
    assert projects["ATT-1"]["project_id"] == f.project.pk
    assert projects["ATT-2"]["project_id"] is None
    assert projects["ATT-2"]["project_name"] == ""
    rows = services.attendance_batch_rows(actor, batch["id"], {})["items"]
    assert all(r["values"] is None and r["raw_values"] is None and r["name"] == "" for r in rows)
    assert rows[1]["errors"] == ["project_unavailable"]
    grant_operation(person, "annotation.view_monthly_attendance", "self")
    assert (
        services.attendance_batch_rows(actor, batch["id"], {})["items"][0]["values"]["wage_days"]
        == "20"
    )
    f.project.role_assignments.filter(role="PA").delete()
    f.project.save()
    rows = services.attendance_batch_rows(actor, batch["id"], {})["items"]
    assert rows[0]["values"] is None and rows[0]["project_id"] is None
    assert services.attendance_batch_rows(actor, batch["id"], {"errors_only": True})["count"] == 2
    history = services.list_attendance_batches(actor, {})["items"][0]
    assert all(p["project_id"] is None and p["project_name"] == "" for p in history["projects"])
    assert history["valid_count"] == 0
    with pytest.raises(PermissionDenied):
        f.confirm(batch, actor=actor, exclude_errors=True)
    assert not models.MonthlyAttendanceSubmission.objects.exists()


def test_other_actor_cannot_read_parent_even_with_review_and_view(batch_fixture):
    from django.http import Http404

    from modules.iam.models import User

    f = batch_fixture
    batch = f.create()
    other = User.objects.create_user(username="other", is_superuser=True)
    with pytest.raises(Http404):
        services.attendance_batch_detail(other, batch["id"])
    with pytest.raises(Http404):
        services.attendance_batch_rows(other, batch["id"], {})
    assert services.list_attendance_batches(other, {})["count"] == 0


def test_unknown_project_not_matched_by_name_and_all_rows_retained(batch_fixture):
    f = batch_fixture
    f.source[0] = integration.ProjectTableSnapshot(
        integration.ATTENDANCE_COLUMNS,
        (f.raw(**{"项目编号": "DOES-NOT-EXIST"}), f.raw(source_row=9)),
        True,
        "SOURCE",
        (),
        revision="802",
        content_digest="e" * 64,
    )
    batch = f.create()
    rows = services.attendance_batch_rows(f.actor, batch["id"], {})["items"]
    assert [r["source_row"] for r in rows] == [4, 9]
    assert rows[0]["project_id"] is None and rows[0]["values"] is None
    assert rows[0]["errors"] == ["project_unavailable"]
    f.confirm(batch, exclude_errors=True)
    assert models.EffectiveMonthlyAttendance.objects.get().project_id == f.project.pk


def test_create_and_confirm_idempotency_never_duplicate_or_change_intent(batch_fixture):
    f = batch_fixture
    key = str(uuid4())
    batch = f.create(idempotency_key=key)
    assert f.create(idempotency_key=key)["id"] == batch["id"]
    with pytest.raises(HttpError) as error:
        f.create(idempotency_key=key, month="2026-10")
    assert error.value.status_code == 409
    confirm_key = str(uuid4())
    result = f.confirm(batch, idempotency_key=confirm_key)
    assert f.confirm(batch, idempotency_key=confirm_key) == result
    with pytest.raises(HttpError) as error:
        f.confirm(batch, idempotency_key=confirm_key, exclude_errors=True)
    assert error.value.status_code == 409
    assert models.MonthlyAttendanceSubmission.objects.count() == 2


def test_confirm_conflict_on_second_project_rolls_back_every_child_and_fact(batch_fixture):
    f = batch_fixture
    batch = f.create()
    models.MonthlyAttendanceSubmission.objects.create(
        actor=f.actor,
        project=f.second,
        month="2026-09-01",
        submitted_at=f.clock[0],
        source_kind="ONLINE",
        read_status="QUEUED",
        intent={},
        idempotency_key=uuid4(),
    )
    with pytest.raises(HttpError) as error:
        f.confirm(batch)
    assert error.value.status_code == 409
    assert not models.MonthlyAttendanceSubmission.objects.filter(batch_id=batch["id"]).exists()
    assert not models.EffectiveMonthlyAttendance.objects.exists()
    assert models.AttendanceBatch.objects.get(pk=batch["id"]).confirmed_at is None


def test_membership_change_requires_repreview_and_old_values_survive(batch_fixture):
    f = batch_fixture
    f.submit()
    batch = f.create()
    models.ProjectMember.objects.filter(project=f.project, person=f.people[0]).update(
        joined_at=datetime(2026, 10, 1, tzinfo=f.clock[0].tzinfo),
    )
    with pytest.raises(HttpError) as error:
        f.confirm(batch)
    assert error.value.status_code == 409
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    assert models.MonthlyAttendanceSubmission.objects.filter(batch_id=batch["id"]).count() == 0


def test_invalid_role_choice_cannot_bypass_duplicates_or_select_another_project(batch_fixture):
    f = batch_fixture
    batch = f.create()
    for choices in ({"999": "ANNOTATOR"}, {"4": "PM"}, {"04": "ANNOTATOR"}):
        with pytest.raises(HttpError) as error:
            services.preview_attendance_batch(
                f.actor,
                batch["id"],
                {
                    "version": batch["version"],
                    "role_choices": choices,
                },
            )
        assert error.value.status_code == 422


def test_late_children_review_independently_and_parent_aggregates(batch_fixture):
    from django.core.exceptions import PermissionDenied

    from modules.approval.models import ApprovalTask
    from modules.iam.models import User

    f = batch_fixture
    batch = f.create()
    f.clock[0] = datetime(2026, 10, 4, tzinfo=f.clock[0].tzinfo)
    result = f.confirm(batch)
    assert result["status"] == "PENDING_REVIEW"
    assert ApprovalTask.objects.count() == 2
    children = list(models.MonthlyAttendanceSubmission.objects.order_by("project_id"))
    payload = dict(version=1, idempotency_key=str(uuid4()), decision="APPROVE")
    with pytest.raises(PermissionDenied):
        services.review_monthly_attendance(f.actor, children[0].pk, payload)
    reviewer = User.objects.create_user(username="batch-reviewer", is_superuser=True)
    services.review_monthly_attendance(reviewer, children[0].pk, payload)
    assert models.EffectiveMonthlyAttendance.objects.count() == 1
    assert services.attendance_batch_detail(f.actor, batch["id"])["status"] == "PENDING_REVIEW"
    services.review_monthly_attendance(
        reviewer,
        children[1].pk,
        {
            "version": 1,
            "idempotency_key": str(uuid4()),
            "decision": "RETURN",
            "reason": "核查",
        },
    )
    assert services.attendance_batch_detail(f.actor, batch["id"])["status"] == "PARTIALLY_REJECTED"


def test_batch_contract_paginates_and_keeps_source_metadata_explicit(batch_fixture):
    from ninja.testing import TestClient

    from modules.annotation.attendance_api import router

    f = batch_fixture
    batch = f.create()
    client = TestClient(router)
    response = client.get(f"/attendance/batches/{batch['id']}", auth=f.actor)
    assert response.status_code == 200
    assert response.json()["source"]["revision"] == "802"
    assert "locator" not in response.json()["source"]
    response = client.get(f"/attendance/batches/{batch['id']}/rows?offset=1&limit=1", auth=f.actor)
    assert response.status_code == 200 and response.json()["count"] == 2
    assert response.json()["items"][0]["source_row"] == 8


def test_retained_value_constraint_change_cannot_silently_drop_previously_valid_row(batch_fixture):
    f = batch_fixture
    f.source[0] = integration.ProjectTableSnapshot(
        integration.ATTENDANCE_COLUMNS,
        (f.raw(**{"备注": ""}), f.raw(f.second, source_row=8)),
        True,
        "SOURCE",
        (),
        revision="802",
        content_digest="f" * 64,
    )
    batch = f.create()
    f.submit(
        rows=[f.row("PM1", role="PM"), f.row("E1", extra_amount="7", remarks="valid"), f.row("E2")]
    )
    with pytest.raises(HttpError) as error:
        f.confirm(batch, exclude_errors=True)
    assert error.value.status_code == 409
    assert not models.MonthlyAttendanceSubmission.objects.filter(batch_id=batch["id"]).exists()
    row = models.EffectiveMonthlyAttendance.objects.get(
        project=f.project, person_key=f"person:{f.people[0].pk}"
    )
    assert row.values["extra_amount"] == "7" and row.values["remarks"] == "valid"


def test_confirm_audit_contains_only_safe_counts_and_exclusion_evidence(batch_fixture):
    import json

    from modules.audit.models import BusinessOperation

    f = batch_fixture
    f.source[0] = integration.ProjectTableSnapshot(
        integration.ATTENDANCE_COLUMNS,
        (
            f.raw(
                **{"其他额外发放金额（如有，请在列备注）": "93812.44", "备注": "private-payroll"}
            ),
            f.raw(employee="UNKNOWN", source_row=12),
        ),
        True,
        "SOURCE",
        (),
        revision="802",
        content_digest="a" * 64,
    )
    batch = f.create()
    f.confirm(batch, exclude_errors=True)
    audit = json.dumps(list(BusinessOperation.objects.values()), default=str)
    assert "93812.44" not in audit and "private-payroll" not in audit
    confirm = BusinessOperation.objects.get(action="attendance_batch.confirm")
    assert confirm.after["excluded_source_rows"] == [12]


def test_project_change_requires_repreview_and_confirmation_time_controls_lateness(batch_fixture):
    f = batch_fixture
    batch = f.create()
    f.project.project_name = "Renamed"
    f.project.save()
    with pytest.raises(HttpError) as error:
        f.confirm(batch)
    assert error.value.status_code == 409
    batch = services.preview_attendance_batch(f.actor, batch["id"], {"version": batch["version"]})
    f.clock[0] = datetime(2026, 10, 4, tzinfo=f.clock[0].tzinfo)
    result = f.confirm(batch, exclude_errors=True, confirmed_name_project_ids=[f.project.pk])
    assert {s["approval_status"] for s in result["submissions"]} == {"PENDING_REVIEW"}
    assert [s["project_id"] for s in result["submissions"]] == [f.second.pk]
    assert models.EffectiveMonthlyAttendance.objects.count() == 0
