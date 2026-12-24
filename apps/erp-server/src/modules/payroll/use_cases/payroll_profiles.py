"""个人薪资档案、生效期多版本、同日冲突人工排序、线路分段与敏感明文受控访问。

架构与业务约束：
- 强制按 `person_id` 一人一主档，严禁按姓名匹配；
- 每次变动必须新增不可变 `PayrollProfileVersion`，绝不原地覆盖历史版本；
- 同月不同日期多次变动保留多段区间，自动封存前序版本 `effective_to`；
- 同日出现两条及以上变动时阻断自动覆盖，标为 `CONFLICT_PENDING`，提供人工排序确认接口；
- 建档与版本生效自动同步 16 项成本标签（按公司薪资标准）并在建档时按招行优先初始化发薪卡；
- 明文查看与导出加 `@sensitive_variables()`，要求独立 `payroll.export_sensitive_payroll`，
  并写入不可变 `PayrollSensitiveAuditLog`（含北京时间、人员统一 ID、原因、导出 SHA256 指纹）。
"""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import BigIntegerField, Exists, F, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr.models import EmploymentAssignment, EmploymentContract, Person
from modules.hr.services import (
    auto_initialize_person_payroll_bank_card,
    payroll_latest_contract_companies,
    payroll_period_assignments,
    person_payroll_bank_cards,
    reveal_person_payroll_bank_card_number,
    scheduling_employment_category,
)
from modules.iam.services import attach_user_names

from ..models import (
    PayrollCardChangeLog,
    PayrollCostGradeLog,
    PayrollEntity,
    PayrollLineSegment,
    PayrollPersonIdentity,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollSensitiveAuditLog,
    PayrollSpecialCostPlan,
)
from .payroll_access import (
    PERM_CHANGE_BANK_CARD,
    PERM_EXPORT_SENSITIVE,
    PERM_MANAGE_PROFILES,
    PERM_MANAGE_SPECIAL_COST,
    PERM_VIEW_PROFILES,
    PERM_VIEW_SOCIAL_SECURITY,
    has_payroll_permission,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_cost_grading import (
    effective_cost_grade_for_person,
    list_special_cost_plans,
    recalculate_cost_grade_for_version,
)
from .payroll_identity import decrypt_id_number, save_person_identity

SHANGHAI = ZoneInfo("Asia/Shanghai")
_UNSET = object()
FUNCTIONAL_DEPT_KEYWORDS = (
    "职能",
    "财务",
    "人事",
    "人力",
    "行政",
    "法务",
    "招聘",
    "运营",
    "研发",
    "技术",
    "产研",
    "管理",
    "总经办",
    "PMO",
)


def _today_beijing() -> date:
    return timezone.localdate(timezone=SHANGHAI)


def _fmt_money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value, ".2f")


def _fmt_ratio(value: Decimal | None) -> str:
    if value is None:
        return "0.8000"
    return format(value, ".4f")


def _active_assignment_for(person_id: int) -> EmploymentAssignment | None:
    return (
        EmploymentAssignment.objects.filter(person_id=person_id, status="ACTIVE")
        .select_related("organization", "position", "work_location")
        .order_by("-effective_from", "-assignment_id")
        .first()
    )


def _derive_default_salary_line(person: Person, assignment: EmploymentAssignment | None) -> str:
    """默认规则：PM → 职能线、PA → 项目线、职能部门 → 职能线，其余交付/标注岗 → 项目线。"""
    pos_name = ""
    dept_name = ""
    if assignment is not None:
        pos_name = (
            assignment.position.position_name
            if assignment.position_id
            else (assignment.position_name_snapshot or "")
        )
        dept_name = (
            assignment.organization.organization_name
            if assignment.organization_id
            else (assignment.department_name_snapshot or "")
        )
    pos_upper = pos_name.strip().upper()
    if "项目经理" in pos_name or pos_upper == "PM" or pos_upper.startswith("PM"):
        return PayrollPersonProfile.SalaryLine.FUNCTIONAL
    if "项目助理" in pos_name or pos_upper == "PA" or pos_upper.startswith("PA"):
        return PayrollPersonProfile.SalaryLine.PROJECT
    if any(keyword in dept_name for keyword in FUNCTIONAL_DEPT_KEYWORDS):
        return PayrollPersonProfile.SalaryLine.FUNCTIONAL
    return PayrollPersonProfile.SalaryLine.PROJECT


def _default_entities(person_ids: list[int], as_of: date) -> dict[int, PayrollEntity | None]:
    """优先按生效日精确匹配已签主合同与旧版平铺合同，严禁模糊匹配或默认主体兜底。"""
    enabled = list(PayrollEntity.objects.filter(is_enabled=True).order_by("pk"))
    if not enabled or not person_ids:
        return {}
    contracts = payroll_latest_contract_companies(
        person_ids, start=as_of, end=as_of, include_conflicts=True
    )
    result: dict[int, PayrollEntity | None] = {}
    for pid, contract in contracts.items():
        company_name = str(contract["company_name"] or "").strip()
        matches = (
            [item for item in enabled if item.name.strip() == company_name] if company_name else []
        )
        result[pid] = matches[0] if len(matches) == 1 else None
    legacy = EmploymentContract.objects.filter(
        status="ACTIVE",
        details__person_id__in=set(person_ids) - contracts.keys(),
        details__terms__isnull=True,
        details__starts_on__lte=as_of.isoformat(),
    ).order_by("-created_at", "-pk")
    for details in legacy.values_list("details", flat=True):
        pid = details["person_id"]
        if pid in result:
            continue
        affiliation = str(details.get("affiliation") or details.get("company_name") or "").strip()
        if affiliation:
            matches = [item for item in enabled if item.name.strip() == affiliation]
            result[pid] = matches[0] if len(matches) == 1 else None
    return {pid: result.get(pid) for pid in person_ids}


def _default_pay_units(person: Person) -> tuple[str, str, str]:
    """全职默认月薪，实习生底薪默认日薪。"""
    if scheduling_employment_category(person.employment_type) == "INTERN":
        return (
            PayrollProfileVersion.PayUnit.DAILY,
            PayrollProfileVersion.PayUnit.MONTHLY,
            PayrollProfileVersion.PayUnit.MONTHLY,
        )
    return (
        PayrollProfileVersion.PayUnit.MONTHLY,
        PayrollProfileVersion.PayUnit.MONTHLY,
        PayrollProfileVersion.PayUnit.MONTHLY,
    )


def _base_pay_unit(person, effective_from, unit, change_type):
    """校验生效日的主任职。已留任转全职后，不能按旧实习身份阻止后续调薪。"""
    rows = payroll_period_assignments([person.pk], effective_from, effective_from).get(person.pk)
    assignment = rows[-1] if rows else None
    employment_type = (assignment and assignment["employment_type"]) or person.employment_type
    intern = scheduling_employment_category(employment_type) == "INTERN"
    if intern:
        conversions = ("INTERN_RETENTION", "CONVERSION")
        start = assignment["effective_from"] if assignment else person.hire_date
        converted = (
            change_type in conversions
            or PayrollProfileVersion.objects.filter(
                profile__person_id=person.pk,
                change_type__in=conversions,
                status=PayrollProfileVersion.Status.EFFECTIVE,
                effective_from__range=(start or date.min, effective_from),
            ).exists()
        )
        if not converted:
            if unit and unit != PayrollProfileVersion.PayUnit.DAILY:
                raise HttpError(422, "实习生底薪须按日薪计薪")
            return PayrollProfileVersion.PayUnit.DAILY
    return unit or PayrollProfileVersion.PayUnit.MONTHLY


def _serialize_version(version: PayrollProfileVersion) -> dict:
    return {
        "id": version.pk,
        "version_no": version.version_no,
        "effective_from": version.effective_from.isoformat(),
        "effective_to": version.effective_to.isoformat() if version.effective_to else None,
        "change_type": version.change_type,
        "status": version.status,
        "conflict_group_date": (
            version.conflict_group_date.isoformat() if version.conflict_group_date else None
        ),
        "sort_order": version.sort_order,
        "payroll_entity_id": version.payroll_entity_id,
        "payroll_entity_name": version.payroll_entity_name_snapshot or version.payroll_entity.name,
        "payroll_entity_current_name": version.payroll_entity.name,
        "payroll_entity_enabled": version.payroll_entity.is_enabled,
        "tax_type": version.tax_type,
        "salary_line": version.salary_line,
        "p_amount": _fmt_money(version.p_amount),
        "p_unit": version.p_unit,
        "a_amount": _fmt_money(version.a_amount),
        "a_unit": version.a_unit,
        "m_amount": _fmt_money(version.m_amount),
        "m_unit": version.m_unit,
        "is_probation": version.is_probation,
        "probation_ratio": _fmt_ratio(version.probation_ratio),
        "probation_months": version.probation_months,
        "probation_end_date": (
            version.probation_end_date.isoformat() if version.probation_end_date else None
        ),
        "intern_probation_offset_days": version.intern_probation_offset_days,
        "position_grade": version.position_grade,
        "default_performance_plan": version.default_performance_plan,
        "pm_guaranteed_performance": _fmt_money(version.pm_guaranteed_performance),
        "pm_guaranteed_until": (
            version.pm_guaranteed_until.isoformat() if version.pm_guaranteed_until else None
        ),
        "approval_ref": version.approval_ref,
        "reason": version.reason,
        "cost_label_snapshot": version.cost_label_snapshot,
        "created_by_name": getattr(version, "created_by_name", None),
        "created_at": version.created_at.isoformat(),
    }


