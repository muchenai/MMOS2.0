"""汇总本人、带教、成果补贴，复用 Offer 就高与截尾样本公式，冻结版本化工资供数。"""

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Q
from ninja.errors import HttpError

from modules.annotation.models import AttendanceMonthEffective
from modules.hr import services as hr
from modules.hr.models import Person
from modules.integration.models import FeishuPersonalAttendanceRead
from modules.organization.services import payroll_calendar_evidence

from ..models import (
    MonthlySalaryAdjustment,
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollFunctionalAttendanceOverride,
    PayrollProfileVersion,
)
from . import rate_evidence as rates
from .commission_calculation import ZERO, text, tier, unique
from .monthly_salary_formulas import manager_performance, pm_guaranteed_commission
from .monthly_salary_inputs import _money as salary_source_amount
from .monthly_source_releases import read_publication
from .salary_precision import exact_amount, sum_parts

D = Decimal


def manual_items(month, inputs, amounts, allocations, issues):
    refs = defaultdict(list)
    for pid, row in unique(inputs["teaching"], lambda x: x["manager_id"]).items():
        income, profit = D(row["learner_income"]), D(row["learner_profit"])
        if profit > income:
            raise HttpError(422, "学员利润不能高于其不含税收入")
        expected = max(ZERO, profit) * tier(profit / income if income else None)
        amount = D(row["amount"])
        if amount != expected:
            raise HttpError(422, "手录带教提成与学员单独算档的结果不符")
        amounts[pid]["TEACHING"] = amount
        refs[pid].append("手录带教核定：" + row["basis"])
    awards = unique(inputs["awards"], lambda x: x["learner_id"])
    known = set(Person.objects.filter(pk__in=awards).values_list("pk", flat=True))
    for learner_id, row in awards.items():
        if (
            learner_id == row["manager_id"]
            or date.fromisoformat(row["review_date"]).replace(day=1) != month
        ):
            raise HttpError(422, "成果补贴需本月评审通过且在职的另一名学员")
        if learner_id not in known:
            issues.append(f"成果补贴学员 #{learner_id} 缺少人员主库依据")
        pid = row["manager_id"]
        amounts[pid]["AWARD"] += D(3000)
        allocations.append(
            {
                "source": f"award:{learner_id}",
                "line": f"award:{learner_id}",
                "project_id": None,
                "person_id": pid,
                "role": "AWARD",
                "amount": "3000",
                "basis": row["basis"],
            }
        )
        refs[pid].append("学员结业评审及在职依据：" + row["basis"])
    return refs


def _offer(version_rows, month, end, working, issues, pid):
    if not version_rows or any(v.status != "EFFECTIVE" for v in version_rows):
        issues.append(f"人员 #{pid} 缺少无冲突的在期薪资档案，无法核实 Offer 保底")
        return None
    # 同月多个档案沿用同一保底可复用；不同金额/截止日禁止擅选最新版本。
    policies = {(v.pm_guaranteed_performance, v.pm_guaranteed_until) for v in version_rows}
    if len(policies) != 1:
        issues.append(f"人员 #{pid} 当月保底版本口径不一致")
        return None
    amount, until = policies.pop()
    if amount is None and until is None or amount == 0:
        return ZERO
    if amount is None or until is None:
        issues.append(f"人员 #{pid} 的 Offer 保底金额和截止日不完整")
        return None
    if until < month:
        return ZERO
    if until >= end:
        return amount  # 满整月不看本人出勤，甚至不依赖日历封口。
    if not working:
        issues.append(f"人员 #{pid} 保底月中到期，缺少完整企业工作日历")
        return None
    return pm_guaranteed_commission(
        commission=0,
        monthly_guarantee=amount,
        required_days=len(working),
        covered_workdays=sum(day <= until for day in working),
    )


