"""Shared date rules for department positions and work locations (MMOS 2.8.0)."""

from datetime import date
from enum import StrEnum


class ValidityMode(StrEnum):
    DATE_RANGE = "DATE_RANGE"
    ALWAYS_ENABLED = "ALWAYS_ENABLED"
    ALWAYS_DISABLED = "ALWAYS_DISABLED"


def resource_is_selectable(
    *,
    business_enabled: bool,
    mode: ValidityMode,
    business_day: date,
    valid_from: date | None = None,
    valid_until: date | None = None,
) -> bool:
    """Check new-use eligibility; callers supply an explicit business date.

    This does not change existing assignments or establish actor authorization.
    Invalid configuration is rejected even when the resource is disabled.
    """
    if type(business_enabled) is not bool:
        raise ValueError("business_enabled must be a boolean")
    if not isinstance(mode, ValidityMode):
        raise ValueError("mode must be a ValidityMode")
    if type(business_day) is not date:
        raise ValueError("business_day must be a date")
    for value in (valid_from, valid_until):
        if value is not None and type(value) is not date:
            raise ValueError("validity bounds must be dates")
    # 业务停用优先；自然日含起止日，不能把在岗时长或出勤天数用于此判断。
    if mode == ValidityMode.DATE_RANGE:
        if valid_from is None or valid_until is None or valid_from > valid_until:
            raise ValueError("date range requires ordered start and end dates")
        return business_enabled and valid_from <= business_day <= valid_until
    return business_enabled and mode == ValidityMode.ALWAYS_ENABLED
