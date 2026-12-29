from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from fractions import Fraction

import pytest

from modules.annotation.pricing import PricingMethod as P
from modules.annotation.use_cases.operations import aggregation as engine


@pytest.mark.parametrize("second_key,second_name,expected", [("p2", "甲", 2), ("p1", "改名", 1)])
def test_headcount_uses_person_identity_not_line_count_or_display_name(
    second_key, second_name, expected
):
    result = engine.calculate_week(
        [
            row(source_id=1, person_key="p1"),
            row(source_id=2, person_key=second_key, name=second_name),
        ],
        pricing_method=P.HOURLY,
        unit_price=D("10"),
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
    )
    assert result.metrics["operator_count"].value == expected


def row(**changes):
    values = dict(
        source_id=1,
        day=date(2026, 10, 30),
        source_kind="internal",
        name="甲",
        work_type="标注",
        attendance_hours=D(8),
        settlement_hours=D(8),
        effective_quantity=D(100),
        role="项目经理",
        hourly_cost=D(30),
        trial_cost=D(0),
    )
    values.update(changes)
    return engine.OutputInput(**values)


def test_split_support_rows_sum_cost_and_output_without_inflating_people():
    result = engine.calculate_week(
        [
            row(
                source_id=1,
                person_key="p1",
                attendance_hours=D(4),
                settlement_hours=D(4),
                effective_quantity=D(12),
            ),
            row(
                source_id=2,
                person_key="p1",
                attendance_hours=D(4),
                settlement_hours=D(4),
                effective_quantity=D(1),
            ),
        ],
        pricing_method=P.PIECEWORK,
        unit_price=D("1.06"),
        checked_quantity=None,
        subsidy=D(0),
        extra_cost=D(0),
    )
    assert result.metrics["operator_count"].value == 1
    assert result.metrics["cost"].value == 240
    assert result.metrics["automatic_quantity"].value == 13
    assert result.metrics["pm_days"].value == 1


@pytest.mark.parametrize("formal", [False, True])
def test_trial_cost_breakdown_counts_hours_once_and_never_adds_trial_to_value(formal):
    rows = [
        row(
            source_id=1,
            work_type="试标",
            attendance_hours=D(4),
            effective_quantity=D(12),
            trial_cost=D(999),
        ),
        row(
            source_id=2,
            work_type="试标",
            attendance_hours=D(4),
            effective_quantity=D(1),
            trial_cost=D(999),
        ),
    ]
    if formal:
        rows.append(row(source_id=3, attendance_hours=D(2), effective_quantity=D(5)))
    result = engine.calculate_week(
        rows,
        pricing_method=P.PIECEWORK,
        unit_price=D("1.06"),
        checked_quantity=None,
        subsidy=D(0),
        extra_cost=D(0),
    )
    assert result.metrics["trial_hours"].value == 8
    assert result.metrics["trial_cost_total"].value == 240
    assert result.metrics["production_cost"].value == (60 if formal else 0)
    assert result.metrics["cost"].value == (300 if formal else 240)
    assert result.metrics["value"].value == (5 if formal else 0)


@pytest.mark.parametrize("reverse", [False, True])
def test_person_day_totals_preserve_daily_rates_and_deduplicate_people(reverse):
    first = date(2026, 10, 30)
    second = date(2026, 10, 31)
    rows = [
        row(
            source_id=1,
            person_key="p1",
            day=first,
            attendance_hours=D(2),
            settlement_hours=D(2),
            hourly_cost=D("10.01"),
        ),
        row(
            source_id=2,
            person_key="p1",
            day=first,
            attendance_hours=D(3),
            settlement_hours=D(3),
            hourly_cost=D("10.01"),
        ),
        row(
            source_id=3,
            person_key="p2",
            day=first,
            attendance_hours=D(4),
            settlement_hours=D(4),
            hourly_cost=D(20),
        ),
        row(
            source_id=4,
            person_key="p1",
            day=second,
            attendance_hours=D(1),
            settlement_hours=D(1),
            hourly_cost=D(30),
        ),
    ]
    if reverse:
        rows.reverse()
    options = dict(
        pricing_method=P.HOURLY,
        unit_price=D("1.06"),
        checked_quantity=None,
        subsidy=D(0),
        extra_cost=D(0),
    )
    # Same display name, distinct people. Rates can differ between dates.
    for day, expected_hours, expected_cost in [(first, 9, D("130.05")), (second, 1, D(30))]:
        result = engine.calculate_week([r for r in rows if r.day == day], **options)
        assert result.metrics["automatic_quantity"].value == expected_hours
        assert result.metrics["cost"].value == expected_cost
    result = engine.calculate_week(rows, **options)
    assert result.metrics["operator_count"].value == 2
    assert result.metrics["automatic_quantity"].value == 10
    assert result.metrics["value"].value == 10
    assert result.metrics["cost"].value == D("160.05")
    assert result.metrics["profit"].value == D("-150.05")


