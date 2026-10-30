"""Display operands from the same personnel cost basis used by the calculation."""

from modules.annotation.pricing import PricingMethod

from ..output_trial_scope import is_trial_work
from .aggregation import number


def cost_basis_projection(row):
    from .sources import amount_text

    method = field = unit = None
    price = quantity = None
    if row.source_kind == "internal":
        method, field, unit = PricingMethod.HOURLY, "attendance_hours", "小时"
        price = number(row.hourly_cost, "hourly_cost").value
    elif row.source_kind == "external" and is_trial_work(row.work_type):
        field, unit = "trial_cost", "元"
    elif row.source_kind == "external" and row.external_pricing_method in tuple(PricingMethod):
        method = row.external_pricing_method
        piece = method == PricingMethod.PIECEWORK
        field = "output_quantity" if piece else "attendance_hours"
        unit = "件" if piece else "小时"
        price = number(row.external_rate, "external_rate").value
    if field:
        quantity = number(getattr(row, field), field).value
    return {
        "output_quantity": amount_text(number(row.output_quantity, "output_quantity").value),
        "cost_pricing_method": method,
        "cost_quantity_field": field,
        "cost_quantity": amount_text(quantity),
        "cost_quantity_unit": unit,
        "cost_unit_price": amount_text(price),
        "additional_trial_cost": amount_text(number(row.trial_cost, "trial_cost").value)
        if row.source_kind == "external" and not is_trial_work(row.work_type)
        else "0",
    }