def _serialize_line_segment(seg: PayrollLineSegment) -> dict:
    return {
        "id": seg.pk,
        "salary_line": seg.salary_line,
        "effective_from": seg.effective_from.isoformat(),
        "effective_to": seg.effective_to.isoformat() if seg.effective_to else None,
        "source_version_id": seg.source_version_id,
        "reason": seg.reason,
        "created_by_name": getattr(seg, "created_by_name", None),
        "created_at": seg.created_at.isoformat(),
    }


def _recompute_version_boundaries(profile: PayrollPersonProfile) -> PayrollProfileVersion | None:
    """按生效日期重算所有 EFFECTIVE 版本的 effective_to，确保同月多变动分段清晰不重叠。"""
    effective_versions = list(
        PayrollProfileVersion.objects.select_for_update()
        .filter(profile=profile, status=PayrollProfileVersion.Status.EFFECTIVE)
        .order_by("effective_from", "sort_order", "pk")
    )
    for idx, ver in enumerate(effective_versions):
        expected_to = (
            effective_versions[idx + 1].effective_from - timedelta(days=1)
            if idx + 1 < len(effective_versions)
            else None
        )
        if ver.effective_to != expected_to:
            ver.effective_to = expected_to
            ver.save(update_fields=["effective_to"])
    return effective_versions[-1] if effective_versions else None


def _recompute_line_segments(profile: PayrollPersonProfile) -> None:
    segments = list(
        PayrollLineSegment.objects.select_for_update()
        .filter(profile=profile)
        .order_by("effective_from", "pk")
    )
    for idx, seg in enumerate(segments):
        expected_to = (
            segments[idx + 1].effective_from - timedelta(days=1)
            if idx + 1 < len(segments)
            else None
        )
        if seg.effective_to != expected_to:
            seg.effective_to = expected_to
            seg.save(update_fields=["effective_to"])


def _upsert_line_segment(
    profile: PayrollPersonProfile,
    *,
    salary_line: str,
    effective_from: date,
    source_version: PayrollProfileVersion | None,
    reason: str,
    user,
) -> None:
    """若当日已有线路分段则就地更新，避免重复插入同日分段触发日期约束 500。"""
    same_day = (
        PayrollLineSegment.objects.select_for_update()
        .filter(profile=profile, effective_from=effective_from)
        .order_by("pk")
        .first()
    )
    if same_day is not None:
        if same_day.source_version_id is None:
            if same_day.salary_line != salary_line:
                raise HttpError(409, "该日期已有不同的人工薪资线路，请核对后再保存")
            return
        same_day.salary_line = salary_line
        same_day.source_version = source_version
        same_day.reason = reason[:255]
        same_day.save(update_fields=["salary_line", "source_version", "reason"])
        _recompute_line_segments(profile)
        return

    prev_seg = (
        PayrollLineSegment.objects.select_for_update()
        .filter(profile=profile, effective_from__lt=effective_from)
        .order_by("-effective_from", "-pk")
        .first()
    )
    if prev_seg is None or prev_seg.salary_line != salary_line:
        PayrollLineSegment.objects.create(
            profile=profile,
            salary_line=salary_line,
            effective_from=effective_from,
            source_version=source_version,
            reason=reason[:255],
            created_by=user,
        )
        _recompute_line_segments(profile)


def _sync_version_lines(profile, version, reason, user):
    _upsert_line_segment(
        profile,
        salary_line=version.salary_line,
        effective_from=version.effective_from,
        source_version=version,
        reason=reason,
        user=user,
    )
    # 原先连续同线的后续版本可能没有独立分段。补录后只在下一版本边界恢复，
    # 不覆盖独立登记的人工分段，也不重建更远的历史。
    following = (
        profile.versions.filter(
            status=PayrollProfileVersion.Status.EFFECTIVE,
            effective_from__gt=version.effective_from,
        )
        .order_by("effective_from")
        .first()
    )
    if (
        following
        and not profile.line_segments.filter(effective_from=following.effective_from).exists()
    ):
        _upsert_line_segment(
            profile,
            salary_line=following.salary_line,
            effective_from=following.effective_from,
            source_version=following,
            reason=f"恢复薪资版本 v{following.version_no} 线路",
            user=user,
        )


def _sync_profile_head_from_version(
    profile: PayrollPersonProfile, latest: PayrollProfileVersion, *, user
) -> None:
    profile.payroll_entity = latest.payroll_entity
    profile.tax_type = latest.tax_type
    profile.salary_line = latest.salary_line
    profile.position_grade = latest.position_grade
    profile.default_performance_plan = latest.default_performance_plan
    profile.is_probation = latest.is_probation
    profile.probation_ratio = latest.probation_ratio
    profile.probation_end_date = latest.probation_end_date
    profile.probation_months = latest.probation_months
    profile.pm_guaranteed_performance = latest.pm_guaranteed_performance
    profile.pm_guaranteed_until = latest.pm_guaranteed_until
    profile.version += 1
    profile.updated_by = user
    profile.save(
        update_fields=[
            "payroll_entity",
            "tax_type",
            "salary_line",
            "position_grade",
            "default_performance_plan",
            "is_probation",
            "probation_ratio",
            "probation_end_date",
            "probation_months",
            "pm_guaranteed_performance",
            "pm_guaranteed_until",
            "version",
            "updated_by",
            "updated_at",
        ]
    )


def _versions_on(as_of: date):
    return (
        PayrollProfileVersion.objects.filter(
            status=PayrollProfileVersion.Status.EFFECTIVE, effective_from__lte=as_of
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=as_of))
        .select_related("payroll_entity")
        .order_by("-effective_from", "-sort_order", "-pk")
    )


def version_as_of_date(profile: PayrollPersonProfile, as_of: date) -> PayrollProfileVersion | None:
    """按任意历史/当前日期反查当时有效的薪资标准版本。"""
    return _versions_on(as_of).filter(profile=profile).first()


def _profiles_on(query, day):
    # 主档保存时间线的末版，筛选和展示都按同一查询日取值。独立线路分段优先。
    current = _versions_on(day).filter(profile=OuterRef("pk"))
    line = (
        PayrollLineSegment.objects.filter(profile=OuterRef("pk"), effective_from__lte=day)
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=day))
        .order_by("-effective_from", "-pk")
    )
    return query.annotate(
        active_line=Coalesce(
            Subquery(line.values("salary_line")[:1]),
            Subquery(current.values("salary_line")[:1]),
            F("salary_line"),
        ),
    )


