from datetime import UTC
from decimal import Decimal

import pytest
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.annotation.use_cases import output_sources
from modules.integration.dto.project_tables import (
    OUTPUT_COLUMNS,
    ProjectTableRow,
    ProjectTableSnapshot,
)


def test_sync_public_service_exists():
    assert callable(getattr(services, "execute_output_sync", None))


def test_header_offset_and_blank_rows_preserve_fact_identity_and_error_row(sync_fixture):
    from modules.integration.use_cases.project_tables import _snapshot

    f = sync_fixture
    good = f.row()
    headers = list(OUTPUT_COLUMNS)
    first = _snapshot([headers, [good.values.get(key) for key in headers]], "SOURCE")
    assert f.sync(first.rows, headers=headers).status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    revisions = models.ProjectOutputRevision.objects.count()
    shifted = _snapshot(
        [["说明"], [], headers, [], [good.values.get(key) for key in headers]], "SOURCE"
    )
    job = f.sync(shifted.rows, headers=headers)
    assert job.updated_count == job.deleted_count == 0
    assert models.ProjectOutputFact.objects.get().pk == fact.pk
    assert models.ProjectOutputRevision.objects.count() == revisions
    bad = f.row(产出量="invalid")
    shifted = _snapshot(
        [["说明"], [], headers, [], [bad.values.get(key) for key in headers]], "SOURCE"
    )
    job = f.sync(shifted.rows, headers=headers)
    assert job.row_errors.get().row_index == 5
    assert models.ProjectOutputFact.objects.get().pk == fact.pk


@pytest.mark.parametrize("value", [46305, 46305.75, "46305", "46305.75", Decimal("46305")])
def test_sheet_serial_date_imports_fact_inside_requested_window(sync_fixture, value):
    f = sync_fixture
    job = f.sync([f.row(日期=value)])
    assert job.status == "SUCCEEDED" and job.processed_count == 1
    assert job.updated_count == 1
    assert models.ProjectOutputFact.objects.get().work_date.isoformat() == "2026-10-10"


def test_sheet_serial_date_keeps_invalid_row_in_requested_error_window(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(日期=46305, 产出量="bad")])
    assert job.status == "FAILED" and job.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "invalid_number"


def test_detail_row_requires_positive_attendance_hours(sync_fixture):
    f = sync_fixture

    job = f.sync([f.row(出勤工时="")])

    assert job.status == "FAILED" and job.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "missing_attendance_hours"


@pytest.mark.parametrize("value", ["0", "-1"])
def test_detail_row_rejects_non_positive_attendance_hours(sync_fixture, value):
    f = sync_fixture

    job = f.sync([f.row(出勤工时=value)])

    assert job.status == "FAILED" and job.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "non_positive_attendance_hours"


def test_detail_row_requires_non_empty_name(sync_fixture):
    f = sync_fixture

    job = f.sync([f.row(姓名="")])

    assert job.status == "FAILED" and job.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "missing_person_name"


def test_detail_row_requires_document_work_type(sync_fixture):
    f = sync_fixture

    job = f.sync([f.row(工作类型="未配置类型", 出勤工时="8")])

    assert job.status == "FAILED" and job.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "invalid_work_type"


def test_sync_accepts_all_standard_work_types(sync_fixture):
    f = sync_fixture
    standard = {
        "标注",
        "质检",
        "试标",
        "培训",
        "返修",
        "项目经理",
        "项目助理",
        "有产值质检",
        "检查",
        "管理",
        "爬坡",
        "内部质检",
    }
    job = f.sync([f.row(工作类型=work) for work in sorted(standard)])
    assert job.status == "SUCCEEDED"
    assert set(models.ProjectOutputFact.objects.values_list("work_type", flat=True)) == standard


