from dataclasses import replace

import pytest

from modules.annotation import models, services
from modules.integration import services as integration

from .test_attendance_batches import batch_fixture as _batch_fixture
from .test_monthly_attendance import attendance_fixture as _attendance_fixture

batch_fixture = _batch_fixture
attendance_fixture = _attendance_fixture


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
def test_zero_valid_batch_is_failed(batch_fixture, kind):
    f = batch_fixture
    rows = (
        ()
        if kind == "empty"
        else ((f.raw(employee="UNKNOWN"),) if kind == "unknown" else (f.raw(), f.raw(source_row=9)))
    )
    f.source[0] = replace(f.source[0], rows=rows)
    b = f.create()
    assert b["read_status"] == "FAILED"
    assert b["error_code"] == "no_valid_rows"
    assert not models.EffectiveMonthlyAttendance.objects.exists()


def test_missing_headers_preserve_specific_columns(batch_fixture, monkeypatch):
    f = batch_fixture

    def failed(*args):
        raise integration.ProjectTableSourceError("invalid_headers", missing_columns=["备注"])

    monkeypatch.setattr(integration, "read_attendance_sheet_source", failed)
    b = f.create()
    assert b["read_status"] == "FAILED"
    assert models.AttendanceBatch.objects.get(pk=b["id"]).missing_columns == ["备注"]


def test_roster_contains_current_effective_values(attendance_fixture):
    f = attendance_fixture
    f.submit_effective("2026-09", "E1", "ANNOTATOR", "21")
    roster = services.monthly_attendance_roster(f.actor, f.project.pk, "2026-09")
    item = next(i for i in roster["items"] if i["employee_no"] == "E1")
    assert item["effective_values"]["ANNOTATOR"]["wage_days"] == "21"


def test_reread_keeps_old_preview_and_fetches_latest(batch_fixture):
    f = batch_fixture
    before = f.create()
    f.source[0] = replace(f.source[0], rows=(f.raw(**{"工资天数": "19"}),), revision="803")
    new = services.preview_attendance_batch(
        f.actor, before["id"], {"version": before["version"], "refresh_source": True}
    )
    assert new["id"] != before["id"]
    assert new["read_status"] == "QUEUED"
    assert models.AttendanceBatch.objects.get(pk=before["id"]).read_status == "SUPERSEDED"
    services.read_attendance_batch(new["id"])
    row = models.AttendanceBatchRow.objects.get(batch_id=new["id"])
    assert row.candidate["values"]["wage_days"] == "19"
    assert models.AttendanceBatchRow.objects.filter(batch_id=before["id"]).count() == 2
    assert not models.EffectiveMonthlyAttendance.objects.exists()


def test_unmatched_name_is_not_projected_as_erp_name(batch_fixture):
    f = batch_fixture
    f.source[0] = replace(f.source[0], rows=(f.raw(employee="UNKNOWN"),))
    b = f.create()
    detail = services.attendance_batch_rows(f.actor, b["id"], {})
    assert detail["items"][0]["name"] == ""
    assert detail["items"][0]["source_name"] == "UNKNOWN"


def test_return_audit_keeps_reason(attendance_fixture):
    from datetime import datetime

    from modules.audit.models import BusinessOperation

    from .test_attendance_reviews import review, reviewer

    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=f.clock[0].tzinfo)
    submission = f.submit()
    review(reviewer(), submission, "RETURN", "请核对出勤天数")
    audit = BusinessOperation.objects.filter(
        action="monthly_attendance.review", object_id=submission["id"]
    ).latest("pk")
    assert audit.reason == "请核对出勤天数"


def test_missing_column_adapter_reports_original_name():
    from modules.integration.attendance_headers import parse_attendance_values
    from modules.integration.dto.project_tables import ATTENDANCE_SOURCE_COLUMNS

    headers = [c for c in ATTENDANCE_SOURCE_COLUMNS if c != "备注"]
    with pytest.raises(integration.ProjectTableSourceError) as caught:
        parse_attendance_values([[], [], headers])
    assert caught.value.missing_columns == ("备注",)
