"""Confirmed r27 arithmetic, independent of source selection and persistence."""

from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from modules.annotation.pricing import PricingMethod
from modules.annotation.use_cases.operations.formulas import (
    formula_price,
    profit,
    profit_margin,
    role_hourly_cost,
    total_cost,
    weekly_value,
)

D = Decimal


@pytest.mark.parametrize("mode", list(PricingMethod))
def test_price_conversion_only_divides_daily_mode(mode):
    result = formula_price(D("848"), mode)
    assert result.value == (106 if mode == PricingMethod.DAILY else 848)
    assert result.issues == ()


def test_golden_financial_example():
    value = weekly_value(
        pricing_method=PricingMethod.PIECEWORK,
        formula_unit_price=D("1.06"),
        checked_quantity=D("1000"),
    )
    cost = total_cost(D("240"), D("450"), D("20"), D("10"))
    assert value.value == 1000
    assert cost.value == 720  # External 450 already contains trial cost 50.
    earned = profit(value.value, cost.value)
    assert earned.value == 280
    assert profit_margin(earned.value, value.value).value == Fraction(7, 25)
    assert role_hourly_cost(D("240")).value == 30


def test_daily_weekly_value_does_not_convert_price_twice():
    price = formula_price(D("848"), PricingMethod.DAILY)
    assert (
        weekly_value(
            pricing_method=PricingMethod.DAILY,
            formula_unit_price=price.value,
            checked_quantity=D("8"),
        ).value
        == 800
    )


@pytest.mark.parametrize("mode", list(PricingMethod))
def test_present_zero_checked_quantity_selects_checked_branch(mode):
    result = weekly_value(
        pricing_method=mode,
        formula_unit_price=D("100"),
        checked_quantity=D("0"),
        automatic_quantity=D("NaN"),
        monthly_days=D("0"),
    )
    assert result.value == 0
    assert result.issues == ()


def test_monthly_fallback_has_no_tax_division():
    assert (
        weekly_value(
            pricing_method=PricingMethod.MONTHLY,
            formula_unit_price=D("2200"),
            automatic_quantity=D("40"),
            monthly_days=D("22"),
        ).value
        == 500
    )


@pytest.mark.parametrize("mode", [PricingMethod.HOURLY, PricingMethod.PIECEWORK])
def test_nonmonthly_fallback_ignores_month_days(mode):
    assert (
        weekly_value(
            pricing_method=mode,
            formula_unit_price=D("1.06"),
            automatic_quantity=D("100"),
        ).value
        == 100
    )


@pytest.mark.parametrize("days", [None, D("0"), D("-1")])
def test_monthly_days_are_required_and_positive(days):
    result = weekly_value(
        pricing_method=PricingMethod.MONTHLY,
        formula_unit_price=D("100"),
        automatic_quantity=D("8"),
        monthly_days=days,
    )
    assert result.value is None
    assert result.issues == (
        "missing:monthly_days" if days is None else "nonpositive:monthly_days",
    )


def test_missing_values_are_not_zero():
    assert formula_price(None, PricingMethod.HOURLY).issues == ("missing:unit_price",)
    assert role_hourly_cost(None).issues == ("missing:role_cost",)
    assert total_cost(D("1"), D("2"), None, None).issues == (
        "missing:subsidy",
        "missing:extra_cost",
    )
    assert profit(None, D("0")).issues == ("missing:value",)
    assert profit_margin(D("0"), None).issues == ("missing:value",)
    result = weekly_value(pricing_method=PricingMethod.HOURLY, formula_unit_price=D("1"))
    assert result.value is None
    assert result.issues == ("missing:automatic_quantity",)


def test_zero_margin_denominator_has_no_result():
    assert profit_margin(D("-10"), D("0")).value is None
    assert profit_margin(D("-10"), D("0")).issues == ("zero:value",)


