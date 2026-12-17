"""分项展示用 Decimal；有循环小数的折算项将精确分数保留到 AU 的唯一取分点。"""

from decimal import Decimal, localcontext
from fractions import Fraction


class _Quotient(Decimal):
    # 只在一次计算中流转，在归档、API 和日志边界之前转为普通十进制文本。
    __slots__ = ("exact",)

    def __new__(cls, display: Decimal, exact: Fraction):
        obj = super().__new__(cls, display)
        obj.exact = exact
        return obj


def exact_amount(amount: Decimal) -> Fraction:
    if isinstance(amount, _Quotient):
        return amount.exact
    # 合法上游金额最多 38 位小数。不能按无界指数展开超大整数。
    if not amount.is_finite() or amount.adjusted() > 100 or amount.as_tuple().exponent < -160:
        raise ValueError("金额超出薪资精度范围")
    return Fraction(amount)


def ratio_amount(numerator: Decimal, denominator: Decimal, extra=Decimal(0)) -> Decimal:
    display = numerator / denominator + extra
    exact = exact_amount(numerator) / exact_amount(denominator) + exact_amount(extra)
    return display if exact_amount(display) == exact else _Quotient(display, exact)


def sum_parts(parts):
    exact = sum((exact_amount(p) for p in parts), Fraction(0))
    with localcontext(prec=38):
        display = Decimal(exact.numerator) / Decimal(exact.denominator)
    return display if exact_amount(display) == exact else _Quotient(display, exact)


def rounded_sum(amounts):
    return cents_half_up(sum((exact_amount(p) for p in amounts), Fraction(0)))


def cents_half_up(exact: Fraction) -> Decimal:
    units, remainder = divmod(abs(exact.numerator) * 100, exact.denominator)
    units += int(2 * remainder >= exact.denominator)
    return Decimal(-units if exact < 0 else units).scaleb(-2)
