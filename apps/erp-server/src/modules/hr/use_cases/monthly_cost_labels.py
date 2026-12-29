"""Effective monthly personnel cost grades and their audited corrections."""

import calendar
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from functools import partial

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max, Min, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..models import EmploymentAssignment, Person, PersonMonthlyCostLabel

DECEMBER = date(2026, 12, 1)
DELIVERY_LINES = frozenset(
    {
        "方言交付线",
        "多语种交付线",
        "代码工程交付线",
        "视听多模态交付线",
        "通用评测交付线",
        "专家任务构建交付线",
        "物理智能交付线",
    }
)
EDIT_PERMISSION = "hr.maintain_monthly_cost_label"
# 与 payroll.PayrollCostGradeLog.SourceMode 取值一致；PAYROLL 为未细分来源的兼容默认值。
PAYROLL_WRITE_SOURCES = frozenset(
    {
        "PAYROLL",
        "AUTO_STANDARD",
        "SPECIAL_PLAN",
        "SPECIAL_PLAN_EXPIRED",
        "TRANSFER_INTERNAL",
        "TRANSFER_INTO_DELIVERY",
        "TRANSFER_OUT_FUNCTIONAL",
        "RULE_REEVALUATION",
        "PENDING_SALARY",
    }
)


def current_label_month():
    return max(DECEMBER, timezone.localdate().replace(day=1))


def _delivery_scope_ids(month: date) -> tuple[bool, set[int]]:
    """查询指定业务月是否配置了 F02 交付部门范围及其展开部门 ID 集合。"""
    from modules.payroll import services as payroll

    return payroll.effective_delivery_department_scope_for_month(month)


def _derive_status(row: PersonMonthlyCostLabel, *, label: str, pending: bool) -> str:
    if row.label_status:
        return row.label_status
    if row.manual_label:
        return PersonMonthlyCostLabel.LabelStatus.MANUAL
    if label:
        return PersonMonthlyCostLabel.LabelStatus.AUTO_STANDARD
    if pending:
        return PersonMonthlyCostLabel.LabelStatus.PENDING
    return PersonMonthlyCostLabel.LabelStatus.EXEMPT


def _projection(row, month=None, *, in_delivery_scope: bool | None = None):
    if row.label_status == PersonMonthlyCostLabel.LabelStatus.CANCELLED:
        label = ""
        pending = False
        status = PersonMonthlyCostLabel.LabelStatus.CANCELLED
        source = "NONE"
        special_daily_rate = None
    else:
        label = row.manual_label or row.source_label
        if row.label_status == PersonMonthlyCostLabel.LabelStatus.PENDING and not label:
            pending = True
        elif in_delivery_scope is not None:
            pending = not label and in_delivery_scope
        else:
            pending = not label and row.delivery_line in DELIVERY_LINES
        status = _derive_status(row, label=label, pending=pending)
        source = "MANUAL" if row.manual_label else "FEISHU" if row.source_record_id else "NONE"
        special_daily_rate = (
            format(row.special_daily_rate, ".2f") if row.special_daily_rate is not None else None
        )
    return {
        "month": month or row.month,
        "label": label,
        "delivery_line": row.delivery_line,
        "version": row.version,
        "pending": pending,
        "source": source,
        "status": status,
        "write_source": row.write_source or None,
        "reason": row.reason or None,
        "special_daily_rate": special_daily_rate,
    }


def empty_monthly_cost_label(month, *, in_delivery_scope: bool | None = None):
    return _projection(
        PersonMonthlyCostLabel(month=month, version=0),
        month=month,
        in_delivery_scope=in_delivery_scope,
    )