def test_sync_rejects_short_work_types_and_suggests_the_full_names(sync_fixture):
    f = sync_fixture
    job = f.sync(
        [
            f.row(工作类型="项目经理"),
            f.row(工作类型="项目助理"),
            f.row(工作类型="经理"),
            f.row(工作类型="助理"),
        ]
    )
    assert job.status == "PARTIAL"
    assert job.error_count == job.updated_count == 2
    assert set(models.ProjectOutputFact.objects.values_list("work_type", flat=True)) == {
        "项目经理",
        "项目助理",
    }
    detail = services.output_job_detail(f.actor, job.pk, {"field": "工作类型"})
    issues = [issue for error in detail["errors"] for issue in error["issues"]]
    assert {issue["source_value"]: issue["expected"] for issue in issues} == {
        "经理": "项目经理",
        "助理": "项目助理",
    }
    for issue in issues:
        assert issue["code"] == "invalid_work_type"
        assert issue["expected"] in issue["advice"]


def test_sync_accepts_corrected_work_types_after_rejection(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(工作类型=["助理"]), f.row(工作类型=[{"text": " 经理 "}])])
    assert job.status == "FAILED"
    assert not models.ProjectOutputFact.objects.exists()
    assert {error.diagnostic_detail["issues"][0]["expected"] for error in job.row_errors.all()} == {
        "项目助理",
        "项目经理",
    }
    corrected = f.sync([f.row(工作类型=["项目助理"]), f.row(工作类型=[{"text": "项目经理"}])])
    assert corrected.status == "SUCCEEDED"
    assert models.ProjectOutputFact.objects.count() == 2


def test_sheet_serial_and_iso_dates_share_duplicate_business_identity(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(日期=46305), f.row(日期="2026-10-10")])
    assert job.status == "FAILED" and job.error_count == 2
    assert not models.ProjectOutputFact.objects.exists()
    assert set(job.row_errors.values_list("code", flat=True)) == {"duplicate_business_key"}


@pytest.mark.parametrize("value", [0, -1, "NaN", "Infinity", 1e30])
def test_invalid_sheet_serial_dates_are_reported(sync_fixture, value):
    f = sync_fixture
    job = f.sync([f.row(日期=value)])
    assert job.status == "FAILED" and job.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "invalid_date"


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_nonfinite_sheet_serial_date_is_rejected(value):
    from modules.annotation.use_cases.output_normalization import RowError, work_date

    with pytest.raises(RowError, match="invalid_date"):
        work_date(value, source_kind="SHEETS")


@pytest.mark.parametrize("value,want", [(0, "1970-01-01"), (1791572400000, "2026-10-10")])
def test_base_numeric_dates_remain_millisecond_timestamps(value, want):
    from modules.annotation.use_cases.output_normalization import work_date

    assert work_date(value, source_kind="BASE").isoformat() == want


@pytest.mark.parametrize("value", ["2026/10/10", "2026.10.10", "2026-10-10 12:30:00"])
def test_unambiguous_year_first_formatted_source_dates(sync_fixture, value):
    f = sync_fixture
    assert f.sync([f.row(日期=value)]).status == "SUCCEEDED"


def test_aware_datetime_date_uses_shanghai(sync_fixture):
    from datetime import datetime

    f = sync_fixture
    f.sync([f.row(日期=datetime(2026, 10, 9, 18, tzinfo=UTC))])
    assert models.ProjectOutputFact.objects.get().work_date.isoformat() == "2026-10-10"


@pytest.mark.parametrize("value", ["10/09/2026", "09/10/2026", "10/9/26"])
def test_ambiguous_locale_date_is_not_guessed(sync_fixture, value):
    f = sync_fixture
    j = f.sync([f.row(日期=value)])
    assert j.error_count == 1


def test_replay_is_idempotent_and_decimal(sync_fixture):
    f = sync_fixture
    first = f.sync([f.row(产出量="10.1234")])
    assert first.status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    assert fact.output_quantity == Decimal("10.1234")
    revision_count = models.ProjectOutputRevision.objects.count()
    second = f.sync([f.row(产出量="10.1234")])
    assert second.updated_count == 0
    assert models.ProjectOutputFact.objects.count() == 1
    assert models.ProjectOutputRevision.objects.count() == revision_count
    assert services.execute_output_sync(second.pk)["updated_count"] == 0


