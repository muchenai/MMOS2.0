from dataclasses import asdict
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from modules.annotation.pricing import PricingMethod as P
from modules.annotation.use_cases.operations import aggregation as engine
from modules.annotation.use_cases.operations.numeric_policy import MissingSourceColumn
from test_operating_aggregation import row


def external(**changes):
    values = {
        **asdict(row(source_kind="external", person_type="外包")),
        "output_quantity": D(12),
        "effective_quantity": D(9),
        "qc_passed_quantity": D(7),
        "attendance_hours": D(4),
        "settlement_hours": D(3),
        "external_rate": D(2),
        "external_pricing_method": P.PIECEWORK,
        "external_rate_issues": (),
    }
    return engine.OutputInput(**(values | changes))


def calculate(item, method=P.PIECEWORK):
    return engine.calculate_week(
        [item],
        pricing_method=method,
        unit_price=D("1.06"),
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        monthly_days=D(20),
    )


def test_external_value_uses_effective_quantity_and_cost_uses_output_quantity():
    result = calculate(external())
    assert result.metrics["automatic_quantity"].value == 9
    assert result.metrics["value"].value == 9
    assert result.metrics["cost"].value == 24


@pytest.mark.parametrize("customer_method", [P.PIECEWORK, P.HOURLY, P.DAILY, P.MONTHLY, None])
@pytest.mark.parametrize("cost_method,expected", [(P.PIECEWORK, 24), (P.HOURLY, 8)])
def test_external_cost_basis_is_independent_of_customer_quote(
    customer_method, cost_method, expected
):
    result = calculate(external(external_pricing_method=cost_method), customer_method)
    assert result.metrics["cost"].value == expected
    assert result.metrics["cost"].issues == ()


@pytest.mark.parametrize("legacy_method", [P.DAILY, P.MONTHLY])
def test_legacy_cost_rates_preserve_hourly_amount_without_dividing_again(legacy_method):
    result = calculate(external(external_pricing_method=legacy_method, external_rate=D(160)))
    assert result.metrics["cost"].value == 640


@pytest.mark.parametrize("cost_method,expected", [(P.PIECEWORK, 24), (P.HOURLY, 8)])
def test_each_external_row_uses_one_cost_basis_and_ignores_legacy_fee(cost_method, expected):
    result = calculate(external(external_pricing_method=cost_method, trial_cost=D(5)))
    assert result.metrics["external_cost"].value == expected
    assert result.metrics["external_trial_cost"].value == 0
    assert result.metrics["cost"].value == expected


@pytest.mark.parametrize("cost_method,expected", [(P.PIECEWORK, 24), (P.HOURLY, 8)])
def test_scheme_two_uses_explicit_cost_basis_like_other_external_people(cost_method, expected):
    result = calculate(external(person_type="方案二", external_pricing_method=cost_method))
    assert result.metrics["cost"].value == expected
    assert result.metrics["cost"].issues == ()


def test_scheme_two_without_cost_configuration_reports_missing_instead_of_trial_fallback():
    result = calculate(
        external(
            person_type="方案二",
            external_rate=None,
            external_pricing_method=None,
            external_rate_issues=("missing:external_rate",),
        )
    )
    assert result.metrics["cost"].value is None
    assert "missing:external_rate" in result.metrics["cost"].issues
    assert "unmapped:scheme_two" not in result.metrics["cost"].issues


@pytest.mark.parametrize("quantity", [D(0), D(12)])
def test_missing_cost_rate_does_not_block_known_revenue(quantity):
    result = calculate(
        external(
            output_quantity=quantity,
            external_rate=None,
            external_pricing_method=None,
            external_rate_issues=("missing:external_rate",),
        )
    )
    assert result.metrics["value"].value == 9
    assert result.metrics["value"].issues == ()
    assert result.metrics["cost"].value is None
    assert "missing:external_rate" in result.metrics["cost"].issues


def test_ambiguous_cost_rate_does_not_block_known_revenue():
    result = calculate(
        external(
            external_rate=None,
            external_pricing_method=None,
            external_rate_issues=("ambiguous:external_rate",),
        )
    )
    assert result.metrics["value"].value == 9
    assert result.metrics["cost"].value is None
    assert "ambiguous:external_rate" in result.metrics["cost"].issues


