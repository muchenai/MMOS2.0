"""2.17.0 §4、§13 合成算例；不加载业务模型、不使用数据库或真实工资明细。"""

from decimal import Decimal, localcontext

import pytest

from modules.payroll.use_cases.monthly_salary_formulas import (
    manager_performance,
    pm_guaranteed_commission,
    prorated_allowance,
    salary_base_columns,
    salary_totals,
    taxable_salary,
    trimmed_manager_mean,
)

D = Decimal
COLUMNS = (
    ("AA", "AB", "AC", "AD", "AE")
    + ("AF", "AG", "AH", "AI", "AJ")
    + ("AK", "AL", "AM", "AN", "AO", "AP")
    + ("AQ", "AR", "AS", "AT")
    + ("AV", "AW", "AX", "AY", "AZ")
)


def segment(p=6000, a=0, m=0, *, p_unit="MONTHLY", a_unit="MONTHLY", m_unit="MONTHLY", days=None):
    return {
        "p_amount": p,
        "a_amount": a,
        "m_amount": m,
        "p_unit": p_unit,
        "a_unit": a_unit,
        "m_unit": m_unit,
        "days_before_next": days,
    }


def base(segments, *, kind="FULL_TIME", required=21, attendance=21, statutory=0, annual=0):
    return salary_base_columns(
        kind=kind,
        required_days=required,
        attendance_days=attendance,
        statutory_days=statutory,
        annual_days=annual,
        segments=segments,
    )


def sheet(**overrides):
    # 用例显式建立已核零的完整行，不从生产函数读取列清单或填补缺项。
    return dict.fromkeys(COLUMNS, D(0)) | overrides


def test_full_time_overtime_and_annual_leave_coexist():
    row = base([segment(6000, 1000, 500)], attendance=23, annual=2)
    assert row.keys() == {"O", "P", "AA", "AB", "AC", "AD", "AE"}
    assert all(isinstance(value, Decimal) for value in row.values())
    assert (row["O"], row["P"]) == (21, 2)
    assert (row["AA"], row["AB"], row["AC"]) == (6000, 1000, 500)
    assert row["AD"].quantize(D("1e-12")) == D("689.655172413793")  # 7500 × 2 / 21.75
    assert row["AE"].quantize(D("1e-12")) == D("714.285714285714")  # 7500 × 2 / 21


def test_probation_change_uses_actual_standards_latest_for_ad_and_original_for_ae():
    terms = [segment(4800, 800, 500, days=10), segment(6000, 1000, 500)]
    row = base(terms, attendance=22, annual=1)
    assert (row["O"], row["P"]) == (21, 1)
    assert row["AA"].quantize(D("1e-12")) == D("5428.571428571429")
    assert row["AB"].quantize(D("1e-12")) == D("904.761904761905")
    assert row["AC"] == 500
    assert row["AD"].quantize(D("1e-12")) == D("344.827586206897")
    assert row["AE"].quantize(D("1e-12")) == D("290.476190476190")


def test_multiple_effective_standards_prorate_each_component_with_its_own_unit():
    parts = [
        segment(100, 200, 20, p_unit="DAILY", m_unit="DAILY", days="3.5"),
        segment(3000, 12, 100, a_unit="DAILY", days=D("6.5")),
        segment(6000, 300, 200),
    ]
    row = base(parts, required=20, attendance=21)
    # 分段为 3.5 / 6.5 / 10 天；首段为留任前的日薪，不给全部分项套末段的月薪单位。
    assert (row["AA"], row["AB"], row["AC"]) == (4325, 263, D("202.5"))
    assert row["AD"].quantize(D("1e-12")) == D("298.850574712644")  # 6500 / 21.75


def test_verified_zero_day_segment_is_not_missing():
    row = base([segment(4000, days=0), segment(6000, days=21), segment(8000)])
    assert row["AA"] == 6000


def test_intern_daily_base_and_monthly_management_allowance():
    assert base([segment(100, 0, 500, p_unit="DAILY")], kind="INTERN", attendance=22) == {
        "O": D(21),
        "P": D(1),
        "AA": D(2100),
        "AB": D(0),
        "AC": D(500),
        "AD": D(100),
        "AE": D(0),
    }


def test_intern_daily_ability_and_monthly_management_allowance_on_partial_month():
    terms = segment(100, 12, 500, p_unit="DAILY", a_unit="DAILY")
    row = base([terms], kind="INTERN", required=20, attendance="12.5", statutory=2)
    assert (row["O"], row["AA"], row["AB"], row["AC"]) == (D("12.5"), 1250, 150, D("312.5"))


@pytest.mark.parametrize("attendance,expected_full", [(18, 21), (15, 18), (20, 21)])
def test_statutory_holidays_only_add_full_time_pay_days_not_overtime(attendance, expected_full):
    full = base([segment()], attendance=attendance, statutory=3)
    intern = base([segment(100, p_unit="DAILY")], kind="INTERN", attendance=attendance, statutory=3)
    assert full["O"] == expected_full
    assert intern["O"] == attendance
    assert full["P"] == intern["P"] == 0


