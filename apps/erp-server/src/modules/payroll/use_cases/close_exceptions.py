"""正式口径的例外必须有本人、归属期、核准来源与原金额，不以负数截零。"""

from datetime import date
from decimal import Decimal

from django.conf import settings

from modules.hr import services as hr

from ..models import PayrollTaxWaiver
from .monthly_salary_formulas import salary_totals


def exceptions_context(cycle, ids):
    waivers = {
        r.person_id: r
        for r in PayrollTaxWaiver.objects.filter(draft__cycle=cycle, person_id__in=ids)
        .order_by("person_id", "-pk")
        .distinct("person_id")
    }
    cfg = settings.PAYROLL_CLOSE_CONFIG.get("periods", {})
    policy = cfg.get(cycle.month.strftime("%Y-%m"), {}) if isinstance(cfg, dict) else {}
    order = policy.get("late_social_collection_order") if isinstance(policy, dict) else None
    from .close_fund_exclusions import verified_noncontributors

    no_fund = verified_noncontributors(cycle.month, ids)
    if (
        not isinstance(order, list)
        or not all(isinstance(c, str) for c in order)
        or len(order) != 3
        or set(order) != {"AW", "AX", "AY"}
        or not policy.get("source_ref")
    ):
        return (
            waivers,
            hr.payroll_confirmed_exits(ids)
            if order is None and isinstance(policy, dict) and policy.get("source_ref")
            else {},
            None,
            no_fund,
        )
    return waivers, hr.payroll_confirmed_exits(ids), order, no_fund


def apply_exceptions(item, proof, context):
    waivers, exits, order, no_fund = context
    pid = item["person_id"]
    cols = item["columns"]
    w = waivers.get(pid)
    changed = False
    if decision := no_fund.get(pid):
        if decision["conflict"]:
            cols["AZ"] = cols["BA"] = cols["BB"] = None
            if "AZ" not in item["missing_columns"]:
                item["missing_columns"].append("AZ")
            item["issues"].append("公积金非缴存核准与在保、补缴或实缴依据矛盾，须先核对。")
        else:
            cols["AZ"] = "0.00"
            item["source_refs"].update(
                fund_not_applicable=decision["reference"], fund_fee_month=decision["fee_month"]
            )
            changed = True
    if (
        w
        and w.active
        and cols["AU"] is not None
        and Decimal(cols["AU"]) == w.taxable
        and w.filing_version_id == proof.get("filing_version")
        and "AV" not in proof.get("values", {})
        and not proof.get("split_tax")
        and not proof.get("whole_tax")
        and cols["AV"] is None
    ):
        cols["AV"] = "0.00"
        item["source_refs"]["tax_waiver"] = str(w.pk)
        changed = True
    # 没有偏序规则时不能猜三险如何分配；可用现金为零时整笔归公司，不存在顺序歧义。
    if (
        order is None
        and pid in exits
        and all(cols.get(c) is not None for c in ("AU", "AS", "AV", "AZ"))
        and Decimal(cols["AU"]) == sum(Decimal(cols[c]) for c in ("AS", "AV", "AZ"))
    ):
        order = ("AW", "AX", "AY")
    if (
        order
        and pid in exits
        and item["source_refs"].get("social_fee_month")
        and all(cols.get(c) is not None for c in ("AU", "AS", "AV", "AW", "AX", "AY", "AZ"))
    ):
        fee = date.fromisoformat(item["source_refs"]["social_fee_month"] + "-01")
        available = Decimal(cols["AU"]) - sum(Decimal(cols[c]) for c in ("AS", "AV", "AZ"))
        if exits[pid] < fee and available >= 0 and available < sum(Decimal(cols[c]) for c in order):
            moved = {}
            for code in order:
                charge = Decimal(cols[code])
                deduct = min(available, charge)
                available -= deduct
                cols[code] = format(deduct, ".2f")
                moved[code] = format(charge - deduct, ".2f")
            item["company_borne_breakdown"] = moved
            item["company_borne_social"] = format(sum(Decimal(n) for n in moved.values()), ".2f")
            changed = True
    if changed:
        item["missing_columns"] = [c for c in item["missing_columns"] if cols[c] is None]
        if not item["missing_columns"]:
            try:
                sums = salary_totals(cols)
            except ValueError as err:
                cols["BB"] = None
                item["issues"].append(str(err))
            else:
                cols.update({k: format(v, ".2f") for k, v in sums.items()})
                item["issues"] = [s for s in item["issues"] if not s.startswith("BB 实发工资为负")]
