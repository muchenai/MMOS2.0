from datetime import date, timedelta
from fractions import Fraction
from types import SimpleNamespace

import pytest

from modules.annotation.use_cases.operations import dashboard
from modules.annotation.use_cases.operations.amount_projection import metric_projection
from modules.annotation.use_cases.operations.numeric_policy import BASELINE
from modules.annotation.use_cases.operations.periods import DateRange


def entry(project_id, value, cost, complete=True):
    return {
        "project_id": project_id,
        "project_name": str(project_id),
        "value": Fraction(value),
        "cost": Fraction(cost),
        "profit": Fraction(value - cost),
        "value_complete": complete,
        "cost_complete": complete,
        "profit_complete": complete,
        "confirmed": True,
        "issues": [],
        "calculation_state": "success",
    }


def test_aggregate_margin_is_ratio_of_sums_not_average():
    result = dashboard.aggregate_entries([entry(1, 100, 50), entry(2, 900, 810)])
    assert result["value"]["value"] == "1000"
    assert result["profit"]["value"] == "140"
    assert result["margin"]["value"] == "0.14"


def test_incomplete_project_is_never_silently_removed():
    result = dashboard.aggregate_entries([entry(1, 100, 50), entry(2, 900, 810, False)])
    assert result["value"]["value"] is None
    assert result["value"]["complete"] is False


def test_default_comparison_does_not_fill_missing_negative_slots():
    selected = dashboard.select_comparison(
        [entry(i, 100 + i, 100) for i in range(1, 9)] + [entry(20, 100, 120), entry(21, 100, 100)],
        "default",
    )
    assert [item["project_id"] for item in selected] == [8, 7, 6, 5, 4, 20]


def test_empty_authorized_scope_returns_zero():
    result = dashboard.aggregate_entries([])
    assert result["value"]["value"] == "0"
    assert result["value"]["issues"] == []


def test_old_coverage_snapshot_is_pending_instead_of_relabelled_as_import_failure():
    from datetime import date
    from types import SimpleNamespace

    from modules.annotation.use_cases.operations.explanations import explain_report
    from modules.annotation.use_cases.operations.periods import DateRange

    report = SimpleNamespace(
        pk=1,
        project_id=1,
        project=SimpleNamespace(project_name="P"),
        week_start=date(2026, 10, 16),
        calculation_status="SUCCEEDED",
        calculation_version=1,
        desired_version=1,
        result={
            "baseline_version": "MMOS1.0-WEEKLY-20261029-V3",
            "issues": ["incomplete:output_date_coverage"],
        },
    )
    row = dashboard._entry(report, DateRange(date(2026, 10, 16), date(2026, 10, 22)))
    assert row["calculation_state"] == "pending"
    reasons = explain_report(report, row)["reasons"]
    assert [item["code"] for item in reasons] == ["calculation:pending"]


def test_current_range_does_not_claim_complete_when_saved_cutoff_is_yesterday(monkeypatch):
    from datetime import date
    from types import SimpleNamespace

    from modules.annotation.use_cases.operations.periods import DateRange

    monkeypatch.setattr(dashboard, "_today", lambda: date(2026, 10, 26))
    report = SimpleNamespace(
        pk=1,
        project_id=1,
        project=SimpleNamespace(project_name="P"),
        week_start=date(2026, 10, 23),
        calculation_status="SUCCEEDED",
        calculation_version=1,
        desired_version=1,
        result={
            "output_value": "100",
            "total_cost": "50",
            "profit": "50",
            "value_complete": True,
            "cost_complete": True,
            "profit_complete": True,
            "source_snapshot": {"cutoff": "2026-10-25"},
        },
    )
    result = dashboard._entry(report, DateRange(date(2026, 10, 23), date(2026, 10, 29)))
    assert result["value_complete"] is False
    assert "stale:business_date" in result["issues"]


