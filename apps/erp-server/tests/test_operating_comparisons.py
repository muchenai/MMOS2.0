"""Amount comparison rules 6–16 and 18; no database or period selection."""

from dataclasses import FrozenInstanceError
from decimal import Decimal, localcontext

import pytest

from modules.annotation.use_cases.operations.comparisons import compare_amounts


def compare(current="120", previous="100", metric="output", **overrides):
    options = {
        "current_amount": Decimal(current) if current is not None else None,
        "previous_amount": Decimal(previous) if previous is not None else None,
        "metric": metric,
        "current_complete": True,
        "previous_complete": True,
        "current_calculation_state": "success",
        "previous_calculation_state": "success",
        "current_confirmed": True,
        "previous_confirmed": True,
    }
    options.update(overrides)
    return compare_amounts(**options)


@pytest.mark.parametrize(
    ("current", "previous", "metric", "change", "label", "difference", "percent"),
    [
        ("0", "0", "output", "unchanged", "持平", "0", None),
        ("25", "0", "output", "new", "新增", "25", None),
        ("-25", "0", "output", "decrease", "减少", "-25", None),
        ("-60", "-100", "profit", "loss_reduced", "减亏", "40", None),
        ("-140", "-100", "profit", "loss_increased", "增亏", "-40", None),
        ("60", "-100", "profit", "turned_profitable", "扭亏为盈", "160", None),
        ("0", "-100", "profit", "break_even", "盈亏平衡", "100", None),
        ("-100", "-100", "profit", "unchanged", "持平", "0", None),
        ("-50000", "100000", "profit", "turned_loss", "由盈转亏", "-150000", None),
        ("0", "100", "profit", "decrease", "减少", "-100", "-100.0"),
        ("-60", "-100", "output", "increase", "增加", "40", None),
        ("-140", "-100", "output", "decrease", "减少", "-40", None),
        ("30", "-100", "output", "increase", "增加", "130", None),
        ("-100", "-100", "output", "unchanged", "持平", "0", None),
        ("-60", "-100", "cost", "increase", "增加", "40", None),
        ("-140", "-100", "cost", "decrease", "减少", "-40", None),
        ("0", "-100", "cost", "increase", "增加", "100", None),
        ("-100", "-100", "cost", "unchanged", "持平", "0", None),
        ("120", "100", "output", "increase", "增加", "20", "20.0"),
        ("80", "100", "cost", "decrease", "减少", "-20", "-20.0"),
        ("-50", "100", "output", "decrease", "减少", "-150", "-150.0"),
        ("100", "100", "output", "unchanged", "持平", "0", "0.0"),
        ("100.049", "100", "output", "small_increase", "小幅增长", "0.049", "0.0"),
        ("99.951", "100", "output", "small_decrease", "小幅下降", "-0.049", "0.0"),
        ("100.05", "100", "output", "increase", "增加", "0.05", "0.1"),
        ("99.95", "100", "output", "decrease", "减少", "-0.05", "-0.1"),
    ],
)
def test_amount_branches_preserve_raw_difference(
    current, previous, metric, change, label, difference, percent
):
    result = compare(current, previous, metric)
    assert result.status == "available"
    assert result.change == change
    assert result.label == label
    assert result.raw_difference == Decimal(difference)
    assert result.percent == (Decimal(percent) if percent is not None else None)


@pytest.mark.parametrize("metric", ["output", "cost", "profit"])
@pytest.mark.parametrize("current, direction", [("120", "up"), ("80", "down"), ("100", "flat")])
def test_color_uses_metric_meaning_and_raw_amount_direction(metric, current, direction):
    result = compare(current, metric=metric)
    assert result.direction == direction
    expected = (
        "gray"
        if direction == "flat"
        else "neutral"
        if metric == "cost"
        else ("green" if direction == "up" else "red")
    )
    assert result.color == expected


@pytest.mark.parametrize(
    "current, previous, color",
    [
        ("-60", "-100", "green"),
        ("-140", "-100", "red"),
        ("60", "-100", "green"),
        ("0", "-100", "green"),
        ("-50", "100", "red"),
        ("100.001", "100", "green"),
        ("99.999", "100", "red"),
    ],
)
def test_profit_exceptions_and_tiny_changes_retain_color(current, previous, color):
    assert compare(current, previous, "profit").color == color