@pytest.mark.parametrize("quantity", [MissingSourceColumn("output_quantity"), D("NaN")])
def test_missing_or_invalid_output_quantity_blocks_cost_only(quantity):
    result = calculate(external(output_quantity=quantity))
    assert result.metrics["value"].value == 9
    assert result.metrics["value"].issues == ()
    assert result.metrics["cost"].value is None


def test_missing_effective_quantity_blocks_revenue_without_discarding_known_cost():
    result = calculate(external(effective_quantity=MissingSourceColumn("effective_quantity")))
    assert result.metrics["value"].value is None
    assert result.metrics["cost"].value == 24
    assert result.metrics["cost"].issues == ()


def rate(
    pk,
    method=P.PIECEWORK,
    *,
    person_type="外包",
    effective_from=date(2026, 10, 1),
    work_stage="PRODUCTION",
):
    return SimpleNamespace(
        pk=pk,
        person_type=person_type,
        work_stage=work_stage,
        pricing_method=method,
        effective_from=effective_from,
        unit_rate=D(pk),
        version=1,
    )


def select(rates, *, person_type="外包", day=date(2026, 10, 30)):
    selected, issues = engine.select_external_rate(rates, person_type, "PRODUCTION", day)
    return SimpleNamespace(rate=selected, issue=issues[0] if issues else None)


def test_external_rate_changes_basis_on_its_effective_day_regardless_of_input_order():
    old = rate(1)
    current = rate(2, P.HOURLY, effective_from=date(2026, 10, 30))
    future = rate(3, effective_from=date(2026, 11, 1))
    unrelated = rate(4, person_type="台湾晶赞")
    rates = [future, old, unrelated, current]
    assert select(rates, day=date(2026, 10, 29)).rate is old
    assert select(list(reversed(rates))).rate is current


@pytest.mark.parametrize("second_method", [P.PIECEWORK, P.HOURLY])
def test_equal_priority_rates_on_latest_day_are_ambiguous(second_method):
    result = select([rate(1), rate(2, second_method)])
    assert result.rate is None
    assert result.issue == "ambiguous:external_rate"


def test_old_conflict_does_not_block_new_unambiguous_rate():
    latest = rate(3, P.HOURLY, effective_from=date(2026, 10, 30))
    result = select([rate(1), rate(2, P.HOURLY), latest])
    assert result.rate is latest
    assert result.issue is None


def test_missing_rate_does_not_fall_forward_to_future_rate():
    result = select([rate(1, effective_from=date(2026, 11, 1))])
    assert result.rate is None
    assert result.issue == "missing:external_rate"


def test_scheme_one_legacy_piece_alias_does_not_need_customer_quote():
    alias = rate(1, person_type="台湾晶赞")
    ignored = rate(2, P.HOURLY, person_type="台湾晶赞", effective_from=date(2026, 10, 30))
    result = select([ignored, alias], person_type="方案一")
    assert result.rate is alias
    assert result.issue is None


def test_exact_identity_wins_over_legacy_alias_on_same_effective_day():
    alias = rate(1, person_type="台湾晶赞")
    exact = rate(2, person_type="方案一")
    assert select([alias, exact], person_type="方案一").rate is exact


def test_scheme_one_exact_category_wins_over_same_day_alias_with_different_method():
    exact = rate(2, P.HOURLY, person_type="方案一")
    result = select(
        [rate(1, person_type="台湾晶赞"), exact],
        person_type="方案一",
    )
    assert result.rate is exact
    assert result.issue is None


def test_scheme_one_exact_category_wins_even_when_alias_is_newer():
    exact = rate(1, P.HOURLY, person_type="方案一")
    alias = rate(2, person_type="台湾晶赞", effective_from=date(2026, 10, 30))
    assert select([alias, exact], person_type="方案一").rate is exact


def test_scheme_one_trial_exact_rate_does_not_hide_production_alias():
    trial = rate(1, P.HOURLY, person_type="方案一", work_stage="TRIAL")
    production = rate(2, person_type="台湾晶赞")
    assert select([trial, production], person_type="方案一").rate is production
