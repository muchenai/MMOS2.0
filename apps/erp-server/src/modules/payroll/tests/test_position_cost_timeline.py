from datetime import date, datetime
from decimal import Decimal

import pytest

from modules.payroll.use_cases.position_cost_timeline import (
    changed_cost_intervals,
    plan_cost_change,
)


def test_forward_carries_history_and_preserves_later_boundaries():
    before = {date(2026, 7, 1): Decimal("100"), date(2026, 12, 1): Decimal("200")}

    after = plan_cost_change(before, month=date(2026, 10, 1), value=Decimal("150"), mode="FORWARD")

    assert after == {
        date(2026, 7, 1): Decimal("100"),
        date(2026, 10, 1): Decimal("150"),
        date(2026, 12, 1): Decimal("200"),
    }
    assert before == {date(2026, 7, 1): Decimal("100"), date(2026, 12, 1): Decimal("200")}


def test_month_only_restores_original_next_month_applicable_value():
    before = {date(2026, 7, 1): Decimal("100"), date(2026, 12, 1): Decimal("200")}

    after = plan_cost_change(
        before, month=date(2026, 10, 1), value=Decimal("150"), mode="MONTH_ONLY"
    )

    assert after == {
        date(2026, 7, 1): Decimal("100"),
        date(2026, 10, 1): Decimal("150"),
        date(2026, 11, 1): Decimal("100"),
        date(2026, 12, 1): Decimal("200"),
    }
    assert before == {date(2026, 7, 1): Decimal("100"), date(2026, 12, 1): Decimal("200")}


@pytest.mark.parametrize("next_value", [Decimal("200"), None, Decimal("0")])
def test_month_only_preserves_explicit_next_month(next_value):
    before = {date(2026, 7, 1): Decimal("100"), date(2026, 11, 1): next_value}

    after = plan_cost_change(
        before, month=date(2026, 10, 1), value=Decimal("150"), mode="MONTH_ONLY"
    )

    assert after[date(2026, 11, 1)] == next_value


def test_empty_timeline_restores_missing_instead_of_zero():
    assert plan_cost_change(
        {}, month=date(2026, 10, 1), value=Decimal("150"), mode="MONTH_ONLY"
    ) == {date(2026, 10, 1): Decimal("150"), date(2026, 11, 1): None}


def test_explicit_missing_stops_older_cost_and_is_restored():
    before = {date(2026, 7, 1): Decimal("100"), date(2026, 9, 1): None}

    after = plan_cost_change(before, month=date(2026, 10, 1), value=Decimal("0"), mode="MONTH_ONLY")

    assert after[date(2026, 10, 1)] == Decimal("0")
    assert after[date(2026, 11, 1)] is None


def test_repeated_adjustments_preserve_existing_restore_boundary():
    original = {date(2026, 7, 1): Decimal("100")}
    first = plan_cost_change(
        original, month=date(2026, 10, 1), value=Decimal("150"), mode="MONTH_ONLY"
    )

    second = plan_cost_change(
        first, month=date(2026, 10, 1), value=Decimal("175"), mode="MONTH_ONLY"
    )

    assert second == {
        date(2026, 7, 1): Decimal("100"),
        date(2026, 10, 1): Decimal("175"),
        date(2026, 11, 1): Decimal("100"),
    }
    assert first[date(2026, 10, 1)] == Decimal("150")


def test_month_only_rolls_december_restore_into_january():
    assert plan_cost_change(
        {date(2026, 7, 1): Decimal("100")},
        month=date(2026, 12, 1),
        value=Decimal("150"),
        mode="MONTH_ONLY",
    ) == {
        date(2026, 7, 1): Decimal("100"),
        date(2026, 12, 1): Decimal("150"),
        date(2027, 1, 1): Decimal("100"),
    }


def test_amounts_keep_full_decimal_precision():
    value = Decimal("123.456789012345678901234567890")

    after = plan_cost_change({}, month=date(2026, 10, 1), value=value, mode="FORWARD")

    assert after[date(2026, 10, 1)].as_tuple() == value.as_tuple()