def test_no_output_still_keeps_attendance_and_manual_costs():
    result = engine.calculate_week(
        [row(person_key="p1", attendance_hours=D(2), effective_quantity=D(0))],
        pricing_method=P.PIECEWORK,
        unit_price=D("1.06"),
        checked_quantity=None,
        subsidy=D(5),
        extra_cost=D(7),
    )
    assert result.metrics["value"].value == 0
    assert result.metrics["cost"].value == 72
    assert result.metrics["profit"].value == -72
    assert result.metrics["margin"].value is None


def test_external_rate_cost_and_name_count_per_source():
    rows = [
        row(),
        row(
            source_id=2,
            source_kind="external",
            person_type="外包",
            output_quantity=D(1000),
            effective_quantity=D(1000),
            external_rate=D("0.4"),
            external_pricing_method=P.PIECEWORK,
            trial_cost=D(50),
        ),
    ]
    result = engine.calculate_week(
        rows,
        pricing_method=P.PIECEWORK,
        unit_price=D("1.06"),
        checked_quantity=D(1000),
        subsidy=D(20),
        extra_cost=D(10),
    )
    assert result.metrics["value"].value == 1000
    assert result.metrics["cost"].value == 670
    assert result.metrics["profit"].value == 330
    assert result.metrics["external_trial_cost"].value == 0
    assert result.metrics["operator_count"].value == 2
    assert result.metrics["pm_days"].value == 1
    assert result.metrics["automatic_quantity"].value == 1100


def test_unconfigured_scheme_two_never_silently_uses_only_the_trial_fee():
    result = engine.external_output_cost(
        row(source_kind="external", person_type="方案二", trial_cost=D(50))
    )
    assert result.value is None
    assert "missing:external_rate" in result.issues


def test_missing_qc_does_not_block_effective_quantity_revenue():
    result = engine.calculate_week(
        [
            row(
                source_kind="external",
                person_type="兼职",
                external_rate=D(1),
                external_pricing_method=P.PIECEWORK,
            )
        ],
        pricing_method=P.PIECEWORK,
        unit_price=D(1),
        checked_quantity=None,
        subsidy=D(0),
        extra_cost=D(0),
    )
    assert result.metrics["automatic_quantity"].value == 100
    assert result.metrics["value"].value == Fraction(5000, 53)


def test_internal_quality_rows_do_not_contribute_to_piecework():
    result = engine.calculate_week(
        [row(work_type="内部质检")],
        pricing_method=P.PIECEWORK,
        unit_price=D(1),
        checked_quantity=None,
        subsidy=D(0),
        extra_cost=D(0),
    )
    assert result.metrics["automatic_quantity"].value == 0
    assert result.metrics["cost"].value == 240


def test_unknown_classification_is_incomplete_not_zero():
    result = engine.calculate_week(
        [row(source_kind="unknown")],
        pricing_method=P.HOURLY,
        unit_price=D(1),
        checked_quantity=D(8),
        subsidy=D(0),
        extra_cost=D(0),
    )
    assert result.metrics["cost"].value is None
    assert result.metrics["value"].value == Fraction(400, 53)
    assert result.issues


def test_frozen_week_value_is_allocated_across_months_by_explicit_workdays():
    start = date(2026, 10, 30)
    calendar = {start + timedelta(days=i): i in (0, 3, 4, 5, 6) for i in range(7)}
    result = engine.allocate_week(
        week_start=start,
        value=Fraction(100),
        subsidy=Fraction(10),
        extra_cost=Fraction(5),
        calendar=calendar,
    )
    assert sum(item.value for item in result.days) == 100
    assert sum(item.value for item in result.days if item.day.month == 10) == 20
    assert sum(item.value for item in result.days if item.day.month == 11) == 80
    assert result.issues == ()


@pytest.mark.parametrize(
    "calendar", [{}, {date(2026, 10, 30) + timedelta(days=i): False for i in range(7)}]
)
def test_unknown_calendar_or_no_working_days_blocks_allocation(calendar):
    result = engine.allocate_week(
        week_start=date(2026, 10, 30),
        value=Fraction(100),
        subsidy=Fraction(0),
        extra_cost=Fraction(0),
        calendar=calendar,
    )
    assert result.days == ()
    assert result.issues


