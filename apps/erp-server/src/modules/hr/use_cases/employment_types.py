"""人员主库员工类型到调配人员类型的统一映射。"""

_FULL_TIME_VALUES = frozenset({"FULL_TIME", "FULLTIME", "全职", "全职员工", "实习转全职"})
_UNQUALIFIED_INTERN_VALUES = frozenset({"INTERN", "INTERNSHIP", "实习", "实习生"})
_STUDENT_INTERN_VALUES = frozenset({"STUDENT_INTERN", "在校实习生"})
_FORMER_INTERN_VALUES = frozenset({"FORMER_INTERN", "往届实习生"})
_PART_TIME_LABOR_VALUES = frozenset({"PART_TIME", "PART_TIME_LABOR", "兼职", "兼职劳务"})
_REEMPLOYED_VALUES = frozenset({"REEMPLOYED", "REHIRED", "LABOR_REHIRED", "返聘", "劳务返聘"})
_CONTRACTOR_VALUES = frozenset({"CONTRACTOR", "外包/劳务", "劳务"})
# 在校、往届实习生统一按实习生办理调配与续签列表归类。
_INTERN_VALUES = _UNQUALIFIED_INTERN_VALUES | _STUDENT_INTERN_VALUES | _FORMER_INTERN_VALUES

_CANONICAL_ONBOARDING_TYPES = {
    **dict.fromkeys(_FULL_TIME_VALUES, "FULL_TIME"),
    **dict.fromkeys(_STUDENT_INTERN_VALUES, "STUDENT_INTERN"),
    **dict.fromkeys(_FORMER_INTERN_VALUES, "FORMER_INTERN"),
    **dict.fromkeys(_PART_TIME_LABOR_VALUES, "PART_TIME_LABOR"),
    **dict.fromkeys(_REEMPLOYED_VALUES, "REEMPLOYED"),
    **dict.fromkeys(_CONTRACTOR_VALUES, "CONTRACTOR"),
}

_DISPLAY_GROUPS = {
    **dict.fromkeys(_FULL_TIME_VALUES, ("FULL_TIME", "全职")),
    **dict.fromkeys(_UNQUALIFIED_INTERN_VALUES, ("INTERN", "实习生")),
    **dict.fromkeys(_STUDENT_INTERN_VALUES, ("STUDENT_INTERN", "在校实习生")),
    **dict.fromkeys(_FORMER_INTERN_VALUES, ("FORMER_INTERN", "往届实习生")),
    **dict.fromkeys({"PART_TIME", "兼职"}, ("PART_TIME", "兼职")),
    **dict.fromkeys({"PART_TIME_LABOR", "兼职劳务"}, ("PART_TIME_LABOR", "兼职劳务")),
    **dict.fromkeys(_CONTRACTOR_VALUES, ("CONTRACTOR", "外包/劳务")),
    **dict.fromkeys(_REEMPLOYED_VALUES, ("REEMPLOYED", "返聘")),
}


def employment_type_display(value: str | None) -> tuple[str, str]:
    """只归并档案中的展示名称，不据此核实身份或更改调配口径。"""
    raw = (value or "").strip()
    if raw in {"", "职位未填写", "未填写"}:
        return "unfilled", "未填写"
    return _DISPLAY_GROUPS.get(raw.upper(), (f"raw:{raw}", raw))


def normalize_onboarding_employment_type(value: str | None) -> str | None:
    """规范化入职建档允许保存的明确用工类型；空值或笼统实习生返回 None。"""
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper()
    return _CANONICAL_ONBOARDING_TYPES.get(normalized)


def resolve_contract_type(value: str | None) -> str:
    """用工类型到标准合同类型单一映射；空值或笼统 INTERN/实习生 阻断返回空串。"""
    if not isinstance(value, str):
        return ""
    normalized = value.strip().upper()
    if not normalized or normalized in _UNQUALIFIED_INTERN_VALUES:
        return ""
    if normalized in _FULL_TIME_VALUES:
        return "劳动合同"
    if normalized in _STUDENT_INTERN_VALUES:
        return "实习生协议"
    if normalized in _FORMER_INTERN_VALUES or normalized in _PART_TIME_LABOR_VALUES:
        return "兼职劳务合同"
    if normalized in _REEMPLOYED_VALUES or normalized in _CONTRACTOR_VALUES:
        return "劳务协议"
    return ""


def contract_template_blocker(value: str | None) -> str | None:
    """返回入职自动发单被用工类型拦截的原因码；合法可识别时返回 None。"""
    if not isinstance(value, str) or not value.strip():
        return "employment_type_unconfirmed"
    normalized = value.strip().upper()
    if normalized in _UNQUALIFIED_INTERN_VALUES:
        return "intern_type_unconfirmed"
    if not resolve_contract_type(value):
        return "employment_type_unconfirmed"
    return None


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
