"""Map attendance sheet columns and normalize cell values used by PM month changes."""

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from modules.integration.services import ATTENDANCE_COLUMNS

FIELDS = dict(
    zip(
        ATTENDANCE_COLUMNS,
        (
            "employee_no",
            "name",
            "employee_type",
            "wage_days",
            "attendance_days",
            "performance_amount",
            "project_manager",
            "project_code",
            "project_name",
            "extra_amount",
            "remarks",
        ),
        strict=True,
    )
)
NUMBERS = ("wage_days", "attendance_days", "performance_amount", "extra_amount")
EDITABLE = ("employee_type", *NUMBERS, "remarks")


def text_value(value):
    """Accept scalars and plain-text segments from the source sheet."""
    if isinstance(value, str):
        return value.strip()
    if type(value) in (int, float):
        return str(value)
    if (
        isinstance(value, (list, tuple))
        and value
        and all(
            isinstance(segment, Mapping)
            and set(segment) <= {"text", "type"}
            and isinstance(segment.get("text"), str)
            and segment.get("type", "text") == "text"
            for segment in value
        )
    ):
        return "".join(segment["text"] for segment in value).strip()
    return None


def number_value(value):
    if isinstance(value, (tuple, list)):
        value = text_value(value)
        if value is None:
            raise ValueError
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError
    try:
        text = str(value)
        if len(text) > 256:
            raise ValueError
        number = Decimal(text)
        if (
            not number.is_finite()
            or len(number.as_tuple().digits) > 256
            or abs(number.as_tuple().exponent) > 256
        ):
            raise ValueError
        return format(number, "f")
    except (InvalidOperation, TypeError):
        raise ValueError from None


def raw_value(value):
    if isinstance(value, Mapping):
        return {str(k): raw_value(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [raw_value(v) for v in value]
    if value is None or isinstance(value, (str, bool, int)):
        return value
    return str(value)