def _assessments(rows):
    by_number = dict(
        Person.objects.filter(
            employee_no__in=[r["employee_no"] for r in rows if r["employee_no"]]
        ).values_list("employee_no", "pk")
    )
    resolved = []
    for row in rows:
        number, pid = row["employee_no"], row["person_id"]
        if number and (number not in by_number or pid is not None and by_number[number] != pid):
            raise HttpError(422, "所选员工的工号无效或与员工记录不一致，请重新选择员工")
        if not number and not pid:
            raise HttpError(422, "请先选择员工（需包含有效员工编号），暂不支持仅按姓名匹配")
        resolved.append({**row, "person_id": by_number[number] if number else pid})
    return unique(resolved, lambda x: x["person_id"])


def _versions(month, end):
    return (
        PayrollProfileVersion.objects.filter(effective_from__lte=end)
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
        .exclude(status="SUPERSEDED")
    )


def _people_and_policies(month, end, recipients, effective):
    profiles = defaultdict(list)
    for v in (
        effective.filter(profile__person_id__in=recipients).select_related("profile").order_by("pk")
    ):
        profiles[v.profile.person_id].append(v)
    people = {
        p.pk: p
        for p in Person.objects.filter(pk__in=recipients).only(
            "person_id", "employee_no", "name", "hire_date", "employment_status"
        )
    }
    working = None
    if any(
        v.pm_guaranteed_until and month <= v.pm_guaranteed_until < end
        for arr in profiles.values()
        for v in arr
    ):
        working, _ = payroll_calendar_evidence(month, end)
    return people, profiles, working


def _has_offer(profiles, month):
    # 金额或截止日仅填一半的在期档案也须核对，不能用“无提成”声明越过。
    return any(
        v.pm_guaranteed_performance != 0
        and (v.pm_guaranteed_performance is not None or v.pm_guaranteed_until is not None)
        and (v.pm_guaranteed_until is None or v.pm_guaranteed_until >= month)
        for v in profiles
    )


ASSESSMENT_FIELD_LABELS = {
    "leverage": "经理岗位系数",
    "base_score": "经理基础达标分",
    "evidence_score": "经理价值举证分",
    "base_amount": "绩效基数",
    "factor": "考核系数",
    "amount": "绩效金额",
}
ASSESSMENT_KIND_LABELS = {
    "MANAGER": "经理",
    "STAFF": "专员/主管",
    "NOT_APPLICABLE": "不适用职能绩效",
    "PROJECT_ONLY": "仅核对项目提成",
}
ASSESSMENT_REQUIRED_FIELDS = {
    "MANAGER": ("leverage", "base_score", "evidence_score"),
    "STAFF": ("base_amount", "factor", "amount"),
    "NOT_APPLICABLE": (),
    "PROJECT_ONLY": (),
}


def validate_assessment_fields(row):
    kind = row["kind"]
    expected = ASSESSMENT_REQUIRED_FIELDS.get(kind, ())
    expected_set = set(expected)
    filled = {k for k in ASSESSMENT_FIELD_LABELS if row.get(k) is not None}
    missing = [ASSESSMENT_FIELD_LABELS[k] for k in expected if k not in filled]
    extra = [
        ASSESSMENT_FIELD_LABELS[k] for k in ASSESSMENT_FIELD_LABELS if k in filled - expected_set
    ]
    kind_label = ASSESSMENT_KIND_LABELS.get(kind, kind)
    if missing:
        raise HttpError(422, f"人员类别为「{kind_label}」时，请补齐必填项：{'、'.join(missing)}")
    if extra:
        if not expected:
            raise HttpError(
                422, f"人员类别为「{kind_label}」时无需填写绩效数值，请清空：{'、'.join(extra)}"
            )
        raise HttpError(
            422, f"人员类别为「{kind_label}」时请勿填写其他类别栏位：{'、'.join(extra)}"
        )
    return filled


def _assessment_ai(row, samples, issues):
    fields = validate_assessment_fields(row)
    if row["kind"] == "MANAGER":
        try:
            return manager_performance(
                positive_manager_totals=samples, **{k: row[k] for k in fields}
            )
        except ValueError as exc:
            issues.append(f"人员 #{row['person_id']} 职能绩效：{exc}")
            return None
    if row["kind"] == "STAFF":
        value = D(row["base_amount"]) * D(row["factor"])
        if value != D(row["amount"]):
            raise HttpError(422, "专员/主管的「绩效基数 × 考核系数」与「绩效金额」不一致，请核对")
        return value
    if row["kind"] == "NOT_APPLICABLE":
        return ZERO
    if row["kind"] == "PROJECT_ONLY":
        return None  # 只核对 AH，不能据此断言 AI 不适用。
    raise HttpError(422, "人员类别无效，请重新选择")