def test_part_time_monthly_then_daily_agreement_uses_only_verified_days():
    row = base(
        [segment(2100, days=5), segment(120, p_unit="DAILY")],
        kind="PART_TIME",
        attendance="12.5",
        statutory=3,
    )
    # 月协议 5 天为 500，日协议 7.5 天为 900；不因假日多算，也不套全职加班公式。
    assert row == {"O": D("12.5"), "P": 0, "AA": 1400, "AB": 0, "AC": 0, "AD": 0, "AE": 0}


@pytest.mark.parametrize("params", [{"attendance": 22}, {"annual": 1}])
def test_part_time_does_not_guess_special_agreement_or_silently_discard_days(params):
    with pytest.raises(ValueError, match="兼职协议"):
        base([segment(120, p_unit="DAILY")], kind="PART_TIME", **params)


@pytest.mark.parametrize(
    "parts,field",
    [
        ([], "分段"),
        ([segment(days=1)], "末段"),
        ([segment(), segment()], "days_before_next"),
        ([segment(days=-1), segment()], "不得为负"),
        ([segment(days=10), segment(days=9), segment()], "超过 O"),
        ([segment() | {"p_unit": "HOURLY"}], "p_unit"),
        ([{k: v for k, v in segment().items() if k != "a_unit"}], "a_unit"),
        ([{k: v for k, v in segment().items() if k != "m_amount"}], "m_amount"),
        ([{k: v for k, v in segment().items() if k != "days_before_next"}], "days_before_next"),
        ([segment(p=None)], "p_amount"),
        ([segment(p=-1)], "p_amount"),
    ],
)
def test_part_time_agreement_gaps_are_blocking_instead_of_zero_or_negative_segments(parts, field):
    with pytest.raises(ValueError, match=field):
        base(parts, kind="PART_TIME", attendance=18)


@pytest.mark.parametrize(
    "params,field",
    [
        ({"kind": "UNKNOWN"}, "kind"),
        ({"required": 0}, "L"),
        ({"required": -1}, "L"),
        ({"attendance": None}, "M"),
        ({"attendance": -1}, "M"),
        ({"statutory": -1}, "N"),
        ({"annual": -1}, "Q"),
        ({"annual": ""}, "Q"),
        ({"annual": True}, "Q"),
        ({"attendance": 2.25}, "M"),
        ({"attendance": D("NaN")}, "M"),
        ({"required": "Infinity"}, "L"),
    ],
)
def test_invalid_days_or_classification_do_not_enter_formulas(params, field):
    with pytest.raises(ValueError, match=field):
        base([segment()], **params)


def test_no_daily_as_monthly_guess_for_overtime_or_annual_leave():
    mixed = segment(6000, 20, a_unit="DAILY")
    assert base([mixed])["AB"] == 420  # 分项单位明确，常规计薪可算。
    with pytest.raises(ValueError, match="AD"):
        base([mixed], attendance=22)
    with pytest.raises(ValueError, match="AE"):
        base([mixed], annual=1)
    with pytest.raises(ValueError, match="AE"):
        base([segment(100, 0, 500, p_unit="DAILY")], kind="INTERN", annual=1)


def test_classification_and_base_unit_must_agree():
    with pytest.raises(ValueError, match="INTERN"):
        base([segment()], kind="INTERN")
    with pytest.raises(ValueError, match="FULL_TIME"):
        base([segment(p_unit="DAILY")])


def test_taxable_first_then_refundable_tax_and_actual_fees_reconcile_to_cents():
    row = sheet(AA="100.0025", AB=D("0.0025"), AS=30, AT=-7, AV="-1.20", AW=2, AX=3, AY=4, AZ=5)
    # 两个半分以下的应发分项先汇总；123.005 不是默认 HALF_EVEN 的 123.00。
    earnings_only = {k: v for k, v in row.items() if k not in {"AV", "AW", "AX", "AY", "AZ"}}
    assert taxable_salary(earnings_only) == D("123.01")
    with pytest.raises(ValueError, match="AV"):
        salary_totals(earnings_only)
    totals = salary_totals(row | {"AU": 12345, "BA": 6789, "BB": 9999})
    assert totals == {"AU": D("123.01"), "BA": D("12.80"), "BB": D("80.21")}
    assert all(value.as_tuple().exponent == -2 for value in totals.values())


def test_all_earning_columns_count_once_and_multiple_rows_reconcile():
    first = dict.fromkeys(COLUMNS, 1) | {"AT": -1}
    second = sheet(AA=10, AS="100.20", AT=-2, AV="-1.50")
    first_totals, second_totals = salary_totals(first), salary_totals(second)
    assert first_totals == {"AU": 18, "BA": 5, "BB": 12}
    assert second_totals == {"AU": D("108.20"), "BA": D("-1.50"), "BB": D("9.50")}
    both = [first_totals, second_totals]
    taxable = sum(row["AU"] for row in both)
    arrears = D(first["AS"]) + D(second["AS"])
    fees = sum(row["BA"] for row in both)
    net = sum(row["BB"] for row in both)
    assert taxable - arrears - fees - net == D("0.00")