def _month_end(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


def _people_in_delivery_scope_map(person_ids, month: date) -> tuple[bool, dict[int, bool]]:
    configured, dept_ids = _delivery_scope_ids(month)
    if not configured or not person_ids:
        return False, {}
    month_end = _month_end(month)
    people = list(
        Person.objects.filter(pk__in=person_ids).values_list(
            "pk", "organization_id", "status", "person_type", "employment_status"
        )
    )
    active_assignments = {
        row.person_id: row.organization_id
        for row in EmploymentAssignment.objects.filter(
            person_id__in=person_ids,
            is_primary=True,
            effective_from__lte=month_end,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
        .order_by("person_id", "-effective_from", "-assignment_id")
        .distinct("person_id")
    }
    result: dict[int, bool] = {}
    for pk, org_id, status, person_type, emp_status in people:
        effective_org = active_assignments.get(pk) or org_id
        is_active = status == "ACTIVE" and person_type == "INTERNAL" and emp_status != "LEFT"
        result[pk] = is_active and effective_org in dept_ids
    return True, result


def monthly_cost_labels(person_ids, month):
    configured, in_scope_map = _people_in_delivery_scope_map(person_ids, month)
    return {
        row.person_id: _projection(
            row,
            month,
            in_delivery_scope=in_scope_map.get(row.person_id) if configured else None,
        )
        for row in PersonMonthlyCostLabel.objects.filter(person_id__in=person_ids, month__lte=month)
        .order_by("person_id", "-month")
        .distinct("person_id")
    }


def effective_monthly_cost_labels_for_pricing(person_ids, month):
    """为项目计价与在项展示补全无记录人员的交付待补判定（职能豁免返回 pending=False）。"""
    if not person_ids:
        return {}
    configured, in_scope_map = _people_in_delivery_scope_map(person_ids, month)
    existing = {
        row.person_id: _projection(
            row,
            month,
            in_delivery_scope=in_scope_map.get(row.person_id) if configured else None,
        )
        for row in PersonMonthlyCostLabel.objects.filter(person_id__in=person_ids, month__lte=month)
        .order_by("person_id", "-month")
        .distinct("person_id")
    }
    if not configured:
        return existing
    result = dict(existing)
    for pid in person_ids:
        if pid not in result:
            result[pid] = empty_monthly_cost_label(
                month, in_delivery_scope=in_scope_map.get(pid, False)
            )
    return result


def current_monthly_cost_labels(person_ids, *, month=None):
    if not person_ids:
        return {}
    target_month = month or current_label_month()
    configured, in_scope_map = _people_in_delivery_scope_map(person_ids, target_month)
    labels = monthly_cost_labels(person_ids, target_month)
    return {
        person_id: labels.get(
            person_id,
            empty_monthly_cost_label(
                target_month,
                in_delivery_scope=in_scope_map.get(person_id, False) if configured else None,
            ),
        )
        for person_id in person_ids
    }


def pending_label_people(rows, month):
    """F07：基于 F02 交付部门子树范围筛选交付待补标签人员，严格排除职能与 CANCELLED 人员。"""
    latest = PersonMonthlyCostLabel.objects.filter(
        person_id=OuterRef("pk"), month__lte=month
    ).order_by("-month")
    configured, dept_ids = _delivery_scope_ids(month)
    if configured:
        if not dept_ids:
            return rows.none()
        annotated = rows.alias(
            cost_source_label=Subquery(latest.values("source_label")[:1]),
            cost_manual_label=Subquery(latest.values("manual_label")[:1]),
            cost_label_status=Subquery(latest.values("label_status")[:1]),
        )
        # 按该月内最新有效主任职部门（含月中入职/调入，无则回退当前 organization_id）判断交付子树
        month_end = _month_end(month)
        month_assignment = (
            EmploymentAssignment.objects.filter(
                person_id=OuterRef("pk"),
                is_primary=True,
                effective_from__lte=month_end,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
            .order_by("-effective_from", "-assignment_id")
        )
        annotated = annotated.alias(
            month_dept_id=Subquery(month_assignment.values("organization_id")[:1])
        )
        in_delivery_q = Q(month_dept_id__in=dept_ids) | (
            Q(month_dept_id__isnull=True) & Q(organization_id__in=dept_ids)
        )
        empty_label_q = (Q(cost_source_label__isnull=True) | Q(cost_source_label="")) & (
            Q(cost_manual_label__isnull=True) | Q(cost_manual_label="")
        )
        not_cancelled_q = Q(cost_label_status__isnull=True) | ~Q(
            cost_label_status=PersonMonthlyCostLabel.LabelStatus.CANCELLED
        )
        return (
            annotated.filter(status="ACTIVE", person_type="INTERNAL")
            .exclude(employment_status="LEFT")
            .filter(in_delivery_q)
            .filter(empty_label_q)
            .filter(not_cancelled_q)
        )

    # 兼容未配置 F02 范围的极简单元测试夹具
    return (
        rows.alias(
            cost_line=Subquery(latest.values("delivery_line")[:1]),
            cost_source_label=Subquery(latest.values("source_label")[:1]),
            cost_manual_label=Subquery(latest.values("manual_label")[:1]),
            cost_label_status=Subquery(latest.values("label_status")[:1]),
        )
        .filter(cost_line__in=DELIVERY_LINES, cost_source_label="", cost_manual_label="")
        .exclude(cost_label_status=PersonMonthlyCostLabel.LabelStatus.CANCELLED)
    )


def person_monthly_cost_label(actor, person_id, *, month):
    from modules.iam.services import business_read_scope

    if month < DECEMBER or month.day != 1:
        raise HttpError(422, "请选择有效的成本月份")
    scope = business_read_scope(actor, "hr.view_people")
    get_object_or_404(Person.objects.only("pk").filter(scope.people_filter()), pk=person_id)
    configured, in_scope_map = _people_in_delivery_scope_map([person_id], month)
    return monthly_cost_labels([person_id], month).get(person_id) or empty_monthly_cost_label(
        month,
        in_delivery_scope=in_scope_map.get(person_id, False) if configured else None,
    )


def _label_edit_queryset(actor):
    from modules.iam.services import business_object_scope

    return Person.objects.filter(business_object_scope(actor, EDIT_PERMISSION).people_filter())


def monthly_cost_label_edit_options(actor, person_id):
    from modules.payroll import services as payroll

    try:
        allowed = _label_edit_queryset(actor).filter(pk=person_id).exists()
    except PermissionDenied:
        allowed = False
    return list(payroll.december_cost_labels()) if allowed else []


def _snapshot(row):
    return {
        **_projection(row),
        "person_id": row.person_id,
        "source_label": row.source_label,
        "source_record_id": row.source_record_id,
    }


def _save(row, before, changes, *, max_versions: dict[int, int] | None = None):
    # A client may have read an inherited value. Revisions must distinguish
    # edits to every effective month for this person, including backdated edits.
    if max_versions is not None:
        next_ver = max_versions.get(row.person_id, 0) + 1
        max_versions[row.person_id] = next_ver
        row.version = next_ver
    else:
        latest = PersonMonthlyCostLabel.objects.filter(person_id=row.person_id).aggregate(
            Max("version")
        )
        row.version = (latest["version__max"] or 0) + 1
    row.save()
    changes.append((row.pk, before, _snapshot(row)))
    return _projection(row)


def _finish_changes(
    changes,
    month,
    *,
    actor=None,
    batch_id=None,
    write_source=None,
    invalidate=True,
    functional_override=False,
):
    from modules.annotation.services import invalidate_person_cost_labels

    # Source corrections hidden by a manual label do not affect project pricing.
    # Labels outside the priced standard set without custom rate are audited without recalculating.
    people = (
        {
            after["person_id"]
            for _, before, after in changes
            if (
                before.get("label"),
                before.get("pending"),
                before.get("status"),
                before.get("special_daily_rate"),
            )
            != (
                after.get("label"),
                after.get("pending"),
                after.get("status"),
                after.get("special_daily_rate"),
            )
        }
        if invalidate
        else set()
    )
    ends = (
        dict(
            PersonMonthlyCostLabel.objects.filter(person_id__in=people, month__gt=month)
            .values("person_id")
            .annotate(end=Min("month"))
            .values_list("person_id", "end")
        )
        if people
        else {}
    )
    groups = defaultdict(list)
    for person_id in sorted(people):
        groups[ends.get(person_id)].append(person_id)
    impacts = {
        end: invalidate_person_cost_labels(ids, month, until_month=end)
        for end, ids in groups.items()
    }
    recalculation_ids: list[str] = []
    for impact in impacts.values():
        rid = impact.get("recalculation_id") if isinstance(impact, dict) else None
        if rid and rid not in recalculation_ids:
            recalculation_ids.append(rid)

    is_payroll_auto = bool(write_source and str(write_source).startswith("PAYROLL:"))
    for row_id, before, after in changes:
        if batch_id is not None:
            after["batch_id"] = batch_id
        if write_source is not None:
            after["write_source"] = write_source
        if functional_override:
            after["functional_override"] = True
        if after["person_id"] in people:
            impact = impacts[ends.get(after["person_id"])]
            if batch_id is None:
                after.update(impact)
            else:
                # The shared job holds the project/week results for the whole batch.
                after["recalculation_id"] = impact["recalculation_id"]
        action = (
            "person.monthly_cost_label_corrected"
            if actor and not is_payroll_auto
            else "person.monthly_cost_label_auto_updated"
            if is_payroll_auto
            else "person.monthly_cost_label_imported"
        )
        record_business_operation(
            actor=actor,
            action=action,
            object_type="person_monthly_cost_label",
            object_id=row_id,
            before=before,
            after=after,
        )
    return recalculation_ids


@contextmanager
def monthly_cost_label_import_batch(*, month, batch_id):
    """Hold HR writes, consolidated report invalidation and their audits in one transaction."""
    if month != DECEMBER:
        raise HttpError(422, "仅支持十二月成本标签")
    with transaction.atomic():
        lock_structure_mutation()
        changes = []
        yield partial(_import_row, month=month, changes=changes)
        _finish_changes(changes, month, batch_id=batch_id)


def import_monthly_cost_label(*, person_id, month, label, delivery_line, source_record_id):
    with monthly_cost_label_import_batch(month=month, batch_id=None) as apply:
        return apply(
            person_id=person_id,
            label=label,
            delivery_line=delivery_line,
            source_record_id=source_record_id,
        )


def _import_row(*, person_id, month, label, delivery_line, source_record_id, changes):
    from modules.payroll.services import december_cost_labels

    if label and label not in december_cost_labels():
        raise HttpError(422, "十二月标签岗位成本无效")
    if not source_record_id or len(source_record_id) > 128 or len(delivery_line) > 128:
        raise HttpError(422, "人员标签来源无效")
    get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    rows = PersonMonthlyCostLabel.objects.filter(month=month)
    row = rows.filter(person_id=person_id).first() or PersonMonthlyCostLabel(
        person_id=person_id, month=month, version=0
    )
    if (row.source_record_id and row.source_record_id != source_record_id) or rows.filter(
        source_record_id=source_record_id
    ).exclude(person_id=person_id).exists():
        raise HttpError(409, "来源记录与人员绑定不一致")
    if (row.source_label, row.delivery_line, row.source_record_id) == (
        label,
        delivery_line,
        source_record_id,
    ):
        return _projection(row)
    before = _snapshot(row)
    row.source_label = label
    row.delivery_line = delivery_line
    row.source_record_id = source_record_id
    return _save(row, before, changes)


@transaction.atomic
def save_person_monthly_cost_label(
    actor,
    person_id,
    *,
    month,
    label,
    expected_version,
    reason: str = "",
    confirm_functional_override: bool = False,
):
    from modules.iam.services import business_read_scope
    from modules.payroll import services as payroll

    lock_structure_mutation()
    view = business_read_scope(actor, "hr.view_people")
    person = get_object_or_404(
        _label_edit_queryset(actor).filter(view.people_filter()).select_for_update(), pk=person_id
    )
    if month < DECEMBER or month.day != 1 or label not in payroll.december_cost_labels():
        raise HttpError(422, "请选择有效的月份和成本级别")
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 5 or len(clean_reason) > 200:
        raise HttpError(422, "纠错原因须为 5–200 字")

    # F08 职能人员防误打标签强确认保护
    configured, in_scope_map = _people_in_delivery_scope_map([person_id], month)
    is_functional_override = False
    if configured and not in_scope_map.get(person_id, False):
        if not confirm_functional_override:
            raise HttpError(
                409,
                "该人员本月归属职能部门，按规则职能岗位不做成本分级；"
                "仅在存在历史交付错账追溯时允许例外维护，请二次确认后提交",
            )
        is_functional_override = True

    row = PersonMonthlyCostLabel.objects.filter(person_id=person_id, month=month).first()
    if row is None:
        inherited = monthly_cost_labels([person_id], month).get(
            person_id
        ) or empty_monthly_cost_label(
            month, in_delivery_scope=in_scope_map.get(person_id) if configured else None
        )
        row = PersonMonthlyCostLabel(
            person_id=person_id, month=month, delivery_line=inherited["delivery_line"], version=0
        )
        before = {**_snapshot(row), **inherited}
    else:
        if (
            row.manual_label == label
            and row.label_status == PersonMonthlyCostLabel.LabelStatus.MANUAL
            and row.reason == clean_reason
        ):
            return _projection(
                row, in_delivery_scope=in_scope_map.get(person_id) if configured else None
            )
        before = _snapshot(row)
    if expected_version != before["version"]:
        raise HttpError(409, "人员成本标签已更新，请刷新后重试")
    row.manual_label = label
    row.label_status = PersonMonthlyCostLabel.LabelStatus.MANUAL
    row.write_source = "MANUAL"
    row.reason = clean_reason
    row.special_plan_id = None
    row.special_daily_rate = None
    changes = []
    result = _save(row, before, changes)
    _finish_changes(
        changes,
        month,
        actor=actor,
        write_source="MANUAL",
        functional_override=is_functional_override,
    )
    payroll.record_manual_cost_label_change(
        person_id=person.pk,
        month=month,
        before_label=before.get("label") or "",
        before_status=before.get("status") or "",
        after_label=label,
        reason=clean_reason,
        actor=actor,
        functional_override=is_functional_override,
    )
    return result


def _prepare_payroll_row_change(
    *,
    person_id: int,
    effective_month: date,
    label: str,
    status: str | None,
    source: str,
    reason: str,
    allow_special: bool,
    expected_version: int | None,
    special_plan_id: int | None,
    special_daily_rate: Decimal | None,
    standard_labels,
    changes: list,
    prefetched: dict | None = None,
) -> tuple[dict, bool]:
    if prefetched is None:
        get_object_or_404(Person.objects.select_for_update(), pk=person_id)
        row = PersonMonthlyCostLabel.objects.filter(
            person_id=person_id, month=effective_month
        ).first()
        if row is None:
            inherited = monthly_cost_labels([person_id], effective_month).get(
                person_id
            ) or empty_monthly_cost_label(effective_month)
            row = PersonMonthlyCostLabel(
                person_id=person_id,
                month=effective_month,
                delivery_line=inherited["delivery_line"],
                version=0,
            )
            before = {**_snapshot(row), **inherited}
        else:
            before = _snapshot(row)
        max_versions = None
    else:
        if person_id not in prefetched["person_ids"]:
            raise HttpError(404, f"未找到人员（ID={person_id}）")
        row = prefetched["exact_rows"].get(person_id)
        if row is None:
            inherited = prefetched["inherited"].get(person_id) or empty_monthly_cost_label(
                effective_month,
                in_delivery_scope=(
                    prefetched["in_scope_map"].get(person_id, False)
                    if prefetched["configured"]
                    else None
                ),
            )
            row = PersonMonthlyCostLabel(
                person_id=person_id,
                month=effective_month,
                delivery_line=inherited["delivery_line"],
                version=0,
            )
            before = {**_snapshot(row), **inherited}
        else:
            before = _snapshot(row)
        max_versions = prefetched["max_versions"]

    target_status = status or (
        PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN
        if allow_special
        else PersonMonthlyCostLabel.LabelStatus.AUTO_STANDARD
        if label
        else PersonMonthlyCostLabel.LabelStatus.PENDING
    )
    target_label = (
        ""
        if target_status
        in {
            PersonMonthlyCostLabel.LabelStatus.CANCELLED,
            PersonMonthlyCostLabel.LabelStatus.PENDING,
            PersonMonthlyCostLabel.LabelStatus.EXEMPT,
        }
        else label
    )
    target_rate = (
        special_daily_rate
        if target_status == PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN
        else None
    )
    target_plan_id = (
        special_plan_id
        if target_status == PersonMonthlyCostLabel.LabelStatus.SPECIAL_PLAN
        else None
    )

    if (
        row.pk is not None
        and row.manual_label == target_label
        and row.label_status == target_status
        and row.special_plan_id == target_plan_id
        and row.special_daily_rate == target_rate
    ):
        return _projection(row), False

    if expected_version is not None and expected_version != before["version"]:
        raise HttpError(409, "人员成本标签已更新，请刷新后重试")

    row.manual_label = target_label
    row.label_status = target_status
    row.write_source = f"PAYROLL:{source}"
    row.reason = (reason or "")[:500]
    row.special_plan_id = target_plan_id
    row.special_daily_rate = target_rate
    result = _save(row, before, changes, max_versions=max_versions)
    if prefetched is not None:
        prefetched["exact_rows"][person_id] = row
    should_invalidate = bool(
        target_label in standard_labels
        or (before.get("label") or "") in standard_labels
        or target_rate is not None
        or before.get("special_daily_rate") is not None
        or before.get("pending") != result["pending"]
        or target_status == PersonMonthlyCostLabel.LabelStatus.CANCELLED
    )
    return result, should_invalidate


@transaction.atomic
def apply_payroll_monthly_cost_label(
    *,
    person_id: int,
    month: date,
    label: str,
    actor=None,
    allow_special: bool = False,
    expected_version: int | None = None,
    source: str = "PAYROLL",
    status: str | None = None,
    reason: str = "",
    special_plan_id: int | None = None,
    special_daily_rate: Decimal | None = None,
) -> dict:
    """由薪资档案标准变更、调岗触发、改版重评或特殊成本方案受控写入员工月度成本标签。"""
    from modules.payroll.services import december_cost_labels

    if source not in PAYROLL_WRITE_SOURCES:
        raise HttpError(422, "成本标签写入来源无效")
    effective_month = max(DECEMBER, month.replace(day=1))
    standard_labels = december_cost_labels()
    if (
        status
        not in {
            PersonMonthlyCostLabel.LabelStatus.CANCELLED,
            PersonMonthlyCostLabel.LabelStatus.PENDING,
        }
        and not allow_special
        and label
        and label not in standard_labels
    ):
        raise HttpError(422, "成本标签不在 16 项标准标签范围内")
    lock_structure_mutation()
    changes: list = []
    result, should_invalidate = _prepare_payroll_row_change(
        person_id=person_id,
        effective_month=effective_month,
        label=label,
        status=status,
        source=source,
        reason=reason,
        allow_special=allow_special,
        expected_version=expected_version,
        special_plan_id=special_plan_id,
        special_daily_rate=special_daily_rate,
        standard_labels=standard_labels,
        changes=changes,
    )
    if changes:
        _finish_changes(
            changes,
            effective_month,
            actor=actor,
            write_source=f"PAYROLL:{source}",
            invalidate=should_invalidate,
        )
    return result


@transaction.atomic
def apply_payroll_monthly_cost_labels_batch(
    *,
    month: date,
    entries: list[dict],
    actor=None,
    source: str = "RULE_REEVALUATION",
    batch_id: int | None = None,
) -> list[str]:
    """F03 批量重评专用：单事务批量写入全部受影响人员标签，合并一次触发项目成本重算。"""
    from modules.payroll.services import december_cost_labels

    if source not in PAYROLL_WRITE_SOURCES:
        raise HttpError(422, "成本标签写入来源无效")
    effective_month = max(DECEMBER, month.replace(day=1))
    standard_labels = december_cost_labels()
    if not entries:
        return []
    lock_structure_mutation()
    unique_pids = sorted({int(e["person_id"]) for e in entries})
    locked_person_ids = set(
        Person.objects.select_for_update()
        .filter(pk__in=unique_pids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    configured, in_scope_map = _people_in_delivery_scope_map(unique_pids, effective_month)
    exact_rows = {
        r.person_id: r
        for r in PersonMonthlyCostLabel.objects.filter(
            person_id__in=unique_pids, month=effective_month
        )
    }
    inherited = {
        r.person_id: _projection(
            r,
            effective_month,
            in_delivery_scope=in_scope_map.get(r.person_id) if configured else None,
        )
        for r in PersonMonthlyCostLabel.objects.filter(
            person_id__in=unique_pids, month__lte=effective_month
        )
        .order_by("person_id", "-month")
        .distinct("person_id")
    }
    max_versions = {
        row["person_id"]: row["max_v"] or 0
        for row in PersonMonthlyCostLabel.objects.filter(person_id__in=unique_pids)
        .values("person_id")
        .annotate(max_v=Max("version"))
    }
    prefetched = {
        "person_ids": locked_person_ids,
        "configured": configured,
        "in_scope_map": in_scope_map,
        "exact_rows": exact_rows,
        "inherited": inherited,
        "max_versions": max_versions,
    }
    changes: list = []
    any_invalidate = False
    for entry in entries:
        _, inv = _prepare_payroll_row_change(
            person_id=int(entry["person_id"]),
            effective_month=effective_month,
            label=entry.get("label") or "",
            status=entry.get("status"),
            source=source,
            reason=entry.get("reason") or "",
            allow_special=bool(entry.get("allow_special", False)),
            expected_version=entry.get("expected_version"),
            special_plan_id=entry.get("special_plan_id"),
            special_daily_rate=entry.get("special_daily_rate"),
            standard_labels=standard_labels,
            changes=changes,
            prefetched=prefetched,
        )
        any_invalidate = any_invalidate or inv
    if not changes:
        return []
    return _finish_changes(
        changes,
        effective_month,
        actor=actor,
        batch_id=batch_id,
        write_source=f"PAYROLL:{source}",
        invalidate=any_invalidate,
    )