def test_nonterminating_tax_division_stays_exact_through_profit_and_margin():
    value = weekly_value(
        pricing_method=PricingMethod.PIECEWORK,
        formula_unit_price=D("1"),
        checked_quantity=D("1"),
    )
    assert value.value == Fraction(50, 53)
    earned = profit(value.value, D("1"))
    assert earned.value == Fraction(-3, 53)
    assert profit_margin(earned.value, value.value).value == Fraction(-3, 50)


@pytest.mark.parametrize("field", ["formula_unit_price", "automatic_quantity", "monthly_days"])
@pytest.mark.parametrize("invalid", [None, D("NaN"), D("sNaN"), D("Infinity"), 1.0])
def test_monthly_fallback_validates_each_required_operand(field, invalid):
    operands = {
        "formula_unit_price": D("1"),
        "automatic_quantity": D("8"),
        "monthly_days": D("3"),
    }
    operands[field] = invalid
    result = weekly_value(pricing_method=PricingMethod.MONTHLY, **operands)
    assert result.value is None
    assert result.issues == (f"{'missing' if invalid is None else 'invalid'}:{field}",)


def test_explicit_zero_operands_are_complete_values():
    assert total_cost(D("0"), D("0"), D("0"), D("0")).value == 0
    assert profit(D("0"), D("0")).value == 0
    assert profit_margin(D("0"), D("1")).value == 0
    assert role_hourly_cost(D("0")).value == 0


def test_exact_fraction_and_unbounded_decimal_precision():
    with localcontext() as context:
        context.prec = 2
        assert weekly_value(
            pricing_method=PricingMethod.MONTHLY,
            formula_unit_price=D("1"),
            automatic_quantity=D("8"),
            monthly_days=D("3"),
        ).value == Fraction(1, 3)
        assert profit_margin(D("1"), D("3")).value == Fraction(1, 3)
        assert profit(D("12345678901234567890.123"), D("0.001")).value == Fraction(
            D("12345678901234567890.122")
        )


def test_negative_inputs_are_arithmetic_not_form_validation():
    assert (
        weekly_value(
            pricing_method=PricingMethod.PIECEWORK,
            formula_unit_price=D("1.06"),
            checked_quantity=D("-2"),
        ).value
        == -2
    )
    assert total_cost(D("-2"), D("0"), D("0"), D("0")).value == -2
    assert profit(D("10"), D("20")).value == -10
    assert profit_margin(D("1"), D("-2")).value == Fraction(-1, 2)


@pytest.mark.parametrize("bad", [D("NaN"), D("sNaN"), D("Infinity"), D("-Infinity"), 1.5])
def test_invalid_numeric_inputs_have_explicit_issues(bad):
    assert formula_price(bad, PricingMethod.DAILY).value is None
    assert role_hourly_cost(bad).value is None
    assert total_cost(bad, D("0"), D("0"), D("0")).value is None
    assert profit(D("0"), bad).value is None
    assert profit_margin(D("1"), bad).value is None
    result = weekly_value(
        pricing_method=PricingMethod.MONTHLY,
        formula_unit_price=D("1"),
        checked_quantity=bad,
    )
    assert result.value is None
    assert result.issues == ("invalid:checked_quantity",)


@pytest.mark.parametrize("mode", [None, "unknown", ""])
def test_unknown_pricing_mode_does_not_silently_become_nonmonthly(mode):
    assert formula_price(D("1"), mode).value is None
    assert (
        weekly_value(
            pricing_method=mode, formula_unit_price=D("1"), automatic_quantity=D("1")
        ).value
        is None
    )


@pytest.mark.parametrize("mode", [None, "unknown", ""])
@pytest.mark.parametrize("quantity", [D("0"), D("2")])
def test_checked_branch_does_not_require_pricing_mode(mode, quantity):
    result = weekly_value(
        pricing_method=mode,
        formula_unit_price=D("1.06"),
        checked_quantity=quantity,
        automatic_quantity=D("NaN"),
        monthly_days=D("NaN"),
    )
    assert result.value == Fraction(quantity)
    assert result.issues == ()
