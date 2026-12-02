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


_DISPLAY_GROUPS = {
    **dict.fromkeys(_FULL_TIME_VALUES, ("FULL_TIME", "全职")),
    **dict.fromkeys({"INTERN", "INTERNSHIP", "实习", "实习生"}, ("INTERN", "实习生")),
    **dict.fromkeys({"STUDENT_INTERN", "在校实习生"}, ("STUDENT_INTERN", "在校实习生")),
    **dict.fromkeys({"FORMER_INTERN", "往届实习生"}, ("FORMER_INTERN", "往届实习生")),
    **dict.fromkeys({"PART_TIME", "兼职"}, ("PART_TIME", "兼职")),
    **dict.fromkeys({"PART_TIME_LABOR", "兼职劳务"}, ("PART_TIME_LABOR", "兼职劳务")),
    **dict.fromkeys({"CONTRACTOR", "外包/劳务"}, ("CONTRACTOR", "外包/劳务")),
    **dict.fromkeys(
        {"REEMPLOYED", "REHIRED", "LABOR_REHIRED", "返聘", "劳务返聘"}, ("REEMPLOYED", "返聘")
    ),
}


def employment_type_display(value: str | None) -> tuple[str, str]:
    """只归并档案中的展示名称，不据此核实身份或更改调配口径。"""
    raw = (value or "").strip()
    if raw in {"", "职位未填写", "未填写"}:
        return "unfilled", "未填写"
    return _DISPLAY_GROUPS.get(raw.upper(), (f"raw:{raw}", raw))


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
