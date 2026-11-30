"""December 2026 personnel cost labels. Import and correction share a locked month row."""

from contextlib import contextmanager
from datetime import date
from functools import partial

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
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


def _projection(row):
    label = row.manual_label or row.source_label
    return {
        "month": row.month,
        "label": label,
        "delivery_line": row.delivery_line,
        "version": row.version,
        "pending": not label and row.delivery_line in DELIVERY_LINES,
        "source": "MANUAL" if row.manual_label else "FEISHU" if row.source_record_id else "NONE",
    }


def empty_monthly_cost_label():
    return _projection(PersonMonthlyCostLabel(month=DECEMBER, version=0))


def monthly_cost_labels(person_ids, month):
    return {
        row.person_id: _projection(row)
        for row in PersonMonthlyCostLabel.objects.filter(person_id__in=person_ids, month=month)
    }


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
    row.version += 1
    row.save()
    changes.append((row.pk, before, _snapshot(row)))
    return _projection(row)


def _finish_changes(changes, month, *, actor=None, batch_id=None):
    from modules.annotation.services import invalidate_person_cost_labels

    # Source corrections hidden by a manual label do not affect project pricing.
    people = {
        after["person_id"]
        for _, before, after in changes
        if (before["label"], before["pending"]) != (after["label"], after["pending"])
    }
    impact = invalidate_person_cost_labels(sorted(people), month) if people else {}
    for row_id, before, after in changes:
        if batch_id is not None:
            after["batch_id"] = batch_id
        if after["person_id"] in people:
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
    if month != DECEMBER or label not in december_cost_labels():
        raise HttpError(422, "请选择有效的十二月成本标签")
    row = PersonMonthlyCostLabel.objects.filter(person_id=person_id, month=month).first()
    if row is None:
        row = PersonMonthlyCostLabel(person_id=person_id, month=month, version=0)
    if row.manual_label == label:
        return _projection(row)
    if expected_version != row.version:
        raise HttpError(409, "人员成本标签已更新，请刷新后重试")
    before = _snapshot(row)
    row.manual_label = label
    changes = []
    result = _save(row, before, changes)
    _finish_changes(changes, month, actor=actor)
    return result
