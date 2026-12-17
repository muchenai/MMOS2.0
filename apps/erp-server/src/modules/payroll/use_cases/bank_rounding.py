"""工资银行行的受约束调分；TAX 行不调用，不改变财务实际申报。"""

from collections import deque
from decimal import Decimal, localcontext
from fractions import Fraction
from math import ceil, floor

_CODES = ("AU", "AS", "AV", "AW", "AX", "AY", "AZ")
_SIGNS = (1, -1, -1, -1, -1, -1, -1)


def _shift(amounts, quotas, nets, limits, start, direction):
    # 残差路径中的中转主体一收一让，只有两端净额改变。配额为整数时不可挪动。
    prev, seen_cols, queue = {start: None}, set(), deque([start])
    while queue:
        i = queue.popleft()
        for c in range(len(_CODES)):
            if c in seen_cols or direction * amounts[i][c] >= ceil(direction * quotas[i][c]):
                continue
            seen_cols.add(c)
            for j, row in enumerate(amounts):
                if j in prev or direction * row[c] <= floor(direction * quotas[j][c]):
                    continue
                prev[j] = i, c
                if direction * (nets[j] - limits[j]) <= 0:
                    queue.append(j)
                    continue
                nets[j] -= direction
                nets[start] += direction
                while j != start:
                    k, column = prev[j]
                    amounts[j][column] -= direction
                    amounts[k][column] += direction
                    j = k
                return
    raise ValueError("无法在已核分摊配额内平衡各主体实发")


def balance_bank_rounding(records, factors):
    if len(records) < 2:
        return
    with localcontext(prec=58):
        amounts = [
            [int(Decimal(r["columns"][k]) * 100) * s for k, s in zip(_CODES, _SIGNS, strict=True)]
            for r in records
        ]
    nets = [sum(row) for row in amounts]
    net = sum(nets)
    if net < 0:
        raise ValueError("整人实发为负，不能用主体间尾差抵销")
    weights = [Fraction(w) for w in factors]
    total = sum(weights)
    lower, upper = ([fn(net * w / total) for w in weights] for fn in (floor, ceil))
    if all(lo <= n <= hi for lo, n, hi in zip(lower, nets, upper, strict=True)):
        return  # 已满足各列与实发的配额，保留原最大余数分配及排序。
    totals = [sum(col) for col in zip(*amounts, strict=True)]
    quotas = [[c * w / total for c in totals] for w in weights]
    for direction, limits in ((1, lower), (-1, upper)):
        for i in range(len(nets)):
            while direction * (nets[i] - limits[i]) < 0:
                _shift(amounts, quotas, nets, limits, i, direction)
    for rec, row in zip(records, amounts, strict=True):
        for k, v, sign in zip(_CODES, row, _SIGNS, strict=True):
            cents = v * sign
            prefix = "-" if cents < 0 else ""
            rec["columns"][k] = f"{prefix}{abs(cents) // 100}.{abs(cents) % 100:02d}"
