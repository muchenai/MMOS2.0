from dataclasses import replace

from modules.annotation import models, services
from modules.annotation.use_cases.output_diagnostics import row_diagnostics
from modules.integration.dto.project_tables import ProjectTableRow


def test_multiple_issues_keep_row_count_and_actual_sheet_location(sync_fixture):
    f = sync_fixture
    bad = replace(f.row(日期="bad", 产出量="oops", 有效产出量="invalid"), source_row=19)
    job = f.sync([bad, f.row()])
    assert job.status == "PARTIAL"
    assert job.error_count == 1
    detail = services.output_job_detail(f.actor, job.pk, {})
    assert detail["diagnostics"]["source_row_count"] == 2
    assert detail["diagnostics"]["accepted_row_count"] == 1
    assert detail["diagnostics"]["failed_row_count"] == 1
    assert detail["diagnostics"]["issue_count"] == 3
    error = detail["errors"][0]
    assert error["source_row"] == 19
    assert error["location_kind"] == "SHEET_ROW"
    assert error["source_record_id"] == ""
    assert {item["field"] for item in error["issues"]} == {"日期", "产出量", "有效产出量"}
    assert all(item["expected"] and item["advice"] for item in error["issues"])


def test_base_location_does_not_expose_index_as_sheet_row():
    row = ProjectTableRow("rec123", {"日期": "bad"}, source_row=3)
    detail = row_diagnostics(row, "invalid_date", "BASE")
    assert detail["source_row"] is None
    assert detail["source_record_id"] == "rec123"
    assert detail["location_kind"] == "BASE_RECORD"


def test_shared_table_skips_other_project_even_with_invalid_fields(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(), f.row(项目名称="其他项目", 日期="bad", 产出量="bad")])
    assert job.status == "SUCCEEDED"
    assert job.diagnostics["candidate_row_count"] == 1
    assert job.diagnostics["skipped_row_count"] == 1
    assert job.diagnostics["skip_reasons"] == [{"code": "other_project", "count": 1}]
    assert job.diagnostics["issue_count"] == 0


def test_no_matching_project_preserves_known_counts(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(项目名称="其他项目")])
    assert job.error_code == "project_name_not_found"
    assert job.diagnostics["source_row_count"] == 1
    assert job.diagnostics["candidate_row_count"] == 0
    assert job.diagnostics["skipped_row_count"] == 1
    detail = services.output_job_detail(f.actor, job.pk, {})
    assert f.project.project_name in detail["job"]["error_message"]


def test_error_field_filter_and_row_pagination(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(日期="bad"), f.row(产出量="bad"), f.row(有效产出量="bad")])
    detail = services.output_job_detail(f.actor, job.pk, {"category": "number", "field": "产出量"})
    assert detail["error_count"] == 1
    assert any(item["field"] == "产出量" for item in detail["errors"][0]["issues"])
    assert detail["diagnostics"]["failed_row_count"] == 3
    assert (
        services.output_job_detail(f.actor, job.pk, {"offset": 1, "limit": 1})["error_count"] == 3
    )


def test_legacy_error_has_no_guessed_location_or_counts(sync_fixture):
    f = sync_fixture
    job = f.job()
    models.ProjectOutputError.objects.create(
        job=job, row_index=4, code="invalid_number", raw_fields={"产出量": "bad"}
    )
    detail = services.output_job_detail(f.actor, job.pk, {})
    assert detail["diagnostics"]["evidence_status"] == "LEGACY"
    assert detail["diagnostics"]["source_row_count"] is None
    assert detail["errors"][0]["source_row"] is None
    assert detail["errors"][0]["issues"][0]["field"] == ""


def test_optional_blank_numeric_keeps_existing_acceptance(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(产出量="", 有效产出量=None)])
    assert job.status == "SUCCEEDED"
    assert job.diagnostics["issue_count"] == 0
    assert job.diagnostics["accepted_row_count"] == 1


def test_source_failure_has_unknown_counts(sync_fixture, monkeypatch):
    from modules.annotation.use_cases import output_sources
    from modules.integration import services as integration

    f = sync_fixture
    job = f.job()

    def denied(*args, **kwargs):
        raise integration.ProjectTableSourceError("source_permission_denied")

    monkeypatch.setattr(output_sources.integration, "read_project_table_source", denied)
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.error_code == "source_permission_denied"
    assert job.diagnostics["evidence_status"] == "NOT_READ"
    assert job.diagnostics["source_row_count"] is None
    assert job.diagnostics["failed_row_count"] is None


def test_invalid_identity_outside_window_is_counted_as_skipped(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(), f.row(项目名称=None, 日期="2025-01-01")])
    assert job.diagnostics["source_row_count"] == 2
    assert job.diagnostics["candidate_row_count"] == 1
    assert job.diagnostics["skipped_row_count"] == 1
    assert job.diagnostics["failed_row_count"] == 0


def test_text_diagnostics_identify_column_without_unmapped_values():
    row = ProjectTableRow(
        "", {"日期": "2026-10-10", "确认状态": "x" * 33, "私密未知列": {"secret": "hidden"}}
    )
    detail = row_diagnostics(row, "text_too_long", "SHEETS")
    assert detail["issues"] == [
        {
            "code": "text_too_long",
            "category": "text",
            "field": "确认状态",
            "source_value": "x" * 33,
            "expected": "不超过 32 个字符",
            "advice": "缩短对应字段文本",
        }
    ]


def test_all_safe_source_errors_have_specific_messages():
    from types import SimpleNamespace

    from modules.annotation.use_cases.output_diagnostics import job_error_message
    from modules.annotation.use_cases.output_sync import SAFE_SOURCE_ERRORS

    for code in SAFE_SOURCE_ERRORS:
        job = SimpleNamespace(
            error_code=code, schema_attempts=[], project=SimpleNamespace(project_name="项目")
        )
        assert job_error_message(job) != "同步未完成，请依据错误代码核对来源或联系管理员", code


def test_date_and_text_issues_are_collected_independently():
    row = ProjectTableRow("", {"日期": "bad", "工号": "e" * 65, "确认状态": {"invalid": "object"}})
    detail = row_diagnostics(row, "invalid_date", "SHEETS")
    assert {(item["code"], item["field"]) for item in detail["issues"]} == {
        ("invalid_date", "日期"),
        ("text_too_long", "工号"),
        ("invalid_text", "确认状态"),
    }
