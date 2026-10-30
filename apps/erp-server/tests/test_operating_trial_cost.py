from decimal import Decimal as D
from fractions import Fraction

from modules.annotation.pricing import PricingMethod as P
from modules.annotation.use_cases.operations.aggregation import calculate_week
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


def test_external_trial_uses_source_amount_once_not_hr_or_stage_rate():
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
    assert result.metrics["external_cost"].value == 777
    assert result.metrics["external_trial_cost"].value == 777
    assert result.metrics["cost"].value == 777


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