@pytest.mark.parametrize("side", ["current", "previous"])
@pytest.mark.parametrize(
    "field, value, status, label",
    [
        ("complete", False, "incomplete", "数据不完整"),
        ("calculation_state", "pending", "calculating", "计算中"),
        ("calculation_state", "calculating", "calculating", "计算中"),
        ("calculation_state", "failed", "failed", "计算失败"),
    ],
)
def test_quality_gate_suppresses_old_comparison(side, field, value, status, label):
    result = compare(**{f"{side}_{field}": value, f"{side}_reasons": ("source detail",)})
    assert result.status == status
    assert result.label == label
    assert result.raw_difference is None
    assert result.display_difference is None
    assert result.percent is None
    assert result.change is None
    assert result.direction is None
    assert result.color == "neutral"
    assert "source detail" in result.reasons


@pytest.mark.parametrize("state, status", [("pending", "calculating"), ("failed", "failed")])
def test_calculation_state_takes_precedence_over_incomplete_old_amounts(state, status):
    result = compare(
        current_complete=False,
        previous_complete=False,
        current_calculation_state=state,
        current_confirmed=False,
    )
    assert result.status == status
    assert result.percent is None
    assert result.raw_difference is None
    assert result.includes_unconfirmed is False


@pytest.mark.parametrize("current, previous", [(None, "0"), ("0", None), (None, None)])
def test_missing_amount_is_never_zero(current, previous):
    result = compare(current, previous)
    assert result.status == "missing"
    assert result.raw_difference is None
    assert result.percent is None
    assert result.reasons


@pytest.mark.parametrize("side", ["current", "previous"])
@pytest.mark.parametrize("invalid", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_non_finite_amount_is_not_calculable(side, invalid):
    result = compare(**{f"{side}_amount": Decimal(invalid)})
    assert result.status == "not_calculable"
    assert result.raw_difference is None
    assert result.percent is None
    assert result.reasons


@pytest.mark.parametrize("side", ["current", "previous"])
def test_unconfirmed_complete_data_participates_until_confirmed(side):
    result = compare(**{f"{side}_confirmed": False})
    assert result.includes_unconfirmed is True
    assert result.percent == Decimal("20.0")
    assert compare().includes_unconfirmed is False
    incomplete = compare(**{f"{side}_confirmed": False, f"{side}_complete": False})
    assert incomplete.status == "incomplete"
    assert incomplete.percent is None
    assert incomplete.includes_unconfirmed is False


@pytest.mark.parametrize("current, expected", [("100.005", "0.01"), ("99.995", "-0.01")])
def test_amount_display_rounds_only_final_difference_half_up(current, expected):
    result = compare(current)
    assert result.display_difference == Decimal(expected)
    assert result.display_difference.as_tuple().exponent == -2


def test_original_amounts_determine_percentage_before_display_rounding():
    result = compare("0.014", "0.006")
    assert result.raw_difference == Decimal("0.008")
    assert result.display_difference == Decimal("0.01")
    assert result.percent == Decimal("133.3")


def test_explicit_totals_are_compared_without_averaging_project_rates():
    # Two projects: 100 -> 200 and 900 -> 900 means 10%, not (100% + 0%) / 2.
    assert compare("1100", "1000").percent == Decimal("10.0")


def test_different_metrics_do_not_share_quality_failures():
    assert compare(metric="cost", current_complete=False).percent is None
    assert compare(metric="output").percent == Decimal("20.0")


def test_arithmetic_is_independent_of_ambient_decimal_precision():
    with localcontext() as context:
        context.prec = 3
        result = compare("123456789012345678901234567890.005", "123456789012345678901234567890")
    assert result.raw_difference == Decimal("0.005")
    assert result.display_difference == Decimal("0.01")
    assert result.change == "small_increase"


def test_percentage_rounding_does_not_double_round_a_value_just_below_half():
    result = compare("100.049999999999999999999999999999999999", "100")
    assert result.percent == Decimal("0.0")
    assert result.change == "small_increase"


def test_result_is_immutable():
    result = compare()
    with pytest.raises(FrozenInstanceError):
        result.percent = Decimal("5")


@pytest.mark.parametrize("invalid", [1, 1.5, "1", [Decimal("1")]])
def test_amounts_must_be_explicit_decimal_totals(invalid):
    with pytest.raises(TypeError):
        compare(current_amount=invalid)


@pytest.mark.parametrize(
    "overrides",
    [
        {"metric": "unknown"},
        {"current_calculation_state": "unknown"},
        {"previous_calculation_state": "unknown"},
    ],
)
def test_unknown_domains_are_rejected(overrides):
    with pytest.raises(ValueError):
        compare(**overrides)