def list_payroll_profiles(
    actor,
    *,
    search: str = "",
    payroll_entity_id: int | None = None,
    salary_line: str = "",
    cost_label: str = "",
    has_conflict: bool | None = None,
    employment_status: str = "",
    offset: int = 0,
    limit: int = 20,
) -> dict:
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    today = _today_beijing()
    conflict_subq = PayrollProfileVersion.objects.filter(
        profile_id=OuterRef("pk"),
        status=PayrollProfileVersion.Status.CONFLICT_PENDING,
    )
    query = (
        PayrollPersonProfile.objects.select_related("person", "payroll_entity")
        .annotate(has_conflict=Exists(conflict_subq))
        .order_by("-has_conflict", "person__employee_no", "pk")
    )
    current = _versions_on(today).filter(profile=OuterRef("pk"))
    query = _profiles_on(query, today).alias(
        active_entity=Coalesce(
            Subquery(current.values("payroll_entity_id")[:1]),
            F("payroll_entity_id"),
            output_field=BigIntegerField(),
        ),
        active_entity_name=Coalesce(
            Subquery(current.values("payroll_entity__name")[:1]), F("payroll_entity__name")
        ),
        active_grade=Coalesce(Subquery(current.values("position_grade")[:1]), F("position_grade")),
        active_label=Coalesce(
            Subquery(current.values("cost_label_snapshot")[:1]), F("current_cost_label")
        ),
    )
    term = (search or "").strip()
    if term:
        query = query.filter(
            Q(person__name__icontains=term)
            | Q(person__employee_no__icontains=term)
            | Q(active_grade__icontains=term)
            | Q(active_entity_name__icontains=term)
        )
    if payroll_entity_id is not None:
        query = query.filter(active_entity=payroll_entity_id)
    if salary_line:
        query = query.filter(active_line=salary_line)
    if cost_label:
        active_special_label = PayrollSpecialCostPlan.objects.filter(
            person_id=OuterRef("person_id"),
            is_active=True,
            effective_from__lte=today,
            effective_to__gte=today,
            label=cost_label,
        )
        query = query.filter(Q(active_label=cost_label) | Exists(active_special_label))
    if has_conflict is True:
        query = query.filter(has_conflict=True)
    elif has_conflict is False:
        query = query.filter(has_conflict=False)
    if employment_status:
        query = query.filter(person__employment_status=employment_status)

    total = query.count()
    profiles = list(
        query.prefetch_related(
            Prefetch(
                "versions",
                queryset=_versions_on(today),
                to_attr="effective_versions_cache",
            ),
            Prefetch(
                "person__special_cost_plans",
                queryset=PayrollSpecialCostPlan.objects.filter(
                    is_active=True,
                    effective_from__lte=today,
                    effective_to__gte=today,
                ).order_by("-effective_from", "-pk"),
                to_attr="active_special_plans_cache",
            ),
        )[offset : offset + limit]
    )
    person_ids = [p.person_id for p in profiles]
    identities = {
        row.person_id: row.id_number_masked
        for row in PayrollPersonIdentity.objects.filter(person_id__in=person_ids).only(
            "person_id", "id_number_masked"
        )
    }
    assignments = {}
    for assign in (
        EmploymentAssignment.objects.filter(person_id__in=person_ids, status="ACTIVE")
        .select_related("organization", "position")
        .order_by("person_id", "-effective_from", "-assignment_id")
        .distinct("person_id")
    ):
        assignments[assign.person_id] = assign

    cards_by_person: dict[int, dict | None] = {}
    for pid in person_ids:
        cards = person_payroll_bank_cards(pid)
        cards_by_person[pid] = next((c for c in cards if c["is_payroll_card"]), None)

    items = []
    for profile in profiles:
        latest = profile.effective_versions_cache[0] if profile.effective_versions_cache else None
        active_special = (
            profile.person.active_special_plans_cache[0]
            if getattr(profile.person, "active_special_plans_cache", None)
            else None
        )
        source = latest or profile
        label = latest.cost_label_snapshot if latest else profile.current_cost_label
        effective_label = active_special.label if active_special else label
        assign = assignments.get(profile.person_id)
        dept_name = (
            assign.organization.organization_name
            if assign and assign.organization_id
            else (assign.department_name_snapshot if assign else "")
        )
        pos_name = (
            assign.position.position_name
            if assign and assign.position_id
            else (assign.position_name_snapshot if assign else "")
        )
        card = cards_by_person.get(profile.person_id)
        items.append(
            {
                "id": profile.pk,
                "person_id": profile.person_id,
                "employee_no": profile.person.employee_no or "",
                "person_name": profile.person.name or "",
                "employment_status": profile.person.employment_status or "",
                "employment_type": profile.person.employment_type or "",
                "department_name": dept_name or "",
                "position_name": pos_name or "",
                "payroll_entity_id": source.payroll_entity_id,
                "payroll_entity_name": source.payroll_entity.name,
                "payroll_entity_enabled": source.payroll_entity.is_enabled,
                "tax_type": source.tax_type,
                "salary_line": profile.active_line,
                "position_grade": source.position_grade,
                "is_probation": source.is_probation,
                "probation_ratio": _fmt_ratio(source.probation_ratio),
                "probation_end_date": (
                    source.probation_end_date.isoformat() if source.probation_end_date else None
                ),
                "p_amount": _fmt_money(latest.p_amount) if latest else "0.00",
                "p_unit": latest.p_unit if latest else PayrollProfileVersion.PayUnit.MONTHLY,
                "a_amount": _fmt_money(latest.a_amount) if latest else "0.00",
                "a_unit": latest.a_unit if latest else PayrollProfileVersion.PayUnit.MONTHLY,
                "m_amount": _fmt_money(latest.m_amount) if latest else "0.00",
                "m_unit": latest.m_unit if latest else PayrollProfileVersion.PayUnit.MONTHLY,
                "retention_subsidy_active": profile.retention_subsidy_active,
                "retention_subsidy_amount": _fmt_money(profile.retention_subsidy_amount),
                "current_cost_label": label,
                "effective_cost_label": effective_label,
                "cost_source_mode": (
                    PayrollCostGradeLog.SourceMode.SPECIAL_PLAN
                    if active_special
                    else PayrollCostGradeLog.SourceMode.AUTO_STANDARD
                ),
                "payroll_card_summary": (
                    f"{card['bank_name']} 尾号{card['last4']}"
                    if card and card.get("last4")
                    else None
                ),
                "id_number_masked": identities.get(profile.person_id) or None,
                "has_conflict": bool(profile.has_conflict),
                "version": profile.version,
                "updated_at": profile.updated_at.isoformat(),
            }
        )
    return {
        "can_manage": has_payroll_permission(actor, PERM_MANAGE_PROFILES),
        "can_change_bank_card": has_payroll_permission(actor, PERM_CHANGE_BANK_CARD),
        "can_manage_special_cost": has_payroll_permission(actor, PERM_MANAGE_SPECIAL_COST),
        "can_export_sensitive": has_payroll_permission(actor, PERM_EXPORT_SENSITIVE),
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
    }


def payroll_profile_detail(actor, person_id: int, *, as_of: date | None = None) -> dict:
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    profile = get_object_or_404(
        PayrollPersonProfile.objects.select_related("person", "payroll_entity"),
        person_id=person_id,
    )
    assign = _active_assignment_for(person_id)
    versions = list(
        profile.versions.select_related("payroll_entity").order_by(
            "-effective_from", "-sort_order", "-pk"
        )
    )
    attach_user_names(versions, id_field="created_by_id", name_field="created_by_name")
    line_segments = list(profile.line_segments.order_by("-effective_from", "-pk"))
    attach_user_names(line_segments, id_field="created_by_id", name_field="created_by_name")
    cards = person_payroll_bank_cards(person_id)
    current_card = next((c for c in cards if c["is_payroll_card"]), None)
    card_logs = list(
        PayrollCardChangeLog.objects.filter(person_id=person_id).order_by("-effective_at", "-pk")[
            :30
        ]
    )
    attach_user_names(card_logs, id_field="actor_id", name_field="actor_name")
    cost_logs = list(
        PayrollCostGradeLog.objects.filter(person_id=person_id).order_by("-created_at", "-pk")[:30]
    )
    attach_user_names(cost_logs, id_field="actor_id", name_field="actor_name")
    identity = (
        PayrollPersonIdentity.objects.filter(person_id=person_id)
        .only("id_number_masked", "updated_at")
        .first()
    )
    query_date = as_of or _today_beijing()
    as_of_ver = version_as_of_date(profile, query_date)
    source = as_of_ver or profile
    line = next(
        (
            seg.salary_line
            for seg in line_segments
            if seg.effective_from <= query_date
            and (not seg.effective_to or seg.effective_to >= query_date)
        ),
        source.salary_line,
    )
    cost_grade = effective_cost_grade_for_person(person_id, as_of=query_date, profile=profile)
    conflict_dates = sorted(
        {
            ver.conflict_group_date.isoformat()
            for ver in versions
            if ver.status == PayrollProfileVersion.Status.CONFLICT_PENDING
            and ver.conflict_group_date is not None
        }
    )
    dept_name = (
        assign.organization.organization_name
        if assign and assign.organization_id
        else (assign.department_name_snapshot if assign else "")
    )
    pos_name = (
        assign.position.position_name
        if assign and assign.position_id
        else (assign.position_name_snapshot if assign else "")
    )
    return {
        "id": profile.pk,
        "person_id": profile.person_id,
        "employee_no": profile.person.employee_no or "",
        "person_name": profile.person.name or "",
        "employment_status": profile.person.employment_status or "",
        "employment_type": profile.person.employment_type or "",
        "department_name": dept_name or "",
        "position_name": pos_name or "",
        "payroll_entity_id": source.payroll_entity_id,
        "payroll_entity_name": source.payroll_entity.name,
        "payroll_entity_enabled": source.payroll_entity.is_enabled,
        "tax_type": source.tax_type,
        "salary_line": line,
        "position_grade": source.position_grade,
        "default_performance_plan": source.default_performance_plan,
        "is_probation": source.is_probation,
        "probation_ratio": _fmt_ratio(source.probation_ratio),
        "probation_months": source.probation_months,
        "probation_end_date": (
            source.probation_end_date.isoformat() if source.probation_end_date else None
        ),
        "pm_guaranteed_performance": _fmt_money(source.pm_guaranteed_performance),
        "pm_guaranteed_until": (
            source.pm_guaranteed_until.isoformat() if source.pm_guaranteed_until else None
        ),
        "retention_subsidy_active": profile.retention_subsidy_active,
        "retention_subsidy_amount": _fmt_money(profile.retention_subsidy_amount),
        "retention_subsidy_effective_month": (
            profile.retention_subsidy_effective_month.strftime("%Y-%m")
            if profile.retention_subsidy_effective_month
            else None
        ),
        "retention_subsidy_cancelled_month": (
            profile.retention_subsidy_cancelled_month.strftime("%Y-%m")
            if profile.retention_subsidy_cancelled_month
            else None
        ),
        "retention_subsidy_note": profile.retention_subsidy_note,
        "id_number_masked": identity.id_number_masked if identity else None,
        "has_id_number": identity is not None,
        "version": profile.version,
        "as_of": query_date.isoformat(),
        "as_of_version": _serialize_version(as_of_ver) if as_of_ver else None,
        "conflict_dates": conflict_dates,
        "versions": [_serialize_version(ver) for ver in versions],
        "line_segments": [_serialize_line_segment(seg) for seg in line_segments],
        "current_card": current_card,
        "bank_cards": cards,
        "card_change_logs": [
            {
                "id": row.pk,
                "person_id": row.person_id,
                "action": row.action,
                "from_account_id": row.from_account_id,
                "from_bank_name": row.from_bank_name,
                "from_last4": row.from_last4,
                "to_account_id": row.to_account_id,
                "to_bank_name": row.to_bank_name,
                "to_last4": row.to_last4,
                "effective_at": row.effective_at.isoformat(),
                "reason": row.reason,
                "approval_ref": row.approval_ref,
                "entrypoint": row.entrypoint,
                "actor_name": getattr(row, "actor_name", None),
                "created_at": row.created_at.isoformat(),
            }
            for row in card_logs
        ],
        "cost_grade": cost_grade,
        "special_cost_plans": list_special_cost_plans(actor, person_id),
        "cost_grade_logs": [
            {
                "id": row.pk,
                "trigger_version_id": row.trigger_version_id,
                "special_plan_id": row.special_plan_id,
                "before_label": row.before_label,
                "after_label": row.after_label,
                "source_mode": row.source_mode,
                "effective_month": row.effective_month.strftime("%Y-%m"),
                "reason": row.reason,
                "actor_name": getattr(row, "actor_name", None),
                "created_at": row.created_at.isoformat(),
            }
            for row in cost_logs
        ],
        "can_manage": has_payroll_permission(actor, PERM_MANAGE_PROFILES),
        "can_change_bank_card": has_payroll_permission(actor, PERM_CHANGE_BANK_CARD),
        "can_manage_special_cost": has_payroll_permission(actor, PERM_MANAGE_SPECIAL_COST),
        "can_export_sensitive": has_payroll_permission(actor, PERM_EXPORT_SENSITIVE),
        "created_at": profile.created_at.isoformat(),
        "updated_at": profile.updated_at.isoformat(),
    }