def test_partial_totals_keep_strict_value_and_distinct_missing_project_counts():
    result = dashboard.aggregate_entries(
        [entry(1, 100, 40), entry(2, 90, 80, False), entry(2, 20, 10, False)]
    )
    assert result["value"]["value"] is None
    assert result["value"]["subtotal"] == "100"
    assert result["value"]["missing_project_count"] == 1
    assert result["profit"]["subtotal"] == "60"
    assert result["margin"]["value"] is None
    assert result["margin"]["subtotal"] is None


def test_profit_subtotal_never_subtracts_different_project_populations():
    value_only = {**entry(1, 100, 40), "cost_complete": False, "profit_complete": False}
    cost_only = {**entry(2, 90, 80), "value_complete": False, "profit_complete": False}
    result = dashboard.aggregate_entries([value_only, cost_only])
    assert result["value"]["subtotal"] == "100"
    assert result["cost"]["subtotal"] == "80"
    assert result["profit"]["subtotal"] is None
    assert result["profit"]["missing_project_count"] == 2


def test_project_comparison_keeps_partial_week_subtotal_without_ranking_it():
    rows = dashboard._project_entries([entry(1, 100, 40), entry(1, 10, 20, False)])
    assert rows[0]["totals"]["value"]["subtotal"] == "100"
    assert rows[0]["totals"]["value"]["missing_project_count"] == 1
    assert dashboard.select_comparison(rows, "default") == []


@pytest.fixture
def failed_report():
    week = date(2026, 10, 23)
    return SimpleNamespace(
        pk=3,
        project_id=7,
        project=SimpleNamespace(project_name="成员"),
        week_start=week,
        calculation_status="FAILED",
        calculation_version=1,
        desired_version=2,
        source_reconciliation_only=False,
        result={
            "baseline_version": BASELINE,
            "input_version": 1,
            "computed_at": "2026-10-29T10:00:00+00:00",
            "source_snapshot": {"cutoff": "2026-10-29"},
            "output_value": "90",
            "total_cost": None,
            "profit": None,
            "value_complete": True,
            "cost_complete": False,
            "profit_complete": False,
            "issues": ["missing:position_cost"],
            "daily": [
                {
                    "day": (week + timedelta(days=i)).isoformat(),
                    "value": "999",
                    "operating_allocated_value_exact": [90, 7],
                    "cost": "1",
                    "profit": "998",
                }
                for i in range(7)
            ],
        },
    )


def test_failed_snapshot_preserves_known_metrics_and_original_missing_reasons(failed_report):
    week = failed_report.week_start
    period = DateRange(week, week + timedelta(days=6))
    row = dashboard.scoped_entry(failed_report, failed_report.project, period)
    totals = dashboard.aggregate_entries([row])
    assert row["calculation_state"] == "failed" and totals["value"]["value"] == "90"
    assert totals["cost"]["value"] is totals["cost"]["subtotal"] is None
    assert totals["cost"]["missing_project_count"] == 1
    assert totals["cost"]["issues"] == ["missing:position_cost", "calculation:failed"]
    assert totals["profit"]["complete"] is False and totals["margin"]["complete"] is False
    # Consumers with a different valuation basis cannot reuse the saved checked value.
    assert not dashboard._entry(failed_report, period)["value_complete"]


@pytest.mark.parametrize(
    "status,version,changes",
    [
        ("PENDING", 1, {}),
        ("RUNNING", 1, {}),
        ("FAILED", 0, {}),
        ("FAILED", 1, {"baseline_version": "V9"}),
        ("FAILED", 1, {"input_version": 2}),
        ("FAILED", 1, {"quantity_unit": "件"}),
        ("FAILED", 1, {"source_snapshot": {"project_payment_costs": "legacy"}}),
    ],
)
def test_pending_unpublished_or_incompatible_result_never_supplies_amount(
    failed_report, status, version, changes
):
    failed_report.calculation_status = status
    failed_report.calculation_version = version
    failed_report.result.update(changes)
    period = DateRange(failed_report.week_start, failed_report.week_start + timedelta(days=6))
    row = dashboard.scoped_entry(failed_report, failed_report.project, period)
    assert row["value"] is None and not row["value_complete"] and not row["stale_ranges"]
    assert "missing:position_cost" not in row["issues"]


