"""五险、提成和稳岗导入的数值文本规则。"""

import re
from decimal import Decimal

_NUMBER = re.compile(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?")


def import_decimal(value: object, *, money: bool = True) -> Decimal | None:
    """只在验证千分位后去分隔符；超出字段精度的非零尾数不得静默丢弃。"""
    if isinstance(value, str):
        text = value.strip().replace("，", ",")
        if money and text.startswith(("¥", "￥")):
            text = text[1:].strip()
        if not _NUMBER.fullmatch(text):
            return None
        amount = Decimal(text.replace(",", ""))
    elif isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        amount = Decimal(str(value))
    else:
        return None
    if not amount.is_finite():
        return None
    _, digits, exponent = amount.as_tuple()
    scale = 8 if money else 4
    if exponent < -scale and any(digits[exponent + scale :]):
        return None
    return amount