def payroll_person_profile_summary(actor, person_id: int) -> dict:
    """供「人员主库详情 → 薪资与保障」读取权威薪资档案摘要；无独立薪资权限直接 403 防存在性探测。"""
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    get_object_or_404(Person.objects.only("pk"), pk=person_id)
    profile = (
        _profiles_on(PayrollPersonProfile.objects.filter(person_id=person_id), _today_beijing())
        .select_related("payroll_entity")
        .first()
    )
    if profile is None:
        return {
            "authorized": True,
            "has_profile": False,
            "person_id": person_id,
            "summary": None,
        }
    today = _today_beijing()
    latest = version_as_of_date(profile, today)
    source = latest or profile
    cost_grade = effective_cost_grade_for_person(person_id, as_of=today, profile=profile)
    return {
        "authorized": True,
        "has_profile": True,
        "person_id": person_id,
        "summary": {
            "profile_id": profile.pk,
            "payroll_entity_name": source.payroll_entity.name,
            "payroll_entity_enabled": source.payroll_entity.is_enabled,
            "tax_type": source.tax_type,
            "salary_line": profile.active_line,
            "position_grade": source.position_grade,
            "default_performance_plan": source.default_performance_plan,
            "is_probation": source.is_probation,
            "probation_ratio": _fmt_ratio(source.probation_ratio),
            "probation_end_date": (
                source.probation_end_date.isoformat() if source.probation_end_date else None
            ),
            "p_amount": _fmt_money(latest.p_amount) if latest else "0.00",
            "p_unit": latest.p_unit if latest else PayrollProfileVersion.PayUnit.MONTHLY,
            "a_amount": _fmt_money(latest.a_amount) if latest else "0.00",
            "a_unit": latest.a_unit if latest else PayrollProfileVersion.PayUnit.MONTHLY,
            "m_amount": _fmt_money(latest.m_amount) if latest else "0.00",
            "m_unit": latest.m_unit if latest else PayrollProfileVersion.PayUnit.MONTHLY,
            "pm_guaranteed_performance": _fmt_money(source.pm_guaranteed_performance),
            "pm_guaranteed_until": (
                source.pm_guaranteed_until.isoformat() if source.pm_guaranteed_until else None
            ),
            "retention_subsidy_active": profile.retention_subsidy_active,
            "retention_subsidy_amount": _fmt_money(profile.retention_subsidy_amount),
            "effective_cost_label": cost_grade["effective_label"],
            "standard_cost_label": cost_grade["standard_label"],
            "cost_source_mode": cost_grade["source_mode"],
            "effective_from": latest.effective_from.isoformat() if latest else None,
        },
    }


def payroll_profile_person_options(actor, *, search: str = "", limit: int = 20) -> list[dict]:
    """返回尚未建立薪资档案的员工候选项及其默认薪资线路/主体/岗位预填值。"""
    require_payroll_permission(actor, PERM_MANAGE_PROFILES)
    query = Person.objects.filter(payroll_profile__isnull=True).order_by("employee_no", "pk")
    term = (search or "").strip()
    if term:
        query = query.filter(Q(name__icontains=term) | Q(employee_no__icontains=term))
    people = list(query[:limit])
    defaults = _default_entities([person.pk for person in people], _today_beijing())
    items = []
    for person in people:
        assign = _active_assignment_for(person.pk)
        default_entity = defaults.get(person.pk)
        p_unit, a_unit, m_unit = _default_pay_units(person)
        pos_name = (
            assign.position.position_name
            if assign and assign.position_id
            else (assign.position_name_snapshot if assign else "")
        )
        dept_name = (
            assign.organization.organization_name
            if assign and assign.organization_id
            else (assign.department_name_snapshot if assign else "")
        )
        items.append(
            {
                "person_id": person.pk,
                "employee_no": person.employee_no or "",
                "name": person.name or "",
                "employment_status": person.employment_status or "",
                "employment_type": person.employment_type or "",
                "department_name": dept_name or "",
                "position_name": pos_name or "",
                "default_salary_line": _derive_default_salary_line(person, assign),
                "default_payroll_entity_id": default_entity.pk if default_entity else None,
                "default_p_unit": p_unit,
                "default_a_unit": a_unit,
                "default_m_unit": m_unit,
                "probation_start_date": (
                    person.probation_start_date.isoformat() if person.probation_start_date else None
                ),
            }
        )
    return items


