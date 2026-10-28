"""Known subtotals must never masquerade as complete financial aggregates."""

from datetime import date, timedelta
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest

from modules.annotation.use_cases.operations import sources
from modules.annotation.use_cases.operations.aggregation import OutputInput

START = date(2026, 10, 23)


def calculation(
    monkeypatch,
    *,
    rows=None,
    subsidy=None,
    extra_cost=None,
    issues=(),
    checked=None,
    unit_price=D(20),
    coverage_context=None,
):
    rows = (
        rows
        if rows is not None
        else [
            OutputInput(
                1,
                START,
                "internal",
                name="甲",
                work_type="有产值质检",
                role="AI训练师",
                attendance_hours=D(8),
                settlement_hours=D(6),
                hourly_cost=D(20),
            ),
            OutputInput(
                2,
                START + timedelta(days=1),
                "internal",
                name="乙",
                work_type="标注",
                role="AI训练师",
                attendance_hours=None,
                settlement_hours=None,
                hourly_cost=D(20),
            ),
        ]
    )
    report = NS(
        pk=None,
        project=NS(pk=60, project_name="测试", parent_id=None, pm_id=None, mentor_pm_id=None),
        week_start=START,
        first_submitted_at=None,
        checked_quantity=checked,
        subsidy=subsidy,
        extra_cost=extra_cost,
        desired_version=0,
    )
    source = dict(
        inputs=rows,
        facts=[NS(pk=r.source_id, employee_no=str(r.source_id), last_job_id=17) for r in rows],
        quote=NS(pricing_method="包时", unit_price=unit_price),
        monthly=None,
        first_month=None,
        issues=issues,
        price_issues=[],
        warnings=(),
        config=NS(table_url="https://example.com/source"),
        latest_job=NS(pk=17, status="PARTIAL"),
        calendar={"days": {START + timedelta(days=i): True for i in range(7)}},
        snapshot={
            "cutoff": "2026-10-28",
            "role_costs": {"AI训练师:2026-10": [date(2026, 8, 1), "permitted-cost-fingerprint"]},
        },
        coverage_context=coverage_context,
    )
    monkeypatch.setattr(sources, "load_report_sources", lambda _: source)
    return sources.calculate_report(report, include_calculation_rows=True)


def metric(result, key):
    return next(m for m in result["calculation_detail"]["metrics"] if m["key"] == key)


def test_partial_known_subtotals_have_counts_and_strict_totals(monkeypatch):
    result = calculation(monkeypatch)
    assert result["automatic_quantity"] is None
    assert result["output_value"] is None
    assert result["total_cost"] is None
    assert result["profit"] is None
    assert result["calculation_detail"]["status"] == "PARTIAL"
    assert metric(result, "automatic_quantity")["subtotal"] == "6"
    assert metric(result, "internal_cost")["subtotal"] == "160"
    assert metric(result, "internal_cost")["known_count"] == 1
    assert metric(result, "internal_cost")["missing_count"] == 1
    assert metric(result, "cost")["missing_count"] == 3
    assert metric(result, "profit")["subtotal"] is None
    missing = next(
        i for i in result["calculation_detail"]["issues"] if i["code"] == "missing:attendance_hours"
    )
    assert missing["count"] == 1
    assert missing["source_ids"] == [2]
    assert missing["dates"] == ["2026-10-24"]
    assert result["calculation_detail"]["rows"][0]["cost"] == "160"
    assert result["calculation_detail"]["rows"][1]["cost"] is None
    assert result["calculation_detail"]["rows"][0]["cost_effective_month"] == "2026-08"


def test_empty_verified_categories_are_zero_but_manual_fees_require_confirmation(monkeypatch):
    result = calculation(monkeypatch, rows=[], subsidy="0", extra_cost="0")
    assert result["total_cost"] == "0"
    assert metric(result, "internal_cost")["complete"] is True
    assert metric(result, "external_cost")["value"] == "0"
    assert result["calculation_detail"]["status"] == "COMPLETE"
    unconfirmed = calculation(monkeypatch, rows=[])
    assert unconfirmed["total_cost"] is None
    assert metric(unconfirmed, "cost")["subtotal"] == "0"
    assert metric(unconfirmed, "cost")["missing_count"] == 2


