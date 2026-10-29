"""Confirmed financial arithmetic from operating dashboard source r27 §4.3/4.4/4.10.

Decimal is the external input type. Fraction is an exact internal representation
also accepted for composing results, independent of ambient Decimal precision.
No persisted/serialized type, display precision or rounding contract is defined
here. Callers own source lookups, input completeness and form validation.
"""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from modules.annotation.pricing import PricingMethod

from .numeric_policy import blank_zero

Amount = Decimal | Fraction


@dataclass(frozen=True, slots=True)
class FormulaResult:
    value: Fraction | None
    issues: tuple[str, ...] = ()


def _inputs(**operands: Amount | None) -> tuple[dict[str, Fraction], tuple[str, ...]]:
    values: dict[str, Fraction] = {}
    issues = []
    for name, operand in operands.items():
        if operand is None:
            issues.append(f"missing:{name}")
        elif isinstance(operand, Decimal) and operand.is_finite():
            values[name] = Fraction(operand)
        elif isinstance(operand, Fraction):
            values[name] = operand
        else:
            issues.append(f"invalid:{name}")
    return values, tuple(issues)


def _mode_issue(pricing_method: PricingMethod | str | None) -> tuple[str, ...]:
    if pricing_method is None:
        return ("missing:pricing_method",)
    if pricing_method not in tuple(PricingMethod):
        return ("invalid:pricing_method",)
    return ()


def formula_price(
    unit_price: Amount | None, pricing_method: PricingMethod | str | None
) -> FormulaResult:
    """Convert only the daily price to hourly price (original formula 23)."""
    values, issues = _inputs(unit_price=unit_price)
    issues += _mode_issue(pricing_method)
    if issues:
        return FormulaResult(None, issues)
    divisor = 8 if pricing_method == PricingMethod.DAILY else 1
    return FormulaResult(values["unit_price"] / divisor)


def role_hourly_cost(role_cost: Amount | None) -> FormulaResult:
    """Divide the supplied role cost by 8; do not interpret it as monthly pay."""
    values, issues = _inputs(role_cost=role_cost)
    if issues:
        return FormulaResult(None, issues)
    return FormulaResult(values["role_cost"] / 8)


def weekly_value(
    *,
    pricing_method: PricingMethod | str | None,
    formula_unit_price: Amount | None,
    checked_quantity: Amount | None = None,
    automatic_quantity: Amount | None = None,
    monthly_days: Amount | None = None,
) -> FormulaResult:
    """Evaluate original formula 16 with an already converted formula price.

    Checked quantity being present (including zero) always takes precedence.
    Only operands of the selected branch are required or validated; checked
    quantity needs no pricing mode because the supplied price is converted. Monthly
    fallback uses customer-required days supplied by the caller, without tax
    division; it does not decide monthly matching or cross-month allocation.
    """
    operands = {"formula_unit_price": formula_unit_price}
    if checked_quantity is not None:
        operands["checked_quantity"] = checked_quantity
    else:
        operands["automatic_quantity"] = automatic_quantity
        if pricing_method == PricingMethod.MONTHLY:
            operands["monthly_days"] = monthly_days
    values, issues = _inputs(**operands)
    if checked_quantity is None:
        issues += _mode_issue(pricing_method)
    if "monthly_days" in values and values["monthly_days"] <= 0:
        issues += ("nonpositive:monthly_days",)
    if issues:
        return FormulaResult(None, issues)
    price = values["formula_unit_price"]
    if checked_quantity is not None:
        return FormulaResult(values["checked_quantity"] * price / Fraction(106, 100))
    quantity = values["automatic_quantity"]
    if pricing_method == PricingMethod.MONTHLY:
        return FormulaResult(quantity / 8 / values["monthly_days"] * price)
    return FormulaResult(quantity * price / Fraction(106, 100))


def total_cost(
    internal_cost: Amount | None,
    external_cost: Amount | None,
    subsidy: Amount | None,
    extra_cost: Amount | None,
) -> FormulaResult:
    """Add four supplied totals; external_cost already includes trial costs.

    Trial cost is a separate display metric, never an additional operand here.
    Blank manual charges are zero; missing derived costs stay incomplete.
    """
    values, issues = _inputs(
        internal_cost=internal_cost,
        external_cost=external_cost,
        subsidy=blank_zero(subsidy, "subsidy"),
        extra_cost=blank_zero(extra_cost, "extra_cost"),
    )
    if issues:
        return FormulaResult(None, issues)
    return FormulaResult(sum(values.values(), Fraction(0)))


def profit(value: Amount | None, cost: Amount | None) -> FormulaResult:
    values, issues = _inputs(value=value, cost=cost)
    if issues:
        return FormulaResult(None, issues)
    return FormulaResult(values["value"] - values["cost"])


def profit_margin(profit: Amount | None, value: Amount | None) -> FormulaResult:
    """Return the raw ratio: 1/5 means 20%, without multiplying by 100."""
    values, issues = _inputs(profit=profit, value=value)
    if issues:
        return FormulaResult(None, issues)
    if values["value"] == 0:
        return FormulaResult(None)
    return FormulaResult(values["profit"] / values["value"])
