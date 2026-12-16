"""二期月薪只读试算。没有上游依据的列为 None，不能导出或晋级正式批次。"""

import calendar
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr import services as hr
from modules.hr.models import Person
from modules.organization.services import payroll_calendar_evidence

from ..models import (
    MonthlySalaryAdjustment,
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollProfileVersion,
)
from .attendance_fusion import sealed_pay_inputs
from .monthly_adjustments import adjustment_snapshot, draft_month
from .monthly_salary_formulas import prorated_allowance, salary_base_columns
from .monthly_salary_inputs import confirmed_source_inputs, finish_trial_columns
from .monthly_source_releases import published_people, source_read_scope
from .payroll_access import PERM_MONTHLY_SALARY_TRIAL, require_payroll_permission

ZERO = Decimal(0)
COLUMNS = (
    *"ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    *(f"A{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    *(f"B{c}" for c in "ABCDEF"),
)
PENDING = (
    "各行按来源列出缺数；未确认的补贴和税费不计为零。草稿对账不等于锁账。",
    "核对范围合并封口考勤、有期内档案、权威发布件和已核手工记录；来源不全时不是最终发薪名单。",
)


def _text(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value) if value is not None else None


def _annual(row, start, end):
    evidence = row.feishu_details_json or {}
    if row.functional_source == PayrollAttendanceFusionRow.FunctionalSource.RESIGNED_EXCEL_IMPORT:
        # 老版月度补导把缺失年假列也归零；仅正数或明确有数值的年假列可信。
        if row.leave_annual_days > 0 or (
            isinstance(evidence, dict) and evidence.get("annual_leave_observed") is True
        ):
            return row.leave_annual_days
        return None
    leaves = evidence.get("leaves") if isinstance(evidence, dict) else None
    if not isinstance(leaves, list):
        return None
    confirmed = ZERO
    in_month = ZERO
    seen = set()
    for item in leaves:
        if not isinstance(item, dict):
            return None
        if item.get("category") != "annual":
            continue
        try:
            first, last = (
                date.fromisoformat(item["start_date"]),
                date.fromisoformat(item["end_date"]),
            )
            if not isinstance(item["days"], (str, int, Decimal)) or isinstance(item["days"], bool):
                return None
            days = Decimal(item["days"])
            if not days.is_finite() or days < 0 or first > last or days > (last - first).days + 1:
                return None
            instance = item.get("instance_code")
            if instance and instance in seen:
                return None
            if instance:
                seen.add(instance)
            confirmed += days
            if start <= first <= last <= end:
                in_month += days
            else:
                raw = item.get("paid_workdates")
                if (
                    not isinstance(raw, list)
                    or len(raw) > 366
                    or not instance
                    or not re.fullmatch(r"[0-9a-f]{64}", str(item.get("work_calendar_digest", "")))
                ):
                    return None
                dates = {date.fromisoformat(value) for value in raw}
                if (
                    len(dates) != days
                    or len(dates) != len(raw)
                    or any(not first <= day <= last for day in dates)
                ):
                    return None
                in_month += sum(start <= day <= end for day in dates)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return None
    # 没有年假记录时，旧版快照未区分「零天」和「来源未接通」，不可据此发薪。
    if confirmed == row.leave_annual_days and (
        confirmed > 0 or evidence.get("annual_leave_observed") is True
    ):
        return in_month
    return None


def _pay_kind(raw):
    if hr.scheduling_employment_category(raw) == "INTERN":
        return "INTERN"
    value = hr.normalize_onboarding_employment_type(raw)
    if value in {"PART_TIME_LABOR", "REEMPLOYED"}:
        return "PART_TIME"
    return "FULL_TIME" if value == "FULL_TIME" else None


def _segments(versions, kind, start, end, hire_date, workdays):
    if not versions or any(v.status != "EFFECTIVE" for v in versions):
        raise ValueError("缺少有效薪资档案，或存在未处理的版本冲突。")
    scope_start = max(start, hire_date or start)
    if scope_start > end:
        raise ValueError("员工入职日期与工资归属月不符。")
    cursor = scope_start
    segments, used = [], []
    for ver in versions:
        left, right = max(scope_start, ver.effective_from), min(end, ver.effective_to or end)
        if right < scope_start:
            continue
        if left != cursor or right < left:
            raise ValueError("薪资标准版本存在空档或重叠，不能自动分段。")
        segment = {}
        for key in ("p", "a", "m"):
            amount = getattr(ver, f"{key}_amount")
            if ver.is_probation and kind == "FULL_TIME" and key in {"p", "a"}:
                amount *= ver.probation_ratio
            segment[f"{key}_amount"] = amount
            segment[f"{key}_unit"] = getattr(ver, f"{key}_unit")
        if right < end and workdays is None:
            raise ValueError("分段工资缺少与封口应出勤一致的企业工作日历。")
        segment["days_before_next"] = (
            Decimal(sum(left <= day <= right for day in workdays)) if right < end else None
        )
        segments.append(segment)
        used.append(ver)
        if right != end:
            cursor = right + timedelta(days=1)
        elif ver is not versions[-1]:
            raise ValueError("薪资标准版本存在重叠。")
    if not used or (used[-1].effective_to or end) < end:
        raise ValueError("薪资标准未覆盖计算区间。")
    return segments, used


def _retention(profile, used, kind, month, row, values, issues):
    """只消费已入档的资格区间，不能把尚未接通的资格计算默认为不合格。"""
    if any(v.change_type == "INTERN_RETENTION" and v.effective_from >= month for v in used):
        return ZERO
    effective, cancelled = (
        profile.retention_subsidy_effective_month,
        profile.retention_subsidy_cancelled_month,
    )
    if effective is None or month < effective:
        return None
    if cancelled is not None and month >= cancelled and not profile.retention_subsidy_active:
        return ZERO
    if kind != "INTERN" or row is None or values["O"] is None:
        return None
    if not profile.retention_subsidy_active or cancelled or row.employment_status != "EMPLOYED":
        return None
    if profile.retention_subsidy_amount != Decimal(500):
        issues.append("稳岗档案标准与月薪折算规则不一致，须核对。")
        return None
    return prorated_allowance(eligible=True, required_days=values["L"], paid_days=values["O"])


@sensitive_variables()
def _trial_row(person, row, versions, cycle, start, end, workdays, statutory, ordinal):
    values = dict.fromkeys(COLUMNS)
    entity_id = None
    issues = []
    kind = _pay_kind(person.employment_type)
    employee_no = (row.employee_no if row else person.employee_no) or ""
    name = row.person_name if row else person.name
    values.update(B=ordinal, C=employee_no, E=name, G=person.employment_type)
    if not employee_no:
        issues.append("缺少员工编号，不能以姓名代替。")
    if not kind:
        issues.append("用工类型未明确，不能选择计薪分支。")
    if row is None:
        issues.append("本月有薪资档案，但封口考勤缺行。")
    else:
        facts = sealed_pay_inputs(row, cycle.sealed_at)
        required, attendance = facts["required_work_days"], facts["total_attendance_days"]
        values.update(
            H=row.department_name,
            I=row.position_name,
            L=required,
            M=attendance,
            AF=facts["project_performance_amount"],
            AG=facts["project_extra_amount"],
        )
        if workdays is None or len(workdays) != required:
            workdays, statutory = None, None
        values["N"] = statutory
        if statutory is None:
            issues.append("企业日历尚不能确认本月国家法定计薪日数（不按连休天数推算）。")
        values["Q"] = _annual(row, start, end)
        if values["Q"] is None:
            issues.append("带薪年假来源未确认，或跨月审批尚未分摊。")
        if required > 0 and attendance >= 0:
            values["P"] = max(attendance - required, ZERO)
            if kind == "INTERN":
                values["O"] = min(attendance, required)
            elif kind == "FULL_TIME" and (attendance >= required or statutory is not None):
                values["O"] = min(required, attendance + (statutory or 0))
        else:
            issues.append("封口应出勤或有效出勤不合法。")
    try:
        segments, used = _segments(versions, kind, start, end, person.hire_date, workdays)
        after = used[-1]
        entity_id = (
            after.payroll_entity_id if len({v.payroll_entity_id for v in used}) == 1 else None
        )
        types = {v.tax_type for v in used}
        tax = (
            {
                "WAGES_SALARIES": "工资薪金",
                "CONTINUOUS_LABOR": "连续劳务",
                "NON_CONTINUOUS_LABOR": "非连续劳务",
            }.get(after.tax_type)
            if len(types) == 1
            else None
        )
        values.update(
            F=after.payroll_entity_name_snapshot or None,
            J=tax,
            U=after.p_amount,
            V=after.a_amount,
            W=after.m_amount,
            X=segments[0]["p_amount"],
            Y=segments[0]["a_amount"],
            Z=segments[0]["m_amount"],
        )
        if len(used) > 1:
            values.update(
                R=after.get_change_type_display(),
                S=after.effective_from,
                T=segments[0]["days_before_next"] if len(used) == 2 else None,
            )
        if len({v.payroll_entity_id for v in used}) > 1:
            values["F"] = None
            issues.append("月中换主体，正式归属与拆分须按财务确认规则。")
        values["AN"] = _retention(after.profile, used, kind, start, row, values, issues)
        if (
            len(used) > 1
            and row
            and (kind == "PART_TIME" or (values["O"] is not None and values["O"] < required))
        ):
            values["T"] = None
            raise ValueError(
                "多版本且有缺勤或属于兼职协议，缺少逐段核准出勤，不能把差额都归到末段。"
            )
        if values["J"] is None:
            issues.append("不能从一期劳务报税标签推断连续或非连续劳务。")
        if (
            row
            and kind
            and values["P"] is not None
            and (values["O"] is not None or kind == "PART_TIME")
        ):
            # 未知 N 仅在 O 与 N 无关时进入计算。未知 Q 不影响 O/P/AA–AD，AE 仍须留空。
            amounts = salary_base_columns(
                kind=kind,
                required_days=required,
                attendance_days=attendance,
                statutory_days=Decimal(statutory or 0),
                annual_days=values["Q"] or ZERO,
                segments=segments,
            )
            values.update(amounts)
            if values["Q"] is None:
                values["AE"] = None
    except ValueError as exc:
        # 只传预定义业务原因，不返回输入值或原始个人数据。
        issues.append(str(exc))
    return {
        "person_id": person.pk,
        "employee_no": employee_no,
        "name": name,
        "salary_line": row.salary_line if row else "",
        "entity_id": entity_id,
        "profile_versions": [v.version_no for v in versions],
        "columns": {k: _text(v) for k, v in values.items()},
        "issues": issues,
    }


def _month_queries(start):
    end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
    cycle = PayrollAttendanceCycle.objects.filter(
        month=start, status="SEALED", sealed_at__isnull=False
    ).first()
    versions = PayrollProfileVersion.objects.filter(
        effective_from__lte=end, status__in=("EFFECTIVE", "CONFLICT_PENDING")
    ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=start))
    if cycle is None:
        return None, versions, Person.objects.none(), end
    published_ids, _ = published_people(start)
    people = Person.objects.filter(
        Q(pk__in=published_ids)
        | Exists(cycle.fusion_rows.filter(person_id=OuterRef("pk")))
        | Exists(versions.filter(profile__person_id=OuterRef("pk")))
        | Exists(
            MonthlySalaryAdjustment.objects.filter(draft__cycle=cycle, person_id=OuterRef("pk"))
        )
    ).only("person_id", "employee_no", "name", "employment_type", "hire_date")
    return cycle, versions, people, end


