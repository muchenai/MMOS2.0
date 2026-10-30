from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from fractions import Fraction
from types import SimpleNamespace

import pytest

from modules.annotation.pricing import PricingMethod as P
from modules.annotation.use_cases.operations.aggregation import calculate_week, select_external_rate
from modules.annotation.use_cases.operations.numeric_policy import MissingSourceColumn
from test_operating_aggregation import row


def calculate(rows, **changes):
    args = dict(
        pricing_method=None,
        unit_price=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        cost_only=True,
    )
    args.update(changes)
    return calculate_week(rows, **args)


def test_external_trial_reads_source_amount_not_hr_rate_or_quantity():
    item = row(
        source_kind="external",
        person_type="兼职",
        work_type="试标",
        role=None,
        hourly_cost=None,
        attendance_hours=D(8),
        external_rate=D(25),
        external_pricing_method=P.HOURLY,
        trial_cost=D(180),
    )
    result = calculate([item])
    assert result.metrics["value"].value == 0
    assert result.metrics["cost"].value == 180
    assert result.metrics["external_trial_cost"].value == 180
    assert result.metrics["profit"].value == -180
    assert result.metrics["margin"].value is None
    assert not result.metrics["cost"].issues


def test_unquoted_formal_internal_work_is_cost_only_not_missing_sales_operands():
    result = calculate([row(hourly_cost=D(25), attendance_hours=D(8))])
    assert result.metrics["value"].value == 0
    assert result.metrics["cost"].value == 200
    assert result.metrics["profit"].value == -200
    assert not result.metrics["value"].issues


def test_external_piece_cost_is_independent_of_hourly_sales_price():
    item = row(
        source_kind="external",
        person_type="兼职",
        hourly_cost=None,
        external_rate=D("2.5"),
        external_pricing_method=P.PIECEWORK,
        output_quantity=D(12),
        effective_quantity=D(9),
        qc_passed_quantity=D(7),
        attendance_hours=D(8),
        trial_cost=D(9),
    )
    result = calculate([item], cost_only=False, pricing_method=P.HOURLY, unit_price=D("10.6"))
    assert result.metrics["value"].value == 80
    assert result.metrics["cost"].value == 39
    assert result.metrics["external_trial_cost"].value == 9


def test_missing_production_rate_stays_incomplete_even_if_hr_cost_is_available():
    item = row(
        source_kind="external",
        person_type="兼职",
        work_type="标注",
        hourly_cost=D(25),
        external_rate=None,
        external_pricing_method=None,
    )
    result = calculate([item])
    assert result.metrics["value"].value == 0
    assert result.metrics["cost"].value is None
    assert "missing:external_rate" in result.metrics["cost"].issues


@pytest.mark.parametrize("category", ["兼职", None])
def test_known_external_trial_needs_no_cost_category_hr_rate_or_billing_quantity(category):
    result = calculate(
        [
            row(
                source_kind="external",
                person_type=category,
                work_type="试标",
                role=None,
                hourly_cost=None,
                attendance_hours=MissingSourceColumn("attendance_hours"),
                qc_passed_quantity=MissingSourceColumn("qc_passed_quantity"),
                external_rate=None,
                external_pricing_method=None,
                external_rate_issues=("ambiguous:external_rate",),
                trial_cost=D("180.125"),
            )
        ]
    )
    assert result.metrics["cost"].value == Fraction(D("180.125"))
    assert result.metrics["external_trial_cost"].value == Fraction(D("180.125"))
    assert result.metrics["profit"].value == -Fraction(D("180.125"))
    assert result.metrics["cost"].issues == ()


@pytest.mark.parametrize(
    "amount,expected,issues",
    [
        (None, 0, ()),
        (D(0), 0, ()),
        (MissingSourceColumn("trial_cost"), None, ("missing_column:trial_cost",)),
        (D("NaN"), None, ("invalid:trial_cost",)),
    ],
)
def test_external_trial_blank_is_zero_but_missing_column_and_invalid_are_not(
    amount, expected, issues
):
    result = calculate(
        [row(source_kind="external", person_type="兼职", work_type="试标", trial_cost=amount)]
    )
    assert result.source_costs[1].value == expected
    assert result.source_costs[1].issues == issues
    assert result.metrics["cost"].value == expected


def test_same_person_day_trial_amounts_sum_once_alongside_formal_fees_and_internal_costs():
    trial = row(
        source_kind="external",
        person_type="兼职",
        person_key="one-external",
        work_type="试标",
        trial_cost=D("180.1"),
        external_rate=D(999),
        external_pricing_method=P.HOURLY,
    )
    result = calculate(
        [
            trial,
            replace(trial, source_id=2, trial_cost=D("69.9")),
            replace(
                trial,
                source_id=3,
                work_type="标注",
                attendance_hours=D(2),
                external_rate=D(25),
                trial_cost=D(5),
            ),
            row(
                source_id=4,
                work_type="试标",
                attendance_hours=D(1),
                hourly_cost=D(30),
                trial_cost=D(999),
            ),
        ]
    )
    assert result.metrics["external_cost"].value == 305
    assert result.metrics["external_trial_cost"].value == 255
    assert result.metrics["trial_cost_total"].value == 280
    assert result.metrics["internal_cost"].value == 30
    assert result.metrics["cost"].value == 335
    assert result.metrics["profit"].value == -335
    assert result.metrics["operator_count"].value == 1


def test_split_person_day_preserves_cost_rates_and_formal_row_separate_trial_fees():
    first = row(
        source_kind="external",
        person_type="兼职",
        person_key="external-one",
        hourly_cost=None,
        external_rate=D(25),
        external_pricing_method=P.HOURLY,
        attendance_hours=D(4),
        trial_cost=D(5),
    )
    second = replace(first, source_id=2, external_rate=D(30))
    result = calculate([first, second])
    assert result.metrics["cost"].value == 230
    assert result.metrics["operator_count"].value == 1


def test_external_rate_conflict_is_not_hidden_by_an_arbitrary_selected_price():
    item = row(
        source_kind="external",
        person_type="兼职",
        external_rate=None,
        external_pricing_method=None,
        external_rate_issues=("ambiguous:external_rate",),
    )
    result = calculate([item])
    assert result.metrics["cost"].value is None
    assert "ambiguous:external_rate" in result.metrics["cost"].issues


def test_rate_selection_uses_stage_and_latest_work_date_not_sales_method():
    base = dict(person_type="兼职", work_stage="TRIAL", pricing_method=P.HOURLY)
    old = SimpleNamespace(**base, effective_from=date(2026, 10, 1), unit_rate=D(20))
    current = SimpleNamespace(**base, effective_from=date(2026, 10, 15), unit_rate=D(25))
    future = SimpleNamespace(**base, effective_from=date(2026, 11, 1), unit_rate=D(99))
    production = SimpleNamespace(
        **{**base, "work_stage": "PRODUCTION"}, effective_from=date(2026, 10, 20), unit_rate=D(888)
    )
    assert select_external_rate(
        [future, old, production, current], "兼职", "TRIAL", date(2026, 10, 23)
    ) == (current, ())
    assert select_external_rate([current], "兼职", "TRIAL", date(2026, 10, 1)) == (
        None,
        ("missing:external_rate",),
    )
    duplicate = SimpleNamespace(
        **{**base, "pricing_method": P.PIECEWORK},
        effective_from=current.effective_from,
        unit_rate=D(1),
    )
    assert select_external_rate([current, duplicate], "兼职", "TRIAL", date(2026, 10, 23)) == (
        None,
        ("ambiguous:external_rate",),
    )
