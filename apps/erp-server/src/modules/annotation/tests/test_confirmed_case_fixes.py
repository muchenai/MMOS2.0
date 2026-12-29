from datetime import datetime
from uuid import uuid4

import pytest
from tests.granular_helpers import create_ready_actor
from tests.test_attendance231_changes import month_case as _month_case

from modules.annotation import models, services
from modules.approval.models import ApprovalAction
from modules.integration import services as integration

month_case = _month_case


def test_disabled_source_keeps_saved_binding(output_fixture):
    f = output_fixture
    f.configure()
    before = models.ProjectOutputConfiguration.objects.get(project=f.project)
    identity = (before.table_url, before.locator, before.field_mapping, before.present_columns)
    services.save_output_source(f.actor, f.project.pk, {"version": before.version, "table_url": ""})
    before.refresh_from_db()
    assert (
        before.table_url,
        before.locator,
        before.field_mapping,
        before.present_columns,
    ) == identity
    assert before.source_status == "DISABLED"


@pytest.mark.parametrize("kind", ["empty", "unknown", "duplicate"])
def test_invalid_month_source_never_replaces_effective_attendance(month_case, kind):
    f = month_case
    f.confirm(f.submit())
    if kind == "empty":
        f.raw.clear()
    elif kind == "unknown":
        f.raw[0].update(employee_no="UNKNOWN", name="源表人员")
    else:
        f.raw.append(dict(f.raw[0]))
    failed = f.submit()
    error = "duplicate_employee" if kind == "duplicate" else "no_valid_rows"
    assert (failed["status"], failed["error_code"]) == ("FAILED", error)
    assert models.AttendanceMonthEffective.objects.get().values["attendance_days"] == "5"
    if kind == "unknown":
        row = failed["rows"][0]
        assert row["person_id"] is None and "unknown_employee_no" in row["errors"]
        assert row["raw_values"]["name"] == "源表人员"


def test_rejected_month_records_reason_but_does_not_publish(month_case, settings):
    f = month_case
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    pending = f.confirm(f.submit())
    reviewer, _ = create_ready_actor(settings, suffix="month-rejection-audit")
    reviewer.is_superuser = True
    reviewer.save(update_fields=["is_superuser"])
    returned = services.review_attendance_month_change(
        reviewer,
        pending["id"],
        {
            "decision": "RETURN",
            "version": pending["version"],
            "reason": "请核对出勤天数",
            "idempotency_key": str(uuid4()),
        },
    )
    assert returned["status"] == "REJECTED"
    assert returned["review_reason"] == "请核对出勤天数"
    assert (
        ApprovalAction.objects.get(
            instance__approval_type="PM_MONTH_ATTENDANCE",
            instance__object_id=pending["id"],
            actor=reviewer,
            decision="RETURN",
        ).reason
        == "请核对出勤天数"
    )
    assert not models.AttendanceMonthEffective.objects.exists()


def test_missing_column_adapter_reports_original_name():
    from modules.integration.attendance_headers import parse_attendance_values
    from modules.integration.dto.project_tables import ATTENDANCE_SOURCE_COLUMNS

    headers = [c for c in ATTENDANCE_SOURCE_COLUMNS if c != "备注"]
    with pytest.raises(integration.ProjectTableSourceError) as caught:
        parse_attendance_values([[], [], headers])
    assert caught.value.missing_columns == ("备注",)
