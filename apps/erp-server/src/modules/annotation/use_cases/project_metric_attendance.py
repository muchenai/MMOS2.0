"""Project metrics and detail pages share one effective-attendance scope."""

from decimal import Decimal, InvalidOperation

from ..metric_people import with_attendance_person_category


def legacy_metric_attendance(project_id, month, person_scope):
    from ..models import EffectiveMonthlyAttendance

    return with_attendance_person_category(
        EffectiveMonthlyAttendance.objects.filter(project_id=project_id, month=month),
        modern=False,
        person_scope=person_scope,
    )


def modern_metric_attendance(actor, project_id, month, person_scope):
    from ..attendance_month_queries import visible_effectives

    return with_attendance_person_category(
        visible_effectives(actor, month).filter(project_id=project_id),
        modern=True,
        person_scope=person_scope,
    )


def summarize_attendance(rows, *, modern):
    from .project_metrics import metric

    rows = list(rows)
    people = {row.person_id if modern else row.person_key or ("unknown", row.pk) for row in rows}
    values = []
    for row in rows:
        try:
            value = Decimal(str(row.values.get("attendance_days")))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if value.is_finite():
            values.append(value)
    return {
        "row_count": len(rows),
        "people_count": len(people),
        "unknown_type_rows": sum(row.person_category == "unknown" for row in rows),
        "total_days": metric(sum(values, Decimal(0)))
        if values and len(values) == len(rows)
        else metric(reason="MISSING_FIELD" if rows else "NO_DATA"),
        "latest_effective_at": max((row.effective_at for row in rows), default=None),
    }
