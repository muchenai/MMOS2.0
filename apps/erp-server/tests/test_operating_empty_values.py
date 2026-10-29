from dataclasses import replace
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from modules.annotation.operations_schemas import OperatingReportCreate, OperatingReportUpdate
from modules.annotation.pricing import PricingMethod as P
from modules.annotation.use_cases.operations import aggregation as engine
from modules.annotation.use_cases.operations import sources
from test_operating_aggregation import row
from test_operating_calculation_detail import calculation, metric


def test_blank_fields_are_zero_without_discarding_other_operands():
    result = engine.calculate_week(
        [
            row(attendance_hours=D(12), settlement_hours=None),
            row(source_id=2, attendance_hours=None, settlement_hours=D(4)),
        ],
        pricing_method=P.HOURLY,
        unit_price=D("21.2"),
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
    )
    assert result.metrics["automatic_quantity"].value == 4
    assert result.metrics["cost"].value == 360
    assert result.metrics["value"].value == 80
    assert result.metrics["profit"].value == -280
    assert result.metrics["pm_days"].value == D("1.5")
    assert not any(code.startswith("missing:") for code in result.issues)


def test_missing_cost_standard_is_only_required_for_nonzero_hours():
    assert engine.internal_output_cost(row(attendance_hours=None, hourly_cost=None)).value == 0
    assert engine.internal_output_cost(row(attendance_hours=D(8), hourly_cost=None)).value is None
    assert engine.automatic_quantity([row(settlement_hours=D("NaN"))], P.HOURLY).issues


def test_preview_and_details_share_zero_policy(monkeypatch):
    result = calculation(monkeypatch)
    assert result["automatic_quantity"] == "6"
    assert result["total_cost"] == "160"
    assert result["profit"] is not None
    assert result["calculation_detail"]["status"] == "COMPLETE"
    assert metric(result, "automatic_quantity")["missing_count"] == 0
    assert metric(result, "cost")["missing_count"] == 0
    detail_row = result["calculation_detail"]["rows"][1]
    assert detail_row["attendance_hours"] == detail_row["settlement_hours"] == "0"
    assert detail_row["cost"] == "0"
    assert detail_row["issues"] == []


def test_zero_denominator_is_not_missing_data(monkeypatch):
    result = calculation(monkeypatch, rows=[])
    assert result["profit_margin"] is None
    assert result["total_cost"] == result["output_value"] == "0"
    assert metric(result, "margin")["complete"] is True
    assert not metric(result, "margin")["issues"]
    assert "zero:value" not in result["warnings"]


def test_required_source_column_is_not_treated_as_an_empty_cell():
    from types import SimpleNamespace

    fact = SimpleNamespace(settlement_hours=None, missing_columns=["项目结算工时"])
    value = sources._fact_number(fact, "settlement_hours")
    result = engine.automatic_quantity([replace(row(), settlement_hours=value)], P.HOURLY)
    assert result.value is None
    assert result.issues
    fact.missing_columns = []
    assert (
        engine.automatic_quantity(
            [replace(row(), settlement_hours=sources._fact_number(fact, "settlement_hours"))],
            P.HOURLY,
        ).value
        == 0
    )


def test_optional_weekly_numbers_preserve_checked_fallback_and_reject_bad_numbers():
    payload = dict(project_id=1, idempotency_key="test", deviation="无", measures="持续核对")
    data = OperatingReportCreate.model_validate(payload)
    assert data.checked_quantity == ""
    assert data.subsidy == data.extra_cost == "0"
    assert (
        OperatingReportUpdate.model_validate(
            dict(version=1, checked_quantity="  ")
        ).checked_quantity
        == ""
    )
    assert OperatingReportUpdate.model_validate(dict(version=1, subsidy="")).subsidy == "0"
    for field in ["checked_quantity", "subsidy", "extra_cost"]:
        with pytest.raises(ValidationError):
            OperatingReportCreate.model_validate({**payload, field: "bad"})


def test_dashboard_verified_empty_totals_and_zero_ratio_are_not_missing():
    from modules.annotation.use_cases.operations.dashboard import aggregate_entries

    totals = aggregate_entries([])
    for key in ["value", "cost", "profit"]:
        assert totals[key]["value"] == "0"
        assert totals[key]["complete"] is True
    assert totals["margin"]["value"] is None
    assert totals["margin"]["issues"] == []


def test_zero_manual_charges_need_no_calendar_allocation():
    result = engine.allocate_week(
        week_start=row().day, value=D(0), subsidy=None, extra_cost=None, calendar={}
    )
    assert not result.issues
    assert all(day.subsidy == day.extra_cost == 0 for day in result.days)