def test_missing_quantity_column_preserves_evidence_but_present_blank_resets_it(sync_fixture):
    f = sync_fixture
    f.sync([f.row(有效产出量="8")])
    missing = [column for column in OUTPUT_COLUMNS if column != "有效产出量"]
    job = f.sync([f.row(产出量="12")], headers=missing)
    assert job.status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    assert fact.output_quantity == 12
    assert fact.effective_quantity is None
    assert "有效产出量" in fact.missing_columns
    assert fact.normalized_fields["有效产出量"] == "8"
    f.sync([f.row(有效产出量="")])
    fact.refresh_from_db()
    assert fact.effective_quantity == fact.output_quantity
    assert fact.normalized_fields["有效产出量"] == "0"
    assert "有效产出量" not in fact.missing_columns


def test_external_name_key_never_creates_hr_person(sync_fixture):
    from modules.hr.models import Person

    f = sync_fixture
    count = Person.objects.count()
    f.sync([f.row(工号="", 姓名="  外部甲  ", 人员类型="外部")])
    fact = models.ProjectOutputFact.objects.get()
    assert fact.person_id is None and fact.person_name == "外部甲"
    assert Person.objects.count() == count
    assert services.output_person_records(f.actor, f.project.pk, fact.person_key, {})["count"] == 1


@pytest.mark.parametrize(
    "extra,code",
    [
        ({"日期": "wrong"}, "invalid_date"),
        ({"产出量": "NaN"}, "invalid_number"),
        ({"产出量": "bad"}, "invalid_number"),
        ({"工号": "unknown"}, "person_not_found"),
        ({"工号": "", "人员类型": "内部"}, "unidentified_person"),
    ],
)
def test_invalid_rows_are_isolated(sync_fixture, extra, code):
    f = sync_fixture
    j = f.sync([f.row(**extra)])
    assert j.status == "FAILED" and j.error_count == 1
    assert models.ProjectOutputFact.objects.count() == 0
    assert models.ProjectOutputError.objects.get().code == code


def test_duplicate_business_keys_all_isolated_even_base_ids(sync_fixture):
    f = sync_fixture
    j = f.sync([ProjectTableRow("r1", f.row().values), ProjectTableRow("r2", f.row().values)])
    assert j.error_count == 2
    assert not models.ProjectOutputFact.objects.exists()


def test_partial_snapshot_never_mutates_saved_facts(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    j = f.sync([f.row(产出量="99")], complete=False)
    assert j.status == "FAILED"
    assert models.ProjectOutputFact.objects.get().output_quantity == Decimal("10")


def test_outdated_queued_job_canceled_without_read(sync_fixture, monkeypatch):
    f = sync_fixture
    j = f.job()
    models.ProjectOutputConfiguration.objects.filter(pk=f.config.pk).update(version=2)
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: pytest.fail("stale IO"),
    )
    services.execute_output_sync(j.pk)
    j.refresh_from_db()
    assert j.status == "CANCELED"


def test_permission_loss_during_read_preserves_facts(sync_fixture, monkeypatch):
    from django.core.exceptions import PermissionDenied

    f = sync_fixture
    original = output_sources.integration.read_project_table_source

    def read(*a, **kw):
        f.actor.is_active = False
        f.actor.save(update_fields=["is_active"])
        return ProjectTableSnapshot(tuple(OUTPUT_COLUMNS), (f.row(),), True, "SOURCE", ())

    monkeypatch.setattr(output_sources.integration, "read_project_table_source", read)
    j = f.job()
    services.execute_output_sync(j.pk)
    j.refresh_from_db()
    assert j.status == "FAILED" and j.error_code == "permission_denied"
    assert not models.ProjectOutputFact.objects.exists()
    with pytest.raises(PermissionDenied):
        services.output_person_records(f.actor, f.project.pk, "any", {})
    monkeypatch.setattr(output_sources.integration, "read_project_table_source", original)