def _check_salary_columns(columns, pid, issues):
    # 不能将超出月薪精度或范围的数额永久过账，造成“提成非空、工资却读不到”的假完整。
    if any(salary_source_amount(v) is None for v in columns.values()):
        issues.append(f"人员 #{pid} 的 AH/AI 超出月薪供数精度或金额范围，须复核")


def _out_of_period_people(month, end, people):
    left_ids = [pid for pid, p in people.items() if p.employment_status == "LEFT"]
    exits = hr.payroll_confirmed_exits(left_ids) if left_ids else {}
    prior_exits = {pid for pid, day in exits.items() if day < month}
    future_hires = {pid for pid, p in people.items() if p.hire_date and p.hire_date > end}
    return prior_exits, future_hires


def _eligible_period_people(month, end, candidate_ids, people, profiles):
    """核验独立于本次考核的当期在职、薪档、考勤或补扣事实；拒绝次月入职与无补扣依据的往月离职人员。"""
    ids = {pid for pid in candidate_ids if pid in people}
    if not ids:
        return set()
    prior_exits, future_hires = _out_of_period_people(month, end, {pid: people[pid] for pid in ids})
    explicit = set(
        MonthlySalaryAdjustment.objects.filter(
            draft__cycle__month=month, person_id__in=ids
        ).values_list("person_id", flat=True)
    )
    explicit.update(
        rates.trial_people()
        .filter(pk__in=ids)
        .filter(rates.confirmed_fee_people(month))
        .values_list("pk", flat=True)
    )
    cycle = PayrollAttendanceCycle.objects.filter(month=month).only("pk").first()
    if cycle is not None:
        approved_rates = rates.rate_entries(cycle)
        explicit.update(pid for pid in ids if str(pid) in approved_rates)
    for group in ("benefits", "training", "insurance"):
        pub = read_publication(group, month=month, person_ids=ids)
        for pid, row in pub.get("rows", {}).items():
            if pid in ids and any(
                v not in (None, False, "", "0", "0.00", []) for v in row.values()
            ):
                explicit.add(pid)
    explicit -= future_hires
    att = set(
        PayrollFunctionalAttendanceOverride.objects.filter(
            cycle__month=month, person_id__in=ids
        ).values_list("person_id", flat=True)
    )
    att.update(
        AttendanceMonthEffective.objects.filter(
            month__month=month, is_removed=False, person_id__in=ids
        ).values_list("person_id", flat=True)
    )
    att.update(
        FeishuPersonalAttendanceRead.objects.filter(
            month=month, state="SUCCESS", person_id__in=ids
        ).values_list("person_id", flat=True)
    )
    fusion_qs = PayrollAttendanceFusionRow.objects.filter(cycle__month=month, person_id__in=ids)
    att.update(fusion_qs.values_list("person_id", flat=True))
    remaining = ids - explicit - prior_exits - future_hires
    in_period = {pid for pid in remaining if profiles.get(pid)}
    need_assign = remaining - in_period
    if need_assign:
        assigns = hr.payroll_period_assignments(list(need_assign), month, end)
        in_period.update(pid for pid in need_assign if assigns.get(pid))
    return explicit | (att - prior_exits - future_hires) | in_period


def _record_exact_ah(exact_rows, pid, exact_val, display_text):
    frac = exact_amount(exact_val)
    if frac != exact_amount(Decimal(display_text)):
        exact_rows[str(pid)] = {"AH": [frac.numerator, frac.denominator]}
    else:
        exact_rows.pop(str(pid), None)


def _has_nonzero_column(columns):
    return any((amt := salary_source_amount(v)) is not None and amt != 0 for v in columns.values())


