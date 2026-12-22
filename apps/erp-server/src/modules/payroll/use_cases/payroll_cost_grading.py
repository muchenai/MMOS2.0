"""16 项分级成本标签按公司薪资标准自动定级 + 特殊成本方案。

核心口径（2026-12-11 纠偏）：
- 严格依据个人薪资档案中的「公司薪资标准」自动定级，绝不按上月实发工资滚动变化；
- 仅当有效薪资标准版本生效（建档/转正/晋升/调岗/调薪/实习地点变更/实习留任）时触发重算并留痕；
- 特殊成本方案（如魔鬼训练营阶梯成本）有效期内优先于常规自动定级，到期自动回退常规标准；
- 写入 `hr.PersonMonthlyCostLabel` 统一经由 `modules.hr.services.apply_payroll_monthly_cost_label`。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person
from modules.hr.services import apply_payroll_monthly_cost_label, monthly_cost_labels
from modules.iam.services import attach_user_names

from ..models import (
    MonthlyCostLabelRate,
    PayrollCostGradeLog,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollSpecialCostPlan,
)
from .december_cost_rates import DECEMBER, LABELS
from .payroll_access import (
    PERM_MANAGE_SPECIAL_COST,
    PERM_VIEW_PROFILES,
    require_payroll_permission,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")
MONTHLY_STANDARD_DAYS = Decimal("21.75")
GRADE_LABELS = tuple(f"L{i}" for i in range(9))
DEFAULT_GRADE_BANDS = (
    ("L0", 3500, 5000),
    ("L1", 5001, 6000),
    ("L2", 6001, 7200),
    ("L3", 7201, 8600),
    ("L4", 8601, 10200),
    ("L5", 10201, 12000),
    ("L6", 12001, 16200),
    ("L7", 16201, 22500),
    ("L8", 22501, 32000),
)


def _today_beijing() -> date:
    return timezone.localdate(timezone=SHANGHAI)


def _monthly_equivalent(amount: Decimal, unit: str) -> Decimal:
    if unit == PayrollProfileVersion.PayUnit.DAILY:
        return amount * MONTHLY_STANDARD_DAYS
    return amount


def _standard_monthly_salary(version: PayrollProfileVersion) -> Decimal:
    return (
        _monthly_equivalent(version.p_amount, version.p_unit)
        + _monthly_equivalent(version.a_amount, version.a_unit)
        + _monthly_equivalent(version.m_amount, version.m_unit)
    )


def _active_position_info(person: Person) -> tuple[str, str]:
    assignment = (
        EmploymentAssignment.objects.filter(person_id=person.pk, status="ACTIVE")
        .select_related("position", "work_location")
        .order_by("-effective_from", "-assignment_id")
        .first()
    )
    if assignment is None:
        return "", ""
    pos_name = (
        assignment.position.position_name
        if assignment.position_id
        else (assignment.position_name_snapshot or "")
    )
    loc_name = (
        assignment.work_location.name
        if assignment.work_location_id
        else (assignment.work_location_name_snapshot or "")
    )
    return pos_name.strip(), loc_name.strip()


def _is_intern_person(person: Person, version: PayrollProfileVersion, pos_name: str) -> bool:
    emp_type = (person.employment_type or "").upper()
    if "INTERN" in emp_type or "实习" in (person.employment_type or ""):
        return True
    if version.tax_type == PayrollPersonProfile.TaxType.INTERN_STIPEND:
        return True
    return version.p_unit == PayrollProfileVersion.PayUnit.DAILY and "实习" in pos_name


def _grade_bands() -> list[tuple[str, int, int]]:
    rows = {
        row.label: (row.reference_salary_lower, row.reference_salary_upper)
        for row in MonthlyCostLabelRate.objects.filter(month=DECEMBER, label__in=GRADE_LABELS)
    }
    bands: list[tuple[str, int, int]] = []
    for label, default_low, default_high in DEFAULT_GRADE_BANDS:
        low, high = rows.get(label, (default_low, default_high))
        bands.append(
            (
                label,
                low if low is not None else default_low,
                high if high is not None else default_high,
            )
        )
    return bands


def resolve_standard_cost_label(person: Person, version: PayrollProfileVersion) -> str:
    """严格根据员工岗位类别与公司薪资标准（P+A+M 月度标准折算）确定 16 项标准成本标签。"""
    pos_name, loc_name = _active_position_info(person)
    grade_hint = (version.position_grade or "").strip().upper()
    pos_upper = pos_name.upper()

    # 1. 显式特殊管理/支持角色标签（PM / PA / QA）
    for role_label in ("PM", "PA", "QA"):
        if grade_hint == role_label or pos_upper == role_label or f"({role_label})" in pos_upper:
            return role_label
        if role_label == "PM" and ("项目经理" in pos_name or pos_upper.startswith("PM")):
            return "PM"
        if role_label == "PA" and ("项目助理" in pos_name or pos_upper.startswith("PA")):
            return "PA"
        if role_label == "QA" and (
            "质检" in pos_name or "质量" in pos_name or pos_upper.startswith("QA")
        ):
            return "QA"

    # 2. 实习生 4 类标准标签（仅依据岗位名称、工作地点与职级，严禁扫描自由备注 reason）
    if _is_intern_person(person, version, pos_name):
        combined = f"{pos_name} {loc_name} {version.position_grade}"
        is_minority_lang = "小语种" in combined or "外语" in combined
        is_online = "线上" in combined or "远程" in combined
        if is_minority_lang:
            return "小语种实习生线上" if is_online else "小语种实习生线下"
        return "线上实习生" if is_online else "线下实习生"

    # 3. 常规全职：按公司月度薪资标准落入 L0~L8 档位
    monthly_std = _standard_monthly_salary(version)
    bands = _grade_bands()
    for label, low, high in bands:
        if low <= monthly_std <= high:
            return label
    if monthly_std < bands[0][1]:
        return bands[0][0]
    return bands[-1][0]


def active_special_cost_plan(
    person_id: int, *, as_of: date | None = None
) -> PayrollSpecialCostPlan | None:
    day = as_of or _today_beijing()
    return (
        PayrollSpecialCostPlan.objects.filter(
            person_id=person_id,
            is_active=True,
            effective_from__lte=day,
            effective_to__gte=day,
        )
        .order_by("-effective_from", "-pk")
        .first()
    )


def effective_cost_grade_for_person(
    person_id: int, *, as_of: date | None = None, profile: PayrollPersonProfile | None = None
) -> dict:
    """只读返回指定日期下员工对外生效的成本标签（特殊方案有效期内优先，过期自动回退常规标准）。"""
    day = as_of or _today_beijing()
    if profile is None:
        profile = PayrollPersonProfile.objects.filter(person_id=person_id).first()
    standard_label = profile.current_cost_label if profile else ""
    if profile is not None:
        standard_label = (
            profile.versions.filter(
                status=PayrollProfileVersion.Status.EFFECTIVE, effective_from__lte=day
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=day))
            .order_by("-effective_from", "-sort_order", "-pk")
            .values_list("cost_label_snapshot", flat=True)
            .first()
        ) or standard_label
    special = active_special_cost_plan(person_id, as_of=day)
    if special is not None:
        return {
            "effective_label": special.label,
            "standard_label": standard_label,
            "source_mode": PayrollCostGradeLog.SourceMode.SPECIAL_PLAN,
            "special_plan_id": special.pk,
            "special_plan_name": special.plan_name,
            "special_effective_from": special.effective_from.isoformat(),
            "special_effective_to": special.effective_to.isoformat(),
            "daily_rate": format(special.daily_rate, ".2f")
            if special.daily_rate is not None
            else None,
        }
    rate_row = (
        MonthlyCostLabelRate.objects.filter(
            month__lte=max(DECEMBER, day.replace(day=1)), label=standard_label
        )
        .order_by("-month")
        .first()
        if standard_label
        else None
    )
    return {
        "effective_label": standard_label,
        "standard_label": standard_label,
        "source_mode": PayrollCostGradeLog.SourceMode.AUTO_STANDARD,
        "special_plan_id": None,
        "special_plan_name": None,
        "special_effective_from": None,
        "special_effective_to": None,
        "daily_rate": format(rate_row.daily_rate, ".2f") if rate_row else None,
    }


def _next_month_first_day(day: date) -> date:
    if day.month == 12:
        return date(day.year + 1, 1, 1)
    return date(day.year, day.month + 1, 1)


def _current_monthly_cost_label_version(person_id: int, month: date) -> int:
    effective_month = max(DECEMBER, month.replace(day=1))
    current = monthly_cost_labels([person_id], effective_month).get(person_id)
    return int(current["version"]) if current is not None else 0


def _sync_special_plan_fallback_month(
    *, person_id: int, plan: PayrollSpecialCostPlan, standard_label: str, actor
) -> None:
    """在特殊成本方案结束次月写入常规标准回退行，确保下游按月继承查询到期自动回退。"""
    if not standard_label:
        return
    revert_month = max(DECEMBER, _next_month_first_day(plan.effective_to))
    # 若结束次月首日已有另一生效中的特殊方案接续，则由接续方案决定，不覆写。
    if active_special_cost_plan(person_id, as_of=revert_month) is not None:
        return
    apply_payroll_monthly_cost_label(
        person_id=person_id,
        month=revert_month,
        label=standard_label,
        actor=actor,
        allow_special=False,
        expected_version=None,
        source=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED,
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
    """在有效薪资标准版本落地时自动重算成本标签：
    - 始终为当前版本记录 `cost_label_snapshot`；
    - 主档 `current_cost_label` 仅以时间线最新生效版本 `latest_version` 为准，
      补录历史回溯版本不得覆写主档当前成本标签；
    - 同步刷新生效/未来特殊成本方案结束次月的常规回退行。
    """
    before_label = profile.current_cost_label or ""
    version_standard_label = resolve_standard_cost_label(profile.person, version)
    version.cost_label_snapshot = version_standard_label
    version.save(update_fields=["cost_label_snapshot"])

    head_version = latest_version or version
    is_latest = head_version.pk == version.pk
    head_standard_label = (
        version_standard_label
        if is_latest
        else resolve_standard_cost_label(profile.person, head_version)
    )

    if profile.current_cost_label != head_standard_label:
        profile.current_cost_label = head_standard_label
        profile.save(update_fields=["current_cost_label", "updated_at"])

    effective_month = max(DECEMBER, version.effective_from.replace(day=1))
    special_at_version = active_special_cost_plan(profile.person_id, as_of=version.effective_from)
    version_effective_label = (
        special_at_version.label if special_at_version is not None else version_standard_label
    )
    source_mode = (
        PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
        if special_at_version is not None
        else PayrollCostGradeLog.SourceMode.AUTO_STANDARD
    )

    PayrollCostGradeLog.objects.create(
        person=profile.person,
        trigger_version=version,
        special_plan=special_at_version,
        before_label=before_label,
        after_label=version_effective_label if is_latest else head_standard_label,
        source_mode=source_mode,
        effective_month=effective_month,
        reason=(reason or version.reason or f"薪资标准版本 v{version.version_no} 触发自动定级")[
            :500
        ],
        actor=actor if getattr(actor, "pk", None) else None,
    )
    effective_expected_version = (
        expected_cost_label_version
        if expected_cost_label_version is not None
        else _current_monthly_cost_label_version(profile.person_id, effective_month)
    )
    apply_payroll_monthly_cost_label(
        person_id=profile.person_id,
        month=effective_month,
        label=version_effective_label,
        actor=actor,
        allow_special=special_at_version is not None,
        expected_version=effective_expected_version,
        source=source_mode,
    )
    if not is_latest:
        # 补录历史版本后，确保最新生效版本所在月份仍维持最新常规标准（或当前特殊方案）
        head_month = max(DECEMBER, head_version.effective_from.replace(day=1))
        special_at_head = active_special_cost_plan(
            profile.person_id, as_of=head_version.effective_from
        )
        head_source_mode = (
            PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
            if special_at_head is not None
            else PayrollCostGradeLog.SourceMode.AUTO_STANDARD
        )
        apply_payroll_monthly_cost_label(
            person_id=profile.person_id,
            month=head_month,
            label=special_at_head.label if special_at_head is not None else head_standard_label,
            actor=actor,
            allow_special=special_at_head is not None,
            expected_version=_current_monthly_cost_label_version(profile.person_id, head_month),
            source=head_source_mode,
        )

    # 同步所有尚未到期特殊方案的结束次月回退标签为最新常规标准
    today = _today_beijing()
    for active_plan in PayrollSpecialCostPlan.objects.filter(
        person_id=profile.person_id,
        is_active=True,
        effective_to__gte=min(today, version.effective_from),
    ):
        _sync_special_plan_fallback_month(
            person_id=profile.person_id,
            plan=active_plan,
            standard_label=head_standard_label,
            actor=actor,
        )

    current_eff = effective_cost_grade_for_person(
        profile.person_id, as_of=max(today, head_version.effective_from), profile=profile
    )
    return current_eff["effective_label"]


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
    user = require_payroll_permission(actor, PERM_MANAGE_SPECIAL_COST)
    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    clean_name = (plan_name or "").strip()
    clean_label = (label or "").strip()
    if not clean_name or not clean_label:
        raise HttpError(422, "特殊成本方案名称与标签均不可为空")
    if effective_to < effective_from:
        raise HttpError(422, "特殊成本方案结束日期不能早于开始日期")
    if daily_rate is not None and daily_rate <= 0:
        raise HttpError(422, "特殊成本日单价必须大于 0")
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
            before_label=before_eff,
            after_label=plan.label,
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
        )
        # 在特殊方案结束次月自动回退常规标准标签，防止 HR 月度成本标签永久停留于特殊方案
        if profile and profile.current_cost_label:
            _sync_special_plan_fallback_month(
                person_id=person.pk,
                plan=plan,
                standard_label=profile.current_cost_label,
                actor=user,
            )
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
    user = require_payroll_permission(actor, PERM_MANAGE_SPECIAL_COST)
    plan = get_object_or_404(
        PayrollSpecialCostPlan.objects.select_for_update(), pk=plan_id, person_id=person_id
    )
    if plan.version != expected_version:
        raise HttpError(409, "特殊成本方案已被他人更新，请刷新后重试")
    before_label = plan.label
    plan.is_active = False
    plan.version += 1
    plan.updated_by = user
    if reason.strip():
        plan.note = f"{plan.note}；停用原因：{reason.strip()}".strip("；")[:500]
    plan.save(update_fields=["is_active", "version", "updated_by", "note", "updated_at"])

    today = _today_beijing()
    profile = PayrollPersonProfile.objects.filter(person_id=person_id).first()
    reverted = effective_cost_grade_for_person(person_id, as_of=today, profile=profile)
    if reverted["effective_label"]:
        effective_month = max(DECEMBER, today.replace(day=1))
        PayrollCostGradeLog.objects.create(
            person_id=person_id,
            special_plan=plan,
            before_label=before_label,
            after_label=reverted["effective_label"],
            source_mode=PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED,
            effective_month=effective_month,
            reason=(reason.strip() or f"停用特殊成本方案 {plan.plan_name}，回退常规标准定级")[:500],
            actor=user,
        )
        revert_source = (
            PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
            if reverted["source_mode"] == PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
            else PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED
        )
        eff_expected_version = (
            expected_cost_label_version
            if expected_cost_label_version is not None
            else _current_monthly_cost_label_version(person_id, effective_month)
        )
        apply_payroll_monthly_cost_label(
            person_id=person_id,
            month=effective_month,
            label=reverted["effective_label"],
            actor=user,
            allow_special=reverted["source_mode"] == PayrollCostGradeLog.SourceMode.SPECIAL_PLAN,
            expected_version=eff_expected_version,
            source=revert_source,
        )
        plan_start_month = max(DECEMBER, plan.effective_from.replace(day=1))
        if plan_start_month > effective_month:
            reverted_future = effective_cost_grade_for_person(
                person_id, as_of=plan_start_month, profile=profile
            )
            if reverted_future["effective_label"]:
                future_source = (
                    PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
                    if reverted_future["source_mode"] == PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
                    else PayrollCostGradeLog.SourceMode.SPECIAL_PLAN_EXPIRED
                )
                apply_payroll_monthly_cost_label(
                    person_id=person_id,
                    month=plan_start_month,
                    label=reverted_future["effective_label"],
                    actor=user,
                    allow_special=reverted_future["source_mode"]
                    == PayrollCostGradeLog.SourceMode.SPECIAL_PLAN,
                    expected_version=_current_monthly_cost_label_version(
                        person_id, plan_start_month
                    ),
                    source=future_source,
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


def cost_grade_catalog(actor) -> list[dict]:
    """返回 16 项分级成本标签、参考月薪区间与非 L0~L8 岗位说明。"""
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    today = _today_beijing()
    month = max(DECEMBER, today.replace(day=1))
    latest_rows = {
        row.label: row
        for row in MonthlyCostLabelRate.objects.filter(
            month__range=(DECEMBER, month), label__in=LABELS
        )
        .order_by("label", "-month")
        .distinct("label")
    }
    december_rows = {
        row.label: row
        for row in MonthlyCostLabelRate.objects.filter(month=DECEMBER, label__in=LABELS)
    }
    items = []
    for label in LABELS:
        row = latest_rows.get(label) or december_rows.get(label)
        dec = december_rows.get(label)
        items.append(
            {
                "label": label,
                "daily_rate": format(row.daily_rate, ".2f") if row else None,
                "reference_salary_lower": dec.reference_salary_lower if dec else None,
                "reference_salary_upper": dec.reference_salary_upper if dec else None,
                "description": (
                    row.description if row and row.description else (dec.description if dec else "")
                ),
                "is_grade_band": label in GRADE_LABELS,
            }
        )
    return items
