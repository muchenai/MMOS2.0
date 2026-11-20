"""Read-only attendance projection for one HR person and month."""

from datetime import date

from ..attendance_month_queries import visible_effectives


def person_attendance(actor, person_id: int, month: date):
    rows = visible_effectives(actor, month).filter(person_id=person_id).select_related("row")
    items = list(rows.order_by("effective_at", "pk"))
    if not items:
        return {
            "state": "NOT_CONNECTED",
            "month": month.strftime("%Y-%m"),
            "total_days": None,
            "daily": [],
            "source": "attendance_month",
        }
    values = items[0].values if isinstance(items[0].values, dict) else {}
    daily = values.get("daily") if isinstance(values.get("daily"), list) else []
    total = values.get("attendance_days")
    try:
        total = int(total) if total is not None else None
    except (TypeError, ValueError):
        total = None
    return {
        "state": "AVAILABLE",
        "month": month.strftime("%Y-%m"),
        "total_days": total,
        "daily": daily,
        "source": "attendance_month",
    }
