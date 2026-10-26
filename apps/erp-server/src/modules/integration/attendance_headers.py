"""Shared template header normalization; never apply to attendance cell values."""

import re

from .dto.project_tables import ATTENDANCE_COLUMNS


def normalize_attendance_header(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    name = re.sub(r"[\s*＊]", "", value).translate(str.maketrans("()", "（）"))
    aliases = {
        "其他额外发放金额（如有，请在I列备注）": ATTENDANCE_COLUMNS[9],
        "其他额外发放金额（如有，请在K列备注）": ATTENDANCE_COLUMNS[9],
    }
    return aliases.get(name, name)