@pytest.mark.parametrize("value,amount", [(None, 0), ("", 0), ("   ", 0), ("15.50", D("15.5"))])
def test_am_is_manual_or_blank_and_is_never_overwritten(value, amount):
    row = sheet(AA=100, AM=value)
    assert salary_totals(row)["BB"] == 100 + amount
    assert row["AM"] == value
    del row["AM"]
    assert salary_totals(row)["BB"] == 100
    assert "AM" not in row


@pytest.mark.parametrize("column", [col for col in COLUMNS if col != "AM"])
def test_missing_earning_or_fee_is_not_a_confirmed_zero(column):
    row = sheet()
    del row[column]
    with pytest.raises(ValueError, match=column):
        salary_totals(row)
    row[column] = None
    with pytest.raises(ValueError, match=column):
        salary_totals(row)


@pytest.mark.parametrize(
    "overrides,field",
    [
        ({"AS": -1}, "AS"),
        ({"AT": 1}, "AT"),
        ({"AR": -1}, "AR"),
        ({"AA": 1.25}, "AA"),
        ({"AM": False}, "AM"),
        ({"AV": " "}, "AV"),
        ({"AX": D("sNaN")}, "AX"),
        ({"AZ": "#N/A"}, "AZ"),
        ({"AS": D("0.005")}, "AS"),
        ({"AV": D("0.005")}, "BA"),
        ({"AZ": D("0.01")}, "BB"),
    ],
)
def test_invalid_amounts_signs_fractional_net_or_negative_net_block(overrides, field):
    with pytest.raises(ValueError, match=field):
        salary_totals(sheet(**overrides))


def test_commuting_and_stability_each_need_own_eligibility_and_share_proration():
    allowance = prorated_allowance(eligible=True, required_days=21, paid_days=18)
    assert allowance.quantize(D("1e-12")) == D("428.571428571429")
    assert prorated_allowance(eligible=False, required_days=21, paid_days=18) == 0
    assert prorated_allowance(eligible=True, required_days=21, paid_days=21) == 500
    with pytest.raises(ValueError, match="资格"):
        prorated_allowance(eligible=None, required_days=21, paid_days=18)
    with pytest.raises(ValueError, match="O"):
        prorated_allowance(eligible=True, required_days=21, paid_days=23)


def test_manager_mean_cuts_two_each_end_for_eighteen_people_rounds_only_e():
    # 顺序打乱、让两端不对称、保留同额的不同经理；中间 14 人均值恰好为 100.005。
    pool = [10000, 1, D("100.07"), 2, 20000, *([100] * 13)]
    assert trimmed_manager_mean(pool) == D("100.01")
    assert manager_performance(
        positive_manager_totals=pool, leverage="1.25", base_score="0.8", evidence_score="0.1"
    ) == D("106.260625")


@pytest.mark.parametrize("pool", [[], [1], [1, 2], [0, 1, 2], [-1, 3, 5], [1, "NaN", 3]])
def test_manager_mean_requires_a_valid_positive_pool_and_a_middle_sample(pool):
    with pytest.raises(ValueError, match="经理"):
        trimmed_manager_mean(pool)


def test_pm_full_month_guarantee_does_not_depend_on_attendance_and_partial_month_uses_calendar():
    # 本人仅出勤 18/21，保底覆盖完整工资月，不能传 O 替代覆盖工作日。
    assert base([segment()], attendance=18)["O"] == 18
    params = {"monthly_guarantee": 4000, "required_days": 21}
    assert pm_guaranteed_commission(commission=3500, covered_workdays=21, **params) == 4000
    assert pm_guaranteed_commission(commission=4200, covered_workdays=21, **params) == 4200
    assert pm_guaranteed_commission(commission=500, covered_workdays=7, **params).quantize(
        D("1e-12")
    ) == D("1333.333333333333")
    with pytest.raises(ValueError, match="覆盖工作日"):
        pm_guaranteed_commission(commission=0, covered_workdays=22, **params)


@pytest.mark.parametrize(
    ("delta", "expected"),
    [("-0.0000000000001", "3800.12"), ("0", "3800.13"), ("0.0000000000001", "3800.13")],
)
def test_au_rounds_exact_sum_not_separately_divided_components(delta, expected):
    cols = base([segment("4975.73", "17.90", "0.82")], required=23, attendance="17.5")
    values = sheet(**{k: v for k, v in cols.items() if k not in ("O", "P")}, AM=delta)
    assert taxable_salary(values) == D(expected)
    assert salary_totals(values)["BB"] == D(expected)


def test_external_decimal_context_does_not_change_salary_or_get_mutated():
    with localcontext(prec=4) as caller:
        row = base([segment()], attendance=23)
        assert taxable_salary(sheet(AA=row["AA"], AD=row["AD"])) == D("6551.72")
        assert caller.prec == 4