@transaction.atomic
@sensitive_variables()
def create_payroll_profile(
    actor,
    *,
    person_id: int,
    effective_from: date,
    payroll_entity_id: int | None = None,
    tax_type: str = PayrollPersonProfile.TaxType.WAGES_SALARIES,
    salary_line: str | None = None,
    position_grade: str = "",
    default_performance_plan: str = "",
    is_probation: bool = False,
    probation_ratio: Decimal = Decimal("0.8000"),
    probation_months: int | None = None,
    probation_end_date: date | None = None,
    intern_probation_offset_days: int = 0,
    p_amount: Decimal = Decimal("0.00"),
    p_unit: str | None = None,
    a_amount: Decimal = Decimal("0.00"),
    a_unit: str | None = None,
    m_amount: Decimal = Decimal("0.00"),
    m_unit: str | None = None,
    pm_guaranteed_performance: Decimal | None = None,
    pm_guaranteed_until: date | None = None,
    id_number: str | None = None,
    approval_ref: str = "",
    reason: str = "",
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_PROFILES)
    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    if PayrollPersonProfile.objects.filter(person=person).exists():
        raise HttpError(409, "该员工已建立个人薪资档案，请通过新增薪资版本维护变更")

    if payroll_entity_id is not None:
        entity = get_object_or_404(PayrollEntity, pk=payroll_entity_id)
        if not entity.is_enabled:
            raise HttpError(422, f"发薪主体「{entity.name}」已停用，不可选为新业务主体")
    else:
        entity = _default_entities([person.pk], effective_from).get(person.pk)
        if entity is None:
            raise HttpError(422, "未匹配到唯一启用的发薪主体，请核对合同及主体配置或明确选择")

    assign = _active_assignment_for(person.pk)
    resolved_line = salary_line or _derive_default_salary_line(person, assign)
    _, default_a_unit, default_m_unit = _default_pay_units(person)
    resolved_p_unit = _base_pay_unit(person, effective_from, p_unit, "INITIAL")
    resolved_a_unit = a_unit or default_a_unit
    resolved_m_unit = m_unit or default_m_unit

    if not position_grade and assign and assign.position_id:
        position_grade = assign.position.position_name[:64]

    effective_probation_months = probation_months if is_probation else None
    effective_probation_end_date = probation_end_date if is_probation else None
    effective_offset_days = intern_probation_offset_days if is_probation else 0

    try:
        profile = PayrollPersonProfile.objects.create(
            person=person,
            payroll_entity=entity,
            tax_type=tax_type,
            salary_line=resolved_line,
            position_grade=(position_grade or "").strip(),
            default_performance_plan=(default_performance_plan or "").strip(),
            is_probation=is_probation,
            probation_ratio=probation_ratio,
            probation_months=effective_probation_months,
            probation_end_date=effective_probation_end_date,
            pm_guaranteed_performance=pm_guaranteed_performance,
            pm_guaranteed_until=pm_guaranteed_until,
            version=1,
            created_by=user,
            updated_by=user,
        )
    except IntegrityError:
        raise HttpError(409, "该员工已存在个人薪资档案") from None

    version = PayrollProfileVersion.objects.create(
        profile=profile,
        version_no=1,
        effective_from=effective_from,
        effective_to=None,
        change_type=PayrollProfileVersion.ChangeType.INITIAL,
        status=PayrollProfileVersion.Status.EFFECTIVE,
        sort_order=1,
        payroll_entity=entity,
        payroll_entity_name_snapshot=entity.name,
        entity_effective_from=effective_from,
        tax_type=tax_type,
        salary_line=resolved_line,
        p_amount=p_amount,
        p_unit=resolved_p_unit,
        a_amount=a_amount,
        a_unit=resolved_a_unit,
        m_amount=m_amount,
        m_unit=resolved_m_unit,
        is_probation=is_probation,
        probation_ratio=probation_ratio,
        probation_months=effective_probation_months,
        probation_end_date=effective_probation_end_date,
        intern_probation_offset_days=effective_offset_days,
        position_grade=profile.position_grade,
        default_performance_plan=profile.default_performance_plan,
        pm_guaranteed_performance=pm_guaranteed_performance,
        pm_guaranteed_until=pm_guaranteed_until,
        approval_ref=(approval_ref or "").strip(),
        reason=(reason or "").strip() or "初始建档",
        created_by=user,
    )
    PayrollLineSegment.objects.create(
        profile=profile,
        salary_line=resolved_line,
        effective_from=effective_from,
        effective_to=None,
        source_version=version,
        reason=(reason or "").strip() or "初始建档",
        created_by=user,
    )

    if id_number and id_number.strip():
        save_person_identity(person_id=person.pk, id_number=id_number, actor=user)

    # 招行优先自动初始化唯一当前发薪卡
    card_init = auto_initialize_person_payroll_bank_card(person.pk)
    if card_init and card_init.get("auto_initialized"):
        PayrollCardChangeLog.objects.create(
            person=person,
            action=PayrollCardChangeLog.Action.AUTO_INIT,
            from_account_id=None,
            to_account_id=card_init["account_id"],
            to_bank_name=card_init.get("bank_name") or "",
            to_last4=card_init.get("last4") or "",
            effective_at=timezone.now(),
            reason="薪资建档自动初始化唯一发薪卡（招商银行优先）",
            entrypoint=PayrollCardChangeLog.Entrypoint.AUTO_INIT,
            actor=user,
        )

    effective_cost = recalculate_cost_grade_for_version(
        profile=profile,
        version=version,
        actor=user,
        reason="个人薪资建档自动定级",
    )
    _withdraw_changed_version_months(profile, effective_from)

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_profile.created",
        object_type="payroll_profile",
        object_id=profile.pk,
        person_id=person.pk,
        reason=(reason or "").strip() or "个人薪资建档",
        detail={
            "version_id": version.pk,
            "effective_from": effective_from.isoformat(),
            "payroll_entity_id": entity.pk,
            "payroll_entity_name": entity.name,
            "salary_line": resolved_line,
            "p": f"{_fmt_money(p_amount)}/{resolved_p_unit}",
            "a": f"{_fmt_money(a_amount)}/{resolved_a_unit}",
            "m": f"{_fmt_money(m_amount)}/{resolved_m_unit}",
            "cost_label": effective_cost,
        },
        public_action="payroll_profile.created",
        public_object_type="payroll_profile",
        public_after={
            "person_id": person.pk,
            "version": profile.version,
            "version_id": version.pk,
            "change_type": version.change_type,
            "status": version.status,
            "salary_line": resolved_line,
            "payroll_entity_id": entity.pk,
            "cost_label": effective_cost,
        },
    )
    return payroll_profile_detail(user, person.pk)


def _withdraw_calculated_drafts(person_id: int, affected: Q) -> None:
    """只撤回计算时包含该人员的未终审版本，保留已归档月份的原始凭据。"""
    from .monthly_adjustments import withdraw_person_calculated_drafts

    withdraw_person_calculated_drafts(person_id, affected)


def _withdraw_changed_version_months(profile: PayrollPersonProfile, effective_from: date) -> None:
    next_start = (
        PayrollProfileVersion.objects.filter(
            profile=profile,
            status=PayrollProfileVersion.Status.EFFECTIVE,
            effective_from__gt=effective_from,
        )
        .order_by("effective_from")
        .values_list("effective_from", flat=True)
        .first()
    )
    affected = Q(cycle__month__gte=effective_from.replace(day=1))
    if next_start:
        affected &= Q(cycle__month__lt=next_start)
    _withdraw_calculated_drafts(profile.person_id, affected)