def test_explicit_project_summary_is_separate_and_not_double_counted(sync_fixture):
    f = sync_fixture
    j = f.sync([f.row(), f.row(工号="", 姓名="", 人员类型="项目汇总", 产出量="15")])
    assert j.error_count == 0
    assert models.ProjectOutputFact.objects.filter(record_kind="SUMMARY").count() == 1
    assert (
        services.output_summary(f.actor, f.project.pk, {})["totals"]["output_quantity"]
        == "15.000000"
    )
    with pytest.raises(HttpError, match="无法定位人员"):
        services.output_person_records(f.actor, f.project.pk, "", {})


def test_subproject_identifier_must_belong_to_project(sync_fixture):
    f = sync_fixture
    j = f.sync([f.row(子项目标识="unknown")])
    assert j.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "subproject_mismatch"


def test_noncanonical_fields_do_not_become_fact_payload(sync_fixture):
    f = sync_fixture
    f.sync([f.row(未确认字段="ignored")])
    assert "未确认字段" not in models.ProjectOutputFact.objects.get().normalized_fields
    assert "未确认字段" not in models.ProjectOutputFact.objects.get().raw_fields


def test_unknown_fields_are_not_persisted_in_errors(sync_fixture):
    f = sync_fixture
    f.sync([f.row(日期="bad", 无关敏感字段="private")])
    assert "无关敏感字段" not in models.ProjectOutputError.objects.get().raw_fields


def test_external_unknown_employee_uses_project_name_identity(sync_fixture):
    f = sync_fixture
    j = f.sync([f.row(工号="external-unknown", 人员类型="外部", 姓名=" 外部乙 ")])
    assert j.status == "SUCCEEDED"
    row = models.ProjectOutputFact.objects.get()
    assert (
        row.person_id is None
        and row.employee_no == "external-unknown"
        and row.person_name == "外部乙"
    )


def test_existing_internal_identity_cannot_be_reclassified_external(sync_fixture):
    f = sync_fixture
    j = f.sync([f.row(人员类型="外部")])
    assert j.status == "FAILED"
    assert models.ProjectOutputError.objects.get().code == "identity_type_conflict"


@pytest.mark.parametrize("value", [True, "Infinity", "1.0000001", "1000000000000000000"])
def test_unrepresentable_numbers_are_row_errors(sync_fixture, value):
    f = sync_fixture
    j = f.sync([f.row(产出量=value)])
    assert j.status == "FAILED" and j.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "invalid_number"