def test_unverified_coverage_cannot_claim_empty_category_is_zero(monkeypatch):
    result = calculation(
        monkeypatch,
        rows=[],
        subsidy="0",
        extra_cost="0",
        issues=("incomplete:output_date_coverage",),
    )
    assert metric(result, "internal_cost")["value"] is None
    assert metric(result, "internal_cost")["subtotal"] is None
    assert result["calculation_detail"]["status"] == "UNAVAILABLE"


@pytest.mark.parametrize(
    "error_date,blocked", [("2026-10-20", False), ("2026-10-24", True), ("坏日期", True)]
)
def test_partial_coverage_only_ignores_proven_outside_week_errors(error_date, blocked):
    job = NS(status="PARTIAL", error_count=1, frozen_source={"locator": {"kind": "SHEETS"}})
    error = NS(raw_fields={"日期": error_date, "姓名": "甲"})
    assert sources.job_blocks_date(job, [error], START + timedelta(days=1)) is blocked


def test_historical_note_error_cannot_prove_original_row_was_non_data():
    from modules.integration.services import OUTPUT_COLUMNS

    job = NS(status="PARTIAL", error_count=1, frozen_source={"locator": {"kind": "SHEETS"}})
    original = {"日期": "任务：每周检查", "自定义业务字段": "实际业务内容"}
    note = NS(raw_fields={key: value for key, value in original.items() if key in OUTPUT_COLUMNS})
    assert "自定义业务字段" not in note.raw_fields
    # ProjectOutputError.raw_fields retains only registered output columns;
    # an unknown but populated business field may already have been stripped.
    assert sources.job_blocks_date(job, [note], START) is True
    assert sources.job_blocks_date(job, [], START) is True


def test_checked_quantity_does_not_invent_per_row_value_or_missing_row_count(monkeypatch):
    result = calculation(monkeypatch, subsidy="0", extra_cost="0", checked="0")
    assert result["output_value"] == "0"
    assert metric(result, "value")["value"] == "0"
    assert metric(result, "value")["missing_count"] == 0
    assert all(row["value"] is None for row in result["calculation_detail"]["rows"])


def test_new_detail_schema_preserves_optional_old_cache_compatibility(monkeypatch):
    from modules.annotation.operations_schemas import OperatingCalculationDetail

    result = calculation(monkeypatch)
    detail = OperatingCalculationDetail.model_validate(result["calculation_detail"])
    assert detail.rows[0].date == START
    assert detail.issues[0].count >= 1


def test_later_replacement_makes_old_fact_unusable_but_future_attempt_does_not():
    fact = NS(last_job_id=10)
    assert sources.fact_has_current_attempt(fact, NS(pk=11, status="PARTIAL")) is False
    assert sources.fact_has_current_attempt(fact, NS(pk=11, status="FAILED")) is False
    assert sources.fact_has_current_attempt(fact, NS(pk=11, status="RUNNING")) is False
    assert sources.fact_has_current_attempt(fact, NS(pk=10, status="PARTIAL")) is True
    assert sources.fact_has_current_attempt(fact, None) is False


def test_locator_fence_rejects_changed_frozen_source():
    config = NS(locator={"kind": "SHEETS", "document_id": "current"})
    old = NS(frozen_source={"locator": {"kind": "SHEETS", "document_id": "old"}})
    assert sources.job_has_current_locator(old, config) is False
    assert sources.job_has_current_locator(NS(frozen_source={}), config) is True


def test_empty_verified_rows_with_unknown_price_never_invent_zero_value(monkeypatch):
    result = calculation(monkeypatch, rows=[], unit_price=None)
    assert metric(result, "value")["subtotal"] is None