@pytest.mark.parametrize(
    "role,key",
    [
        ("中级项目经理", "senior_pm_days"),
        ("项目经理", "pm_days"),
        ("代理PM", "assistant_days"),
        ("高级项目助理", "senior_assistant_days"),
        ("质检组长（QA）", "qa_lead_days"),
        ("AI训练与评测专员", "full_time_days"),
        ("AI训练师(线下实习生)", "offline_intern_days"),
        ("AI训练师(线上实习生)", "online_intern_days"),
        ("德阳实习生（本科）", "deyang_bachelor_days"),
        ("德阳实习生（专科）", "deyang_college_days"),
    ],
)
def test_every_frozen_role_attendance_group(role, key):
    result = engine.calculate_week(
        [row(role=role, attendance_hours=D(12))],
        pricing_method=P.HOURLY,
        unit_price=D(106),
        checked_quantity=D(8),
        subsidy=D(0),
        extra_cost=D(0),
    )
    assert result.metrics[key].value == Fraction(3, 2)
    assert all(
        metric.value == 0
        for name, metric in result.metrics.items()
        if name in engine.ROLE_GROUPS and name != key
    )


@pytest.mark.parametrize("person_type", sorted(engine.EXTERNAL_TYPES - {"兼职"}))
def test_rate_based_external_classes_use_output_pieces_or_attendance_hours(person_type):
    external = row(
        source_kind="external",
        person_type=person_type,
        external_rate=D(2),
        external_pricing_method=P.PIECEWORK,
        output_quantity=D(100),
        trial_cost=D(3),
    )
    assert engine.external_output_cost(external, P.PIECEWORK).value == 200
    assert (
        engine.external_output_cost(replace(external, external_pricing_method=P.MONTHLY)).value
        == 16
    )


def test_unknown_classification_blocks_both_source_subtotals():
    result = engine.calculate_week(
        [row(source_kind="unknown")],
        pricing_method=P.HOURLY,
        unit_price=D(106),
        checked_quantity=D(8),
        subsidy=D(0),
        extra_cost=D(0),
    )
    assert result.metrics["external_cost"].value is None
    assert result.metrics["internal_cost"].value is None
    assert result.metrics["external_hours"].value is None


@pytest.mark.parametrize(
    "work_types,expected",
    [
        (["助理"], 0),
        (["项目助理"], 1),
        (["项目助理", "质检"], 1),
        (["项目经理"], 0),
    ],
)
def test_weekly_quality_headcount_for_same_person(work_types, expected):
    result = engine.calculate_week(
        [row(source_id=i, person_key="p1", work_type=work) for i, work in enumerate(work_types, 1)],
        pricing_method=P.HOURLY,
        unit_price=D("10"),
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
    )
    assert result.metrics["quality_count"].value == expected


def test_billable_quality_counts_as_quality_and_keeps_piecework_output():
    result = engine.calculate_week(
        [row(work_type="有产值质检")],
        pricing_method=P.PIECEWORK,
        unit_price=D("1.06"),
        checked_quantity=None,
        subsidy=D(0),
        extra_cost=D(0),
    )
    assert result.metrics["quality_count"].value == 1
    assert result.metrics["automatic_quantity"].value == 100


@pytest.mark.parametrize("method", list(P))
@pytest.mark.parametrize("work", ["质检", "检查", "管理", "内部质检", "试标"])
def test_cost_only_work_keeps_actual_position_cost_without_selling_hours_or_units(method, work):
    work_row = row(work_type=work, role="线上实习生", hourly_cost=D("22.84"), attendance_hours=D(3))
    result = engine.calculate_week(
        [work_row],
        pricing_method=method,
        unit_price=D(20),
        checked_quantity=D(50),
        monthly_days=D(20),
        subsidy=None,
        extra_cost=None,
    )
    assert result.metrics["value"].value == 0
    assert result.metrics["internal_cost"].value == D("68.52")
    productive = row(source_id=2, work_type="有产值质检")
    assert engine.automatic_quantity([work_row, productive], method) == engine.automatic_quantity(
        [productive], method
    )


@pytest.mark.parametrize(
    "work_type", ["标注", "返修", "项目经理", "项目助理", "有产值质检", "爬坡", "培训", "兼职"]
)
@pytest.mark.parametrize(
    "method,price,expected",
    [
        (P.PIECEWORK, "1.06", 17),
        (P.HOURLY, "10.60", 60),
        (P.DAILY, "84.80", 60),
        (P.MONTHLY, "1600", 60),
    ],
)
def test_productive_work_types_follow_customer_pricing(work_type, method, price, expected):
    # Distinct quantities ensure attendance hours are never billed as settlement hours.
    item = row(
        work_type=work_type,
        effective_quantity=D(17),
        settlement_hours=D(6),
        attendance_hours=D(4),
        source_kind="external" if work_type == "兼职" else "internal",
        person_type="兼职" if work_type == "兼职" else "内部",
    )
    normal_qa = row(source_id=2, work_type="质检", effective_quantity=D(123), settlement_hours=D(8))
    result = engine.calculate_week(
        [item, normal_qa],
        pricing_method=method,
        unit_price=D(price),
        checked_quantity=None,
        monthly_days=D(20),
        subsidy=None,
        extra_cost=None,
    )
    assert result.metrics["value"].value == expected
