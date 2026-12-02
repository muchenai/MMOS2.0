"""Historical identity for project metrics, without reading current personnel lists."""

from typing import Literal

from django.db.models import Case, CharField, F, Q, Value, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce

PersonScope = Literal["all", "internal", "external"]
INTERNAL_NUMBER = r"^MCE[0-9]{1,18}$"
EXTERNAL_NUMBER = r"^EXT[0-9]{10}$"


def with_attendance_person_category(rows, *, person_scope):
    bound = Q(
        row__person_id=F("person_id"),
        row__project_id=F("project_id"),
        row__change__month_id=F("month_id"),
    )
    rows = rows.alias(
        _frozen_metric_kind=Coalesce(
            KeyTextTransform("person_kind", "row__scope_snapshot"),
            Value(""),
            output_field=CharField(),
        )
    )
    internal = Q(_frozen_metric_kind="internal") | Q(row__employee_no__regex=INTERNAL_NUMBER)
    external = Q(_frozen_metric_kind="external") | Q(row__employee_no__regex=EXTERNAL_NUMBER)
    rows = rows.annotate(
        person_category=Case(
            When(bound & internal & ~external, then=Value("internal")),
            When(bound & external & ~internal, then=Value("external")),
            default=Value("unknown"),
            output_field=CharField(),
        )
    )
    return rows if person_scope == "all" else rows.filter(person_category=person_scope)


def attendance_category_fields(row):
    return {
        "person_category": row.person_category,
        "person_category_reason": "缺少可核实的历史人员类别"
        if row.person_category == "unknown"
        else "",
    }
