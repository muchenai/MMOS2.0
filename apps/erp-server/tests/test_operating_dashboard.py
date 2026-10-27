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


def test_empty_scope_is_not_claimed_verified_zero():
    result = dashboard.aggregate_entries([])
    assert result["value"]["value"] is None
    assert "no_records" in result["value"]["issues"]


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
