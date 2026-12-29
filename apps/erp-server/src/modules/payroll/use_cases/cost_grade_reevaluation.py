"""F03 规则/映射改版试算预览、指纹防漂移与批量重评生效 + F09 异步重算查询与财务独家重试。"""

from __future__ import annotations

import calendar
import hashlib
import json
from datetime import date
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person, PersonMonthlyCostLabel
from modules.hr.services import apply_payroll_monthly_cost_labels_batch, monthly_cost_labels
from modules.iam.services import (
    attach_user_names,
    business_permission_scope,
    interactive_user,
    require_finance_workspace,
)

from ..models import (
    CostGradePositionMapping,
    CostGradeReevaluationBatch,
    CostGradeReevaluationItem,
    MonthlyCostLabelRate,
    PayrollCostGradeLog,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollSpecialCostPlan,
)
from .cost_grade_mappings import (
    apply_mappings_draft_in_tx,
    effective_delivery_scope,
    effective_position_mappings_map,
    expand_organization_subtrees,
    validate_mappings_draft_payload,
)
from .cost_grade_standards import (
    apply_standards_draft_in_tx,
    effective_cost_grade_standards_map,
    effective_grade_bands,
    parse_cost_month,
    validate_standards_draft,
)
from .december_cost_rates import DECEMBER, LABELS
from .payroll_access import (
    PERM_MANAGE_COST_GRADE_STANDARDS,
    PERM_PUBLISH_COST_GRADE_REEVALUATION,
    PERM_VIEW_COST_GRADE_STANDARDS,
    PERM_VIEW_PROFILES,
    has_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_cost_grading import (
    _sync_special_plan_fallback_month,
    evaluate_person_cost_grade,
)
from .position_cost_access import company_scope, cost_actor

_LABEL_RANK = {label: idx for idx, label in enumerate(LABELS)}


def _lock_reevaluation_month(target_month: date) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            [f"payroll.cost_grade_reeval:{target_month.isoformat()}"],
        )


def _require_reeval_preview_actor(actor):
    user = interactive_user(actor)
    if user is None or not has_payroll_permission(user, PERM_MANAGE_COST_GRADE_STANDARDS):
        raise PermissionDenied
    return user


def _require_reeval_publish_actor(actor):
    user = interactive_user(actor)
    if user is None or not has_payroll_permission(user, PERM_PUBLISH_COST_GRADE_REEVALUATION):
        raise PermissionDenied
    return user


def _require_finance_recalc_retry_actor(actor):
    """F09 (AC18): 仅财务持有重试权限方可重试项目重算，人事运营与薪酬 / PMO / 普通人事返回 403。"""
    checked = cost_actor(actor, lock=True)
    require_finance_workspace(checked)
    company_scope(checked)
    if not checked.is_superuser and (
        business_permission_scope(checked, "payroll.view_position_costs") != "all"
        or business_permission_scope(checked, "payroll.retry_position_cost_recalculation") != "all"
    ):
        raise PermissionDenied
    return checked


def _can_retry_recalculation(actor) -> bool:
    try:
        user = interactive_user(actor)
        if user is None:
            return False
        if user.is_superuser:
            return True
        checked = cost_actor(user)
        require_finance_workspace(checked)
        company_scope(checked)
        return (
            business_permission_scope(checked, "payroll.view_position_costs") == "all"
            and business_permission_scope(checked, "payroll.retry_position_cost_recalculation")
            == "all"
        )
    except PermissionDenied:
        return False


def _can_view_recalculations(actor) -> bool:
    user = interactive_user(actor)
    if user is None:
        return False
    if user.is_superuser or has_payroll_permission(user, PERM_VIEW_COST_GRADE_STANDARDS):
        return True
    try:
        checked = cost_actor(user)
        require_finance_workspace(checked)
        company_scope(checked)
        return business_permission_scope(checked, "payroll.view_position_costs") == "all"
    except PermissionDenied:
        return False


