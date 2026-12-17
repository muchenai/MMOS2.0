"""最大余数初分后的受约束调分：全表守恒、个人非负、各列不越整分配额。"""

from decimal import Decimal as D
from fractions import Fraction
from math import ceil, floor
from random import Random

from modules.payroll.use_cases.bank_rounding import balance_bank_rounding
from modules.payroll.use_cases.close_attribution import portion

CODES = ("AU", "AS", "AV", "AW", "AX", "AY", "AZ")


def check(weights, cents):
    rows = [{"columns": {}} for _ in weights]
    for code, value in zip(CODES, cents, strict=True):
        for row, part in zip(rows, portion(D(value).scaleb(-2), weights), strict=True):
            row["columns"][code] = str(part)
    balance_bank_rounding(rows, weights)
    money = [[int(D(r["columns"][k]) * 100) for k in CODES] for r in rows]
    assert [sum(col) for col in zip(*money, strict=True)] == cents
    for w, row in zip(weights, money, strict=True):
        net = row[0] - sum(row[1:])
        net_quota = Fraction((cents[0] - sum(cents[1:])) * w, sum(weights))
        assert max(0, floor(net_quota)) <= net <= ceil(net_quota)
        for actual, total in zip(row, cents, strict=True):
            q = Fraction(total * w, sum(weights))
            assert floor(q) <= actual <= ceil(q)
    return money


def test_small_deductions_must_not_make_one_bank_payment_negative():
    rows = check([1, 1], [200002, 1, 1, 200000, 0, 0, 0])
    assert all(row[0] == sum(row[1:]) for row in rows)


def test_equal_weights_also_split_nonzero_net_within_one_cent_quota():
    rows = check([1, 1], [200004, 1, 1, 0, 0, 0, 0])
    assert [r[0] - sum(r[1:]) for r in rows] == [100001, 100001]


def test_bank_rounding_with_refunds_zero_weights_and_tiny_net():
    rng = Random(217)
    for _ in range(500):
        weights = [rng.randrange(20) for _ in range(rng.randrange(2, 12))] + [1]
        deductions = [
            rng.randrange(151),
            rng.randrange(-2000, 151),
            *(rng.randrange(251) for _ in range(4)),
        ]
        check(weights, [sum(deductions) + rng.randrange(6), *deductions])
