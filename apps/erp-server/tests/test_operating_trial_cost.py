from datetime import date, timedelta
from decimal import Decimal as D
from fractions import Fraction
from types import SimpleNamespace

import pytest

from modules.annotation.pricing import PricingMethod as P
from modules.annotation.use_cases.operations.aggregation import calculate_week
from modules.annotation.use_cases.operations.periods import DateRange
from modules.annotation.use_cases.operations.trial_costs import (
    COST_UNKNOWN,
    TrialWindow,
    adjust_trial_entry,
)
from test_operating_aggregation import row


def test_trial_without_quote_has_zero_revenue_and_exact_position_cost():
    result = calculate_week(
        [
            row(
                work_type="试标",
                attendance_hours=D("3.5"),
                hourly_cost=D("22.84125"),
                settlement_hours=None,
            )
        ],
        pricing_method=None,
        unit_price=None,
        checked_quantity=D(99),
        subsidy=None,
        extra_cost=None,
        trial_only=True,
    )
    assert result.metrics["value"].value == 0
    assert result.metrics["cost"].value == Fraction(D("79.944375"))
    assert result.metrics["automatic_quantity"].value == Fraction(D("3.5"))
    assert result.metrics["profit"].value == -Fraction(D("79.944375"))


def test_external_trial_without_project_payment_has_zero_cost():
    result = calculate_week(
        [
            row(
                work_type="试标",
                source_kind="external",
                person_type="兼职",
                attendance_hours=D(4),
                hourly_cost=D(999),
                external_rate=D(25),
                external_pricing_method=P.HOURLY,
                trial_cost=D(777),
            )
        ],
        pricing_method=None,
        unit_price=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        trial_only=True,
    )
    assert result.metrics["external_cost"].value == 0
    assert result.metrics["external_trial_cost"].value == 0
    assert result.metrics["cost"].value == 0


def test_formal_week_keeps_trial_cost_but_never_prices_trial_work():
    rows = [
        row(
            work_type="试标",
            attendance_hours=D(4),
            settlement_hours=D(1000),
            effective_quantity=D(1000),
        ),
        row(source_id=2, attendance_hours=D(8), settlement_hours=D(8), effective_quantity=D(10)),
    ]
    result = calculate_week(
        rows,
        pricing_method=P.HOURLY,
        unit_price=D("10.6"),
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
    )
    assert result.metrics["automatic_quantity"].value == 8
    assert result.metrics["value"].value == 80
    assert result.metrics["cost"].value == 360


@pytest.mark.parametrize(
    "start,end,expected",
    [(0, 6, Fraction(1)), (0, 1, Fraction(1, 3)), (2, 5, Fraction(2, 3)), (4, 6, 0)],
)
def test_window_only_moves_selected_dates_and_preserves_exact_cost(start, end, expected):
    week = date(2026, 10, 16)
    report = SimpleNamespace(
        week_start=week,
        trial_cost_window=TrialWindow(week + timedelta(days=1), week + timedelta(days=3)),
        trial_daily_internal={(week + timedelta(days=i)).isoformat(): ["1", "3"] for i in range(7)},
    )
    raw = {
        "cost": Fraction(10),
        "profit": Fraction(1),
        "cost_complete": True,
        "profit_complete": True,
        "issues": [],
        "calculation_state": "success",
    }
    result = adjust_trial_entry(
        report, DateRange(week + timedelta(days=start), week + timedelta(days=end)), raw
    )
    assert result["company_borne_cost"] == expected
    assert result["cost"] + result["company_borne_cost"] == raw["cost"] == 10
    assert result["profit"] == 1 + expected
    assert "company_borne_cost" not in raw


def test_missing_daily_internal_amount_does_not_become_zero():
    week = date(2026, 10, 16)
    report = SimpleNamespace(
        week_start=week, trial_cost_window=TrialWindow(week, week), trial_daily_internal={}
    )
    result = adjust_trial_entry(
        report,
        DateRange(week, week),
        {
            "cost": 3000,
            "profit": -3000,
            "cost_complete": True,
            "profit_complete": True,
            "issues": [],
            "calculation_state": "success",
        },
    )
    assert result["cost"] is result["profit"] is result["company_borne_cost"] is None
    assert result["company_borne_cost_complete"] is result["cost_complete"] is False
    assert COST_UNKNOWN in result["issues"]


def test_trial_missing_position_cost_is_not_free():
    result = calculate_week(
        [row(work_type="试标", hourly_cost=None)],
        pricing_method=None,
        unit_price=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        trial_only=True,
    )
    assert result.metrics["value"].value == 0
    assert result.metrics["cost"].value is None
    assert "missing:hourly_cost" in result.metrics["cost"].issues