@sensitive_variables()
def _build_trial_rows(cycle, versions, page, start, end, *, offset=0, with_deductions=True):
    if not page:
        return []
    ids = [p.pk for p in page]
    sealed = {r.person_id: r for r in cycle.fusion_rows.filter(person_id__in=ids)}
    by_person = defaultdict(list)
    for v in (
        versions.filter(profile__person_id__in=ids)
        .select_related("profile")
        .order_by("effective_from", "sort_order", "pk")
    ):
        by_person[v.profile.person_id].append(v)
    working, statutory = payroll_calendar_evidence(start, end)
    adjustments = {
        r.person_id: adjustment_snapshot(r)
        for r in MonthlySalaryAdjustment.objects.filter(draft__cycle=cycle, person_id__in=ids)
        .select_related("draft__cycle")
        .order_by("person_id", "-version")
        .distinct("person_id")
    }
    facts = confirmed_source_inputs(start, ids)
    deductions = {}
    if with_deductions:
        from .statutory_batches_read import confirmed_deduction_context

        deductions = confirmed_deduction_context(start, ids)
    items = []
    for idx, person in enumerate(page, offset + 1):
        pid = person.pk
        item = _trial_row(
            person, sealed.get(pid), by_person[pid], cycle, start, end, working, statutory, idx
        )
        adjustment = adjustments.get(pid)
        proof = deductions.get(pid, {})
        refs = {
            **facts[pid].references,
            **proof.get("refs", {}),
            "attendance": f"{cycle.pk}@{cycle.version}",
        }
        item["issues"].extend(facts[pid].issues)
        if adjustment:
            refs["adjustment"] = f"{adjustment['id']}@{adjustment['version']}"
        item.update(
            adjustment_version=adjustment["version"] if adjustment else 0,
            adjustment=adjustment,
            source_refs=refs,
            missing_columns=finish_trial_columns(
                item["columns"],
                facts[pid],
                adjustment,
                proof.get("values", {}),
                item["issues"],
                eligible_period=start >= date(2026, 12, 1),
                labor_wages=proof.get("labor_wages", ()),
            ),
        )
        items.append(item)
    return items