def _load_target_month_evaluation_context(
    target_month: date,
    *,
    draft_standards: dict[str, dict] | None,
    draft_delivery_departments: list[dict] | None,
    draft_mappings: list[dict] | None,
) -> dict:
    """一次性批量预取试算/发布所需的全员任职、薪资版本、特殊方案与现有月度标签（零 N+1）。"""
    # 规则状态
    std_map = effective_cost_grade_standards_map(target_month)
    rate_map = {
        row.label: row
        for row in MonthlyCostLabelRate.objects.filter(
            month__range=(DECEMBER, target_month), label__in=LABELS
        )
        .order_by("label", "-month")
        .distinct("label")
    }
    scope_ver, _, current_delivery_depts = effective_delivery_scope(target_month)
    current_mappings = effective_position_mappings_map(target_month, include_inactive=False)

    if draft_delivery_departments is not None:
        effective_delivery_depts = expand_organization_subtrees(
            (d["organization_id"], d["include_descendants"]) for d in draft_delivery_departments
        )
        scope_configured = True
    else:
        effective_delivery_depts = current_delivery_depts
        scope_configured = scope_ver is not None

    effective_mappings: dict[int, CostGradePositionMapping | dict] = dict(current_mappings)
    if draft_mappings is not None:
        for item in draft_mappings:
            pos_id = item["position_id"]
            if item["is_active"]:
                effective_mappings[pos_id] = item
            else:
                effective_mappings.pop(pos_id, None)

    grade_bands = effective_grade_bands(target_month, draft_standards=draft_standards)

    # 全公司在职内部人员（以目标生效月 1 日为切点）
    people = list(
        Person.objects.filter(status="ACTIVE", person_type="INTERNAL")
        .exclude(employment_status=Person.EmploymentStatus.LEFT)
        .select_related("organization", "position", "work_location_ref")
        .order_by("person_id")
    )
    person_ids = [p.pk for p in people]

    # 目标月 1 日有效主任职（无则回退当前 ACTIVE 任职）
    assignments_by_person: dict[int, EmploymentAssignment] = {
        a.person_id: a
        for a in EmploymentAssignment.objects.filter(
            person_id__in=person_ids,
            is_primary=True,
            effective_from__lte=target_month,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=target_month))
        .select_related("organization", "position", "work_location")
        .order_by("person_id", "-effective_from", "-assignment_id")
        .distinct("person_id")
    }
    missing_assign_ids = [pid for pid in person_ids if pid not in assignments_by_person]
    if missing_assign_ids:
        for a in (
            EmploymentAssignment.objects.filter(person_id__in=missing_assign_ids, status="ACTIVE")
            .select_related("organization", "position", "work_location")
            .order_by("person_id", "-effective_from", "-assignment_id")
            .distinct("person_id")
        ):
            assignments_by_person[a.person_id] = a

    profiles_by_person = {
        p.person_id: p for p in PayrollPersonProfile.objects.filter(person_id__in=person_ids)
    }
    profile_ids = [p.pk for p in profiles_by_person.values()]

    versions_by_profile: dict[int, PayrollProfileVersion] = {
        v.profile_id: v
        for v in PayrollProfileVersion.objects.filter(
            profile_id__in=profile_ids,
            status=PayrollProfileVersion.Status.EFFECTIVE,
            effective_from__lte=target_month,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=target_month))
        .order_by("profile_id", "-effective_from", "-sort_order", "-pk")
        .distinct("profile_id")
    }
    missing_prof_ids = [pid for pid in profile_ids if pid not in versions_by_profile]
    if missing_prof_ids:
        for v in (
            PayrollProfileVersion.objects.filter(
                profile_id__in=missing_prof_ids,
                status=PayrollProfileVersion.Status.EFFECTIVE,
                effective_from__lte=target_month,
            )
            .order_by("profile_id", "-effective_from", "-sort_order", "-pk")
            .distinct("profile_id")
        ):
            versions_by_profile[v.profile_id] = v

    target_month_end = target_month.replace(
        day=calendar.monthrange(target_month.year, target_month.month)[1]
    )
    special_plans_by_person: dict[int, PayrollSpecialCostPlan] = {
        sp.person_id: sp
        for sp in PayrollSpecialCostPlan.objects.filter(
            person_id__in=person_ids,
            is_active=True,
            effective_from__lte=target_month_end,
            effective_to__gte=target_month,
        )
        .order_by("person_id", "-effective_from", "-pk")
        .distinct("person_id")
    }

    current_labels = monthly_cost_labels(person_ids, target_month)
    exact_month_rows = {
        row.person_id: row
        for row in PersonMonthlyCostLabel.objects.filter(
            person_id__in=person_ids, month=target_month
        )
    }

    # 基线版本快照（任何规则、单价、映射、范围或人员基线变化均会导致指纹变化 -> 409）
    all_mapping_versions = list(
        CostGradePositionMapping.objects.filter(month__range=(DECEMBER, target_month))
        .order_by("position_id", "-month", "-pk")
        .values_list(
            "position_id",
            "month",
            "version",
            "is_active",
            "path_type",
            "target_label",
            "location_mode",
        )
    )
    baseline_fingerprint_obj = {
        "standards": [
            (
                label,
                std_map[label].month.isoformat() if label in std_map else None,
                std_map[label].version if label in std_map else 0,
            )
            for label in LABELS
        ],
        "rates": [
            (
                label,
                rate_map[label].month.isoformat() if label in rate_map else None,
                rate_map[label].version if label in rate_map else 0,
            )
            for label in LABELS
        ],
        "scope": (
            scope_ver.month.isoformat(),
            scope_ver.version,
            sorted(current_delivery_depts),
        )
        if scope_ver
        else None,
        "mappings": [
            (pos_id, m.isoformat(), ver, active, pt, tl, lm)
            for pos_id, m, ver, active, pt, tl, lm in all_mapping_versions
        ],
        "people": [
            (
                p.pk,
                p.assignment_version,
                assignments_by_person[p.pk].pk if p.pk in assignments_by_person else None,
                versions_by_profile[profiles_by_person[p.pk].pk].pk
                if p.pk in profiles_by_person and profiles_by_person[p.pk].pk in versions_by_profile
                else None,
                (special_plans_by_person[p.pk].pk, special_plans_by_person[p.pk].version)
                if p.pk in special_plans_by_person
                else None,
                current_labels[p.pk]["version"] if p.pk in current_labels else 0,
            )
            for p in people
        ],
    }

    return {
        "people": people,
        "assignments_by_person": assignments_by_person,
        "profiles_by_person": profiles_by_person,
        "versions_by_profile": versions_by_profile,
        "special_plans_by_person": special_plans_by_person,
        "current_labels": current_labels,
        "exact_month_rows": exact_month_rows,
        "effective_delivery_depts": effective_delivery_depts,
        "scope_configured": scope_configured,
        "effective_mappings": effective_mappings,
        "grade_bands": grade_bands,
        "baseline_fingerprint_obj": baseline_fingerprint_obj,
    }


