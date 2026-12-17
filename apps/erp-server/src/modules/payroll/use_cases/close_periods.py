"""核对已确认的公积金费款月。个税期间和税类一起由当前已核原件提供。"""

from collections import defaultdict

from ninja.errors import HttpError

from .statutory_batches_read import _backpay_facts, _confirmed_facts


def period_evidence(month, people):
    periods = defaultdict(dict)
    normal = _confirmed_facts(month, people).filter(kind="FUND")
    for facts in (normal, _backpay_facts(month, people)):
        for pid, fee in facts.values_list("person_id", "fee_month"):
            value = fee.strftime("%Y-%m")
            if periods[pid].setdefault("fund", value) != value:
                raise HttpError(409, "同一工资月存在不一致的费款所属月，须核对")
    return periods
