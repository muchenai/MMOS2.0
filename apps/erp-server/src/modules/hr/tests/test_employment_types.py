import pytest

from modules.hr.services import scheduling_employment_category


@pytest.mark.parametrize(
    ("value", "category"),
    [
        ("FULL_TIME", "FULL_TIME"),
        ("full_time", "FULL_TIME"),
        ("FullTime", "FULL_TIME"),
        (" 全职 ", "FULL_TIME"),
        ("全职员工", "FULL_TIME"),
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