def _compute_preview_digest(
    *,
    target_month: date,
    mode: str,
    draft_payload: dict,
    overwrite_manual: bool,
    baseline_fingerprint_obj: dict,
) -> str:
    canonical = json.dumps(
        {
            "target_month": target_month.isoformat(),
            "mode": mode,
            "draft_payload": draft_payload,
            "overwrite_manual": overwrite_manual,
            "baseline": baseline_fingerprint_obj,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _classify_label_change(
    *,
    before_label: str,
    before_status: str,
    after_label: str,
    after_status: str,
    special_preserved: bool,
    has_manual_override: bool,
    overwrite_manual: bool,
) -> tuple[str, str]:
    if special_preserved:
        return CostGradeReevaluationItem.ChangeCategory.SPECIAL_PRESERVED, "特殊方案覆盖不变"

    if has_manual_override and not overwrite_manual:
        return (
            CostGradeReevaluationItem.ChangeCategory.MANUAL_PRESERVED,
            "本月存在人工纠错，默认保留",
        )

    if after_status == PersonMonthlyCostLabel.LabelStatus.CANCELLED:
        if before_label:
            if has_manual_override and overwrite_manual:
                return (
                    CostGradeReevaluationItem.ChangeCategory.MANUAL_OVERWRITTEN,
                    "覆盖本月人工纠错并取消（职能豁免）",
                )
            return CostGradeReevaluationItem.ChangeCategory.CANCELLED, "取消（职能豁免）"
        return CostGradeReevaluationItem.ChangeCategory.UNCHANGED, ""

    if after_status == PersonMonthlyCostLabel.LabelStatus.EXEMPT:
        return CostGradeReevaluationItem.ChangeCategory.UNCHANGED, ""

    if after_status == PersonMonthlyCostLabel.LabelStatus.PENDING:
        return (
            CostGradeReevaluationItem.ChangeCategory.PENDING_SALARY,
            "无有效薪资档案，维持待补标签",
        )

    if before_label == after_label:
        return CostGradeReevaluationItem.ChangeCategory.UNCHANGED, ""

    if has_manual_override and overwrite_manual:
        return (
            CostGradeReevaluationItem.ChangeCategory.MANUAL_OVERWRITTEN,
            f"覆盖本月人工纠错（{before_label} → {after_label}）",
        )

    if not before_label and after_label:
        return CostGradeReevaluationItem.ChangeCategory.ADDED, "新增标签"

    # L0-L8 或标准档之间比较升/降档
    before_rank = _LABEL_RANK.get(before_label)
    after_rank = _LABEL_RANK.get(after_label)
    if before_rank is not None and after_rank is not None:
        if after_rank > before_rank:
            return (
                CostGradeReevaluationItem.ChangeCategory.UPGRADED,
                f"{before_label} → {after_label}",
            )
        if after_rank < before_rank:
            return (
                CostGradeReevaluationItem.ChangeCategory.DOWNGRADED,
                f"{before_label} → {after_label}",
            )
    return CostGradeReevaluationItem.ChangeCategory.UPGRADED, f"{before_label} → {after_label}"


def _simulate_rows(context: dict, *, target_month: date, overwrite_manual: bool) -> list[dict]:
    rows: list[dict] = []
    for person in context["people"]:
        assignment = context["assignments_by_person"].get(person.pk)
        profile = context["profiles_by_person"].get(person.pk)
        version = context["versions_by_profile"].get(profile.pk) if profile else None
        special_plan = context["special_plans_by_person"].get(person.pk)

        prior = context["current_labels"].get(person.pk)
        before_label = prior["label"] if prior else ""
        before_status = prior.get("status", "") if prior else ""
        exact_row = context["exact_month_rows"].get(person.pk)
        has_manual_override = bool(
            exact_row is not None
            and exact_row.label_status == PersonMonthlyCostLabel.LabelStatus.MANUAL
        )

        ev = evaluate_person_cost_grade(
            person,
            as_of=target_month,
            month=target_month,
            assignment=assignment,
            version=version,
            special_plan=special_plan,
            delivery_dept_ids=context["effective_delivery_depts"],
            scope_configured=context["scope_configured"],
            position_mappings=context["effective_mappings"],
            grade_bands=context["grade_bands"],
        )

        # 非交付部门但存量带有旧标签 → 目标生效月写入显式 CANCELLED 行（不回改历史月）
        if not ev.in_delivery_scope and special_plan is None and before_label:
            after_label = ""
            after_status = PersonMonthlyCostLabel.LabelStatus.CANCELLED
        elif ev.location_conflict:
            after_label = before_label
            after_status = before_status or PersonMonthlyCostLabel.LabelStatus.AUTO_STANDARD
        else:
            after_label = ev.effective_label
            after_status = ev.status

        special_preserved = special_plan is not None
        category, note = _classify_label_change(
            before_label=before_label,
            before_status=before_status,
            after_label=after_label,
            after_status=after_status,
            special_preserved=special_preserved,
            has_manual_override=has_manual_override,
            overwrite_manual=overwrite_manual,
        )
        if ev.location_conflict:
            note = ev.conflict_detail or "实习生岗位与地点冲突，保留原标签"
            category = CostGradeReevaluationItem.ChangeCategory.UNCHANGED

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
        rows.append(
            {
                "person": person,
                "person_id": person.pk,
                "employee_no": person.employee_no or "",
                "person_name": person.name,
                "department_name": dept_name,
                "position_name": pos_name,
                "salary_basis": ev.salary_basis,
                "before_label": before_label,
                "before_status": before_status,
                "after_label": before_label
                if (has_manual_override and not overwrite_manual and not special_preserved)
                else after_label,
                "after_status": before_status
                if (has_manual_override and not overwrite_manual and not special_preserved)
                else after_status,
                "background_standard_label": ev.standard_label,
                "change_category": category,
                "specialist_m_nonzero": ev.specialist_m_nonzero,
                "has_manual_override": has_manual_override,
                "special_plan_preserved": special_preserved,
                "location_conflict": ev.location_conflict,
                "special_plan": special_plan,
                "profile": profile,
                "version": version,
                "note": note[:255],
            }
        )
    return rows


def _serialize_reevaluation_item(
    item: CostGradeReevaluationItem, *, include_salary: bool = False
) -> dict:
    return {
        "id": item.pk,
        "person_id": item.person_id,
        "employee_no": item.employee_no,
        "person_name": item.person_name,
        "department_name": item.department_name,
        "position_name": item.position_name,
        "salary_basis": (
            format(item.salary_basis, ".2f")
            if include_salary and item.salary_basis is not None
            else None
        ),
        "before_label": item.before_label,
        "before_status": item.before_status or None,
        "after_label": item.after_label,
        "after_status": item.after_status or None,
        "change_category": item.change_category,
        "specialist_m_nonzero": bool(item.specialist_m_nonzero) if include_salary else False,
        "has_manual_override": item.has_manual_override,
        "special_plan_preserved": item.special_plan_preserved,
        "location_conflict": item.location_conflict,
        "note": item.note,
    }


def _sync_batch_recalculation_status(batch: CostGradeReevaluationBatch) -> list[dict]:
    from modules.annotation import services as annotation

    if not batch.recalculation_ids:
        return []
    statuses = annotation.position_cost_recalculation_status(change_ids=batch.recalculation_ids)
    status_values = {row["status"] for row in statuses}
    if batch.status in {
        CostGradeReevaluationBatch.Status.COMPLETED,
        CostGradeReevaluationBatch.Status.PARTIAL_FAILED,
    }:
        new_status = (
            CostGradeReevaluationBatch.Status.PARTIAL_FAILED
            if "FAILED" in status_values
            else CostGradeReevaluationBatch.Status.COMPLETED
        )
        if new_status != batch.status:
            batch.status = new_status
            batch.save(update_fields=["status", "updated_at"])
    return statuses


def _serialize_batch(
    batch: CostGradeReevaluationBatch,
    *,
    items_qs=None,
    page: int = 1,
    limit: int = 50,
    recalc_statuses: list[dict] | None = None,
    include_salary: bool = False,
    attach_names: bool = True,
) -> dict:
    if attach_names:
        attach_user_names([batch], id_field="previewed_by_id", name_field="previewed_by_name")
        attach_user_names([batch], id_field="published_by_id", name_field="published_by_name")
    out = {
        "id": batch.pk,
        "target_month": batch.target_month.strftime("%Y-%m"),
        "mode": batch.mode,
        "status": batch.status,
        "preview_digest": batch.preview_digest,
        "overwrite_manual": batch.overwrite_manual,
        "reason": batch.reason,
        "total_evaluated": batch.total_evaluated,
        "upgraded_count": batch.upgraded_count,
        "downgraded_count": batch.downgraded_count,
        "added_count": batch.added_count,
        "cancelled_count": batch.cancelled_count,
        "special_preserved_count": batch.special_preserved_count,
        "unchanged_count": batch.unchanged_count,
        "pending_salary_count": batch.pending_salary_count,
        "recalculation_ids": list(batch.recalculation_ids or []),
        "recalculation_statuses": recalc_statuses if recalc_statuses is not None else [],
        "previewed_by_name": getattr(batch, "previewed_by_name", None),
        "published_by_name": getattr(batch, "published_by_name", None),
        "previewed_at": batch.previewed_at.isoformat(),
        "published_at": batch.published_at.isoformat() if batch.published_at else None,
    }
    if items_qs is not None:
        total_items = items_qs.count()
        offset = max(0, (page - 1) * limit)
        out["items_total"] = total_items
        out["page"] = page
        out["limit"] = limit
        out["items"] = [
            _serialize_reevaluation_item(row, include_salary=include_salary)
            for row in items_qs[offset : offset + limit]
        ]
    return out


@transaction.atomic
def preview_cost_grade_reevaluation(
    actor,
    *,
    target_month: str,
    mode: str = CostGradeReevaluationBatch.Mode.RULE_CHANGE,
    draft_standards: list[dict] | None = None,
    draft_delivery_departments: list[dict] | None = None,
    draft_mappings: list[dict] | None = None,
    overwrite_manual: bool = False,
    page: int = 1,
    limit: int = 50,
) -> dict:
    """F03：规则/映射改版或 2027-01 上线存量校准试算预览（只读模拟，返回带指纹的试算快照）。"""
    user = _require_reeval_preview_actor(actor)
    month = parse_cost_month(target_month)
    if mode not in {
        CostGradeReevaluationBatch.Mode.RULE_CHANGE,
        CostGradeReevaluationBatch.Mode.CUTOVER_CALIBRATION,
    }:
        raise HttpError(422, "试算模式无效")
    if page < 1 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")

    norm_standards: dict[str, dict] = {}
    if draft_standards:
        norm_standards, _ = validate_standards_draft(month, draft_standards)
    norm_depts, norm_mappings, _ = validate_mappings_draft_payload(
        month,
        delivery_departments=draft_delivery_departments,
        mappings=draft_mappings,
    )
    draft_payload = {
        "standards": norm_standards,
        "delivery_departments": norm_depts,
        "mappings": norm_mappings,
    }

    context = _load_target_month_evaluation_context(
        month,
        draft_standards=norm_standards or None,
        draft_delivery_departments=norm_depts,
        draft_mappings=norm_mappings,
    )
    digest = _compute_preview_digest(
        target_month=month,
        mode=mode,
        draft_payload=draft_payload,
        overwrite_manual=overwrite_manual,
        baseline_fingerprint_obj=context["baseline_fingerprint_obj"],
    )
    simulated = _simulate_rows(context, target_month=month, overwrite_manual=overwrite_manual)

    counts = {
        "total_evaluated": len(simulated),
        "upgraded_count": 0,
        "downgraded_count": 0,
        "added_count": 0,
        "cancelled_count": 0,
        "special_preserved_count": 0,
        "unchanged_count": 0,
        "pending_salary_count": 0,
    }
    for row in simulated:
        cat = row["change_category"]
        if cat == CostGradeReevaluationItem.ChangeCategory.UPGRADED:
            counts["upgraded_count"] += 1
        elif cat == CostGradeReevaluationItem.ChangeCategory.DOWNGRADED:
            counts["downgraded_count"] += 1
        elif cat == CostGradeReevaluationItem.ChangeCategory.ADDED:
            counts["added_count"] += 1
        elif cat == CostGradeReevaluationItem.ChangeCategory.CANCELLED:
            counts["cancelled_count"] += 1
        elif cat == CostGradeReevaluationItem.ChangeCategory.SPECIAL_PRESERVED:
            counts["special_preserved_count"] += 1
        elif cat == CostGradeReevaluationItem.ChangeCategory.PENDING_SALARY:
            counts["pending_salary_count"] += 1
        elif cat == CostGradeReevaluationItem.ChangeCategory.MANUAL_OVERWRITTEN:
            if row["after_status"] == PersonMonthlyCostLabel.LabelStatus.CANCELLED:
                counts["cancelled_count"] += 1
            elif _LABEL_RANK.get(row["after_label"], 0) < _LABEL_RANK.get(row["before_label"], 0):
                counts["downgraded_count"] += 1
            else:
                counts["upgraded_count"] += 1
        else:
            counts["unchanged_count"] += 1

    batch = CostGradeReevaluationBatch.objects.create(
        target_month=month,
        mode=mode,
        status=CostGradeReevaluationBatch.Status.PREVIEW,
        preview_digest=digest,
        draft_payload=draft_payload,
        overwrite_manual=overwrite_manual,
        previewed_by=user,
        **counts,
    )
    CostGradeReevaluationItem.objects.bulk_create(
        [
            CostGradeReevaluationItem(
                batch=batch,
                person_id=row["person_id"],
                employee_no=row["employee_no"],
                person_name=row["person_name"],
                department_name=row["department_name"],
                position_name=row["position_name"],
                salary_basis=row["salary_basis"],
                before_label=row["before_label"],
                before_status=row["before_status"],
                after_label=row["after_label"],
                after_status=row["after_status"],
                change_category=row["change_category"],
                specialist_m_nonzero=row["specialist_m_nonzero"],
                has_manual_override=row["has_manual_override"],
                special_plan_preserved=row["special_plan_preserved"],
                location_conflict=row["location_conflict"],
                note=row["note"],
            )
            for row in simulated
        ]
    )

    items_qs = batch.items.exclude(
        change_category=CostGradeReevaluationItem.ChangeCategory.UNCHANGED
    ).order_by("id")
    can_view_salary = has_payroll_permission(user, PERM_VIEW_PROFILES)
    return _serialize_batch(
        batch, items_qs=items_qs, page=page, limit=limit, include_salary=can_view_salary
    )


@transaction.atomic
def publish_cost_grade_reevaluation(
    actor,
    batch_id: int,
    *,
    preview_digest: str,
    reason: str,
    confirm_high_risk: bool = True,
) -> dict:
    """F03：高风险二次确认发布规则/映射改版并批量重评目标生效月全员标签（指纹防漂移 + 并发锁）。"""
    user = _require_reeval_publish_actor(actor)
    if not confirm_high_risk:
        raise HttpError(422, "请勾选高风险二次确认后再发布批量重评")
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 5 or len(clean_reason) > 200:
        raise HttpError(422, "变更原因须为 5–200 字")

    batch = get_object_or_404(CostGradeReevaluationBatch.objects.select_for_update(), pk=batch_id)
    month = batch.target_month
    _lock_reevaluation_month(month)

    if (
        CostGradeReevaluationBatch.objects.filter(
            target_month=month, status=CostGradeReevaluationBatch.Status.RUNNING
        )
        .exclude(pk=batch.pk)
        .exists()
    ):
        raise HttpError(409, "当前月份正在执行批量重评，请等待完成后刷新重试")

    if batch.status != CostGradeReevaluationBatch.Status.PREVIEW:
        raise HttpError(409, "该试算批次已发布或不可重复发布")
    if (preview_digest or "").strip() != batch.preview_digest:
        raise HttpError(409, "规则或人员基线已发生变化，请点击重新试算后再发布")

    draft_payload = batch.draft_payload or {}
    norm_standards = draft_payload.get("standards") or {}
    norm_depts = draft_payload.get("delivery_departments")
    norm_mappings = draft_payload.get("mappings")

    # 实时重算基线指纹，防止试算与发布期间并发漂移
    context = _load_target_month_evaluation_context(
        month,
        draft_standards=norm_standards or None,
        draft_delivery_departments=norm_depts,
        draft_mappings=norm_mappings,
    )
    live_digest = _compute_preview_digest(
        target_month=month,
        mode=batch.mode,
        draft_payload=draft_payload,
        overwrite_manual=batch.overwrite_manual,
        baseline_fingerprint_obj=context["baseline_fingerprint_obj"],
    )
    if live_digest != batch.preview_digest:
        raise HttpError(409, "规则或人员基线已发生变化，请点击重新试算后再发布")

    # 1. 进入 RUNNING 并原子落库 F01 标准 / F02 范围与映射（绝不触碰历史月与 MonthlyCostLabelRate）
    batch.status = CostGradeReevaluationBatch.Status.RUNNING
    batch.reason = clean_reason
    batch.published_by = user
    batch.save(update_fields=["status", "reason", "published_by", "updated_at"])

    if norm_standards:
        apply_standards_draft_in_tx(month=month, normalized_standards=norm_standards, actor=user)
    if norm_depts is not None or norm_mappings is not None:
        apply_mappings_draft_in_tx(
            month=month,
            delivery_departments=norm_depts,
            mappings=norm_mappings,
            actor=user,
        )

    # 2. 按模拟结果批量写入目标生效月标签（保护特殊方案、保留人工纠错、缺薪资不写 L0）
    simulated = _simulate_rows(context, target_month=month, overwrite_manual=batch.overwrite_manual)
    batch_entries: list[dict] = []
    grade_logs: list[PayrollCostGradeLog] = []
    ref_label = (
        f"上线存量校准批次 #{batch.pk}"
        if batch.mode == CostGradeReevaluationBatch.Mode.CUTOVER_CALIBRATION
        else f"规则改版重评批次 #{batch.pk}"
    )

    for row in simulated:
        cat = row["change_category"]
        person = row["person"]
        profile = row["profile"]
        version = row["version"]

        # 生效中特殊方案：刷新后台常规标准快照与到期次月回退，对外保持特殊方案不变
        if cat == CostGradeReevaluationItem.ChangeCategory.SPECIAL_PRESERVED:
            bg_std = row["background_standard_label"]
            if profile is not None and profile.current_cost_label != bg_std:
                profile.current_cost_label = bg_std
                profile.save(update_fields=["current_cost_label", "updated_at"])
            if row["special_plan"] is not None:
                _sync_special_plan_fallback_month(
                    person=person, plan=row["special_plan"], actor=user, version_override=version
                )
            continue

        if cat in {
            CostGradeReevaluationItem.ChangeCategory.UNCHANGED,
            CostGradeReevaluationItem.ChangeCategory.MANUAL_PRESERVED,
        }:
            continue

        if cat == CostGradeReevaluationItem.ChangeCategory.PENDING_SALARY:
            batch_entries.append(
                {
                    "person_id": person.pk,
                    "label": "",
                    "status": PersonMonthlyCostLabel.LabelStatus.PENDING,
                    "reason": clean_reason,
                }
            )
            continue

        # UPGRADED / DOWNGRADED / ADDED / CANCELLED / MANUAL_OVERWRITTEN
        if profile is not None:
            new_std = (
                ""
                if row["after_status"] == PersonMonthlyCostLabel.LabelStatus.CANCELLED
                else row["after_label"]
            )
            if profile.current_cost_label != new_std:
                profile.current_cost_label = new_std
                profile.save(update_fields=["current_cost_label", "updated_at"])
        if version is not None and version.specialist_m_nonzero != row["specialist_m_nonzero"]:
            version.specialist_m_nonzero = row["specialist_m_nonzero"]
            version.save(update_fields=["specialist_m_nonzero"])

        batch_entries.append(
            {
                "person_id": person.pk,
                "label": row["after_label"],
                "status": row["after_status"],
                "reason": clean_reason,
            }
        )
        grade_logs.append(
            PayrollCostGradeLog(
                person=person,
                trigger_version=version,
                reevaluation_batch=batch,
                trigger_ref=ref_label,
                before_label=row["before_label"],
                before_status=row["before_status"],
                after_label=row["after_label"],
                after_status=row["after_status"],
                source_mode=PayrollCostGradeLog.SourceMode.RULE_REEVALUATION,
                effective_month=month,
                specialist_m_nonzero=row["specialist_m_nonzero"],
                metadata={
                    "batch_id": batch.pk,
                    "mode": batch.mode,
                    "change_category": cat,
                    "overwrote_manual": cat
                    == CostGradeReevaluationItem.ChangeCategory.MANUAL_OVERWRITTEN,
                },
                reason=clean_reason,
                actor=user,
            )
        )

    if grade_logs:
        PayrollCostGradeLog.objects.bulk_create(grade_logs)

    recalc_ids = (
        apply_payroll_monthly_cost_labels_batch(
            month=month,
            entries=batch_entries,
            actor=user,
            source=PayrollCostGradeLog.SourceMode.RULE_REEVALUATION,
            batch_id=batch.pk,
        )
        if batch_entries
        else []
    )

    batch.recalculation_ids = recalc_ids
    batch.published_at = timezone.now()
    batch.status = CostGradeReevaluationBatch.Status.COMPLETED
    batch.save(update_fields=["recalculation_ids", "published_at", "status", "updated_at"])

    recalc_statuses = _sync_batch_recalculation_status(batch)

    # 写公共业务审计（不含薪资明文）+ 薪资敏感审计
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll.cost_grade_reevaluation_published",
        object_type="cost_grade_reevaluation_batch",
        object_id=batch.pk,
        reason=clean_reason,
        detail={
            "batch_id": batch.pk,
            "target_month": month.strftime("%Y-%m"),
            "mode": batch.mode,
            "preview_digest": batch.preview_digest,
            "total_evaluated": batch.total_evaluated,
            "upgraded_count": batch.upgraded_count,
            "downgraded_count": batch.downgraded_count,
            "added_count": batch.added_count,
            "cancelled_count": batch.cancelled_count,
            "special_preserved_count": batch.special_preserved_count,
            "recalculation_ids": recalc_ids,
        },
        public_action="payroll.cost_grade_reevaluation_published",
        public_object_type="cost_grade_reevaluation_batch",
        public_after={
            "batch_id": batch.pk,
            "target_month": month.strftime("%Y-%m"),
            "mode": batch.mode,
            "status": batch.status,
            "preview_digest": batch.preview_digest,
            "total_evaluated": batch.total_evaluated,
            "upgraded_count": batch.upgraded_count,
            "downgraded_count": batch.downgraded_count,
            "added_count": batch.added_count,
            "cancelled_count": batch.cancelled_count,
            "special_preserved_count": batch.special_preserved_count,
            "recalculation_ids": recalc_ids,
        },
    )
    items_qs = batch.items.exclude(
        change_category=CostGradeReevaluationItem.ChangeCategory.UNCHANGED
    ).order_by("id")
    can_view_salary = has_payroll_permission(user, PERM_VIEW_PROFILES)
    return _serialize_batch(
        batch,
        items_qs=items_qs,
        recalc_statuses=recalc_statuses,
        include_salary=can_view_salary,
    )


def get_cost_grade_reevaluation_batch(
    actor,
    batch_id: int,
    *,
    change_category: str | None = None,
    include_unchanged: bool = False,
    page: int = 1,
    limit: int = 50,
) -> dict:
    user = interactive_user(actor)
    if user is None or not (
        has_payroll_permission(user, PERM_VIEW_COST_GRADE_STANDARDS)
        or has_payroll_permission(user, PERM_MANAGE_COST_GRADE_STANDARDS)
    ):
        raise PermissionDenied
    if page < 1 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    batch = get_object_or_404(CostGradeReevaluationBatch, pk=batch_id)
    recalc_statuses = _sync_batch_recalculation_status(batch)
    qs = batch.items.order_by("id")
    if change_category:
        qs = qs.filter(change_category=change_category)
    elif not include_unchanged:
        qs = qs.exclude(change_category=CostGradeReevaluationItem.ChangeCategory.UNCHANGED)
    can_view_salary = has_payroll_permission(user, PERM_VIEW_PROFILES)
    return _serialize_batch(
        batch,
        items_qs=qs,
        page=page,
        limit=limit,
        recalc_statuses=recalc_statuses,
        include_salary=can_view_salary,
    )


def list_cost_grade_reevaluation_batches(
    actor,
    *,
    target_month: str | None = None,
    status: str | None = None,
    page: int = 1,
    limit: int = 20,
) -> dict:
    user = interactive_user(actor)
    if user is None or not (
        has_payroll_permission(user, PERM_VIEW_COST_GRADE_STANDARDS)
        or has_payroll_permission(user, PERM_MANAGE_COST_GRADE_STANDARDS)
    ):
        raise PermissionDenied
    if page < 1 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    qs = CostGradeReevaluationBatch.objects.order_by("-previewed_at", "-pk")
    if target_month:
        qs = qs.filter(target_month=parse_cost_month(target_month))
    if status:
        qs = qs.filter(status=status)
    total = qs.count()
    offset = (page - 1) * limit
    rows = list(qs[offset : offset + limit])
    if rows:
        attach_user_names(rows, id_field="previewed_by_id", name_field="previewed_by_name")
        attach_user_names(rows, id_field="published_by_id", name_field="published_by_name")
    return {
        "total": total,
        "page": page,
        "limit": limit,
        "items": [_serialize_batch(row, attach_names=False) for row in rows],
    }


def list_cost_grade_recalculations(
    actor, *, status: str | None = None, page: int = 1, limit: int = 20
) -> dict:
    """F09：查询成本级别改价/重评触发的异步项目成本重算任务列表与失败原因。"""
    from modules.annotation import services as annotation

    if not _can_view_recalculations(actor):
        raise PermissionDenied
    if page < 1 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    data = annotation.list_monthly_label_recalculations(status=status, page=page, limit=limit)
    data["can_retry"] = _can_retry_recalculation(actor)
    return data


@transaction.atomic
def retry_cost_grade_recalculation(actor, change_id: UUID) -> dict:
    """F09 (AC18)：仅财务可重试失败的成本级别项目重算任务（非财务返回 403）。"""
    from modules.annotation import services as annotation

    user = _require_finance_recalc_retry_actor(actor)
    result = annotation.retry_monthly_label_recalculation(change_id=str(change_id))
    record_business_operation(
        actor=user,
        action="payroll.cost_grade_recalculation_retried",
        object_type="cost_grade_recalculation",
        object_id=0,
        after={
            "change_id": str(change_id),
            "generation": result["generation"],
            "status": result["status"],
        },
    )
    return result
