"""Explicit legacy cutover uses isolated fixtures, never a business database."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from io import StringIO
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections, connections
from ninja.errors import HttpError

from modules.annotation import models
from modules.hr.models import Person
from modules.iam.models import User


@pytest.fixture
def legacy_case(db, settings):
    settings.ATTENDANCE_MONTH_ENABLED = False
    actor = User.objects.create_user(username="legacy-migration", is_superuser=True)
    original_actor = User.objects.create_user(username="legacy-original")
    owner = Person.objects.create(employee_no="MIG-PM", name="Historical owner")
    current_pm = Person.objects.create(employee_no="MIG-CURRENT", name="Current owner")
    person = Person.objects.create(employee_no="MIG-E1", name="Synthetic employee")
    project = models.Project.objects.create(
        project_code="MIG-1",
        project_name="Synthetic project",
        customer=models.Customer.objects.create(customer_name="Synthetic customer"),
        pm=current_pm,
    )
    submitted_at = datetime(2026, 10, 3, 23, 59, 59, tzinfo=ZoneInfo("Asia/Shanghai"))
    effective_at = submitted_at + timedelta(days=2)

    def make_effective(
        *, role="ANNOTATOR", person_key=None, employee_no=person.employee_no, project_override=None
    ):
        selected_project = project_override or project
        submission = models.MonthlyAttendanceSubmission.objects.create(
            project=selected_project,
            month=date(2026, 9, 1),
            actor=original_actor,
            submitted_at=submitted_at,
            late=False,
            source_kind="ONLINE",
            intent={},
            idempotency_key=uuid4(),
            read_status="SUCCEEDED",
            roster_snapshot=[{"person_key": f"person:{owner.pk}", "roles": ["PM"]}],
        )
        key = person_key or f"person:{person.pk}"
        row = models.MonthlyAttendanceRow.objects.create(
            submission=submission,
            ordinal=7,
            source_record_key="legacy-source-key",
            person_key=key,
            employee_no=employee_no,
            name="Frozen employee name",
            role=role,
            raw_values={"attendance_days": "5", "remarks": "original"},
            values={"attendance_days": "5", "wage_days": "20", "performance_amount": "98765.43"},
            effective_at=effective_at,
            updated=True,
        )
        return models.EffectiveMonthlyAttendance.objects.create(
            project=selected_project,
            month=submission.month,
            person_key=key,
            role=role,
            row=row,
            values=row.values,
            effective_at=effective_at,
        )

    effective = make_effective()
    return SimpleNamespace(**locals())


def migration_module():
    from modules.annotation.use_cases import attendance_month_migration

    return attendance_month_migration


def assignment(case, effective=None, owner=None):
    selected = effective or case.effective
    report = migration_module().preflight_attendance_month_legacy()
    entry = next(row for row in report["rows"] if row["legacy_effective_id"] == selected.pk)
    return {
        "legacy_effective_id": selected.pk,
        "owner_pm_id": (owner or case.owner).pk,
        "source_digest": entry["source_digest"],
    }


def test_preflight_reports_safe_historical_ids_without_selecting_current_pm_or_actor(legacy_case):
    f = legacy_case
    report = migration_module().preflight_attendance_month_legacy()
    assert report["ready"] is False and report["unmapped_count"] == 1
    row = report["rows"][0]
    assert row["owner_candidates"] == [
        {"owner_pm_id": f.owner.pk, "evidence": "submission_roster_pm"}
    ]
    assert row["current_project_pm_id"] == f.current_pm.pk
    assert row["source_row_id"] == f.effective.row_id
    assert row["person_id"] == f.person.pk
    assert len(row["source_digest"]) == 64
    serialized = json.dumps(report)
    assert "98765.43" not in serialized and "Frozen employee name" not in serialized
    assert "values" not in row and "raw_values" not in row
    assert not models.AttendanceMonth.objects.exists()


def test_dry_run_validates_explicit_assignment_without_creating_month_or_mapping(legacy_case):
    f = legacy_case
    result = migration_module().import_attendance_month_legacy(f.actor, [assignment(f)])
    assert result["dry_run"] is True and result["imported_count"] == 1
    assert result["items"][0]["owner_pm_id"] == f.owner.pk
    assert not models.AttendanceMonth.objects.exists()
    assert not models.AttendanceLegacyMapping.objects.exists()


def test_import_preserves_frozen_actor_times_values_and_is_idempotent(legacy_case):
    f = legacy_case
    chosen = assignment(f)
    before = models.EffectiveMonthlyAttendance.objects.values().get(pk=f.effective.pk)
    service = migration_module().import_attendance_month_legacy
    result = service(f.actor, [chosen], dry_run=False)
    assert result["imported_count"] == 1 and result["existing_count"] == 0
    current = models.AttendanceMonthEffective.objects.select_related("row__change", "month").get()
    assert current.month.owner_pm_id == f.owner.pk
    assert current.person_id == f.person.pk
    assert current.values == f.effective.values
    assert current.row.raw_values == f.effective.row.raw_values
    assert current.row.employee_no == f.person.employee_no
    assert current.row.source_record_key == "legacy-source-key"
    assert current.row.change.actor_id == f.original_actor.pk
    assert current.row.change.kind == "MIGRATION" and current.row.change.status == "APPLIED"
    assert current.submitted_at == f.submitted_at
    assert current.effective_at == f.effective_at
    assert current.row.change.submitted_at == f.submitted_at
    assert models.AttendanceLegacyMapping.objects.get().actor_id == f.actor.pk
    repeated = service(f.actor, [chosen], dry_run=False)
    assert repeated["imported_count"] == 0 and repeated["existing_count"] == 1
    assert models.AttendanceMonthChange.objects.count() == 1
    assert models.EffectiveMonthlyAttendance.objects.values().get(pk=f.effective.pk) == before
    assert migration_module().attendance_month_migration_readiness() == {
        "ready": True,
        "unmapped_count": 0,
        "active_legacy_count": 0,
        "changed_mapping_count": 0,
    }


@pytest.mark.parametrize("field", ["values", "row_id", "submitted_at"])
def test_stale_source_digest_blocks_import_without_partial_writes(legacy_case, field):
    f = legacy_case
    chosen = assignment(f)
    if field == "values":
        models.EffectiveMonthlyAttendance.objects.filter(pk=f.effective.pk).update(
            values={"attendance_days": "6"}
        )
    elif field == "submitted_at":
        models.MonthlyAttendanceSubmission.objects.filter(pk=f.effective.row.submission_id).update(
            submitted_at=f.submitted_at + timedelta(seconds=1)
        )
    else:
        other = f.make_effective(role="QC")
        other_row = other.row
        other.delete()
        models.EffectiveMonthlyAttendance.objects.filter(pk=f.effective.pk).update(row=other_row)
    with pytest.raises(HttpError) as error:
        migration_module().import_attendance_month_legacy(f.actor, [chosen], dry_run=False)
    assert error.value.status_code == 409
    assert not models.AttendanceMonthEffective.objects.exists()


def test_changed_already_mapped_source_blocks_readiness_and_repeat(legacy_case):
    f = legacy_case
    chosen = assignment(f)
    service = migration_module().import_attendance_month_legacy
    service(f.actor, [chosen], dry_run=False)
    models.EffectiveMonthlyAttendance.objects.filter(pk=f.effective.pk).update(
        values={"attendance_days": "8"}
    )
    result = migration_module().attendance_month_migration_readiness()
    assert result["ready"] is False and result["changed_mapping_count"] == 1
    assert result["unmapped_count"] == 0
    with pytest.raises(HttpError) as error:
        service(f.actor, [chosen], dry_run=False)
    assert error.value.status_code == 409
    assert models.AttendanceMonthEffective.objects.get().values["attendance_days"] == "5"


def test_multiple_legacy_roles_cannot_merge_into_same_new_key(legacy_case):
    f = legacy_case
    other = f.make_effective(role="QC")
    report = migration_module().preflight_attendance_month_legacy()
    assert all("potential_new_key_collision" in row["issues"] for row in report["rows"])
    chosen = [assignment(f), assignment(f, other)]
    with pytest.raises(HttpError) as error:
        migration_module().import_attendance_month_legacy(f.actor, chosen, dry_run=False)
    assert error.value.status_code == 409
    assert not models.AttendanceMonth.objects.exists()


@pytest.mark.parametrize(
    "person_key,employee_no",
    [("external:42", "EXT"), ("person:999999", "X"), ("person:0", "X"), (None, "")],
)
def test_unresolved_or_uncredentialed_person_never_imports_by_name(
    legacy_case, person_key, employee_no
):
    f = legacy_case
    other = f.make_effective(role="QC", person_key=person_key, employee_no=employee_no)
    chosen = assignment(f, other)
    with pytest.raises(HttpError) as error:
        migration_module().import_attendance_month_legacy(f.actor, [chosen], dry_run=False)
    assert error.value.status_code == 409
    assert not models.AttendanceLegacyMapping.objects.exists()


@pytest.mark.parametrize(
    "read_status,approval_status",
    [("QUEUED", "NOT_REQUIRED"), ("RUNNING", "NOT_REQUIRED"), ("SUCCEEDED", "PENDING_REVIEW")],
)
def test_active_legacy_submission_prevents_even_valid_assignment(
    legacy_case, read_status, approval_status
):
    f = legacy_case
    chosen = assignment(f)
    models.MonthlyAttendanceSubmission.objects.filter(pk=f.effective.row.submission_id).update(
        read_status=read_status, approval_status=approval_status
    )
    assert migration_module().attendance_month_migration_readiness()["active_legacy_count"] == 1
    with pytest.raises(HttpError):
        migration_module().import_attendance_month_legacy(f.actor, [chosen], dry_run=False)
    assert not models.AttendanceMonth.objects.exists()


@pytest.mark.parametrize("read_status", ["QUEUED", "RUNNING", "SUCCEEDED"])
def test_unconfirmed_legacy_batch_prevents_import(legacy_case, read_status):
    f = legacy_case
    models.AttendanceBatch.objects.create(
        actor=f.actor,
        month=date(2026, 9, 1),
        created_at=f.submitted_at,
        idempotency_key=uuid4(),
        intent={},
        read_status=read_status,
    )
    assert migration_module().attendance_month_migration_readiness()["active_legacy_count"] == 1
    with pytest.raises(HttpError):
        migration_module().import_attendance_month_legacy(f.actor, [assignment(f)], dry_run=False)


def test_import_requires_scope_maintenance_and_disabled_feature(legacy_case, settings):
    f = legacy_case
    chosen = assignment(f)
    service = migration_module().import_attendance_month_legacy
    with pytest.raises(PermissionDenied):
        service(f.original_actor, [chosen], dry_run=False)
    settings.ATTENDANCE_MONTH_ENABLED = True
    with pytest.raises(HttpError) as error:
        service(f.actor, [chosen], dry_run=False)
    assert error.value.status_code == 409
    assert not models.AttendanceMonth.objects.exists()


def test_mapping_cannot_reassign_existing_mapping_or_missing_owner(legacy_case):
    f = legacy_case
    chosen = assignment(f)
    service = migration_module().import_attendance_month_legacy
    with pytest.raises(HttpError):
        service(f.actor, [{**chosen, "owner_pm_id": 999999}], dry_run=False)
    service(f.actor, [chosen], dry_run=False)
    with pytest.raises(HttpError):
        service(f.actor, [{**chosen, "owner_pm_id": f.current_pm.pk}], dry_run=False)
    assert models.AttendanceLegacyMapping.objects.count() == 1


def test_existing_new_key_cannot_be_overwritten_by_another_legacy_role(legacy_case):
    f = legacy_case
    service = migration_module().import_attendance_month_legacy
    service(f.actor, [assignment(f)], dry_run=False)
    existing = models.AttendanceMonthEffective.objects.values().get()
    other = f.make_effective(role="QC")
    with pytest.raises(HttpError) as error:
        service(f.actor, [assignment(f, other)], dry_run=False)
    assert error.value.status_code == 409
    assert models.AttendanceMonthEffective.objects.values().get() == existing
    assert models.AttendanceLegacyMapping.objects.count() == 1


def test_explicit_scope_maintenance_grant_can_import_without_superuser(legacy_case):
    f = legacy_case
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="manage_attendance_scope"
    )
    f.original_actor.user_permissions.add(permission)
    result = migration_module().import_attendance_month_legacy(
        f.original_actor, [assignment(f)], dry_run=False
    )
    assert result["imported_count"] == 1
    assert models.AttendanceLegacyMapping.objects.get().actor_id == f.original_actor.pk


def test_owner_evidence_change_after_preflight_requires_new_review(legacy_case):
    f = legacy_case
    chosen = assignment(f)
    models.MonthlyAttendanceSubmission.objects.filter(pk=f.effective.row.submission_id).update(
        roster_snapshot=[]
    )
    with pytest.raises(HttpError) as error:
        migration_module().import_attendance_month_legacy(f.actor, [chosen], dry_run=False)
    assert error.value.status_code == 409
    assert not models.AttendanceMonth.objects.exists()


def test_every_assignment_is_validated_before_writing_any_new_month(legacy_case):
    f = legacy_case
    other = f.make_effective(role="QC")
    chosen = [assignment(f), {**assignment(f, other), "owner_pm_id": 999999}]
    with pytest.raises(HttpError):
        migration_module().import_attendance_month_legacy(f.actor, chosen, dry_run=False)
    assert not models.AttendanceMonth.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_imports_share_months_without_key_overwrite_or_deadlock(legacy_case):
    f = legacy_case
    sources = [f.effective]
    for number in (2, 3, 4):
        project = models.Project.objects.create(
            project_code=f"MIG-{number}",
            project_name=f"Synthetic project {number}",
            customer=f.project.customer,
        )
        sources.append(f.make_effective(project_override=project))
    batches = [
        [assignment(f, sources[0]), assignment(f, sources[1], f.current_pm)],
        [assignment(f, sources[2], f.current_pm), assignment(f, sources[3])],
    ]
    barrier = Barrier(2)

    def run(chosen):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return migration_module().import_attendance_month_legacy(f.actor, chosen, dry_run=False)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(run, chosen) for chosen in batches]
        results = [future.result(timeout=20) for future in futures]
    assert [result["imported_count"] for result in results] == [2, 2]
    assert models.AttendanceMonth.objects.count() == 2
    assert models.AttendanceMonthEffective.objects.count() == 4
    assert models.AttendanceLegacyMapping.objects.count() == 4
    assert migration_module().attendance_month_migration_readiness()["ready"] is True


@pytest.mark.parametrize("assignments", [[], {}, [None], [{"legacy_effective_id": True}]])
def test_malformed_mapping_fails_before_any_write(legacy_case, assignments):
    with pytest.raises(HttpError) as error:
        migration_module().import_attendance_month_legacy(
            legacy_case.actor, assignments, dry_run=False
        )
    assert error.value.status_code == 422
    assert not models.AttendanceMonth.objects.exists()


def test_commands_default_to_read_only_and_need_explicit_apply_actor_and_mapping(
    legacy_case, tmp_path
):
    f = legacy_case
    output = StringIO()
    call_command("preflight_attendance_month", "--json", stdout=output)
    assert json.loads(output.getvalue())["unmapped_count"] == 1
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps([assignment(f)]), encoding="utf-8")
    output = StringIO()
    call_command(
        "import_attendance_month",
        "--mapping",
        str(path),
        "--actor-id",
        str(f.actor.pk),
        stdout=output,
    )
    assert json.loads(output.getvalue())["dry_run"] is True
    assert not models.AttendanceMonth.objects.exists()
    with pytest.raises(CommandError):
        call_command("import_attendance_month", "--mapping", str(path), "--apply")
    call_command(
        "import_attendance_month",
        "--mapping",
        str(path),
        "--actor-id",
        str(f.actor.pk),
        "--apply",
        stdout=StringIO(),
    )
    assert models.AttendanceLegacyMapping.objects.count() == 1