@transaction.atomic
def create_payroll_profile_version(
    actor,
    person_id: int,
    *,
    effective_from: date,
    change_type: str,
    expected_version: int,
    payroll_entity_id: int | None = None,
    tax_type: str | None = None,
    salary_line: str | None = None,
    p_amount: Decimal | None = None,
    p_unit: str | None = None,
    a_amount: Decimal | None = None,
    a_unit: str | None = None,
    m_amount: Decimal | None = None,
    m_unit: str | None = None,
    is_probation: bool | None = None,
    probation_ratio: Decimal | None = None,
    probation_months: int | None | object = _UNSET,
    probation_end_date: date | None | object = _UNSET,
    intern_probation_offset_days: int = 0,
    position_grade: str | None | object = _UNSET,
    default_performance_plan: str | None | object = _UNSET,
    pm_guaranteed_performance: Decimal | None | object = _UNSET,
    pm_guaranteed_until: date | None | object = _UNSET,
    approval_ref: str = "",
    reason: str = "",
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_PROFILES)
    profile = get_object_or_404(
        PayrollPersonProfile.objects.select_for_update().select_related("person", "payroll_entity"),
        person_id=person_id,
    )
    if profile.version != expected_version:
        raise HttpError(409, "个人薪资档案已被他人更新，请刷新后重试")

    if not approval_ref.strip() and not reason.strip():
        raise HttpError(422, "请填写关联审批单号或变动说明")

    # 变动基准按业务日期确定，主档可能已经指向下个月的版本。
    prior = version_as_of_date(profile, effective_from)
    if prior is None:
        prior = (
            profile.versions.filter(
                status=PayrollProfileVersion.Status.EFFECTIVE,
                effective_from__lt=effective_from,
            )
            .select_related("payroll_entity")
            .order_by("-effective_from", "-sort_order", "-pk")
            .first()
        )
    entity_from = effective_from
    if payroll_entity_id is not None:
        entity = get_object_or_404(PayrollEntity, pk=payroll_entity_id)
        if not entity.is_enabled and (prior is None or entity.pk != prior.payroll_entity_id):
            raise HttpError(422, f"发薪主体「{entity.name}」已停用，不可选为新业务主体")
    elif prior:
        entity = prior.payroll_entity
        entity_from = prior.entity_effective_from or prior.effective_from
    else:
        entity = _default_entities([person_id], effective_from).get(person_id)
        if entity is None:
            raise HttpError(422, "未匹配到唯一启用的发薪主体，请核对合同及主体配置或明确选择")

    # 服务层也支持内部部分变更。未提供的字段继承当期值，显式零值不能被覆盖。
    if prior is None and None in (p_amount, a_amount, m_amount, p_unit, a_unit, m_unit):
        raise HttpError(422, "无可继承的生效标准，请填写底薪、补贴及计薪单位")
    base = prior or PayrollProfileVersion()
    p_amount = base.p_amount if p_amount is None else p_amount
    a_amount = base.a_amount if a_amount is None else a_amount
    m_amount = base.m_amount if m_amount is None else m_amount
    p_unit = _base_pay_unit(profile.person, effective_from, p_unit or base.p_unit, change_type)
    a_unit = a_unit or base.a_unit
    m_unit = m_unit or base.m_unit
    line = (
        profile.line_segments.filter(effective_from__lte=effective_from)
        .order_by("-effective_from", "-pk")
        .first()
    )

    next_version_no = (
        PayrollProfileVersion.objects.filter(profile=profile)
        .order_by("-version_no")
        .values_list("version_no", flat=True)
        .first()
        or 0
    ) + 1

    resolved_line = salary_line or (line.salary_line if line else base.salary_line)
    if not resolved_line:
        resolved_line = _derive_default_salary_line(
            profile.person, _active_assignment_for(person_id)
        )
    resolved_tax = tax_type or base.tax_type
    resolved_probation = base.is_probation if is_probation is None else is_probation
    resolved_ratio = base.probation_ratio if probation_ratio is None else probation_ratio
    resolved_prob_months = base.probation_months if probation_months is _UNSET else probation_months
    resolved_prob_end = (
        base.probation_end_date if probation_end_date is _UNSET else probation_end_date
    )
    resolved_grade = (
        base.position_grade
        if position_grade is _UNSET or position_grade is None
        else str(position_grade).strip()
    )
    resolved_plan = (
        base.default_performance_plan
        if default_performance_plan is _UNSET or default_performance_plan is None
        else str(default_performance_plan).strip()
    )
    resolved_pm_perf = (
        base.pm_guaranteed_performance
        if pm_guaranteed_performance is _UNSET
        else pm_guaranteed_performance
    )
    resolved_pm_until = (
        base.pm_guaranteed_until if pm_guaranteed_until is _UNSET else pm_guaranteed_until
    )

    same_day_existing = list(
        PayrollProfileVersion.objects.select_for_update()
        .filter(
            profile=profile,
            effective_from=effective_from,
            status__in=[
                PayrollProfileVersion.Status.EFFECTIVE,
                PayrollProfileVersion.Status.CONFLICT_PENDING,
            ],
        )
        .order_by("sort_order", "pk")
    )

    is_conflict = len(same_day_existing) > 0
    new_status = (
        PayrollProfileVersion.Status.CONFLICT_PENDING
        if is_conflict
        else PayrollProfileVersion.Status.EFFECTIVE
    )
    version = PayrollProfileVersion.objects.create(
        profile=profile,
        version_no=next_version_no,
        effective_from=effective_from,
        effective_to=None,
        change_type=change_type,
        status=new_status,
        conflict_group_date=effective_from if is_conflict else None,
        sort_order=len(same_day_existing) + 1,
        payroll_entity=entity,
        payroll_entity_name_snapshot=entity.name,
        entity_effective_from=entity_from,
        tax_type=resolved_tax,
        salary_line=resolved_line,
        p_amount=p_amount,
        p_unit=p_unit,
        a_amount=a_amount,
        a_unit=a_unit,
        m_amount=m_amount,
        m_unit=m_unit,
        is_probation=resolved_probation,
        probation_ratio=resolved_ratio,
        probation_months=resolved_prob_months,
        probation_end_date=resolved_prob_end,
        intern_probation_offset_days=intern_probation_offset_days,
        position_grade=resolved_grade,
        default_performance_plan=resolved_plan,
        pm_guaranteed_performance=resolved_pm_perf,
        pm_guaranteed_until=resolved_pm_until,
        approval_ref=(approval_ref or "").strip(),
        reason=(reason or "").strip(),
        created_by=user,
    )

    effective_cost = profile.current_cost_label
    if is_conflict:
        # 阻断自动覆盖：将同日已有版本一并标为同日冲突待核，等待人工排序确认。
        for existing in same_day_existing:
            if existing.status != PayrollProfileVersion.Status.CONFLICT_PENDING:
                existing.status = PayrollProfileVersion.Status.CONFLICT_PENDING
                existing.conflict_group_date = effective_from
                existing.save(update_fields=["status", "conflict_group_date"])
        profile.version += 1
        profile.updated_by = user
        profile.save(update_fields=["version", "updated_by", "updated_at"])
    else:
        latest = _recompute_version_boundaries(profile)
        if latest is not None:
            _sync_profile_head_from_version(profile, latest, user=user)
        _sync_version_lines(
            profile, version, reason.strip() or f"薪资版本 v{version.version_no} 同步线路", user
        )
        effective_cost = recalculate_cost_grade_for_version(
            profile=profile,
            version=version,
            latest_version=latest,
            actor=user,
            reason=(reason or "").strip() or f"薪资版本 v{version.version_no} 生效重算成本标签",
        )

    _withdraw_changed_version_months(profile, effective_from)
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_profile.version_created",
        object_type="payroll_profile",
        object_id=profile.pk,
        person_id=profile.person_id,
        reason=(reason or "").strip() or f"新增薪资版本 v{version.version_no}",
        detail={
            "version_id": version.pk,
            "version_no": version.version_no,
            "change_type": change_type,
            "status": version.status,
            "effective_from": effective_from.isoformat(),
            "p": f"{_fmt_money(p_amount)}/{p_unit}",
            "a": f"{_fmt_money(a_amount)}/{a_unit}",
            "m": f"{_fmt_money(m_amount)}/{m_unit}",
            "approval_ref": version.approval_ref,
            "cost_label": effective_cost,
        },
        public_action="payroll_profile.version_created",
        public_object_type="payroll_profile",
        public_after={
            "person_id": profile.person_id,
            "version": profile.version,
            "version_id": version.pk,
            "change_type": change_type,
            "status": version.status,
            "salary_line": resolved_line,
            "payroll_entity_id": entity.pk,
            "cost_label": effective_cost,
        },
    )
    return payroll_profile_detail(user, person_id)


@transaction.atomic
def resolve_same_day_conflict(
    actor,
    person_id: int,
    *,
    conflict_date: date,
    ordered_version_ids: list[int],
    reason: str,
    expected_version: int,
) -> dict:
    """人工排序确认同日多条冲突薪资版本：保留全部历史版本，末尾版本作为当日最终生效标准。"""
    user = require_payroll_permission(actor, PERM_MANAGE_PROFILES)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "确认同日冲突排序必须填写核对说明")
    profile = get_object_or_404(
        PayrollPersonProfile.objects.select_for_update().select_related("person", "payroll_entity"),
        person_id=person_id,
    )
    if profile.version != expected_version:
        raise HttpError(409, "个人薪资档案已被他人更新，请刷新后重试")
    pending = list(
        PayrollProfileVersion.objects.select_for_update()
        .filter(
            profile=profile,
            status=PayrollProfileVersion.Status.CONFLICT_PENDING,
            conflict_group_date=conflict_date,
        )
        .select_related("payroll_entity")
    )
    if len(pending) < 2:
        raise HttpError(409, "该日期不存在待核对的同日冲突版本")
    pending_by_id = {ver.pk: ver for ver in pending}
    if len(ordered_version_ids) != len(pending) or set(ordered_version_ids) != set(pending_by_id):
        raise HttpError(422, "排序列表必须精确包含当日全部冲突版本，且不可重复")

    winner: PayrollProfileVersion | None = None
    for idx, vid in enumerate(ordered_version_ids, start=1):
        ver = pending_by_id[vid]
        ver.sort_order = idx
        ver.conflict_group_date = None
        if idx < len(ordered_version_ids):
            ver.status = PayrollProfileVersion.Status.SUPERSEDED
            ver.effective_to = conflict_date
        else:
            ver.status = PayrollProfileVersion.Status.EFFECTIVE
            winner = ver
        ver.save(update_fields=["sort_order", "conflict_group_date", "status", "effective_to"])

    assert winner is not None
    latest = _recompute_version_boundaries(profile)
    if latest is not None:
        _sync_profile_head_from_version(profile, latest, user=user)

    _sync_version_lines(profile, winner, f"同日冲突人工排序确认：{clean_reason}", user)

    effective_cost = recalculate_cost_grade_for_version(
        profile=profile,
        version=winner,
        latest_version=latest,
        actor=user,
        reason=f"同日冲突确认生效 v{winner.version_no}：{clean_reason}",
    )

    _withdraw_changed_version_months(profile, conflict_date)
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_profile.conflict_resolved",
        object_type="payroll_profile",
        object_id=profile.pk,
        person_id=profile.person_id,
        reason=clean_reason,
        detail={
            "conflict_date": conflict_date.isoformat(),
            "ordered_version_ids": ordered_version_ids,
            "winner_version_id": winner.pk,
            "cost_label": effective_cost,
        },
        public_action="payroll_profile.conflict_resolved",
        public_object_type="payroll_profile",
        public_after={
            "person_id": profile.person_id,
            "version": profile.version,
            "version_id": winner.pk,
            "status": winner.status,
            "cost_label": effective_cost,
        },
    )
    return payroll_profile_detail(user, person_id)


@transaction.atomic
def add_payroll_line_segment(
    actor,
    person_id: int,
    *,
    salary_line: str,
    effective_from: date,
    expected_version: int,
    reason: str = "",
) -> dict:
    """支持月中跨薪资线路（项目线 / 职能线）分段记录。"""
    user = require_payroll_permission(actor, PERM_MANAGE_PROFILES)
    profile = get_object_or_404(
        PayrollPersonProfile.objects.select_for_update(), person_id=person_id
    )
    if profile.version != expected_version:
        raise HttpError(409, "个人薪资档案已被他人更新，请刷新后重试")
    if PayrollLineSegment.objects.filter(profile=profile, effective_from=effective_from).exists():
        raise HttpError(409, "该生效日期已存在薪资线路分段记录")
    PayrollLineSegment.objects.create(
        profile=profile,
        salary_line=salary_line,
        effective_from=effective_from,
        reason=(reason or "").strip() or "薪资线路分段调整",
        created_by=user,
    )
    _recompute_line_segments(profile)
    latest_seg = profile.line_segments.order_by("-effective_from", "-pk").first()
    if latest_seg is not None:
        profile.salary_line = latest_seg.salary_line
    profile.version += 1
    profile.updated_by = user
    profile.save(update_fields=["salary_line", "version", "updated_by", "updated_at"])
    _withdraw_calculated_drafts(
        profile.person_id, Q(cycle__month__gte=effective_from.replace(day=1))
    )
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_profile.line_segment_added",
        object_type="payroll_profile",
        object_id=profile.pk,
        person_id=profile.person_id,
        reason=(reason or "").strip() or "薪资线路分段调整",
        detail={"salary_line": salary_line, "effective_from": effective_from.isoformat()},
        public_action="payroll_profile.line_segment_added",
        public_object_type="payroll_profile",
        public_after={
            "person_id": profile.person_id,
            "version": profile.version,
            "salary_line": profile.salary_line,
        },
    )
    return payroll_profile_detail(user, person_id)


