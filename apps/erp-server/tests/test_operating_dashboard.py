from fractions import Fraction

from modules.annotation.use_cases.operations import dashboard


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