@sensitive_variables()
@source_read_scope()
def taxable_wages_for_people(month, person_ids):
    """受信任的导入服务内部调用；绝不从上传内容读取本期 AU，也不反读本批代扣。"""
    start = draft_month(month)
    ids = set(person_ids)
    if not ids:
        return {}
    cycle, versions, people, end = _month_queries(start)
    values = dict.fromkeys(ids)
    if cycle is not None:
        people = people.filter(pk__in=ids).order_by("pk")
        for batch_start in range(0, len(ids), 500):
            page = list(people[batch_start : batch_start + 500])
            if not page:
                break
            for item in _build_trial_rows(cycle, versions, page, start, end, with_deductions=False):
                au = item["columns"]["AU"]
                values[item["person_id"]] = Decimal(au) if au is not None else None
    return values


@sensitive_variables()
@source_read_scope()
def monthly_salary_trial(actor, *, month, employee_no="", offset=0, limit=20):
    require_payroll_permission(actor, PERM_MONTHLY_SALARY_TRIAL)
    start = draft_month(month)
    if (
        type(offset) is not int
        or type(limit) is not int
        or offset < 0
        or not 1 <= limit <= 100
        or not isinstance(employee_no, str)
        or len(employee_no) > 64
    ):
        raise HttpError(422, "分页或员工编号参数无效")
    cycle, versions, people, end = _month_queries(start)
    result = {
        "month": start.strftime("%Y-%m"),
        "state": "NOT_SEALED",
        "sealed_at": None,
        "cycle_version": None,
        "total": 0,
        "items": [],
        "missing_sources": list(PENDING),
        "can_lock": False,
    }
    if cycle is None:
        return result
    if employee_no.strip():
        people = people.filter(
            Q(employee_no=employee_no.strip())
            | Exists(
                cycle.fusion_rows.filter(person_id=OuterRef("pk"), employee_no=employee_no.strip())
            )
        )
    page = list(people.order_by("employee_no", "pk")[offset : offset + limit])
    result.update(
        state="PREVIEW" if cycle.fusion_rows.exists() else "EMPTY",
        sealed_at=cycle.sealed_at,
        cycle_version=cycle.version,
        total=people.count(),
        items=_build_trial_rows(cycle, versions, page, start, end, offset=offset),
    )
    return result