@transaction.atomic
@sensitive_variables()
def update_payroll_person_identity(
    actor, person_id: int, *, id_number: str, reason: str = ""
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_PROFILES)
    get_object_or_404(PayrollPersonProfile.objects.only("pk"), person_id=person_id)
    identity = save_person_identity(person_id=person_id, id_number=id_number, actor=user)
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_profile.identity_updated",
        object_type="payroll_profile",
        object_id=person_id,
        person_id=person_id,
        reason=(reason or "").strip() or "更新员工证件密文",
        detail={"id_number_masked": identity.id_number_masked},
        public_action="payroll_profile.identity_updated",
        public_object_type="payroll_profile",
        public_after={"person_id": person_id},
    )
    return {
        "person_id": person_id,
        "id_number_masked": identity.id_number_masked,
        "updated_at": identity.updated_at.isoformat(),
    }


@transaction.atomic
def set_retention_subsidy_status(
    *,
    person_id: int,
    active: bool,
    amount: Decimal = Decimal("500.00"),
    effective_month: date | None = None,
    cancelled_month: date | None = None,
    note: str = "",
    actor=None,
    expected_version: int | None = None,
    clear_qualification: bool = False,
) -> PayrollPersonProfile:
    """预留给闭环二的受控写入入口：达标次月自动入档、转全职当月取消、离职自动失效。"""
    profile = get_object_or_404(
        PayrollPersonProfile.objects.select_for_update(), person_id=person_id
    )
    if expected_version is not None and profile.version != expected_version:
        raise HttpError(409, "个人薪资档案已被他人更新，请刷新后重试")
    if amount < 0:
        raise HttpError(422, "稳岗补贴标准额不可为负数")
    previous = (
        profile.retention_subsidy_effective_month,
        profile.retention_subsidy_cancelled_month,
        profile.retention_subsidy_active,
        profile.retention_subsidy_amount,
    )
    profile.retention_subsidy_active = active
    profile.retention_subsidy_amount = amount
    if effective_month is not None:
        profile.retention_subsidy_effective_month = effective_month.replace(day=1)
    elif clear_qualification:
        # 累计更正后从未达标。转全职、离职则仍保留原生效月及取消前的资格。
        profile.retention_subsidy_effective_month = None
    if cancelled_month is not None:
        profile.retention_subsidy_cancelled_month = cancelled_month.replace(day=1)
    elif active or clear_qualification:
        profile.retention_subsidy_cancelled_month = None
    profile.retention_subsidy_note = (note or "").strip()[:255]
    current = (
        profile.retention_subsidy_effective_month,
        profile.retention_subsidy_cancelled_month,
        profile.retention_subsidy_active,
        profile.retention_subsidy_amount,
    )
    if current != previous:
        # 只撤回包含此人的未终审试算。已归档的月份保留原凭据，须走更正流程。
        affected = Q(pk__in=[])
        for start, stop, enabled, _ in (previous, current):
            if start and (enabled or stop):
                period = Q(cycle__month__gte=start)
                if stop:
                    period &= Q(cycle__month__lt=stop)
                affected |= period
        _withdraw_calculated_drafts(person_id, affected)
    profile.version += 1
    if getattr(actor, "pk", None):
        profile.updated_by = actor
    profile.save(
        update_fields=[
            "retention_subsidy_active",
            "retention_subsidy_amount",
            "retention_subsidy_effective_month",
            "retention_subsidy_cancelled_month",
            "retention_subsidy_note",
            "version",
            "updated_by",
            "updated_at",
        ]
    )
    record_payroll_sensitive_audit(
        actor=actor,
        action="payroll_profile.retention_subsidy_updated",
        object_type="payroll_profile",
        object_id=profile.pk,
        person_id=profile.person_id,
        reason=profile.retention_subsidy_note or "更新稳岗补贴生效状态",
        detail={
            "active": active,
            "amount": _fmt_money(amount),
            "effective_month": (
                profile.retention_subsidy_effective_month.strftime("%Y-%m")
                if profile.retention_subsidy_effective_month
                else None
            ),
            "cancelled_month": (
                profile.retention_subsidy_cancelled_month.strftime("%Y-%m")
                if profile.retention_subsidy_cancelled_month
                else None
            ),
        },
        public_action="payroll_profile.retention_subsidy_updated",
        public_object_type="payroll_profile",
        public_after={"person_id": profile.person_id, "version": profile.version},
    )
    return profile


def update_retention_subsidy_action(
    actor,
    person_id: int,
    *,
    active: bool,
    amount: Decimal = Decimal("500.00"),
    effective_month: date | None = None,
    cancelled_month: date | None = None,
    note: str = "",
    expected_version: int,
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_PROFILES)
    set_retention_subsidy_status(
        person_id=person_id,
        active=active,
        amount=amount,
        effective_month=effective_month,
        cancelled_month=cancelled_month,
        note=note,
        actor=user,
        expected_version=expected_version,
    )
    return payroll_profile_detail(user, person_id)


def get_payroll_person_identity(actor, person_id: int) -> dict:
    """供 CLI 重放读取员工脱敏证件摘要，绝不返回或落库明文。"""
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    identity = get_object_or_404(PayrollPersonIdentity, person_id=person_id)
    return {
        "person_id": person_id,
        "id_number_masked": identity.id_number_masked,
        "updated_at": identity.updated_at.isoformat(),
    }


def get_payroll_sensitive_reveal_receipt(actor, person_id: int, audit_log_id: int) -> dict:
    """CLI 幂等重放回执：必须复核独立明文导出权限，且绝不持久化或重放明文。"""
    require_payroll_permission(actor, PERM_EXPORT_SENSITIVE)
    log = get_object_or_404(
        PayrollSensitiveAuditLog,
        pk=audit_log_id,
        person_id=person_id,
        action="payroll_sensitive.revealed",
    )
    return {
        "person_id": person_id,
        "bank_name": None,
        "bank_card_plain": None,
        "id_number_plain": None,
        "audit_log_id": log.pk,
    }


def get_payroll_sensitive_export_receipt(actor, audit_log_id: int) -> dict:
    """CLI 幂等重放回执：必须复核独立明文导出权限，仅返回审计指纹回执，绝不落库明文 CSV。"""
    require_payroll_permission(actor, PERM_EXPORT_SENSITIVE)
    log = get_object_or_404(
        PayrollSensitiveAuditLog,
        pk=audit_log_id,
        action="payroll_sensitive.exported",
    )
    detail = log.detail_json if isinstance(log.detail_json, dict) else {}
    return {
        "filename": str(detail.get("filename") or ""),
        "content_csv": "",
        "row_count": int(detail.get("row_count") or 0),
        "export_sha256": log.export_sha256,
        "audit_log_id": log.pk,
    }


def _csv_safe_text(value: str) -> str:
    """防 CSV 公式注入（= / + / - / @ 开头加前导制表符）。"""
    if value and value[0] in ("=", "+", "-", "@"):
        return "\t" + value
    return value


def _csv_excel_text_number(value: str) -> str:
    """长数字文本保护：前导制表符阻止 Excel/WPS 将 18 位身份证号或银行卡号截断为科学计数法。"""
    if not value:
        return ""
    return "\t" + value


@transaction.atomic
@sensitive_variables()
def reveal_payroll_sensitive(actor, person_id: int, *, fields: list[str], reason: str) -> dict:
    """高敏感明文查看：仅限独立 `payroll.export_sensitive_payroll` 权限，强制落不可变审计日志。"""
    user = require_payroll_permission(actor, PERM_EXPORT_SENSITIVE)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "查看证件或发薪卡明文必须填写查看原因")
    requested = [f for f in fields if f in {"bank_card", "id_number"}]
    if not requested:
        raise HttpError(422, "请至少指定一个要查看的敏感字段")
    has_salary_profile = PayrollPersonProfile.objects.filter(person_id=person_id).exists()
    audit_object_type = "payroll_profile"
    if "bank_card" in requested:
        if not has_salary_profile:
            raise Http404("人员薪资档案不存在")
    elif not has_salary_profile:
        from ..models import PayrollSocialSecurityProfile

        has_social_profile = (
            has_payroll_permission(user, PERM_VIEW_SOCIAL_SECURITY)
            and PayrollSocialSecurityProfile.objects.filter(person_id=person_id).exists()
        )
        if not has_social_profile:
            raise Http404("人员薪资档案不存在")
        audit_object_type = "payroll_social_security_profile"

    bank_plain = None
    bank_name = None
    id_plain = None
    if "bank_card" in requested:
        card_info = reveal_person_payroll_bank_card_number(person_id)
        if card_info:
            bank_plain = card_info["account_number_plain"]
            bank_name = card_info["bank_name"]
    if "id_number" in requested:
        identity = PayrollPersonIdentity.objects.filter(person_id=person_id).first()
        if identity is not None:
            id_plain = decrypt_id_number(identity)

    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_sensitive.revealed",
        object_type=audit_object_type,
        object_id=person_id,
        person_id=person_id,
        reason=clean_reason,
        detail={
            "fields": requested,
            "has_bank_card": bool(bank_plain),
            "has_id_number": bool(id_plain),
        },
        public_action="payroll_sensitive.revealed",
        public_object_type="payroll_sensitive_access",
        public_after={"person_id": person_id, "action": "reveal"},
    )
    return {
        "person_id": person_id,
        "bank_name": bank_name,
        "bank_card_plain": bank_plain,
        "id_number_plain": id_plain,
        "audit_log_id": log.pk,
    }