def salary_results(month, amounts, refs, inputs, issues, *, exact_rows=None):
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    assessments = _assessments(inputs["assessments"])
    effective = _versions(month, end)
    offer_ids = set(
        effective.filter(
            pm_guaranteed_performance__gt=0, pm_guaranteed_until__gte=month
        ).values_list("profile__person_id", flat=True)
    )
    all_ids = set(amounts) | set(assessments) | offer_ids
    identities, profiles, working = _people_and_policies(month, end, all_ids, effective)
    prior_exits, future_hires = _out_of_period_people(month, end, identities)
    out_of_period = prior_exits | future_hires
    recipients = set(amounts) | set(assessments) | (offer_ids - out_of_period)
    only_assessed = {
        pid
        for pid in assessments
        if not amounts.get(pid) and (pid in out_of_period or not _has_offer(profiles[pid], month))
    }
    check_ids = only_assessed | (recipients & out_of_period)
    eligible_assessed = _eligible_period_people(month, end, check_ids, identities, profiles)
    raw_samples = {
        pid: a.get("PM", ZERO) + a.get("TEACHING", ZERO)
        for pid, a in amounts.items()
        if "PM" in a or "TEACHING" in a
    }
    samples = {pid: v for pid, v in raw_samples.items() if v > 0}
    results = []
    for pid in sorted(recipients):
        person = identities.get(pid)
        if person is None or not person.employee_no:
            issues.append(f"人员 #{pid} 不存在或缺少员工编号，不能按姓名代匹配")
        elif pid in future_hires or (pid in check_ids and pid not in eligible_assessed):
            issues.append(
                f"人员 #{pid} 缺少本月在职、薪资档案、考勤或补扣依据，不能纳入本期绩效供数"
            )
        a = amounts.get(pid, {})
        columns, guarantee = {}, None
        prof = profiles[pid]
        has_offer = pid not in out_of_period and _has_offer(prof, month)
        if "PM" in a or "TEACHING" in a or "AWARD" in a or has_offer:
            guarantee = _offer(prof, month, end, working, issues, pid) if has_offer else ZERO
            if has_offer:
                refs[pid].extend(f"payroll-profile-version:{v.pk}" for v in prof)
        elif a:
            guarantee = ZERO
        if guarantee is not None:
            # 3,000 元是成果补贴，不进入经理提成样本、不被 Offer 保底吸收。
            commission = sum((v for key, v in a.items() if key != "AWARD"), ZERO)
            best = guarantee if exact_amount(guarantee) >= exact_amount(commission) else commission
            ah_val = sum_parts([best, a.get("AWARD", ZERO)])
            columns["AH"] = text(ah_val)
            if exact_rows is not None:
                _record_exact_ah(exact_rows, pid, ah_val, columns["AH"])
        row = assessments.get(pid)
        if row:
            if row.get("no_project_commission"):
                if a or has_offer:
                    raise HttpError(422, "无项目提成声明与角色分配或有效 Offer 保底矛盾")
                columns["AH"] = "0"
            refs[pid].append("职能考核依据：" + row["basis"])
            if (value := _assessment_ai(row, samples.values(), issues)) is not None:
                columns["AI"] = text(value)
            if row["kind"] == "PROJECT_ONLY" and "AH" not in columns:
                issues.append(f"人员 #{pid} 缺少 AH 项目、保底或明确无提成的依据")
        if pid in prior_exits and _has_nonzero_column(columns):
            issues.append(
                f"人员 #{pid} 已于本月前离职，有额提成或绩效须走补发渠道，不能作为当期 AH/AI 过账"
            )
        _check_salary_columns(columns, pid, issues)
        results.append(
            dict(
                person_id=pid,
                employee_no=person.employee_no if person else "",
                name=person.name if person else "",
                components={k: text(v) for k, v in a.items()},
                salary_columns=columns,
                guarantee=text(guarantee),
                manager_sample=text(samples.get(pid)),
                basis=refs[pid],
            )
        )
    return results


