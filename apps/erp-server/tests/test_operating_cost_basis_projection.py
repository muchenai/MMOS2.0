from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from modules.annotation.use_cases.operations.aggregation import (
    OutputInput,
    external_output_cost,
    internal_output_cost,
)
from modules.annotation.use_cases.operations.cost_basis import cost_basis_projection


def row(kind="internal", **values):
    return OutputInput(
        source_id=1,
        day=date(2026, 10, 30),
        source_kind=kind,
        work_type=values.pop("work_type", "标注"),
        attendance_hours=Decimal(8),
        settlement_hours=Decimal(6),
        output_quantity=Decimal(12),
        effective_quantity=Decimal(9),
        hourly_cost=Decimal(20),
        external_rate=Decimal(2),
        **values,
    )


def test_cost_projection_separates_internal_attendance_from_revenue_hours():
    data = cost_basis_projection(row())
    assert data["cost_quantity_field"] == "attendance_hours"
    assert data["cost_quantity"] == "8"
    assert data["cost_unit_price"] == "20"
    assert data["cost_quantity_unit"] == "小时"


@pytest.mark.parametrize("hours,days,cost", [("4", "0.5", "40"), ("9.25", "1.15625", "92.5")])
def test_training_uses_fixed_person_day_rate_without_position(hours, days, cost):
    training = replace(row(work_type="培训"), attendance_hours=Decimal(hours), hourly_cost=None)
    amount = internal_output_cost(training)
    assert amount.value == Fraction(cost) and not amount.issues
    basis = cost_basis_projection(training)
    assert basis["cost_quantity_field"] == "training_days"
    assert basis["cost_pricing_method"] == "包天"
    assert basis["cost_quantity_unit"] == "人天"
    assert basis["cost_quantity"] == days
    assert basis["cost_unit_price"] == "80"


def test_part_time_training_cost_is_sourced_from_project_payments():
    training = row("external", work_type="培训", person_type="兼职")
    assert external_output_cost(training).value == 0
    assert cost_basis_projection(training)["cost_quantity_field"] == "project_payment"


def test_external_piece_projection_uses_output_not_effective_or_qc_quantity():
    data = cost_basis_projection(row("external", external_pricing_method="计件"))
    assert data["cost_quantity_field"] == "output_quantity"
    assert data["cost_quantity"] == "12"
    assert data["cost_unit_price"] == "2"
    assert data["cost_quantity_unit"] == "件"


def test_trial_and_unknown_cost_modes_do_not_infer_customer_pricing():
    trial = cost_basis_projection(row("external", work_type="试标", trial_cost=Decimal("180.125")))
    assert trial["cost_quantity_field"] == "project_payment"
    assert trial["cost_quantity"] is None
    assert trial["cost_quantity_unit"] is None
    assert trial["cost_unit_price"] is None
    assert trial["cost_pricing_method"] is None
    assert trial["additional_trial_cost"] is None
    assert cost_basis_projection(row("external"))["cost_quantity_field"] is None
    assert cost_basis_projection(row("unknown"))["cost_quantity"] is None


def test_formal_cost_projection_ignores_legacy_trial_fee():
    data = cost_basis_projection(
        row("external", external_pricing_method="计件", trial_cost=Decimal(5))
    )
    assert data["additional_trial_cost"] is None
    internal = cost_basis_projection(row(work_type="试标", trial_cost=Decimal(999)))
    assert internal["additional_trial_cost"] is None


def test_trial_reference_unit_is_hours_even_with_a_piece_quote(monkeypatch):
    from test_operating_calculation_detail import calculation, metric

    result = calculation(monkeypatch, rows=[row(work_type="试标")], pricing_method="计件")
    assert metric(result, "automatic_quantity")["unit"] == "小时"