def test_unchanged_replay_advances_observation_to_protect_late_old_job(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    j = f.sync([f.row()])
    assert models.ProjectOutputFact.objects.get().last_job_id == j.pk


def test_historical_invalid_rows_are_not_persisted_by_recent_job(sync_fixture):
    f = sync_fixture
    j = f.sync([f.row(), f.row(日期="2026-09-01", 产出量="bad")])
    assert j.status == "SUCCEEDED" and j.processed_count == 1 and j.error_count == 0
    assert not models.ProjectOutputError.objects.exists()
    assert models.ProjectOutputFact.objects.count() == 1
    assert j.deletion_status == "PENDING_VERIFICATION"


@pytest.mark.parametrize("source_kind", ["SHEETS", "BASE"])
@pytest.mark.parametrize("bad_first", [False, True])
@pytest.mark.parametrize("existing", [False, True])
def test_identifiable_invalid_duplicate_isolates_both_and_preserves_old_fact(
    sync_fixture, monkeypatch, source_kind, bad_first, existing
):
    from modules.integration import services as integration

    f = sync_fixture
    if source_kind == "BASE":
        f.config.locator = dict(
            kind="BASE", document_id="base1", table_id="table1", view_id="view1"
        )
        f.config.save()
        monkeypatch.setattr(
            integration,
            "verify_project_table_records",
            lambda *a: integration.ProjectTableDeletionEvidence((), ()),
        )
    if existing:
        f.sync([integration.ProjectTableRow("r1", f.row(产出量="5").values)])
    rows = [
        integration.ProjectTableRow("r1", f.row().values),
        integration.ProjectTableRow("r2", f.row(产出量="bad").values),
    ]
    j = f.sync(list(reversed(rows)) if bad_first else rows)
    assert j.error_count == 2 and j.updated_count == 0 and j.status == "FAILED"
    assert set(models.ProjectOutputError.objects.filter(job=j).values_list("code", flat=True)) == {
        "duplicate_business_key"
    }
    if existing:
        assert models.ProjectOutputFact.objects.get().output_quantity == Decimal("5")
    else:
        assert not models.ProjectOutputFact.objects.exists()


def test_duplicate_with_invalid_optional_field_isolates_both(sync_fixture):
    f = sync_fixture
    j = f.sync([f.row(), f.row(确认状态={"invalid": True})])
    assert j.error_count == 2 and not models.ProjectOutputFact.objects.exists()


def test_child_code_and_pk_are_duplicate_business_identity(sync_fixture):
    f = sync_fixture
    child = models.Project.objects.create(
        project_code="CHILD", project_name="Child", parent=f.project, customer=f.project.customer
    )
    j = f.sync([f.row(子项目标识=child.project_code), f.row(子项目标识=str(child.pk))])
    assert j.error_count == 2 and not models.ProjectOutputFact.objects.exists()


def test_child_summary_code_covers_detail_with_pk(sync_fixture):
    f = sync_fixture
    child = models.Project.objects.create(
        project_code="CHILD", project_name="Child", parent=f.project, customer=f.project.customer
    )
    f.sync(
        [
            f.row(
                子项目标识=child.project_code, 工号="", 姓名="", 人员类型="项目汇总", 产出量="15"
            ),
            f.row(子项目标识=str(child.pk)),
        ]
    )
    assert (
        services.output_summary(f.actor, f.project.pk, {})["totals"]["output_quantity"]
        == "15.000000"
    )


def test_child_identifier_spelling_change_replays_same_fact(sync_fixture):
    f = sync_fixture
    child = models.Project.objects.create(
        project_code="CHILD", project_name="Child", parent=f.project, customer=f.project.customer
    )
    f.sync([f.row(子项目标识=child.project_code)])
    original = models.ProjectOutputFact.objects.get()
    f.sync([f.row(子项目标识=str(child.pk))])
    fact = models.ProjectOutputFact.objects.get()
    assert fact.pk == original.pk
    assert models.ProjectOutputRevision.objects.count() == 1
    assert fact.subproject_identifier == str(child.pk)
    assert fact.raw_fields["子项目标识"] == str(child.pk)


def test_ambiguous_child_code_and_pk_is_row_error(sync_fixture):
    f = sync_fixture
    child = models.Project.objects.create(
        project_code="CHILD", project_name="Child", parent=f.project, customer=f.project.customer
    )
    models.Project.objects.create(
        project_code=str(child.pk),
        project_name="Other",
        parent=f.project,
        customer=f.project.customer,
    )
    j = f.sync([f.row(子项目标识=str(child.pk))])
    assert j.error_count == 1
    assert models.ProjectOutputError.objects.get().code == "ambiguous_subproject"


def test_project_summary_covers_child_detail_without_double_count(sync_fixture):
    f = sync_fixture
    child = models.Project.objects.create(
        project_code="CHILD", project_name="Child", parent=f.project, customer=f.project.customer
    )
    f.sync(
        [
            f.row(工号="", 姓名="", 人员类型="项目汇总", 工作类型="", 产出量="15"),
            f.row(子项目标识=child.project_code),
        ]
    )
    assert (
        services.output_summary(f.actor, f.project.pk, {})["totals"]["output_quantity"]
        == "15.000000"
    )


def test_project_summary_uses_current_source_only(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    models.ProjectOutputConfiguration.objects.filter(pk=f.config.pk).update(
        logical_source_id="replacement"
    )
    assert services.output_summary(f.actor, f.project.pk, {})["totals"] == {}


def test_legacy_capabilities_expose_output_entry_without_config_grant(sync_fixture):
    from modules.annotation.use_cases.access import capabilities

    f = sync_fixture
    assert capabilities(f.actor)["operations"]["annotation.sync_project_output"]


def test_output_project_projection_hides_source_locator(sync_fixture):
    f = sync_fixture
    row = services.output_projects(f.actor, {})["items"][0]
    assert row["can_sync"]
    assert "table_url" not in row and "file_id" not in row
