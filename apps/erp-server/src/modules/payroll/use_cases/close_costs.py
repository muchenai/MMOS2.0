"""试算时生成可核对的分摊与培训依据，锁定时才写下游事实。"""

from calendar import monthrange
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction

from django.db.models import F, OuterRef, Q, Subquery, Sum
from ninja.errors import HttpError

from modules.hr import services as hr

from ..models import (
    PayrollApprovedCost,
    PayrollCloseRow,
    PayrollCloseVersion,
    PayrollTrainingReservation,
    TrainingSubsidyPayable,
)
from .close_attribution import portion
from .monthly_source_releases import read_publication


def auxiliary_inputs(month, ids, *, lock=False):
    from modules.annotation import services as annotation

    end = month.replace(day=monthrange(month.year, month.month)[1])
    hours, project_codes, incomplete_fact_people = annotation.payroll_cost_weights(
        ids, month, end, lock=lock
    )
    social = read_publication("insurance", month=month, person_ids=ids)
    train = read_publication("training", month=month, person_ids=ids)
    # 核准扣款和锁账共用工资月行锁。正常缴存只计原始过账；补缴只取成功回执上的单位份额。
    from ..coverage_services import confirmed_employer_fund_for_people

    unit_fund = confirmed_employer_fund_for_people(month, ids)
    from ..models import PayrollAttendanceFusionRow

    incomplete_hours = set(incomplete_fact_people) | {
        pid
        for pid, details in PayrollAttendanceFusionRow.objects.filter(
            cycle__month=month, person_id__in=ids, project_attendance_days__gt=0
        ).values_list("person_id", "project_details_json")
        if not _covers_projects(details, hours.get(pid, ()), project_codes)
    }
    return hours, social.get("rows", {}), train.get("rows", {}), unit_fund, incomplete_hours


def _covers_projects(details, weights, project_codes):
    """只要求有正出勤的项目具备全期同步证据且有正工时权重。历史封口只有唯一项目编号；不按名称补配。"""
    if not isinstance(details, list) or not details:
        return False
    projects = {pk for pk, _, hours in weights if hours > 0 and pk in project_codes}
    codes = {}
    for pk in projects:
        code, covered_days = project_codes[pk]
        codes[code] = max(codes.get(code, 0), covered_days)
    for item in details:
        if not isinstance(item, dict):
            return False
        try:
            days = Decimal(str(item["attendance_days"]))
            if not days.is_finite() or days < 0:
                return False
        except (KeyError, ArithmeticError):
            return False
        if not days:
            continue
        pk, code = item.get("project_id"), item.get("project_code")
        if pk is not None:
            if type(pk) is not int or pk not in projects or days > project_codes[pk][1]:
                return False
        elif code != "" and (code not in codes or days > codes[code]):
            # 老封口的空编号为部门行，不是有编号但尚未同步工时的项目。
            return False
    return True


def _cents(v):
    try:
        n = Decimal(str(v))
        ok = n.is_finite() and 0 <= n < 10**18 and n == n.quantize(Decimal(".01"))
    except (ArithmeticError, TypeError, ValueError):
        ok = False
    if not ok:
        raise HttpError(409, "单位成本或应发来源缺少经核金额")
    return n


def cost_and_claim(row, person, month, aux, *, lock=False):
    hours, social, training, fund, incomplete_hours = aux
    pid = person.pk
    cols = row["columns"]
    s = social.get(pid, {})
    employer = _cents(s.get("employer_social"))
    employer_fund = _cents(
        "0" if "fund_not_applicable" in row.get("source_refs", {}) else fund.get(pid)
    )
    amount = _cents(cols["AO"])
    proof = training.get(pid, {}).get("payable_ids", [])
    if (
        not isinstance(proof, list)
        or any(type(i) is not int or i <= 0 for i in proof)
        or len(set(proof)) != len(proof)
        or len(proof) > 256
    ):
        raise HttpError(409, "培训来源明细无效")
    if amount or proof:
        q = (
            TrainingSubsidyPayable.objects.filter(pk__in=proof)
            .select_related("candidate")
            .order_by("pk")
        )
        if lock:
            q = q.select_for_update(of=("self",))
        rows = list(q)
        owners = hr.verified_training_payroll_owners([r.candidate for r in rows])
        same_month = set(
            PayrollTrainingReservation.objects.filter(
                payable_id__in=proof, row__close__month=month
            ).values_list("payable_id", flat=True)
        )
        if (
            len(rows) != len(proof)
            or any(
                owners.get(r.candidate_id) != pid
                or (r.downstream_locked_at and r.pk not in same_month)
                for r in rows
            )
            or sum((r.amount for r in rows), Decimal(0)) != amount
        ):
            raise HttpError(409, "培训补贴应发、人员关联、金额或占用状态不符")
    if pid in incomplete_hours:
        raise HttpError(409, "员工有项目出勤但缺有效项目成本分摊工时")
    weights = hours.get(pid, [])
    if not weights:
        # 没有项目出勤和项目工时才可归公司。
        weights = [(None, month, Decimal(0))]
    factors = [r[2] for r in weights] if any(r[2] for r in weights) else [Decimal(1)]
    amounts = {
        "taxable": cols["AU"],
        "net": cols["BB"],
        "employer_social": employer,
        "employer_fund": employer_fund,
        "company_borne": row.get("company_borne_social", "0.00"),
    }
    parts = [
        {"project_id": p, "day": d.isoformat(), "hours": format(h, "f")} for p, d, h in weights
    ]
    for name, value in amounts.items():
        for r, v in zip(parts, portion(value, factors), strict=True):
            r[name] = format(v, ".2f")
    return parts, sorted(proof)


