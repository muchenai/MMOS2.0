import pytest

from modules.hr.services import scheduling_employment_category
from modules.hr.use_cases.employment_types import (
    contract_template_blocker,
    employment_type_display,
    normalize_onboarding_employment_type,
    resolve_contract_type,
)
from modules.hr.use_cases.renewal_policy import employee_group


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (" full_time ", ("FULL_TIME", "全职")),
        ("全职员工", ("FULL_TIME", "全职")),
        ("实习转全职", ("FULL_TIME", "全职")),
        (" 实习转全职 ", ("FULL_TIME", "全职")),
        ("在校实习生", ("STUDENT_INTERN", "在校实习生")),
        ("former_intern", ("FORMER_INTERN", "往届实习生")),
        ("兼职劳务", ("PART_TIME_LABOR", "兼职劳务")),
        (" 职位未填写 ", ("unfilled", "未填写")),
        (None, ("unfilled", "未填写")),
        ("unfilled", ("raw:unfilled", "unfilled")),
        ("实习-弃用", ("raw:实习-弃用", "实习-弃用")),
    ],
)
def test_employment_type_display(raw, expected):
    assert employment_type_display(raw) == expected


@pytest.mark.parametrize(
    ("value", "category"),
    [
        ("FULL_TIME", "FULL_TIME"),
        ("full_time", "FULL_TIME"),
        ("FullTime", "FULL_TIME"),
        (" 全职 ", "FULL_TIME"),
        ("全职员工", "FULL_TIME"),
        ("实习转全职", "FULL_TIME"),
        (" 实习转全职 ", "FULL_TIME"),
        ("INTERN", "INTERN"),
        ("intern", "INTERN"),
        ("INTERNSHIP", "INTERN"),
        ("student_intern", "INTERN"),
        ("FORMER_INTERN", "INTERN"),
        ("实习", "INTERN"),
        ("实习生", "INTERN"),
        ("在校实习生", "INTERN"),
        ("\t往届实习生\n", "INTERN"),
        # 兼职协议、未填写、已弃用和空值都不能推断成全职或实习生。
        ("PART_TIME", "UNKNOWN"),
        ("兼职劳务", "UNKNOWN"),
        ("职位未填写", "UNKNOWN"),
        ("实习-弃用", "UNKNOWN"),
        ("", "UNKNOWN"),
        ("   ", "UNKNOWN"),
        (None, "UNKNOWN"),
        (1, "UNKNOWN"),
        (True, "UNKNOWN"),
    ],
)
def test_scheduling_employment_category_maps_person_master_values(value, category):
    assert scheduling_employment_category(value) == category


def test_intern_to_full_time_uses_full_time_rules():
    assert normalize_onboarding_employment_type("实习转全职") == "FULL_TIME"
    assert resolve_contract_type("实习转全职") == "劳动合同"
    assert contract_template_blocker("实习转全职") is None
    assert employee_group("实习转全职") == "FULL_TIME"
