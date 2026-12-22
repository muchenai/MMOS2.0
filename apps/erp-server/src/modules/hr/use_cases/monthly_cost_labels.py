"""Effective monthly personnel cost grades and their audited corrections."""

from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from functools import partial

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max, Min, OuterRef, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..models import Person, PersonMonthlyCostLabel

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
    {"PAYROLL", "AUTO_STANDARD", "SPECIAL_PLAN", "SPECIAL_PLAN_EXPIRED"}
)


def current_label_month():
    return max(DECEMBER, timezone.localdate().replace(day=1))


def _projection(row, month=None):
    label = row.manual_label or row.source_label
    return {
        "month": month or row.month,
        "label": label,
        "delivery_line": row.delivery_line,
        "version": row.version,
        "pending": not label and row.delivery_line in DELIVERY_LINES,
        "source": "MANUAL" if row.manual_label else "FEISHU" if row.source_record_id else "NONE",
    }


def empty_monthly_cost_label(month):
    return _projection(PersonMonthlyCostLabel(month=month, version=0))


def monthly_cost_labels(person_ids, month):
    return {
        row.person_id: _projection(row, month)
        for row in PersonMonthlyCostLabel.objects.filter(person_id__in=person_ids, month__lte=month)
        .order_by("person_id", "-month")
        .distinct("person_id")
    }


def current_monthly_cost_labels(person_ids):
    if not person_ids:
        return {}
    month = current_label_month()
    labels = monthly_cost_labels(person_ids, month)
    empty = empty_monthly_cost_label(month)
    return {person_id: labels.get(person_id, empty) for person_id in person_ids}


def pending_label_people(rows, month):
    latest = PersonMonthlyCostLabel.objects.filter(
        person_id=OuterRef("pk"), month__lte=month
    ).order_by("-month")
    return rows.alias(
        cost_line=Subquery(latest.values("delivery_line")[:1]),
        cost_source_label=Subquery(latest.values("source_label")[:1]),
        cost_manual_label=Subquery(latest.values("manual_label")[:1]),
    ).filter(cost_line__in=DELIVERY_LINES, cost_source_label="", cost_manual_label="")


def person_monthly_cost_label(actor, person_id, *, month):
    from modules.iam.services import business_read_scope

    if month < DECEMBER or month.day != 1:
        raise HttpError(422, "请选择有效的成本月份")
    scope = business_read_scope(actor, "hr.view_people")
    get_object_or_404(Person.objects.only("pk").filter(scope.people_filter()), pk=person_id)
    return monthly_cost_labels([person_id], month).get(person_id) or empty_monthly_cost_label(month)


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


def _save(row, before, changes):
    # A client may have read an inherited value. Revisions must distinguish
    # edits to every effective month for this person, including backdated edits.
    latest = PersonMonthlyCostLabel.objects.filter(person_id=row.person_id).aggregate(
        Max("version")
    )
    row.version = (latest["version__max"] or 0) + 1
    row.save()
    changes.append((row.pk, before, _snapshot(row)))
    return _projection(row)


def _finish_changes(
    changes, month, *, actor=None, batch_id=None, write_source=None, invalidate=True
):
    from modules.annotation.services import invalidate_person_cost_labels

    # Source corrections hidden by a manual label do not affect project pricing.
    # Labels outside the priced standard set are audited without recalculating projects.
    people = (
        {
            after["person_id"]
            for _, before, after in changes
            if (before["label"], before["pending"]) != (after["label"], after["pending"])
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
    for row_id, before, after in changes:
        if batch_id is not None:
            after["batch_id"] = batch_id
        if write_source is not None:
            after["write_source"] = write_source
        if after["person_id"] in people:
            impact = impacts[ends.get(after["person_id"])]
            if batch_id is None:
                after.update(impact)
            else:
                # The shared job holds the project/week results for the whole batch.
                after["recalculation_id"] = impact["recalculation_id"]
        record_business_operation(
            actor=actor,
            action="person.monthly_cost_label_corrected"
            if actor
            else "person.monthly_cost_label_imported",
            object_type="person_monthly_cost_label",
            object_id=row_id,
            before=before,
            after=after,
        )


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
def save_person_monthly_cost_label(actor, person_id, *, month, label, expected_version):
    from modules.iam.services import business_read_scope
    from modules.payroll.services import december_cost_labels

    lock_structure_mutation()
    view = business_read_scope(actor, "hr.view_people")
    get_object_or_404(
        _label_edit_queryset(actor).filter(view.people_filter()).select_for_update(), pk=person_id
    )
    if month < DECEMBER or month.day != 1 or label not in december_cost_labels():
        raise HttpError(422, "请选择有效的月份和成本级别")
    row = PersonMonthlyCostLabel.objects.filter(person_id=person_id, month=month).first()
    if row is None:
        inherited = monthly_cost_labels([person_id], month).get(
            person_id
        ) or empty_monthly_cost_label(month)
        row = PersonMonthlyCostLabel(
            person_id=person_id, month=month, delivery_line=inherited["delivery_line"], version=0
        )
        before = {**_snapshot(row), **inherited}
    else:
        if row.manual_label == label:
            return _projection(row)
        before = _snapshot(row)
    if expected_version != before["version"]:
        raise HttpError(409, "人员成本标签已更新，请刷新后重试")
    row.manual_label = label
    changes = []
    result = _save(row, before, changes)
    _finish_changes(changes, month, actor=actor)
    return result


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
) -> dict:
    """由薪资档案标准变更或特殊成本方案受控写入员工月度成本标签，维持跨模块单向边界。

    expected_version: 调用方读到的当月生效版本（``monthly_cost_labels`` 返回的 ``version``）。
        传入后若人事已改过该月标签则返回 409，避免静默覆盖；后台自动回退可不传。
    source: 写入来源，记入业务留痕 ``after.write_source``，取值见 ``PAYROLL_WRITE_SOURCES``。
    返回值与 ``person_monthly_cost_label`` 相同的投影结构。
    """
    from modules.payroll.services import december_cost_labels

    if source not in PAYROLL_WRITE_SOURCES:
        raise HttpError(422, "成本标签写入来源无效")
    effective_month = max(DECEMBER, month.replace(day=1))
    standard_labels = december_cost_labels()
    if not allow_special and label and label not in standard_labels:
        raise HttpError(422, "成本标签不在 16 项标准标签范围内")
    lock_structure_mutation()
    get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    row = PersonMonthlyCostLabel.objects.filter(person_id=person_id, month=effective_month).first()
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
        if row.manual_label == label:
            return _projection(row)
        before = _snapshot(row)
    if expected_version is not None and expected_version != before["version"]:
        raise HttpError(409, "人员成本标签已更新，请刷新后重试")
    row.manual_label = label
    changes = []
    result = _save(row, before, changes)
    # 特殊方案标签不参与项目计价，但同样留痕，便于区分人事修改与薪资写入。
    _finish_changes(
        changes,
        effective_month,
        actor=actor,
        write_source=f"PAYROLL:{source}",
        invalidate=label in standard_labels or before.get("label") in standard_labels,
    )
    return result
