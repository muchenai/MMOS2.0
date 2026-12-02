"""Project metrics and details use the same visible, non-removed PM-month facts."""

from ..attendance_month_queries import totals, visible_effectives
from ..metric_people import with_attendance_person_category


def modern_metric_attendance(actor, project_id, month, person_scope):
    return with_attendance_person_category(
        visible_effectives(actor, month).filter(project_id=project_id), person_scope=person_scope
    )


def summarize_attendance(rows):
    rows = list(rows)
    summary = totals(rows)
    missing = bool(summary["missing_count"])
    return {
        "row_count": len(rows),
        "people_count": len({row.person_id for row in rows}),
        "unknown_type_rows": sum(row.person_category == "unknown" for row in rows),
        "total_days": {
            "value": summary["total_days"],
            "reason": "MISSING_FIELD" if missing else "" if rows else "NO_DATA",
            "partial": missing,
        },
        "latest_effective_at": max((row.effective_at for row in rows), default=None),
    }