def test_failed_snapshot_only_allocates_visible_manager_days(failed_report):
    week = failed_report.week_start
    segments = [
        SimpleNamespace(start=week + timedelta(days=i), end=week + timedelta(days=i), manager_id=11)
        for i in (1, 4)
    ]
    project = SimpleNamespace(operating_segment_only=True, operating_segments=segments)
    row = dashboard.scoped_entry(failed_report, project, DateRange(week, week + timedelta(days=6)))
    assert row["value"] == Fraction(180, 7) and row["profit"] == Fraction(180, 7) - 2
    assert row["value_complete"] and row["profit_complete"]
    assert row["scope_label"] == "筛选范围小计"
    metric = dashboard.aggregate_entries([row])["profit"]
    assert [r["start"] for r in metric["stale_ranges"]] == ["2026-10-24", "2026-10-27"]
    assert all(r["end"] == r["start"] for r in metric["stale_ranges"])
    assert not metric_projection(metric, False).get("stale_ranges")
    # Missing an authorized day's allocation must not pull in weekly or actual-day revenue.
    failed_report.result["daily"][4]["operating_allocated_value_exact"] = None
    row = dashboard.scoped_entry(failed_report, project, DateRange(week, week + timedelta(days=6)))
    assert not row["value_complete"] and not row["profit_complete"] and row["cost"] == 2


@pytest.mark.parametrize("offset", [0, 3])
@pytest.mark.parametrize("preview", [False, True])
def test_failed_cutoff_never_counts_later_zero_filled_days(failed_report, offset, preview):
    if preview:
        failed_report.pk = None
        failed_report.preview_last_success = True
        failed_report.result["issues"].append("calculation:last_success")
    week = failed_report.week_start
    failed_report.result["source_snapshot"]["cutoff"] = "2026-10-25"
    for i, day in enumerate(failed_report.result["daily"]):
        day.update(
            value="10" if i < 3 else "0", cost="1" if i < 3 else "0", profit="9" if i < 3 else "0"
        )
    period = DateRange(week + timedelta(days=offset), week + timedelta(days=6))
    row = dashboard.scoped_entry(failed_report, failed_report.project, period)
    totals = dashboard.aggregate_entries([row])
    assert all(not metric["complete"] and metric["value"] is None for metric in totals.values())
    assert "stale:business_date" in row["issues"] and row["calculation_state"] == "failed"
    for key, known in (("value", "30"), ("cost", "3"), ("profit", "27")):
        metric = totals[key]
        assert metric["subtotal"] == (None if offset else known)
        assert metric["missing_project_count"] == 1
        assert [(s["start"], s["end"]) for s in metric.get("stale_ranges", ())] == (
            [] if offset else [("2026-10-23", "2026-10-25")]
        )
    assert dashboard._company_cost([row], include_project=True)["subtotal"] == (
        None if offset else "3"
    )


def test_failed_cutoff_and_manager_intersect_before_allocating(failed_report):
    week = failed_report.week_start
    failed_report.result["source_snapshot"]["cutoff"] = "2026-10-25"
    project = SimpleNamespace(
        operating_segment_only=True,
        operating_segments=[
            SimpleNamespace(start=date(2026, 10, 24), end=date(2026, 10, 27), manager_id=11)
        ],
    )
    row = dashboard.scoped_entry(failed_report, project, DateRange(week, week + timedelta(days=6)))
    totals = dashboard.aggregate_entries([row])
    assert not totals["value"]["complete"] and totals["value"]["subtotal"] == dashboard.amount_text(
        Fraction(180, 7)
    )
    assert totals["cost"]["subtotal"] == "2"
    assert [(s["start"], s["end"]) for s in totals["cost"]["stale_ranges"]] == [
        ("2026-10-24", "2026-10-25")
    ]
