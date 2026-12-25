from datetime import date

import pytest
from tests.granular_helpers import grant_operation

from modules.annotation import services
from modules.annotation.models import ProjectOutputError, ProjectOutputFact, ProjectOutputSyncJob
from modules.annotation.output_schemas import MetricDataIssue
from modules.annotation.tests.test_project_metrics import metrics_fixture as metrics_fixture
from modules.annotation.use_cases.output_normalization import display_text
from modules.annotation.use_cases.project_metric_numbers import rejected_number_issues

# Base returns text cells as segments and formula/lookup cells wrapped with their result type.
EMPLOYEE_SEGMENTS = [{"text": "MCE00001234", "type": "text"}]
NAME_FORMULA = {"type": 1, "value": [{"text": "张三", "type": "text"}]}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        (" MCE00001234 ", "MCE00001234"),
        (12, "12"),
        (12.0, "12"),
        (12.5, "12.5"),
        (EMPLOYEE_SEGMENTS, "MCE00001234"),
        ([{"text": "MCE", "type": "text"}, {"text": "00001234", "type": "text"}], "MCE00001234"),
        ({"type": 1, "value": EMPLOYEE_SEGMENTS}, "MCE00001234"),
        ({"type": 2, "value": [12]}, "12"),
        (["标注"], "标注"),
        (["标注", "质检"], "标注、质检"),
        ([{"id": "ou_1", "name": "张三"}], "张三"),
        ({"link": "https://example.com/a", "text": "说明"}, "说明"),
        ({"link_record_ids": ["rec1"]}, '{"link_record_ids": ["rec1"]}'),
    ],
)
def test_display_text_reads_base_cell_structures(value, expected):
    assert display_text(value) == expected


def test_display_text_truncates_after_unwrapping():
    assert display_text([{"text": "甲" * 200, "type": "text"}], 128) == "甲" * 128


def reject_synced_row(f, code, **raw_fields):
    f.sync([f.row()])
    fact = ProjectOutputFact.objects.get()
    rejected = f.job()
    ProjectOutputSyncJob.objects.filter(pk=rejected.pk).update(status="PARTIAL")
    ProjectOutputError.objects.create(
        job=rejected,
        row_index=0,
        source_record_key=fact.source_record_key,
        code=code,
        raw_fields={
            "日期": "2026-10-10",
            "工号": EMPLOYEE_SEGMENTS,
            "姓名": NAME_FORMULA,
            "人员类型": "内部",
            "工作类型": "标注",
            **raw_fields,
        },
    )


@pytest.mark.parametrize(
    ("code", "column", "source_value"),
    [
        ("person_not_found", "工号", "MCE00001234"),
        # No single source cell: the code stays in error_code, never in the source value.
        ("duplicate_business_key", "产出记录", ""),
    ],
)
def test_rejected_row_issue_shows_base_text_and_its_error_code(
    metrics_fixture, sync_fixture, code, column, source_value
):
    f = sync_fixture
    # New test files run in GRANULAR mode, where a PM reads their own project by scope.
    grant_operation(f.person, "annotation.view_project", "self")
    reject_synced_row(f, code)
    details = services.project_metric_data_issues(f.actor, f.project.pk, month="2026-10")
    assert details["count"] == 1
    item = details["items"][0]
    assert item["employee_no"] == "MCE00001234"
    assert item["person_name"] == "张三"
    assert item["column"] == column
    assert item["source_value"] == source_value
    assert item["reason"] == "REJECTED_ROW"
    assert MetricDataIssue.model_validate(item).error_code == code


def test_rejected_number_issue_shows_base_text(sync_fixture):
    f = sync_fixture
    reject_synced_row(f, "invalid_number", 产出量=[{"text": "12件", "type": "text"}])
    issues = rejected_number_issues(
        f.project, f.config.logical_source_id, date(2026, 10, 1), date(2026, 10, 31)
    )
    assert [
        (
            item["employee_no"],
            item["person_name"],
            item["column"],
            item["source_value"],
            item["reason"],
            item["error_code"],
        )
        for item in issues
    ] == [("MCE00001234", "张三", "产出量", "12件", "REJECTED_NUMBER", "invalid_number")]