def completed_salary_results(
    month,
    published_rows,
    inputs,
    issues,
    *,
    base_version=1,
    target_version=None,
    prior_versions=None,
    prior_exact=None,
):
    """以上一已发布版为底，只添有独立依据的缺列。经理样本与原角色金额均保持冻结。"""
    if not inputs["assessments"] or any(v for k, v in inputs.items() if k != "assessments"):
        raise HttpError(422, "绩效补充须有逐人核定依据，不接受成本、角色、带教或亏损参数")
    assessments = _assessments(inputs["assessments"])
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    people, profiles, working = _people_and_policies(month, end, assessments, _versions(month, end))
    prior_exits, future_hires = _out_of_period_people(month, end, people)
    out_of_period = prior_exits | future_hires
    rows = {r["person_id"]: r for r in published_rows}
    new_candidates = {
        pid
        for pid in assessments
        if pid not in rows and (pid in out_of_period or not _has_offer(profiles[pid], month))
    }
    eligible_new = _eligible_period_people(month, end, new_candidates, people, profiles)
    row_versions = {
        str(r["person_id"]): int((prior_versions or {}).get(str(r["person_id"]), base_version))
        for r in published_rows
    }
    exact_rows = dict(prior_exact or {})
    samples = [D(r["manager_sample"]) for r in published_rows if r["manager_sample"] is not None]
    for pid, row in assessments.items():
        person = people.get(pid)
        old = rows.get(pid)
        if (
            not person
            or not person.employee_no
            or (old and old["employee_no"] != person.employee_no)
        ):
            raise HttpError(422, "绩效补充人员不存在、缺少工号或与原过账身份不符")
        if pid in future_hires or (pid in new_candidates and pid not in eligible_new):
            issues.append(
                f"人员 #{pid} 缺少本月在职、薪资档案、考勤或补扣依据，不能通过补充纳入本期绩效供数"
            )
        prior = old or {
            "person_id": pid,
            "employee_no": person.employee_no,
            "name": person.name,
            "components": {},
            "manager_sample": None,
            "guarantee": None,
            "basis": [],
            "salary_columns": {},
        }
        columns = prior["salary_columns"]
        if (row["kind"] != "PROJECT_ONLY" and "AI" in columns) or (
            (row["kind"] == "PROJECT_ONLY" or row["no_project_commission"]) and "AH" in columns
        ):
            raise HttpError(
                409, f"{person.name}（{person.employee_no}）的该项结果已确认，不能用补充发布覆盖"
            )
        added = {}
        basis = [*prior["basis"], "工资供数补充依据：" + row["basis"]]
        guarantee = prior["guarantee"]
        if "AH" not in columns:
            has_offer = pid not in out_of_period and _has_offer(profiles[pid], month)
            if row["no_project_commission"]:
                if prior["components"] or has_offer:
                    raise HttpError(422, "无项目提成声明与角色分配或有效 Offer 保底矛盾")
                added["AH"] = "0"
            elif has_offer and not prior["components"]:
                value = _offer(profiles[pid], month, end, working, issues, pid)
                if value is not None:
                    guarantee = added["AH"] = text(value)
                    _record_exact_ah(exact_rows, pid, value, added["AH"])
                    basis.extend(f"payroll-profile-version:{v.pk}" for v in profiles[pid])
        if (value := _assessment_ai(row, samples, issues)) is not None:
            added["AI"] = text(value)
        if pid in prior_exits and _has_nonzero_column(added):
            issues.append(
                f"人员 #{pid} 已于本月前离职，有额提成或绩效须走补发，不能通过补充过账当期 AH/AI"
            )
        _check_salary_columns(added, pid, issues)
        if not added:
            issues.append(f"人员 #{pid} 没有可发布的缺列，请核对绩效、保底或不适用依据")
        rows[pid] = {
            **prior,
            "salary_columns": {**columns, **added},
            "guarantee": guarantee,
            "basis": basis,
        }
        if target_version is not None:
            row_versions[str(pid)] = target_version
    ordered = [rows[pid] for pid in sorted(rows)]
    if prior_versions is None and prior_exact is None and target_version is None:
        return ordered
    return ordered, row_versions, exact_rows
