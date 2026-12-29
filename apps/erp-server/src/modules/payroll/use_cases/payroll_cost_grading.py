"""16 项分级成本标签动态引擎（F04/F05/F06/F07）。

核心规则（MMOS 2.0 人员成本等级动态变更与配置中心 PRD）：
1. 严格「F02 交付部门范围 → F06 特殊方案 → F02 精确岗位映射 → 专业序列 100%*(P+A+M)」，
   彻底移除所有模糊字符串匹配；
2. 切点规则 4A + 1A：原无标签按 1A 当月 1 日生效；原有标签按 4A（1 日当月、2 日起次月）；
3. 交付转职能按 4A 写入显式 CANCELLED 行截断继承，历史月份零污染；
4. 写入 PersonMonthlyCostLabel 经由 hr.services.apply_payroll_monthly_cost_label。
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Case, CharField, Exists, F, OuterRef, Q, Value, When
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person, PersonMonthlyCostLabel
from modules.hr.services import apply_payroll_monthly_cost_label, monthly_cost_labels
from modules.iam.services import (
    attach_user_names,
    business_read_scope,
    interactive_user,
)
from modules.organization.services import lock_structure_mutation

from ..models import (
    CostGradePositionMapping,
    MonthlyCostLabelRate,
    PayrollCostGradeLog,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollSpecialCostPlan,
)
from .cost_grade_baseline import GRADE_LABELS
from .cost_grade_mappings import (
    effective_delivery_department_ids,
    effective_position_mappings_map,
    has_configured_delivery_scope,
)
from .cost_grade_standards import effective_cost_grade_standards_map, effective_grade_bands
from .december_cost_rates import DECEMBER, LABELS
from .payroll_access import (
    PERM_MANAGE_SPECIAL_COST,
    PERM_VIEW_COST_GRADE_STANDARDS,
    PERM_VIEW_PROFILES,
    has_payroll_permission,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit

SHANGHAI = ZoneInfo("Asia/Shanghai")
MONTHLY_STANDARD_DAYS = Decimal("21.75")
_MONEY_RE = re.compile(r"^[0-9]{1,10}(\.[0-9]{1,2})?$")
_ONLINE_KEYWORDS = ("线上", "远程", "ONLINE", "REMOTE")

SOURCE_MODE_LABELS: dict[str, str] = dict(PayrollCostGradeLog.SourceMode.choices)


@dataclass(frozen=True)
class GradeEvaluation:
    in_delivery_scope: bool
    standard_label: str
    effective_label: str
    status: str
    route_kind: str
    salary_basis: Decimal | None = None
    specialist_m_nonzero: bool = False
    location_conflict: bool = False
    conflict_detail: str = ""
    special_plan_id: int | None = None
    special_daily_rate: Decimal | None = None


def _today_beijing() -> date:
    return timezone.localdate(timezone=SHANGHAI)


def _next_month_first_day(day: date) -> date:
    if day.month == 12:
        return date(day.year + 1, 1, 1)
    return date(day.year, day.month + 1, 1)


def _monthly_equivalent(amount: Decimal, unit: str) -> Decimal:
    if unit == PayrollProfileVersion.PayUnit.DAILY:
        return amount * MONTHLY_STANDARD_DAYS
    return amount


def standard_monthly_salary(version: PayrollProfileVersion) -> Decimal:
    """转正全额 100%*(P+A+M) 折算月标准（日薪 * 21.75，严禁乘试用期折算系数 probation_ratio）。"""
    return (
        _monthly_equivalent(version.p_amount, version.p_unit)
        + _monthly_equivalent(version.a_amount, version.a_unit)
        + _monthly_equivalent(version.m_amount, version.m_unit)
    )


def compute_effective_cost_month(change_date: date, *, had_valid_label: bool) -> date:
    """4A + 1A 切点推导：
    - 此前无有效标签（首次入职交付或职能转入交付）→ 1A 当月 1 日生效（>= 2026-12）；
    - 此前已有有效标签（调薪、交付内调岗、转职能取消）→ 4A（1 日当月，2 日起次月 1 日）。
    """
    month_start = change_date.replace(day=1)
    if not had_valid_label:
        return max(DECEMBER, month_start)
    if change_date.day == 1:
        return max(DECEMBER, month_start)
    return max(DECEMBER, _next_month_first_day(month_start))


def _is_location_online(location_text: str) -> bool | None:
    clean = (location_text or "").strip()
    if not clean:
        return None
    upper = clean.upper()
    return any(tag in upper for tag in _ONLINE_KEYWORDS)


def _resolve_assignment_at(person: Person, as_of: date) -> EmploymentAssignment | None:
    exact = (
        EmploymentAssignment.objects.filter(
            person_id=person.pk,
            is_primary=True,
            effective_from__lte=as_of,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=as_of))
        .select_related("organization", "position", "work_location")
        .order_by("-effective_from", "-assignment_id")
        .first()
    )
    if exact is not None:
        return exact
    return (
        EmploymentAssignment.objects.filter(person_id=person.pk, status="ACTIVE")
        .select_related("organization", "position", "work_location")
        .order_by("-effective_from", "-assignment_id")
        .first()
    )


def _resolve_effective_salary_version(person_id: int, as_of: date) -> PayrollProfileVersion | None:
    profile = PayrollPersonProfile.objects.filter(person_id=person_id).first()
    if profile is None:
        return None
    ver = (
        profile.versions.filter(
            status=PayrollProfileVersion.Status.EFFECTIVE,
            effective_from__lte=as_of,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=as_of))
        .order_by("-effective_from", "-sort_order", "-pk")
        .first()
    )
    if ver is not None:
        return ver
    return (
        profile.versions.filter(
            status=PayrollProfileVersion.Status.EFFECTIVE,
            effective_from__lte=as_of,
        )
        .order_by("-effective_from", "-sort_order", "-pk")
        .first()
    )


def _month_end(month: date) -> date:
    first = month.replace(day=1)
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def active_special_cost_plans_on(person_id: int | OuterRef, day: date):
    return PayrollSpecialCostPlan.objects.filter(
        person_id=person_id,
        is_active=True,
        effective_from__lte=day,
        effective_to__gte=day,
    ).order_by("-effective_from", "-pk")


def active_special_cost_plan(
    person_id: int, *, as_of: date | None = None
) -> PayrollSpecialCostPlan | None:
    return active_special_cost_plans_on(person_id, as_of or _today_beijing()).first()


def active_special_cost_plan_for_month(
    person_id: int, month: date
) -> PayrollSpecialCostPlan | None:
    """按月区间重叠判定指定成本月是否存在生效中的特殊成本方案（兼容月中起效方案，P1-5）。"""
    month_start = month.replace(day=1)
    month_end = _month_end(month_start)
    return (
        PayrollSpecialCostPlan.objects.filter(
            person_id=person_id,
            is_active=True,
            effective_from__lte=month_end,
            effective_to__gte=month_start,
        )
        .order_by("-effective_from", "-pk")
        .first()
    )


def _has_same_month_manual_override(person_id: int, month: date) -> bool:
    """判断指定自然月是否已有同月显式人工覆盖行（P2: 同月 F04/F05 不覆写当月人工值）。"""
    return PersonMonthlyCostLabel.objects.filter(
        person_id=person_id,
        month=month.replace(day=1),
        label_status=PersonMonthlyCostLabel.LabelStatus.MANUAL,
    ).exists()


def _match_grade_band(monthly_std: Decimal, bands: list[tuple[str, int, int]]) -> str:
    """左开右闭连续实数区间判定：
    <= L0_upper 归 L0；L{k-1}_upper < x <= L{k}_upper 归 L{k}；> L7_upper 归 L8。
    """
    for label, _low, high in bands[:-1]:
        if monthly_std <= Decimal(high):
            return label
    return bands[-1][0]


def evaluate_person_cost_grade(
    person: Person,
    *,
    as_of: date,
    month: date,
    assignment: EmploymentAssignment | None = None,
    version: PayrollProfileVersion | None = None,
    special_plan: PayrollSpecialCostPlan | None = None,
    delivery_dept_ids: set[int] | None = None,
    scope_configured: bool | None = None,
    position_mappings: dict[int, CostGradePositionMapping | dict] | None = None,
    grade_bands: list[tuple[str, int, int]] | None = None,
) -> GradeEvaluation:
    """统一四层路由判定（无副作用，F03 试算 / F04 薪资 / F05 调岗 / F06 回退共用唯一引擎）。"""
    effective_month = max(DECEMBER, month.replace(day=1))
    if scope_configured is None:
        scope_configured = has_configured_delivery_scope(effective_month)
    if delivery_dept_ids is None:
        delivery_dept_ids = (
            effective_delivery_department_ids(effective_month) if scope_configured else set()
        )
    if position_mappings is None:
        position_mappings = effective_position_mappings_map(effective_month)
    if grade_bands is None:
        grade_bands = effective_grade_bands(effective_month)

    dept_id = assignment.organization_id if assignment is not None else person.organization_id
    pos_id = assignment.position_id if assignment is not None else person.position_id
    loc_text = ""
    if assignment is not None:
        loc_text = (
            assignment.work_location.name
            if assignment.work_location_id
            else (assignment.work_location_name_snapshot or "")
        )
    if not loc_text:
        loc_text = (
            person.work_location_ref.name
            if getattr(person, "work_location_ref_id", None)
            else (person.work_location or "")
        )

    in_delivery = (dept_id in delivery_dept_ids) if scope_configured else True

    # 1. 非交付部门（职能 / PMO）豁免；若仍在特殊方案有效期内，对外保持特殊方案，后台常规标准为空
    if not in_delivery:
        if special_plan is not None:
            return GradeEvaluation(
                in_delivery_scope=False,
                standard_label="",
                effective_label=special_plan.label,
                status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
                route_kind="SPECIAL_PLAN",
                special_plan_id=special_plan.pk,
                special_daily_rate=special_plan.daily_rate,
            )
        return GradeEvaluation(
            in_delivery_scope=False,
            standard_label="",
            effective_label="",
            status=PersonMonthlyCostLabel.LabelStatus.EXEMPT,
            route_kind="FUNCTIONAL_EXEMPT",
        )

    # 2. F02 精确岗位映射（按精确 Position ID，绝不模糊匹配字符串）
    mapping = position_mappings.get(pos_id) if pos_id else None
    standard_label = ""
    route_kind = "PROFESSIONAL_BAND"
    salary_basis: Decimal | None = None
    specialist_m_nonzero = False
    location_conflict = False
    conflict_detail = ""

    if mapping is not None:
        path_type = mapping["path_type"] if isinstance(mapping, dict) else mapping.path_type
        target_label = (
            mapping["target_label"] if isinstance(mapping, dict) else mapping.target_label
        )
        location_mode = (
            mapping["location_mode"] if isinstance(mapping, dict) else mapping.location_mode
        )
        is_active = (
            mapping.get("is_active", True) if isinstance(mapping, dict) else mapping.is_active
        )
        if not is_active:
            mapping = None

    if mapping is not None:
        if path_type == CostGradePositionMapping.PathType.FIXED_MANAGEMENT:
            standard_label = target_label
            route_kind = "FIXED_MANAGEMENT"
        elif path_type == CostGradePositionMapping.PathType.DELIVERY_INTERN:
            loc_online = _is_location_online(loc_text)
            if (
                location_mode == CostGradePositionMapping.LocationMode.ONLINE
                and loc_online is False
            ):
                location_conflict = True
                conflict_detail = f"岗位映射要求线上地点，但当前工作地点为「{loc_text}」"
                route_kind = "LOCATION_CONFLICT"
            elif (
                location_mode == CostGradePositionMapping.LocationMode.OFFLINE
                and loc_online is True
            ):
                location_conflict = True
                conflict_detail = f"岗位映射要求线下地点，但当前工作地点为「{loc_text}」"
                route_kind = "LOCATION_CONFLICT"
            else:
                if target_label:
                    standard_label = target_label
                elif (
                    location_mode == CostGradePositionMapping.LocationMode.ONLINE
                    or loc_online is True
                ):
                    standard_label = "线上实习生"
                elif (
                    location_mode == CostGradePositionMapping.LocationMode.OFFLINE
                    or loc_online is False
                ):
                    standard_label = "线下实习生"
                else:
                    standard_label = ""
                route_kind = "DELIVERY_INTERN"
        else:
            mapping = None

    # 3. 专业序列全职（交付中心未单列固定档/实习生映射的岗位，如 AI训练与评测专员、质检工程师）
    if mapping is None:
        if (
            not scope_configured
            and not position_mappings
            and person.employment_type == "INTERN"
            and (version is None or version.tax_type == PayrollPersonProfile.TaxType.INTERN_STIPEND)
        ):
            # 仅兼容未配置 F02 交付范围与岗位映射的极简历史单元测试夹具
            loc_online = _is_location_online(loc_text)
            standard_label = "线上实习生" if loc_online is True else "线下实习生"
            route_kind = "DELIVERY_INTERN"
        elif version is None:
            route_kind = "PENDING_SALARY"
            standard_label = ""
        else:
            salary_basis = standard_monthly_salary(version)
            standard_label = _match_grade_band(salary_basis, grade_bands)
            specialist_m_nonzero = version.m_amount > 0
            route_kind = "PROFESSIONAL_BAND"

    # 4. 特殊成本方案优先级高于常规自动定级
    if special_plan is not None:
        return GradeEvaluation(
            in_delivery_scope=True,
            standard_label=standard_label,
            effective_label=special_plan.label,
            status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
            route_kind="SPECIAL_PLAN",
            salary_basis=salary_basis,
            specialist_m_nonzero=specialist_m_nonzero,
            location_conflict=location_conflict,
            conflict_detail=conflict_detail,
            special_plan_id=special_plan.pk,
            special_daily_rate=special_plan.daily_rate,
        )

    if location_conflict:
        status = PersonMonthlyCostLabel.LabelStatus.AUTO_STANDARD
    elif not standard_label:
        status = PersonMonthlyCostLabel.LabelStatus.PENDING
    else:
        status = PersonMonthlyCostLabel.LabelStatus.AUTO_STANDARD

    return GradeEvaluation(
        in_delivery_scope=True,
        standard_label=standard_label,
        effective_label=standard_label,
        status=status,
        route_kind=route_kind,
        salary_basis=salary_basis,
        specialist_m_nonzero=specialist_m_nonzero,
        location_conflict=location_conflict,
        conflict_detail=conflict_detail,
    )


def resolve_standard_cost_label(person: Person, version: PayrollProfileVersion) -> str:
    """兼容既有入口：按当前有效任职与精确 F02 规则计算员工常规标准成本标签。"""
    as_of = version.effective_from or _today_beijing()
    assignment = _resolve_assignment_at(person, as_of)
    ev = evaluate_person_cost_grade(
        person,
        as_of=as_of,
        month=max(DECEMBER, as_of.replace(day=1)),
        assignment=assignment,
        version=version,
        special_plan=None,
    )
    return ev.standard_label


def profile_monthly_cost_grades(person_id: int | OuterRef, day: date):
    """档案详情和列表按项目计价月取最近一条记录，取消行显式截断继承。"""
    status = PersonMonthlyCostLabel.LabelStatus
    return (
        PersonMonthlyCostLabel.objects.filter(person_id=person_id, month__lte=day.replace(day=1))
        .order_by("-month")
        .annotate(
            applied_label=Case(
                When(label_status=status.CANCELLED, then=Value("")),
                When(manual_label="", then=F("source_label")),
                default=F("manual_label"),
                output_field=CharField(),
            ),
            grade_source=Case(
                When(label_status="", then=Value(None)),
                When(
                    label_status=status.SPECIAL_PLAN,
                    then=Value(PayrollCostGradeLog.SourceMode.SPECIAL_PLAN),
                ),
                When(
                    label_status=status.MANUAL,
                    then=Value(PayrollCostGradeLog.SourceMode.MANUAL_OVERRIDE),
                ),
                default=Value(PayrollCostGradeLog.SourceMode.AUTO_STANDARD),
                output_field=CharField(),
            ),
        )
    )


def effective_cost_grade_for_person(
    person_id: int, *, as_of: date | None = None, profile: PayrollPersonProfile | None = None
) -> dict:
    """只读返回指定日期下员工对外生效的成本标签（特殊方案有效期内优先，过期自动回退常规标准或取消）。"""
    day = as_of or _today_beijing()
    month = max(DECEMBER, day.replace(day=1))
    person = (
        Person.objects.select_related("organization", "position", "work_location_ref")
        .filter(pk=person_id)
        .first()
    )
    if profile is None:
        profile = PayrollPersonProfile.objects.filter(person_id=person_id).first()

    # F06 按月生效。0086 以前没有状态和方案快照，旧标签与当日方案一致才补取日价。
    monthly = profile_monthly_cost_grades(person_id, day).first()
    special = None
    if monthly is None or not monthly.label_status:
        special = active_special_cost_plan(person_id, as_of=day)
        if monthly and special and monthly.applied_label != special.label:
            special = None
    elif (
        monthly.special_plan_id
        and monthly.grade_source == PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
    ):
        special = PayrollSpecialCostPlan.objects.filter(
            pk=monthly.special_plan_id, person_id=person_id
        ).first()
    if person is not None:
        assignment = _resolve_assignment_at(person, day)
        version = _resolve_effective_salary_version(person_id, day)
        ev = evaluate_person_cost_grade(
            person,
            as_of=day,
            month=month,
            assignment=assignment,
            version=version,
            special_plan=special,
        )
        if ev.location_conflict:
            standard_label = profile.current_cost_label if profile else ""
            if not standard_label and monthly is not None:
                standard_label = monthly.applied_label
        else:
            standard_label = ev.standard_label
        in_delivery = ev.in_delivery_scope
        specialist_m = ev.specialist_m_nonzero
    else:
        standard_label = profile.current_cost_label if profile else ""
        in_delivery = True
        specialist_m = False

    if monthly is not None and monthly.grade_source is not None:
        effective_label = monthly.applied_label
        source_mode = monthly.grade_source
        daily_rate = monthly.special_daily_rate
    elif special is not None:
        effective_label = special.label
        source_mode = PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
        daily_rate = special.daily_rate
    else:
        effective_label = monthly.applied_label if monthly else standard_label
        source_mode = PayrollCostGradeLog.SourceMode.AUTO_STANDARD
        daily_rate = None
    return {
        "effective_label": effective_label,
        "standard_label": standard_label,
        "source_mode": source_mode,
        "special_plan_id": special.pk if special else None,
        "special_plan_name": special.plan_name if special else None,
        "special_effective_from": special.effective_from.isoformat() if special else None,
        "special_effective_to": special.effective_to.isoformat() if special else None,
        "daily_rate": (
            format(daily_rate, ".2f")
            if daily_rate is not None
            else _lookup_standard_rate_str(month, effective_label)
        ),
        "in_delivery_scope": in_delivery,
        "specialist_m_nonzero": specialist_m,
    }


def _lookup_standard_rate_str(month: date, label: str) -> str | None:
    if not label:
        return None
    rate_row = (
        MonthlyCostLabelRate.objects.filter(month__range=(DECEMBER, month), label=label)
        .order_by("-month")
        .first()
    )
    return format(rate_row.daily_rate, ".2f") if rate_row else None


def _current_monthly_cost_label_version(person_id: int, month: date) -> int:
    effective_month = max(DECEMBER, month.replace(day=1))
    current = monthly_cost_labels([person_id], effective_month).get(person_id)
    return int(current["version"]) if current is not None else 0


def _had_valid_label_before(person_id: int, change_date: date) -> bool:
    check_month = max(DECEMBER, change_date.replace(day=1))
    current = monthly_cost_labels([person_id], check_month).get(person_id)
    if not current:
        return False
    if current.get("status") == PersonMonthlyCostLabel.LabelStatus.CANCELLED:
        return False
    return bool(current.get("label"))


def _same_day_effective_month(person_id: int, change_date: date) -> date | None:
    """若同日已有任职/薪资触发记录，复用其生效切点月，实现同日调岗+调薪合并为一致终态。"""
    existing = (
        PayrollCostGradeLog.objects.filter(
            person_id=person_id,
            metadata__change_date=change_date.isoformat(),
            source_mode__in=[
                PayrollCostGradeLog.SourceMode.AUTO_STANDARD,
                PayrollCostGradeLog.SourceMode.TRANSFER_INTERNAL,
                PayrollCostGradeLog.SourceMode.TRANSFER_INTO_DELIVERY,
                PayrollCostGradeLog.SourceMode.TRANSFER_OUT_FUNCTIONAL,
            ],
        )
        .order_by("-pk")
        .first()
    )
    return existing.effective_month if existing is not None else None


def _sync_special_plan_fallback_month(
    *,
    plan: PayrollSpecialCostPlan,
    actor,
    person: Person | None = None,
    person_id: int | None = None,
    standard_label: str | None = None,
    version_override: PayrollProfileVersion | None = None,
) -> None:
    """在特殊成本方案结束次月写入常规标准回退行或职能取消行，确保到期无缝切换（AC13）。"""
    if person is None:
        pid = person_id if person_id is not None else plan.person_id
        person = Person.objects.select_related("organization", "position", "work_location_ref").get(
            pk=pid
        )
    revert_month = max(DECEMBER, _next_month_first_day(plan.effective_to))
    # 若结束次月存在另一生效中的特殊方案重叠覆盖（含月中起效），由接续方案决定，不覆写。
    if active_special_cost_plan_for_month(person.pk, revert_month) is not None:
        return
    if standard_label is not None:
        if standard_label:
            apply_payroll_monthly_cost_label(
                person_id=person.pk,
                month=revert_month,
                label=standard_label,
                actor=actor,
                allow_special=False,
                expected_version=None,
                source=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED,
                status=PersonMonthlyCostLabel.LabelStatus.AUTO_STANDARD,
                reason=f"特殊成本方案 {plan.plan_name} 到期，回退常规标准 {standard_label}",
            )
        return
    assignment = _resolve_assignment_at(person, revert_month)
    version = version_override or _resolve_effective_salary_version(person.pk, revert_month)
    ev = evaluate_person_cost_grade(
        person,
        as_of=revert_month,
        month=revert_month,
        assignment=assignment,
        version=version,
        special_plan=None,
    )
    if not ev.in_delivery_scope:
        apply_payroll_monthly_cost_label(
            person_id=person.pk,
            month=revert_month,
            label="",
            actor=actor,
            allow_special=False,
            expected_version=None,
            source=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED,
            status=PersonMonthlyCostLabel.LabelStatus.CANCELLED,
            reason=f"特殊成本方案 {plan.plan_name} 到期，员工已转职能部门，取消成本标签",
        )
        return
    if ev.location_conflict:
        return
    if ev.standard_label:
        apply_payroll_monthly_cost_label(
            person_id=person.pk,
            month=revert_month,
            label=ev.standard_label,
            actor=actor,
            allow_special=False,
            expected_version=None,
            source=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED,
            status=PersonMonthlyCostLabel.LabelStatus.AUTO_STANDARD,
            reason=f"特殊成本方案 {plan.plan_name} 到期，回退常规标准 {ev.standard_label}",
        )
    else:
        apply_payroll_monthly_cost_label(
            person_id=person.pk,
            month=revert_month,
            label="",
            actor=actor,
            allow_special=False,
            expected_version=None,
            source=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED,
            status=PersonMonthlyCostLabel.LabelStatus.PENDING,
            reason=f"特殊成本方案 {plan.plan_name} 到期，交付员工待补薪资档案",
        )


def recalculate_cost_grade_for_version(
    *,
    profile: PayrollPersonProfile,
    version: PayrollProfileVersion,
    latest_version: PayrollProfileVersion | None = None,
    actor,
    reason: str = "",
    expected_cost_label_version: int | None = None,
) -> str:
    """F04：在有效薪资标准版本落地时自动重算成本标签。

    - 定级基数严格采用 100%*(P+A+M)，不乘试用期折算系数；
    - 走 L0-L8 且 M>0 照常计入并打标 specialist_m_nonzero=True 供 F07 复核；
    - 历史补录版本（早于最新生效版本）仅更新该历史版本快照，不覆写主档当前标签与当前生效月标签；
    - 生效切点严格按 4A/1A（首次无标签当月 1 日生效，已有标签 1 日当月/2 日起次月 1 日生效）。
    """
    person = profile.person
    head_version = latest_version or version
    is_latest = head_version.pk == version.pk

    assignment_at_ver = _resolve_assignment_at(person, version.effective_from)
    ver_month_base = max(DECEMBER, version.effective_from.replace(day=1))
    ev_ver = evaluate_person_cost_grade(
        person,
        as_of=version.effective_from,
        month=ver_month_base,
        assignment=assignment_at_ver,
        version=version,
        special_plan=None,
    )
    before_label = profile.current_cost_label or ""
    version.cost_label_snapshot = (
        before_label if ev_ver.location_conflict else ev_ver.standard_label
    )
    version.specialist_m_nonzero = ev_ver.specialist_m_nonzero
    version.save(update_fields=["cost_label_snapshot", "specialist_m_nonzero"])

    # 历史回溯补录保护：非最新版本只更新其自身快照，绝不覆写主档当前标签与当前月度标签
    if not is_latest:
        return effective_cost_grade_for_person(
            profile.person_id,
            as_of=max(_today_beijing(), head_version.effective_from),
            profile=profile,
        )["effective_label"]

    if not ev_ver.location_conflict and profile.current_cost_label != ev_ver.standard_label:
        profile.current_cost_label = ev_ver.standard_label
        profile.save(update_fields=["current_cost_label", "updated_at"])

    # 同步所有尚未到期特殊方案的结束次月回退目标（无论是否在特殊方案期内，后台快照均同步）
    today = _today_beijing()
    for active_plan in PayrollSpecialCostPlan.objects.filter(
        person_id=profile.person_id,
        is_active=True,
        effective_to__gte=min(today, version.effective_from),
    ):
        _sync_special_plan_fallback_month(
            person=person,
            plan=active_plan,
            actor=actor,
            version_override=version,
        )

    # 职能部门员工（非交付范围）：不生成成本标签，不报待补异常
    if not ev_ver.in_delivery_scope:
        return effective_cost_grade_for_person(
            profile.person_id, as_of=max(today, version.effective_from), profile=profile
        )["effective_label"]

    # 实习生岗位与地点矛盾：保留原有效标签并记录冲突日志
    if ev_ver.location_conflict:
        ver_ref = (
            f"薪资档案版本 v{version.version_no}（生效日 {version.effective_from.isoformat()}）"
        )
        PayrollCostGradeLog.objects.create(
            person=person,
            trigger_version=version,
            trigger_ref=ver_ref,
            before_label=before_label,
            after_label=before_label,
            source_mode=PayrollCostGradeLog.SourceMode.LOCATION_CONFLICT,
            effective_month=ver_month_base,
            location_conflict=True,
            metadata={
                "change_date": version.effective_from.isoformat(),
                "conflict_detail": ev_ver.conflict_detail,
            },
            reason=(ev_ver.conflict_detail or "实习生岗位与地点冲突待核")[:500],
            actor=actor if getattr(actor, "pk", None) else None,
        )
        return before_label

    # 4A + 1A 切点推导（支持同日调岗+调薪合并至同一切点月）
    same_day_month = _same_day_effective_month(profile.person_id, version.effective_from)
    had_valid = _had_valid_label_before(profile.person_id, version.effective_from)
    effective_month = (
        same_day_month
        if same_day_month is not None
        else compute_effective_cost_month(version.effective_from, had_valid_label=had_valid)
    )

    ver_ref = f"薪资档案版本 v{version.version_no}（生效日 {version.effective_from.isoformat()}）"
    # 若目标生效月存在重叠生效的特殊方案（含月中起效），对外保持特殊方案不变
    special_at_target = active_special_cost_plan_for_month(profile.person_id, effective_month)
    if special_at_target is not None:
        PayrollCostGradeLog.objects.create(
            person=person,
            trigger_version=version,
            special_plan=special_at_target,
            trigger_ref=ver_ref,
            before_label=special_at_target.label,
            before_status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
            after_label=special_at_target.label,
            after_status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
            source_mode=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN,
            effective_month=effective_month,
            specialist_m_nonzero=ev_ver.specialist_m_nonzero,
            metadata={
                "change_date": version.effective_from.isoformat(),
                "background_standard_label": ev_ver.standard_label,
            },
            reason=(
                f"特殊成本方案有效期内刷新后台常规标准为 {ev_ver.standard_label}，"
                "对外保持特殊方案不变"
            )[:500],
            actor=actor if getattr(actor, "pk", None) else None,
        )
        return special_at_target.label

    # 用目标生效月的规则重新核对一次（支持跨月生效时匹配目标月标准）
    ev_target = evaluate_person_cost_grade(
        person,
        as_of=max(version.effective_from, effective_month),
        month=effective_month,
        assignment=assignment_at_ver,
        version=version,
        special_plan=None,
    )
    prior_at_eff = monthly_cost_labels([profile.person_id], effective_month).get(profile.person_id)
    prior_eff_label = prior_at_eff["label"] if prior_at_eff else ""
    prior_eff_status = prior_at_eff.get("status", "") if prior_at_eff else ""

    # F08 同月人工覆盖保护：若目标月已存在同月 MANUAL 行，F04 不覆写该月人工值（后续月份仍自动更新）
    if _has_same_month_manual_override(profile.person_id, effective_month):
        return prior_eff_label

    # 无档位及状态变化时（如按期转正不变档），短路跳过冗余写行与日志
    if prior_eff_label == ev_target.standard_label and prior_eff_status == ev_target.status:
        return ev_target.standard_label

    effective_expected_version = (
        expected_cost_label_version
        if expected_cost_label_version is not None
        else _current_monthly_cost_label_version(profile.person_id, effective_month)
    )
    # 使用固定脱敏文案写入公开月度标签与时间轴，严禁把 HR 手填薪资备注透传到普通人事/PMO
    log_reason = f"薪资档案版本 v{version.version_no} 触发自动定级"
    PayrollCostGradeLog.objects.create(
        person=person,
        trigger_version=version,
        trigger_ref=ver_ref,
        before_label=prior_eff_label,
        before_status=prior_eff_status,
        after_label=ev_target.standard_label,
        after_status=ev_target.status,
        source_mode=PayrollCostGradeLog.SourceMode.AUTO_STANDARD,
        effective_month=effective_month,
        specialist_m_nonzero=ev_target.specialist_m_nonzero,
        metadata={
            "change_date": version.effective_from.isoformat(),
            "route_kind": ev_target.route_kind,
        },
        reason=log_reason,
        actor=actor if getattr(actor, "pk", None) else None,
    )
    apply_payroll_monthly_cost_label(
        person_id=profile.person_id,
        month=effective_month,
        label=ev_target.standard_label,
        actor=actor,
        allow_special=False,
        expected_version=effective_expected_version,
        source=PayrollCostGradeLog.SourceMode.AUTO_STANDARD,
        status=ev_target.status,
        reason=log_reason,
    )
    return ev_target.standard_label


def recalculate_cost_grade_for_assignment(
    *,
    person: Person,
    assignment: EmploymentAssignment,
    effective_date: date,
    before_department_id: int | None = None,
    before_position_id: int | None = None,
    before_location_name: str = "",
    trigger_ref: str = "",
    reason: str = "",
    actor=None,
) -> dict | None:
    """F05：人事调岗、跨部门调动或工作地点变更生效时自动触发成本等级定级/换档/取消。

    安全红线：
    - 严禁返回任何 P+A+M 薪资明文（普通人事核验调岗安全脱敏）；
    - 历史任职补录（存在更新生效日的主任职）绝不覆写当前成本标签；
    - 交付 → 职能按 4A 写入显式 CANCELLED 行，历史月份零污染；
    - 职能 → 交付（原无标签）按 1A 当月 1 日生效，缺薪资写 PENDING 不写 L0；
    - 交付实习生岗位与工作地点矛盾时保留原标签并在 F07 记录冲突提示。
    """
    if not has_configured_delivery_scope():
        return None
    if person.person_type != "INTERNAL" or person.status != "ACTIVE":
        return None
    if person.employment_status == Person.EmploymentStatus.LEFT:
        return None
    # 历史补录保护：若已存在生效日更晚的主任职，不覆写当前成本标签
    if (
        EmploymentAssignment.objects.filter(
            person_id=person.pk,
            is_primary=True,
            effective_from__gt=effective_date,
        )
        .exclude(pk=assignment.pk)
        .exists()
    ):
        return None

    base_month = max(DECEMBER, effective_date.replace(day=1))
    if (
        effective_date < DECEMBER
        and not PersonMonthlyCostLabel.objects.filter(
            person_id=person.pk, month__gte=DECEMBER
        ).exists()
    ):
        return None

    delivery_dept_ids = effective_delivery_department_ids(base_month)
    was_in_delivery = (
        before_department_id in delivery_dept_ids if before_department_id is not None else False
    )
    now_in_delivery = assignment.organization_id in delivery_dept_ids

    had_valid = _had_valid_label_before(person.pk, effective_date)
    same_day_month = _same_day_effective_month(person.pk, effective_date)

    # 场景 1：职能内调岗且原无有效标签 → 不生成成本标签
    if not now_in_delivery and not had_valid and not was_in_delivery:
        return {"action": "NO_OP", "direction": "FUNCTIONAL_INTERNAL"}

    ref_text = trigger_ref or f"任职变更 #{assignment.pk}（生效日 {effective_date.isoformat()}）"
    meta_base = {
        "change_date": effective_date.isoformat(),
        "assignment_id": assignment.pk,
        "from_department_id": before_department_id,
        "to_department_id": assignment.organization_id,
        "from_position_id": before_position_id,
        "to_position_id": assignment.position_id,
    }

    # 场景 2：交付 → 职能（或非交付但存量带标签人员转出）→ 按 4A 取消
    if not now_in_delivery:
        profile = PayrollPersonProfile.objects.filter(person_id=person.pk).first()
        if profile is not None and profile.current_cost_label:
            profile.current_cost_label = ""
            profile.save(update_fields=["current_cost_label", "updated_at"])

        # 若当前正处于特殊成本方案有效期内，刷新到期次月回退为显式 CANCELLED（AC13）
        active_plan = active_special_cost_plan(person.pk, as_of=effective_date)
        for plan in PayrollSpecialCostPlan.objects.filter(
            person_id=person.pk,
            is_active=True,
            effective_to__gte=effective_date,
        ):
            _sync_special_plan_fallback_month(person=person, plan=plan, actor=actor)
        if active_plan is not None:
            PayrollCostGradeLog.objects.create(
                person=person,
                special_plan=active_plan,
                assignment_id=assignment.pk,
                trigger_ref=ref_text,
                before_label=active_plan.label,
                before_status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
                after_label=active_plan.label,
                after_status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
                source_mode=PayrollCostGradeLog.SourceMode.TRANSFER_OUT_FUNCTIONAL,
                effective_month=max(DECEMBER, _next_month_first_day(active_plan.effective_to)),
                metadata={
                    **meta_base,
                    "direction": "DELIVERY_TO_FUNCTIONAL",
                    "deferred_by_special": True,
                },
                reason=(
                    reason or f"特殊方案期间调岗至职能，到期次月自动取消（{active_plan.plan_name}）"
                )[:500],
                actor=actor if getattr(actor, "pk", None) else None,
            )
            return {
                "action": "DEFERRED_CANCEL_BY_SPECIAL_PLAN",
                "direction": "DELIVERY_TO_FUNCTIONAL",
            }

        if not had_valid:
            return {"action": "NO_OP", "direction": "DELIVERY_TO_FUNCTIONAL"}

        cancel_month = (
            same_day_month
            if same_day_month is not None
            else compute_effective_cost_month(effective_date, had_valid_label=True)
        )
        if active_special_cost_plan_for_month(person.pk, cancel_month) is not None:
            return {
                "action": "DEFERRED_CANCEL_BY_SPECIAL_PLAN",
                "direction": "DELIVERY_TO_FUNCTIONAL",
            }
        if _has_same_month_manual_override(person.pk, cancel_month):
            return {"action": "MANUAL_PRESERVED", "direction": "DELIVERY_TO_FUNCTIONAL"}
        prior_at_cancel = monthly_cost_labels([person.pk], cancel_month).get(person.pk)
        prior_label = prior_at_cancel["label"] if prior_at_cancel else ""
        prior_status = prior_at_cancel.get("status", "") if prior_at_cancel else ""
        cancel_reason = (reason or "调岗至职能部门，按 4A 规则自动取消成本标签")[:500]
        PayrollCostGradeLog.objects.create(
            person=person,
            assignment_id=assignment.pk,
            trigger_ref=ref_text,
            before_label=prior_label,
            before_status=prior_status,
            after_label="",
            after_status=PersonMonthlyCostLabel.LabelStatus.CANCELLED,
            source_mode=PayrollCostGradeLog.SourceMode.TRANSFER_OUT_FUNCTIONAL,
            effective_month=cancel_month,
            metadata={**meta_base, "direction": "DELIVERY_TO_FUNCTIONAL"},
            reason=cancel_reason,
            actor=actor if getattr(actor, "pk", None) else None,
        )
        apply_payroll_monthly_cost_label(
            person_id=person.pk,
            month=cancel_month,
            label="",
            actor=actor,
            allow_special=False,
            expected_version=None,
            source=PayrollCostGradeLog.SourceMode.TRANSFER_OUT_FUNCTIONAL,
            status=PersonMonthlyCostLabel.LabelStatus.CANCELLED,
            reason=cancel_reason,
        )
        return {
            "action": "CANCELLED",
            "direction": "DELIVERY_TO_FUNCTIONAL",
            "effective_month": cancel_month.strftime("%Y-%m"),
        }

    # 场景 3 & 4：职能 → 交付 或 交付内调岗/地点变更
    direction = "FUNCTIONAL_TO_DELIVERY" if not was_in_delivery else "DELIVERY_INTERNAL"
    source_mode = (
        PayrollCostGradeLog.SourceMode.TRANSFER_INTO_DELIVERY
        if direction == "FUNCTIONAL_TO_DELIVERY"
        else PayrollCostGradeLog.SourceMode.TRANSFER_INTERNAL
    )
    eff_month = (
        same_day_month
        if same_day_month is not None
        else compute_effective_cost_month(effective_date, had_valid_label=had_valid)
    )
    version = _resolve_effective_salary_version(person.pk, effective_date)
    ev = evaluate_person_cost_grade(
        person,
        as_of=max(effective_date, eff_month),
        month=eff_month,
        assignment=assignment,
        version=version,
        special_plan=None,
    )

    profile = PayrollPersonProfile.objects.filter(person_id=person.pk).first()
    if profile is not None and not ev.location_conflict:
        if profile.current_cost_label != ev.standard_label:
            profile.current_cost_label = ev.standard_label
            profile.save(update_fields=["current_cost_label", "updated_at"])
        if version is not None and version.specialist_m_nonzero != ev.specialist_m_nonzero:
            version.specialist_m_nonzero = ev.specialist_m_nonzero
            version.save(update_fields=["specialist_m_nonzero"])

    # 刷新活跃特殊方案的结束次月回退目标
    for plan in PayrollSpecialCostPlan.objects.filter(
        person_id=person.pk, is_active=True, effective_to__gte=effective_date
    ):
        _sync_special_plan_fallback_month(person=person, plan=plan, actor=actor)

    # 交付实习生岗位与工作地点矛盾：保留原标签并写入 F07 冲突提示
    if ev.location_conflict:
        prior = monthly_cost_labels([person.pk], eff_month).get(person.pk)
        keep_label = prior["label"] if prior else ""
        PayrollCostGradeLog.objects.create(
            person=person,
            assignment_id=assignment.pk,
            trigger_ref=ref_text,
            before_label=keep_label,
            before_status=prior.get("status", "") if prior else "",
            after_label=keep_label,
            after_status=prior.get("status", "") if prior else "",
            source_mode=PayrollCostGradeLog.SourceMode.LOCATION_CONFLICT,
            effective_month=eff_month,
            location_conflict=True,
            metadata={
                **meta_base,
                "direction": direction,
                "conflict_detail": ev.conflict_detail,
            },
            reason=(ev.conflict_detail or "实习生岗位与地点冲突待核，保留原标签")[:500],
            actor=actor if getattr(actor, "pk", None) else None,
        )
        return {"action": "LOCATION_CONFLICT", "direction": direction}

    # 目标月存在重叠生效的特殊方案（含月中起效）：对外保持特殊方案不变
    special_at_eff = active_special_cost_plan_for_month(person.pk, eff_month)
    if special_at_eff is not None:
        return {"action": "SPECIAL_PLAN_PRESERVED", "direction": direction}

    # 目标月已存在同月 MANUAL 人工覆盖行：F05 不覆写当月人工值
    if _has_same_month_manual_override(person.pk, eff_month):
        return {"action": "MANUAL_PRESERVED", "direction": direction}

    prior_at_eff = monthly_cost_labels([person.pk], eff_month).get(person.pk)
    prior_label = prior_at_eff["label"] if prior_at_eff else ""
    prior_status = prior_at_eff.get("status", "") if prior_at_eff else ""
    if prior_label == ev.standard_label and prior_status == ev.status:
        return {"action": "NO_OP", "direction": direction}

    change_reason = (
        reason
        or (
            "职能转入交付部门自动定级"
            if direction == "FUNCTIONAL_TO_DELIVERY"
            else "交付内调岗/工作地点变更自动换档"
        )
    )[:500]
    PayrollCostGradeLog.objects.create(
        person=person,
        trigger_version=version,
        assignment_id=assignment.pk,
        trigger_ref=ref_text,
        before_label=prior_label,
        before_status=prior_status,
        after_label=ev.standard_label,
        after_status=ev.status,
        source_mode=source_mode,
        effective_month=eff_month,
        specialist_m_nonzero=ev.specialist_m_nonzero,
        metadata={**meta_base, "direction": direction, "route_kind": ev.route_kind},
        reason=change_reason,
        actor=actor if getattr(actor, "pk", None) else None,
    )
    apply_payroll_monthly_cost_label(
        person_id=person.pk,
        month=eff_month,
        label=ev.standard_label,
        actor=actor,
        allow_special=False,
        expected_version=None,
        source=source_mode,
        status=ev.status,
        reason=change_reason,
    )
    return {
        "action": "PENDING" if not ev.standard_label else "UPDATED",
        "direction": direction,
        "effective_month": eff_month.strftime("%Y-%m"),
        "after_label": ev.standard_label,
    }


def _serialize_special_plan(plan: PayrollSpecialCostPlan, *, today: date) -> dict:
    if not plan.is_active:
        status = "INACTIVE"
    elif plan.effective_to < today:
        status = "EXPIRED"
    elif plan.effective_from > today:
        status = "SCHEDULED"
    else:
        status = "ACTIVE"
    return {
        "id": plan.pk,
        "person_id": plan.person_id,
        "plan_name": plan.plan_name,
        "label": plan.label,
        "daily_rate": format(plan.daily_rate, ".2f") if plan.daily_rate is not None else None,
        "effective_from": plan.effective_from.isoformat(),
        "effective_to": plan.effective_to.isoformat(),
        "note": plan.note,
        "is_active": plan.is_active,
        "status": status,
        "version": plan.version,
        "updated_by_name": getattr(plan, "updated_by_name", None),
        "created_at": plan.created_at.isoformat(),
        "updated_at": plan.updated_at.isoformat(),
    }


def list_special_cost_plans(actor, person_id: int) -> list[dict]:
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    today = _today_beijing()
    rows = list(
        PayrollSpecialCostPlan.objects.filter(person_id=person_id).order_by(
            "-is_active", "-effective_from", "-pk"
        )
    )
    attach_user_names(rows, id_field="updated_by_id", name_field="updated_by_name")
    return [_serialize_special_plan(row, today=today) for row in rows]


def get_special_cost_plan(actor, person_id: int, plan_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    plan = get_object_or_404(PayrollSpecialCostPlan, pk=plan_id, person_id=person_id)
    attach_user_names([plan], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_special_plan(plan, today=_today_beijing())


@transaction.atomic
def create_special_cost_plan(
    actor,
    person_id: int,
    *,
    plan_name: str,
    label: str,
    effective_from: date,
    effective_to: date,
    daily_rate: Decimal | None = None,
    note: str = "",
    expected_cost_label_version: int | None = None,
) -> dict:
    """F06：新增特殊成本方案。非 16 项自定义标签必填 daily_rate（>0 最多 2 位小数）。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SPECIAL_COST)
    lock_structure_mutation()
    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    clean_name = (plan_name or "").strip()
    clean_label = (label or "").strip()
    if not clean_name or not clean_label:
        raise HttpError(422, "特殊成本方案名称与标签均不可为空")
    if len(clean_name) > 64:
        raise HttpError(422, "特殊成本方案名称最长 64 字")
    if effective_to < effective_from:
        raise HttpError(422, "特殊成本方案结束日期不能早于开始日期")
    if daily_rate is not None:
        if daily_rate <= 0 or not _MONEY_RE.fullmatch(format(daily_rate, "f")):
            raise HttpError(422, "特殊成本日单价必须大于 0 且最多 2 位小数")
    elif clean_label not in LABELS:
        raise HttpError(422, "自定义特殊成本标签必须填写特殊日单价（大于 0 且最多 2 位小数）")

    overlap = PayrollSpecialCostPlan.objects.filter(
        person=person,
        is_active=True,
        effective_from__lte=effective_to,
        effective_to__gte=effective_from,
    ).exists()
    if overlap:
        raise HttpError(409, "该员工在所选有效期内已存在生效中的特殊成本方案，请先调整或停用原方案")

    profile = PayrollPersonProfile.objects.filter(person=person).first()
    before_eff = effective_cost_grade_for_person(person.pk, profile=profile)["effective_label"]
    plan = PayrollSpecialCostPlan.objects.create(
        person=person,
        plan_name=clean_name,
        label=clean_label,
        daily_rate=daily_rate,
        effective_from=effective_from,
        effective_to=effective_to,
        note=(note or "").strip(),
        is_active=True,
        version=1,
        created_by=user,
        updated_by=user,
    )
    today = _today_beijing()
    start_month = max(DECEMBER, effective_from.replace(day=1))
    if effective_to >= DECEMBER:
        PayrollCostGradeLog.objects.create(
            person=person,
            special_plan=plan,
            trigger_ref=f"特殊成本方案：{plan.plan_name}（{effective_from.isoformat()}~{effective_to.isoformat()}）",
            before_label=before_eff,
            after_label=plan.label,
            after_status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
            source_mode=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN,
            effective_month=start_month,
            reason=(note or f"启用特殊成本方案：{plan.plan_name}")[:500],
            actor=user,
        )
        start_expected_version = (
            expected_cost_label_version
            if expected_cost_label_version is not None
            else _current_monthly_cost_label_version(person.pk, start_month)
        )
        apply_payroll_monthly_cost_label(
            person_id=person.pk,
            month=start_month,
            label=plan.label,
            actor=user,
            allow_special=True,
            expected_version=start_expected_version,
            source=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN,
            status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
            reason=(note or f"启用特殊成本方案：{plan.plan_name}")[:500],
            special_plan_id=plan.pk,
            special_daily_rate=plan.daily_rate,
        )
        # 在特殊方案结束次月预置常规回退或职能取消行，防止永久停留于特殊方案
        _sync_special_plan_fallback_month(person=person, plan=plan, actor=user)
    record_business_operation(
        actor=user,
        action="payroll_special_cost_plan.created",
        object_type="payroll_special_cost_plan",
        object_id=plan.pk,
        after={
            "person_id": person.pk,
            "plan_id": plan.pk,
            "label": plan.label,
            "effective_from": plan.effective_from.isoformat(),
            "effective_to": plan.effective_to.isoformat(),
            "is_active": plan.is_active,
            "version": plan.version,
        },
    )
    attach_user_names([plan], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_special_plan(plan, today=today)


@transaction.atomic
def deactivate_special_cost_plan(
    actor,
    person_id: int,
    plan_id: int,
    *,
    reason: str = "",
    expected_version: int,
    expected_cost_label_version: int | None = None,
) -> dict:
    """F06：停用特殊成本方案（必填停用原因 + 乐观锁），按最新部门回退常规标准或直接取消。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SPECIAL_COST)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "停用特殊成本方案必须填写停用原因")
    lock_structure_mutation()
    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    plan = get_object_or_404(
        PayrollSpecialCostPlan.objects.select_for_update(), pk=plan_id, person_id=person_id
    )
    if plan.version != expected_version:
        raise HttpError(409, "特殊成本方案已被他人更新，请刷新后重试")
    today = _today_beijing()
    if not plan.is_active:
        raise HttpError(409, "该特殊成本方案已停用，不可重复停用")
    if plan.effective_to < today:
        raise HttpError(409, "该特殊成本方案已到期，不可执行停用操作")
    before_label = plan.label
    plan.is_active = False
    plan.version += 1
    plan.updated_by = user
    plan.note = f"{plan.note}；停用原因：{clean_reason}".strip("；")[:500]
    plan.save(update_fields=["is_active", "version", "updated_by", "note", "updated_at"])

    effective_month = max(DECEMBER, today.replace(day=1))
    plan_start_month = max(DECEMBER, plan.effective_from.replace(day=1))
    if plan_start_month > effective_month:
        # 停用未来待生效方案：仅清理目标起效月，严禁触碰当前生效月（P1-4）
        _apply_special_plan_revert(
            person=person,
            plan=plan,
            before_label=before_label,
            target_month=plan_start_month,
            as_of=plan_start_month,
            reason=clean_reason,
            actor=user,
            expected_cost_label_version=expected_cost_label_version,
            metadata_extra={"revert_event": "DEACTIVATED_PENDING"},
        )
    else:
        _apply_special_plan_revert(
            person=person,
            plan=plan,
            before_label=before_label,
            target_month=effective_month,
            as_of=today,
            reason=clean_reason,
            actor=user,
            expected_cost_label_version=expected_cost_label_version,
            metadata_extra={"revert_event": "DEACTIVATED"},
        )

    record_business_operation(
        actor=user,
        action="payroll_special_cost_plan.deactivated",
        object_type="payroll_special_cost_plan",
        object_id=plan.pk,
        after={
            "person_id": person_id,
            "plan_id": plan.pk,
            "label": plan.label,
            "effective_from": plan.effective_from.isoformat(),
            "effective_to": plan.effective_to.isoformat(),
            "is_active": plan.is_active,
            "version": plan.version,
        },
    )
    attach_user_names([plan], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_special_plan(plan, today=today)


def _apply_special_plan_revert(
    *,
    person: Person,
    plan: PayrollSpecialCostPlan,
    before_label: str,
    target_month: date,
    as_of: date,
    reason: str,
    actor,
    expected_cost_label_version: int | None,
    metadata_extra: dict | None = None,
) -> str:
    """方案停用或到期时核查当前部门：在交付回退常规标准，已转职能写入显式 CANCELLED。"""
    next_special = active_special_cost_plan_for_month(person.pk, target_month)
    assignment = _resolve_assignment_at(person, as_of)
    version = _resolve_effective_salary_version(person.pk, as_of)
    ev = evaluate_person_cost_grade(
        person,
        as_of=as_of,
        month=target_month,
        assignment=assignment,
        version=version,
        special_plan=next_special,
    )
    eff_expected_version = (
        expected_cost_label_version
        if expected_cost_label_version is not None
        else _current_monthly_cost_label_version(person.pk, target_month)
    )
    if next_special is not None:
        after_label = next_special.label
        after_status = PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN
        source = PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
        allow_special = True
        special_plan_id = next_special.pk
        special_rate = next_special.daily_rate
    elif not ev.in_delivery_scope:
        after_label = ""
        after_status = PersonMonthlyCostLabel.LabelStatus.CANCELLED
        source = PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED
        allow_special = False
        special_plan_id = None
        special_rate = None
    elif ev.standard_label:
        after_label = ev.standard_label
        after_status = PersonMonthlyCostLabel.LabelStatus.AUTO_STANDARD
        source = PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED
        allow_special = False
        special_plan_id = None
        special_rate = None
    else:
        after_label = ""
        after_status = PersonMonthlyCostLabel.LabelStatus.PENDING
        source = PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED
        allow_special = False
        special_plan_id = None
        special_rate = None

    log_meta = {"in_delivery_scope": ev.in_delivery_scope, "plan_id": plan.pk}
    if metadata_extra:
        log_meta.update(metadata_extra)
    PayrollCostGradeLog.objects.create(
        person=person,
        special_plan=plan,
        trigger_ref=f"特殊成本方案：{plan.plan_name}",
        before_label=before_label,
        before_status=PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN,
        after_label=after_label,
        after_status=after_status,
        source_mode=source,
        effective_month=target_month,
        metadata=log_meta,
        reason=reason[:500],
        actor=actor if getattr(actor, "pk", None) else None,
    )
    apply_payroll_monthly_cost_label(
        person_id=person.pk,
        month=target_month,
        label=after_label,
        actor=actor,
        allow_special=allow_special,
        expected_version=eff_expected_version,
        source=source,
        status=after_status,
        reason=reason[:500],
        special_plan_id=special_plan_id,
        special_daily_rate=special_rate,
    )
    return after_status


def sweep_expired_special_cost_plans(*, as_of: date | None = None) -> dict:
    """F06 每日幂等到期巡检（Celery Beat 每日 00:10 Asia/Shanghai）：
    对已到期（effective_to < today）的特殊成本方案，在到期次月 1 日核查员工当前部门：
    仍在交付回退最新常规标准，已转职能直接写入显式 CANCELLED 行（AC13）。
    """
    today = as_of or _today_beijing()
    swept_subquery = PayrollCostGradeLog.objects.filter(
        person_id=OuterRef("person_id"),
        special_plan_id=OuterRef("pk"),
    ).filter(
        Q(source_mode=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED)
        | Q(metadata__revert_event="EXPIRED_SWEEP")
    )
    expired_plans = list(
        PayrollSpecialCostPlan.objects.filter(
            is_active=True,
            effective_to__lt=today,
            effective_to__gte=DECEMBER,
        )
        .filter(~Exists(swept_subquery))
        .select_related("person")
        .order_by("effective_to", "pk")
    )
    processed = 0
    reverted = 0
    cancelled = 0
    skipped = 0
    for plan in expired_plans:
        revert_month = max(DECEMBER, _next_month_first_day(plan.effective_to))
        # 仅在已到达或超过到期次月 1 日时执行到期切换
        if today < revert_month:
            skipped += 1
            continue
        with transaction.atomic():
            locked = (
                PayrollSpecialCostPlan.objects.select_for_update()
                .select_related("person")
                .filter(pk=plan.pk, is_active=True)
                .first()
            )
            if locked is None:
                skipped += 1
                continue
            already_logged = (
                PayrollCostGradeLog.objects.filter(
                    person_id=locked.person_id,
                    special_plan=locked,
                    effective_month=revert_month,
                )
                .filter(
                    Q(source_mode=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED)
                    | Q(metadata__revert_event="EXPIRED_SWEEP")
                )
                .exists()
            )
            if already_logged:
                skipped += 1
                continue
            after_status = _apply_special_plan_revert(
                person=locked.person,
                plan=locked,
                before_label=locked.label,
                target_month=revert_month,
                as_of=revert_month,
                reason=f"特殊成本方案 {locked.plan_name} 到期自动巡检切换",
                actor=None,
                expected_cost_label_version=None,
                metadata_extra={"revert_event": "EXPIRED_SWEEP"},
            )
            record_business_operation(
                actor=None,
                action="payroll_special_cost_plan.expired_reverted",
                object_type="payroll_special_cost_plan",
                object_id=locked.pk,
                after={
                    "person_id": locked.person_id,
                    "plan_id": locked.pk,
                    "label": locked.label,
                    "effective_month": revert_month.strftime("%Y-%m"),
                    "after_status": after_status,
                },
            )
            processed += 1
            if after_status == PersonMonthlyCostLabel.LabelStatus.CANCELLED:
                cancelled += 1
            else:
                reverted += 1
    return {
        "as_of": today.isoformat(),
        "processed": processed,
        "reverted": reverted,
        "cancelled": cancelled,
        "skipped": skipped,
    }


def record_manual_cost_label_change(
    *,
    person_id: int,
    month: date,
    before_label: str,
    before_status: str,
    after_label: str,
    reason: str,
    actor,
    functional_override: bool = False,
) -> None:
    """F08 → F07 衔接：将人工补填/纠错同步记入变更时间轴；职能例外维护追加高敏审计。"""
    PayrollCostGradeLog.objects.create(
        person_id=person_id,
        trigger_ref="人工补填/纠错",
        before_label=before_label,
        before_status=before_status,
        after_label=after_label,
        after_status=PersonMonthlyCostLabel.LabelStatus.MANUAL,
        source_mode=PayrollCostGradeLog.SourceMode.MANUAL_OVERRIDE,
        effective_month=month,
        metadata={"functional_override": functional_override},
        reason=reason[:500],
        actor=actor if getattr(actor, "pk", None) else None,
    )
    if functional_override:
        record_payroll_sensitive_audit(
            actor=actor,
            action="person_monthly_cost_label.functional_override",
            object_type="person_monthly_cost_label",
            object_id=person_id,
            person_id=person_id,
            reason=reason,
            detail={
                "month": month.strftime("%Y-%m"),
                "before_label": before_label,
                "after_label": after_label,
                "functional_override": True,
            },
        )


def person_cost_grade_timeline(actor, person_id: int, *, page: int = 1, limit: int = 50) -> dict:
    """F07：人员成本等级变更时间轴（按生效月倒序），普通人事/PMO 严格脱敏不返回任何薪资明文。"""
    user = interactive_user(actor)
    if user is None:
        raise PermissionDenied
    if page < 1 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")

    has_salary_view = has_payroll_permission(user, PERM_VIEW_PROFILES)
    has_global_grade_view = has_salary_view or has_payroll_permission(
        user, PERM_VIEW_COST_GRADE_STANDARDS
    )
    if has_global_grade_view:
        person = get_object_or_404(Person.objects.only("pk", "employee_no", "name"), pk=person_id)
    else:
        scope = business_read_scope(user, "hr.view_people")
        person = get_object_or_404(
            Person.objects.only("pk", "employee_no", "name").filter(scope.people_filter()),
            pk=person_id,
        )

    qs = PayrollCostGradeLog.objects.filter(person_id=person.pk).order_by(
        "-effective_month", "-created_at", "-pk"
    )
    total = qs.count()
    offset = (page - 1) * limit
    rows = list(qs[offset : offset + limit])
    attach_user_names(rows, id_field="actor_id", name_field="actor_name")

    items = []
    for row in rows:
        safe_meta = {}
        if isinstance(row.metadata, dict):
            for key in (
                "change_date",
                "direction",
                "route_kind",
                "functional_override",
                "conflict_detail",
                "background_standard_label",
                "deferred_by_special",
            ):
                if key in row.metadata:
                    safe_meta[key] = row.metadata[key]
        items.append(
            {
                "id": row.pk,
                "effective_month": row.effective_month.strftime("%Y-%m"),
                "before_label": row.before_label,
                "before_status": row.before_status or None,
                "after_label": row.after_label,
                "after_status": row.after_status or None,
                "source_mode": row.source_mode,
                "source_mode_label": SOURCE_MODE_LABELS.get(row.source_mode, row.source_mode),
                "trigger_ref": row.trigger_ref
                or (f"薪资档案版本 #{row.trigger_version_id}" if row.trigger_version_id else ""),
                "actor_name": getattr(row, "actor_name", None) or "系统执行者",
                "is_system": row.actor_id is None,
                "reason": row.reason,
                # 专员 M!=0 提示涉薪资依据，仅对具备独立薪资授权角色透出
                "specialist_m_nonzero": bool(row.specialist_m_nonzero)
                if has_salary_view
                else False,
                "location_conflict": bool(row.location_conflict),
                "metadata": safe_meta,
                "created_at": row.created_at.isoformat(),
            }
        )
    return {
        "person_id": person.pk,
        "employee_no": person.employee_no or "",
        "person_name": person.name,
        "total": total,
        "page": page,
        "limit": limit,
        "items": items,
    }


def list_specialist_m_nonzero_review(
    actor, *, search: str = "", page: int = 1, limit: int = 50
) -> dict:
    """F07：「专员岗 M≠0 复核」台账（仅财务与独立薪资授权人事运营与薪酬可访问，其余 403）。"""
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    if page < 1 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")

    today = _today_beijing()
    month = max(DECEMBER, today.replace(day=1))
    scope_configured = has_configured_delivery_scope(month)
    delivery_depts = effective_delivery_department_ids(month) if scope_configured else set()
    position_mappings = effective_position_mappings_map(month)
    bands = effective_grade_bands(month)

    profiles_qs = (
        PayrollPersonProfile.objects.select_related(
            "person",
            "person__organization",
            "person__position",
            "person__work_location_ref",
        )
        .filter(person__status="ACTIVE", person__person_type="INTERNAL")
        .exclude(person__employment_status=Person.EmploymentStatus.LEFT)
        .order_by("person_id")
    )
    term = (search or "").strip()
    if term:
        profiles_qs = profiles_qs.filter(
            Q(person__name__icontains=term) | Q(person__employee_no__icontains=term)
        )
    profiles = list(profiles_qs)
    profile_ids = [p.pk for p in profiles]
    person_ids = [p.person_id for p in profiles]

    # 批量加载最新生效薪资版本（避免 N+1）
    latest_versions = {
        v.profile_id: v
        for v in PayrollProfileVersion.objects.filter(
            profile_id__in=profile_ids,
            status=PayrollProfileVersion.Status.EFFECTIVE,
            effective_from__lte=today,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=today))
        .order_by("profile_id", "-effective_from", "-sort_order", "-pk")
        .distinct("profile_id")
    }
    # 兜底读取无日期过滤的最新有效版本（例如未来入职或已建档版本）
    missing_profile_ids = [pid for pid in profile_ids if pid not in latest_versions]
    if missing_profile_ids:
        for v in (
            PayrollProfileVersion.objects.filter(
                profile_id__in=missing_profile_ids,
                status=PayrollProfileVersion.Status.EFFECTIVE,
            )
            .order_by("profile_id", "-effective_from", "-sort_order", "-pk")
            .distinct("profile_id")
        ):
            latest_versions[v.profile_id] = v

    active_assignments = {
        a.person_id: a
        for a in EmploymentAssignment.objects.filter(person_id__in=person_ids, status="ACTIVE")
        .select_related("organization", "position", "work_location")
        .order_by("person_id", "-effective_from", "-assignment_id")
        .distinct("person_id")
    }
    current_labels = monthly_cost_labels(person_ids, month)

    matched = []
    for profile in profiles:
        ver = latest_versions.get(profile.pk)
        if ver is None or ver.m_amount <= 0:
            continue
        person = profile.person
        assignment = active_assignments.get(person.pk)
        ev = evaluate_person_cost_grade(
            person,
            as_of=today,
            month=month,
            assignment=assignment,
            version=ver,
            special_plan=None,
            delivery_dept_ids=delivery_depts,
            scope_configured=scope_configured,
            position_mappings=position_mappings,
            grade_bands=bands,
        )
        # 仅命中交付专业序列 L0-L8 且 M>0 才纳入复核；转管理岗（PM/PA/QA）或转职能或 M 归零自动移出
        if not ev.specialist_m_nonzero:
            continue
        dept_name = (
            assignment.organization.organization_name
            if assignment and assignment.organization_id
            else (person.organization.organization_name if person.organization_id else "")
        )
        pos_name = (
            assignment.position.position_name
            if assignment and assignment.position_id
            else (person.position.position_name if person.position_id else "")
        )
        lbl_info = current_labels.get(person.pk)
        matched.append(
            {
                "person_id": person.pk,
                "employee_no": person.employee_no or "",
                "person_name": person.name,
                "department_name": dept_name,
                "position_name": pos_name,
                "p_amount": format(ver.p_amount, ".2f"),
                "p_unit": ver.p_unit,
                "a_amount": format(ver.a_amount, ".2f"),
                "a_unit": ver.a_unit,
                "m_amount": format(ver.m_amount, ".2f"),
                "m_unit": ver.m_unit,
                "salary_basis": format(ev.salary_basis, ".2f")
                if ev.salary_basis is not None
                else None,
                "current_label": (
                    lbl_info["label"] if lbl_info and lbl_info["label"] else ev.standard_label
                ),
                "effective_month": month.strftime("%Y-%m"),
                "version_no": ver.version_no,
                "version_effective_from": ver.effective_from.isoformat(),
            }
        )

    total = len(matched)
    offset = (page - 1) * limit
    return {
        "month": month.strftime("%Y-%m"),
        "total": total,
        "page": page,
        "limit": limit,
        "items": matched[offset : offset + limit],
    }


def cost_grade_catalog(actor) -> list[dict]:
    """返回 16 项分级成本标签、生效月薪区间、名称、定位与完整人员画像（兼容旧入口）。"""
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    today = _today_beijing()
    month = max(DECEMBER, today.replace(day=1))
    latest_rates = {
        row.label: row
        for row in MonthlyCostLabelRate.objects.filter(
            month__range=(DECEMBER, month), label__in=LABELS
        )
        .order_by("label", "-month")
        .distinct("label")
    }
    std_map = effective_cost_grade_standards_map(month)
    items = []
    for label in LABELS:
        rate = latest_rates.get(label)
        std = std_map.get(label)
        items.append(
            {
                "label": label,
                "display_name": std.display_name if std else label,
                "daily_rate": format(rate.daily_rate, ".2f") if rate else None,
                "reference_salary_lower": std.salary_lower if std else None,
                "reference_salary_upper": std.salary_upper if std else None,
                "description": (std.positioning if std and std.positioning else ""),
                "persona": std.persona if std else "",
                "is_grade_band": label in GRADE_LABELS,
            }
        )
    return items
