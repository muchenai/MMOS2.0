"""人员主库员工类型到调配人员类型的统一映射。"""

_FULL_TIME_VALUES = frozenset({"FULL_TIME", "FULLTIME", "全职", "全职员工"})
# 在校、往届实习生统一按实习生办理调配。
_INTERN_VALUES = frozenset(
    {
        "INTERN",
        "INTERNSHIP",
        "STUDENT_INTERN",
        "FORMER_INTERN",
        "实习",
        "实习生",
        "在校实习生",
        "往届实习生",
    }
)


def scheduling_employment_category(value):
    """把员工类型原值映射为 FULL_TIME / INTERN / UNKNOWN。

    兼职劳务、职位未填写、已弃用或空值都保持 UNKNOWN：签兼职协议不能单独决定是否
    为实习生，也不按姓名、岗位或合同推断。
    """
    if not isinstance(value, str):
        return "UNKNOWN"
    normalized = value.strip().upper()
    if normalized in _FULL_TIME_VALUES:
        return "FULL_TIME"
    if normalized in _INTERN_VALUES:
        return "INTERN"
    return "UNKNOWN"
