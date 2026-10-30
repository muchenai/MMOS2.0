from datetime import date
from decimal import Decimal

from modules.annotation.use_cases.operations.aggregation import OutputInput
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


def test_external_piece_projection_uses_output_not_effective_or_qc_quantity():
    data = cost_basis_projection(row("external", external_pricing_method="计件"))
    assert data["cost_quantity_field"] == "output_quantity"
    assert data["cost_quantity"] == "12"
    assert data["cost_unit_price"] == "2"
    assert data["cost_quantity_unit"] == "件"


def test_trial_and_unknown_cost_modes_do_not_infer_customer_pricing():
    trial = cost_basis_projection(row("external", work_type="试标", trial_cost=Decimal("180.125")))
    assert trial["cost_quantity_field"] == "trial_cost"
    assert trial["cost_quantity"] == "180.125"
    assert trial["cost_quantity_unit"] == "元"
    assert trial["cost_unit_price"] is None
    assert trial["cost_pricing_method"] is None
    assert trial["additional_trial_cost"] == "0"
    assert cost_basis_projection(row("external"))["cost_quantity_field"] is None
    assert cost_basis_projection(row("unknown"))["cost_quantity"] is None


def test_cost_projection_explains_additional_trial_cost_without_double_counting():
    data = cost_basis_projection(
        row("external", external_pricing_method="计件", trial_cost=Decimal(5))
    )
    assert data["additional_trial_cost"] == "5"
    assert (
        cost_basis_projection(row(work_type="试标", trial_cost=Decimal(999)))[
            "additional_trial_cost"
        ]
        == "0"
    )


def test_trial_reference_unit_is_hours_even_with_a_piece_quote(monkeypatch):
    from test_operating_calculation_detail import calculation, metric

    result = calculation(monkeypatch, rows=[row(work_type="试标")], pricing_method="计件")
    assert metric(result, "automatic_quantity")["unit"] == "小时"