def test_note_requires_proven_sheet_locator():
    job = NS(status="PARTIAL", error_count=1, frozen_source={})
    note = NS(raw_fields={"日期": "任务说明"})
    assert sources.job_blocks_date(job, [note], START) is True


@pytest.mark.parametrize("raw_date", [46200, 1792706400000, "46200", "1792706400000"])
def test_unknown_source_kind_never_interprets_ambiguous_numeric_error_date(raw_date):
    job = NS(status="PARTIAL", error_count=1, frozen_source={})
    error = NS(raw_fields={"日期": raw_date, "姓名": "人员"})
    assert sources.job_blocks_date(job, [error], START) is True


def test_staffing_labels_are_human_readable(monkeypatch):
    result = calculation(monkeypatch)
    assert metric(result, "full_time_days")["label"] == "全职岗位出勤"


def test_coverage_issue_retains_counted_dates_and_job_provenance(monkeypatch):
    result = calculation(
        monkeypatch,
        rows=[],
        issues=("incomplete:output_date_coverage",),
        coverage_context={"count": 2, "dates": ["2026-10-24", "2026-10-25"], "job_id": 17},
    )
    issue = next(
        i
        for i in result["calculation_detail"]["issues"]
        if i["code"] == "incomplete:output_date_coverage"
    )
    assert issue["count"] == 2
    assert issue["dates"] == ["2026-10-24", "2026-10-25"]
    assert issue["job_id"] == 17


@pytest.mark.parametrize(
    "status,calculated_version", [("PENDING", 1), ("FAILED", 1), ("RUNNING", 1), ("SUCCEEDED", 1)]
)
def test_noncurrent_cache_never_reads_new_operands(monkeypatch, status, calculated_version):
    from modules.annotation.use_cases.operations.report_queries import calculation_detail_projection

    report = NS(
        calculation_status=status, calculation_version=calculated_version, desired_version=2
    )
    cached = {"metrics": [{"key": "value", "value": "100"}], "rows": [{"cost": "old"}]}
    computed = {"calculation_detail": cached, "input_fingerprint": "published"}

    def forbidden(*args, **kwargs):
        raise AssertionError("Pending reports must keep their published snapshot")

    monkeypatch.setattr(sources, "calculate_report", forbidden)
    projected = calculation_detail_projection(report, computed, include_rows=True)
    assert projected["metrics"] == cached["metrics"]
    assert projected["rows"] == []
    assert cached["rows"] == [{"cost": "old"}]


@pytest.mark.parametrize(
    "fresh_fingerprint,expected_rows", [("published", [{"cost": "100"}]), ("changed", [])]
)
def test_current_cache_only_attaches_rows_from_matching_snapshot(
    monkeypatch, fresh_fingerprint, expected_rows
):
    from modules.annotation.use_cases.operations.report_queries import calculation_detail_projection

    report = NS(calculation_status="SUCCEEDED", calculation_version=2, desired_version=2)
    cached = {"metrics": [{"key": "value", "value": "100"}], "rows": []}
    computed = {"calculation_detail": cached, "input_fingerprint": "published"}
    monkeypatch.setattr(
        sources,
        "calculate_report",
        lambda *args, **kwargs: {
            "input_fingerprint": fresh_fingerprint,
            "calculation_detail": {
                "metrics": [{"key": "value", "value": "200"}],
                "rows": [{"cost": "100"}],
            },
        },
    )
    projected = calculation_detail_projection(report, computed, include_rows=True)
    assert projected["metrics"] == cached["metrics"]
    assert projected["rows"] == expected_rows


def test_legacy_cache_read_is_readonly_and_never_grafts_fresh_detail(monkeypatch):
    from modules.annotation.use_cases.operations.report_queries import calculation_detail_projection

    report = NS(calculation_status="SUCCEEDED", calculation_version=2, desired_version=2)

    def forbidden(*args, **kwargs):
        raise AssertionError("Legacy cache must await background recalculation")

    monkeypatch.setattr(sources, "calculate_report", forbidden)
    assert calculation_detail_projection(report, {}, include_rows=True) is None
