"""备资口径：计算完整总额与已知小计分开；同人跨主体的上月代扣按列归集。"""

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.conf import settings
from ninja.errors import HttpError

ZERO = Decimal(0)
CENT = Decimal("0.01")
DEDUCTIONS = ("AV", "AW", "AX", "AY", "AZ")
LABELS = {"AV": "个税", "AW": "养老", "AX": "医疗", "AY": "失业", "AZ": "公积金"}
EXTRAS = {
    "employer_social": "单位社保",
    "employer_fund": "单位公积金",
    "income_tax": "个人所得税",
    "employer_liability": "雇主责任险",
}
VIEW = "payroll.view_funding_estimates"
GENERATE = "payroll.generate_funding_estimates"
EXPORT = "payroll.export_funding_estimates"
ATTACH = "payroll.export_salary_approval_attachment"
LOCK = "payroll.lock_monthly_salary"


def enabled_extras():
    config = settings.PAYROLL_FORECAST_CONFIG
    if (
        not isinstance(config, dict)
        or config.keys() - EXTRAS.keys()
        or any(type(v) is not bool for v in config.values())
    ):
        raise HttpError(422, "备资附带项配置无效；请核对开关名称及布尔值")
    return [k for k in EXTRAS if config.get(k)]


def previous(month):
    return (month - timedelta(days=1)).replace(day=1)


def dec(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        return None
    try:
        v = Decimal(value)
    except InvalidOperation:
        return None
    return v if v.is_finite() else None


def money(value):
    return format(value.quantize(CENT, rounding=ROUND_HALF_UP), "f") if value is not None else None


def complete_sum(values):
    vals = list(values)
    return sum(vals, ZERO) if vals and None not in vals else None


def locked_people(snapshot):
    people = defaultdict(list)
    for row in (snapshot or {}).get("rows", []):
        people[row["person_id"]].append(row)
    return people


def prior_amount(rows, employee_no, column):
    if not employee_no or any(r.get("employee_no") != employee_no for r in rows):
        return None
    return complete_sum(dec(r["columns"].get(column)) for r in rows)


def bank_groups(rows):
    """主体拆分只读固化快照的 BANK 分段；不会重新分配薪资或按名字分组。"""
    groups = defaultdict(list)
    for r in rows:
        # 早期单主体快照可只有实体和 columns，已有拆分时不能再加一次整人行。
        allocations = (r.get("settlement_allocations") or {}).get("BANK")
        for part in allocations if allocations else (r,):
            groups[part.get("entity_id")].append(part)
    return groups


def formal_groups(snapshot):
    if snapshot is None:
        return {}
    groups = bank_groups(snapshot["rows"])
    if snapshot["rows"]:
        groups["company"] = snapshot["rows"]
    return {
        key: {
            "net": money(complete_sum(dec(r["columns"].get("BB")) for r in rows)),
            "name": rows[0].get("entity_name") or "发薪主体待核对",
        }
        for key, rows in groups.items()
    }


def delta(value, base):
    a, b = dec(value), dec(base)
    if a is None or b is None:
        return None, None
    return money(a - b), money((a - b) * 100 / abs(b)) if b else None


def fold_rows(rows, *, key, name, prior, extras):
    count = len(rows)
    gross = complete_sum(dec(r["gross"]) for r in rows)
    withheld = complete_sum(dec(r["withheld"]) for r in rows)
    net = complete_sum(dec(r["net"]) for r in rows)
    prior_net = prior.get(key, {}).get("net", "0.00" if "company" in prior else None)
    change, rate = delta(net, prior_net)

    def known(field):
        values = [dec(r[field]) for r in rows if r[field] is not None]
        return money(sum(values, ZERO)) if values else None

    def counts(field):
        return dict(sorted(Counter(v for r in rows for v in set(r[field])).items()))

    return {
        "scope": "COMPANY" if key == "company" else "ENTITY",
        "entity_id": None if key == "company" else key,
        "name": name,
        "people": count,
        "ready_people": sum(r["net"] is not None for r in rows),
        "gross": money(gross),
        "withheld": money(withheld),
        "net": money(net),
        "known_gross": known("known_gross"),
        "known_withheld": known("known_withheld"),
        "known_net": known("known_net"),
        "prior_net": prior_net,
        "change": change,
        "change_percent": rate,
        "sources": counts("sources"),
        "pending": counts("pending"),
        "components": {
            col: money(
                sum((dec(r["components"][col]) for r in rows if col in r["components"]), ZERO)
            )
            for col in sorted({col for r in rows for col in r["components"]})
        },
        "extras": {k: money(complete_sum(dec(r["extras"].get(k)) for r in rows)) for k in extras},
    }


def estimate_groups(rows, entity_names, snapshot, extras):
    prior = formal_groups(snapshot)
    groups = defaultdict(list)
    names = dict(entity_names)
    for row in rows:
        key = row["entity_id"]
        groups[key].append(row)
        names.setdefault(key, row["entity_name"])
    for key in prior:
        if key != "company":
            names.setdefault(key, prior[key]["name"])
    result = [
        fold_rows(rows, key="company", name="全公司", prior=prior, extras=extras),
        *(
            fold_rows(groups[k], key=k, name=v, prior=prior, extras=extras)
            for k, v in names.items()
        ),
    ]
    # 未知主体不能假装不存在：即使一家主体已归属的人员都齐备，仍可能有待分配金额。
    if groups[None]:
        for g in result[1:]:
            if g["entity_id"] is not None:
                g["pending"]["另有发薪主体未确定人员"] = len(groups[None])
                for metric in ("gross", "withheld", "net", "change", "change_percent"):
                    g[metric] = None
    return result


def with_actual(summary, locked, *, amounts=None):
    amounts = formal_groups(locked) if amounts is None else amounts
    out = []
    seen = set()
    for group in summary["groups"]:
        key = "company" if group["scope"] == "COMPANY" else group["entity_id"]
        seen.add(key)
        actual = amounts.get(key, {}).get("net")
        variance, _ = delta(actual, group["net"])
        out.append({**group, "actual_net": actual, "variance": variance})
    for key in amounts.keys() - seen:
        ref = amounts[key]
        group = fold_rows(
            [], key=key, name=ref["name"], prior={}, extras=summary["groups"][0]["extras"]
        )
        group["pending"]["该主体不在生成时的预估范围"] = 1
        out.append({**group, "actual_net": ref["net"], "variance": None})
    return out