def reserve_training(close, new_rows):
    wanted = {}
    for r in new_rows:
        for pid in r.snapshot["training_payable_ids"]:
            if pid in wanted:
                raise HttpError(409, "同一培训应发不能分配两次")
            wanted[pid] = r
    prior = {
        r.payable_id: r
        for r in PayrollTrainingReservation.objects.select_for_update().filter(
            row__close__month=close.month
        )
    }
    all_ids = set(prior) | set(wanted)
    locked = {
        p.pk: p
        for p in TrainingSubsidyPayable.objects.select_for_update()
        .filter(pk__in=all_ids)
        .order_by("pk")
    }
    if set(locked) != all_ids:
        raise HttpError(409, "培训来源已失效")
    for pid, payable in locked.items():
        if pid not in wanted:
            prior[pid].delete()
            payable.downstream_locked_at = None
        else:
            if pid not in prior and payable.downstream_locked_at:
                raise HttpError(409, "培训记录已被其他工资月占用")
            if pid in prior:
                rec = prior[pid]
                rec.row = wanted[pid]
                rec.save(update_fields=("row",))
            else:
                PayrollTrainingReservation.objects.create(payable=payable, row=wanted[pid])
            payable.downstream_locked_at = close.locked_at
        payable.save(update_fields=("downstream_locked_at",))


def _current(qs, month_path):
    prefix = month_path.removesuffix("__month")
    last = (
        PayrollCloseVersion.objects.filter(month=OuterRef(month_path))
        .order_by("-version")
        .values("pk")[:1]
    )
    return qs.filter(**{prefix + "_id": Subquery(last)}).filter(
        Q(**{prefix + "__draft__state": "LOCKED"})
        | Q(
            **{
                prefix + "__draft__state": "CALCULATED",
                prefix + "__approval_evidence__mode": "CALCULATED_SNAPSHOT",
                prefix + "__calculation__revision": F(prefix + "__draft__revision"),
            }
        )
    )


def approved_pay_facts(person_ids, months):
    rows = _current(
        PayrollCloseRow.objects.filter(person_id__in=person_ids, close__month__in=months),
        "close__month",
    )
    values = {}
    for pid, month, s in rows.values_list("person_id", "close__month", "snapshot"):
        values[pid, month] = Decimal(s["approved_cost"])
    if not values:
        return {"status": "NOT_AVAILABLE", "monthly": {}, "daily": {}}
    return {"status": "AVAILABLE", "monthly": values, "daily": {}, "frozen": set(values)}


def approved_project_costs(project_ids, start, end):
    facts = _current(
        PayrollApprovedCost.objects.filter(project_id__in=project_ids, day__range=(start, end)),
        "row__close__month",
    )
    total = defaultdict(Decimal)
    for proj, dt, rule, gross, net, social, fund, late in facts.values_list(
        "project_id",
        "day",
        "row__snapshot__cost_basis",
        "taxable",
        "net",
        "employer_social",
        "employer_fund",
        "company_borne",
    ):
        total[proj, dt] += (net if rule == "NET_PLUS_EMPLOYER" else gross) + social + fund + late
    return dict(total)


def approved_project_wages(project_ids, start, end):
    """2.19 真实利润只取核定现金应发，沿用工资锁定时的项目出勤权重。"""
    # 分母必须覆盖该人该月全部项目，不能先截取可见项目或查询日期。
    month_hours = (
        PayrollApprovedCost.objects.filter(
            row_id=OuterRef("row_id"), project__isnull=False, hours__gt=0
        )
        .values("row_id")
        .annotate(total=Sum("hours"))
        .values("total")
    )
    facts = _current(
        PayrollApprovedCost.objects.filter(project_id__in=project_ids, day__range=(start, end)),
        "row__close__month",
    ).annotate(month_hours=Subquery(month_hours))
    amounts = defaultdict(Fraction)
    missing = set()
    for project, day, hours, denominator, state, taxable, arrears in facts.values_list(
        "project_id",
        "day",
        "hours",
        "month_hours",
        "row__close__draft__state",
        "row__snapshot__columns__AU",
        "row__snapshot__columns__AS",
    ):
        # 仅有试算快照未锁账、缺薪资依据或有效分母均不以零补齐。
        if state != "LOCKED" or taxable is None or arrears is None or not denominator or hours <= 0:
            missing.add((project, day))
            continue
        # 现金应发 = 报税工资 AU - 补发应报税 AS，不混入单位社保等雇主成本。
        gross = Fraction(taxable) - Fraction(arrears)
        amounts[project, day] += gross * Fraction(hours) / Fraction(denominator)
    return dict(amounts), missing