def test_forward_accepts_last_representable_month_without_next_month():
    assert plan_cost_change({}, month=date(9999, 12, 1), value=None, mode="FORWARD") == {
        date(9999, 12, 1): None
    }


def test_month_only_rejects_unrepresentable_restore_month_without_mutation():
    before = {date(9999, 11, 1): Decimal("100")}

    with pytest.raises(ValueError):
        plan_cost_change(before, month=date(9999, 12, 1), value=None, mode="MONTH_ONLY")

    assert before == {date(9999, 11, 1): Decimal("100")}


@pytest.mark.parametrize("mode", ["", "forward", "UNKNOWN", None, 1])
def test_rejects_unknown_mode(mode):
    with pytest.raises(ValueError):
        plan_cost_change({}, month=date(2026, 10, 1), value=None, mode=mode)


@pytest.mark.parametrize("month", [date(2026, 10, 2), datetime(2026, 10, 1), "2026-10-01", None, 0])
def test_rejects_invalid_input_month(month):
    with pytest.raises(ValueError):
        plan_cost_change({}, month=month, value=None, mode="FORWARD")


@pytest.mark.parametrize(
    "value",
    [
        Decimal("-0.01"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        100,
        1.5,
        "100",
        True,
    ],
)
def test_rejects_invalid_input_amount(value):
    with pytest.raises(ValueError):
        plan_cost_change({}, month=date(2026, 10, 1), value=value, mode="FORWARD")


@pytest.mark.parametrize(
    "before",
    [
        {date(2026, 7, 2): None},
        {datetime(2026, 7, 1): None},
        {"2026-07-01": None},
        {date(2026, 7, 1): Decimal("-1")},
        {date(2026, 7, 1): Decimal("NaN")},
        {date(2026, 7, 1): Decimal("Infinity")},
        {date(2026, 7, 1): 0},
    ],
)
def test_validates_all_history_even_when_overwriting_or_before_first_month(before):
    with pytest.raises(ValueError):
        plan_cost_change(before, month=date(2026, 1, 1), value=None, mode="FORWARD")


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ({}, {}, []),
        ({}, {date(2026, 1, 1): None}, []),
        (
            {date(2026, 1, 1): Decimal("100")},
            {date(2026, 1, 1): Decimal("100.00"), date(2026, 2, 1): Decimal("100")},
            [],
        ),
        ({}, {date(2026, 1, 1): Decimal("0")}, [(date(2026, 1, 1), None)]),
        ({date(2026, 1, 1): Decimal("100")}, {}, [(date(2026, 1, 1), None)]),
        (
            {date(2026, 1, 1): Decimal("100"), date(2026, 3, 1): None},
            {date(2026, 2, 1): Decimal("100")},
            [(date(2026, 1, 1), date(2026, 2, 1)), (date(2026, 3, 1), None)],
        ),
        (
            {date(2026, 1, 1): Decimal("100")},
            {
                date(2026, 1, 1): Decimal("150"),
                date(2026, 2, 1): Decimal("175"),
                date(2026, 3, 1): Decimal("100"),
            },
            [(date(2026, 1, 1), date(2026, 3, 1))],
        ),
        (
            {date(2026, 1, 1): Decimal("100"), date(2026, 4, 1): Decimal("200")},
            {
                date(2026, 1, 1): Decimal("100"),
                date(2026, 2, 1): None,
                date(2026, 3, 1): Decimal("100"),
                date(2026, 4, 1): Decimal("250"),
            },
            [(date(2026, 2, 1), date(2026, 3, 1)), (date(2026, 4, 1), None)],
        ),
    ],
)
def test_difference_intervals_compare_effective_values(before, after, expected):
    original_before = before.copy()
    original_after = after.copy()

    assert changed_cost_intervals(before, after) == expected
    assert before == original_before
    assert after == original_after


@pytest.mark.parametrize("invalid", [{date(2026, 1, 2): None}, {date(2026, 1, 1): -1}])
@pytest.mark.parametrize("side", ["before", "after"])
def test_difference_validates_both_timelines(invalid, side):
    with pytest.raises(ValueError):
        changed_cost_intervals(
            invalid if side == "before" else {}, invalid if side == "after" else {}
        )