@transaction.atomic
@sensitive_variables()
def export_payroll_profiles_csv(
    actor, *, reason: str, person_ids: list[int] | None = None, include_plaintext: bool = True
) -> dict:
    """受控导出薪资档案 CSV：计算导出文件 SHA256 指纹并写入不可变薪资审计日志。"""
    user = require_payroll_permission(actor, PERM_EXPORT_SENSITIVE)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "导出薪资敏感明细必须填写导出原因")
    today = _today_beijing()
    query = PayrollPersonProfile.objects.select_related("person", "payroll_entity").order_by(
        "person__employee_no", "pk"
    )
    if person_ids:
        query = query.filter(person_id__in=person_ids)
    profiles = list(_profiles_on(query, _today_beijing()))
    identities = {
        row.person_id: row
        for row in PayrollPersonIdentity.objects.filter(
            person_id__in=[p.person_id for p in profiles]
        )
    }

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "人员ID",
            "工号",
            "姓名",
            "在职状态",
            "发薪主体",
            "报税类型",
            "薪资线路",
            "基础底薪P",
            "底薪单位",
            "能力补贴A",
            "能力单位",
            "管理补贴M",
            "管理单位",
            "试用期",
            "试用折算",
            "稳岗补贴",
            "生效成本标签",
            "发薪银行",
            "发薪卡号",
            "身份证号",
        ]
    )
    employment_status_labels = {
        "EMPLOYED": "在职",
        "LEFT": "已离职",
        "LEAVING": "离职办理中",
        "PENDING_ONBOARDING": "待入职",
        "INACTIVE": "已停用",
    }
    tax_type_labels = {
        "WAGES_SALARIES": "工资薪金",
        "CONTINUOUS_LABOR": "连续劳务",
        "NON_CONTINUOUS_LABOR": "非连续劳务",
        "LABOR_REMUNERATION": "劳务报酬",
        "INTERN_STIPEND": "实习劳务",
    }
    salary_line_labels = {
        "PROJECT": "项目线",
        "FUNCTIONAL": "职能线",
    }
    pay_unit_labels = {
        "MONTHLY": "元/月",
        "DAILY": "元/天",
    }

    for profile in profiles:
        latest = version_as_of_date(profile, today)
        source = latest or profile
        cost_grade = effective_cost_grade_for_person(
            profile.person_id, as_of=today, profile=profile
        )
        bank_name = ""
        bank_number = ""
        if include_plaintext:
            card_plain = reveal_person_payroll_bank_card_number(profile.person_id)
            if card_plain:
                bank_name = card_plain.get("bank_name") or ""
                bank_number = card_plain.get("account_number_plain") or ""
        else:
            cards = person_payroll_bank_cards(profile.person_id)
            curr = next((c for c in cards if c["is_payroll_card"]), None)
            if curr:
                bank_name = curr.get("bank_name") or ""
                bank_number = curr.get("account_number_masked") or ""

        id_text = ""
        ident = identities.get(profile.person_id)
        if ident is not None:
            id_text = decrypt_id_number(ident) if include_plaintext else ident.id_number_masked

        emp_status_code = profile.person.employment_status or ""
        p_unit_code = latest.p_unit if latest else "MONTHLY"
        a_unit_code = latest.a_unit if latest else "MONTHLY"
        m_unit_code = latest.m_unit if latest else "MONTHLY"
        writer.writerow(
            [
                profile.person_id,
                _csv_safe_text(profile.person.employee_no or ""),
                _csv_safe_text(profile.person.name or ""),
                employment_status_labels.get(emp_status_code, emp_status_code),
                _csv_safe_text(source.payroll_entity.name or ""),
                tax_type_labels.get(source.tax_type, source.tax_type),
                salary_line_labels.get(profile.active_line, profile.active_line),
                _fmt_money(latest.p_amount) if latest else "0.00",
                pay_unit_labels.get(p_unit_code, p_unit_code),
                _fmt_money(latest.a_amount) if latest else "0.00",
                pay_unit_labels.get(a_unit_code, a_unit_code),
                _fmt_money(latest.m_amount) if latest else "0.00",
                pay_unit_labels.get(m_unit_code, m_unit_code),
                "是" if source.is_probation else "否",
                _fmt_ratio(source.probation_ratio),
                _fmt_money(profile.retention_subsidy_amount)
                if profile.retention_subsidy_active
                else "0.00",
                _csv_safe_text(cost_grade["effective_label"]),
                _csv_safe_text(bank_name),
                _csv_excel_text_number(bank_number),
                _csv_excel_text_number(id_text),
            ]
        )

    raw_bytes = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    stamp = timezone.localtime(timezone.now(), SHANGHAI).strftime("%Y%m%d-%H%M%S")
    filename = f"payroll-profiles-{stamp}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_sensitive.exported",
        object_type="payroll_profile_export",
        object_id=digest[:16],
        person_id=profiles[0].person_id if len(profiles) == 1 else None,
        reason=clean_reason,
        export_sha256=digest,
        detail={
            "filename": filename,
            "row_count": len(profiles),
            "include_plaintext": include_plaintext,
            "person_ids": [p.person_id for p in profiles],
        },
        public_action="payroll_sensitive.exported",
        public_object_type="payroll_sensitive_access",
        public_after={
            "action": "export_plaintext" if include_plaintext else "export_masked",
            "row_count": len(profiles),
            "export_sha256": digest,
        },
    )
    return {
        "filename": filename,
        "content_csv": raw_bytes.decode("utf-8"),
        "row_count": len(profiles),
        "export_sha256": digest,
        "audit_log_id": log.pk,
    }


def list_payroll_sensitive_audit_logs(
    actor, *, person_id: int | None = None, action: str = "", offset: int = 0, limit: int = 20
) -> dict:
    require_payroll_permission(actor, PERM_VIEW_PROFILES)
    query = PayrollSensitiveAuditLog.objects.select_related("person").order_by("-created_at", "-pk")
    if person_id is not None:
        query = query.filter(person_id=person_id)
    if action:
        query = query.filter(action=action)
    total = query.count()
    rows = list(query[offset : offset + limit])
    attach_user_names(rows, id_field="actor_id", name_field="actor_name")
    return {
        "items": [
            {
                "id": row.pk,
                "actor_name": getattr(row, "actor_name", None),
                "person_id": row.person_id,
                "person_name": row.person.name if row.person_id else None,
                "action": row.action,
                "object_type": row.object_type,
                "object_id": row.object_id,
                "reason": row.reason,
                "export_sha256": row.export_sha256 or None,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


# ---------------------------------------------------------------------------
# Internal read-only handoffs for Phase 1 Loops 2, 3, 4, 5
# ---------------------------------------------------------------------------


def probation_due_profiles_internal(*, as_of: date | None = None) -> list[dict]:
    """供闭环三「到期转正审批卡滞预警」单向只读读取试用期与预计转正日期。"""
    day = as_of or _today_beijing()
    rows = PayrollPersonProfile.objects.filter(
        is_probation=True,
        probation_end_date__isnull=False,
        person__employment_status="EMPLOYED",
    ).select_related("person", "payroll_entity")
    return [
        {
            "person_id": row.person_id,
            "employee_no": row.person.employee_no or "",
            "person_name": row.person.name,
            "probation_end_date": row.probation_end_date,
            "probation_ratio": row.probation_ratio,
            "payroll_entity_id": row.payroll_entity_id,
            "overdue_days": (day - row.probation_end_date).days,
        }
        for row in rows
    ]


def pm_guaranteed_performance_internal(person_id: int, *, as_of: date | None = None) -> dict | None:
    """供闭环五「PM Offer 保底绩效就高折算」单向只读读取保底金额及截止日。"""
    day = as_of or _today_beijing()
    profile = PayrollPersonProfile.objects.filter(person_id=person_id).first()
    if profile is None or profile.pm_guaranteed_performance is None:
        return None
    active = profile.pm_guaranteed_until is None or day <= profile.pm_guaranteed_until
    return {
        "person_id": person_id,
        "pm_guaranteed_performance": profile.pm_guaranteed_performance,
        "pm_guaranteed_until": profile.pm_guaranteed_until,
        "is_active": active,
    }
