"""Read-only attendance projection for one HR person and month."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import PermissionDenied

from modules.hr.models import Person
from modules.iam.services import business_read_scope

from ..attendance_month_queries import visible_effectives
from ..models import AttendanceMonthEffective


def _decimal_text(value, *, scale="0.001"):
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return None
        return format(number.quantize(Decimal(scale), rounding=ROUND_HALF_UP), "f")
    except (InvalidOperation, TypeError, ValueError):
        return None


def person_attendance(actor, person_id: int, month: date):
    if (
        isinstance(getattr(settings, "FEISHU_PERSONAL_ATTENDANCE", None), dict)
        and settings.FEISHU_PERSONAL_ATTENDANCE.get("enabled") is True
    ):
        from modules.integration import services as integration_services

        projection = integration_services.personal_attendance(actor, person_id, month)
        if projection is not None:
            return projection
    if actor is None:
        rows = visible_effectives(actor, month).filter(person_id=person_id)
    else:
        try:
            scope = business_read_scope(actor, "hr.view_people")
        except PermissionDenied:
            rows = visible_effectives(actor, month).filter(person_id=person_id)
        else:
            if not Person.objects.filter(scope.people_filter(), pk=person_id).exists():
                raise PermissionDenied
            rows = AttendanceMonthEffective.objects.filter(
                is_removed=False, month__month=month, person_id=person_id
            )
    rows = rows.select_related("row")
    items = list(rows.order_by("-effective_at", "-pk"))
    if not items:
        return {
            "state": "NOT_CONNECTED",
            "month": month.strftime("%Y-%m"),
            "total_hours": None,
            "total_days": None,
            "read_at": None,
            "daily": [],
            "history": [],
            "source": "attendance_month",
        }

    def snapshot_totals(values):
        values = values if isinstance(values, dict) else {}
        total_hours = _decimal_text(
            values.get("total_hours")
            if values.get("total_hours") is not None
            else values.get("attendance_hours")
        )
        total_days = _decimal_text(
            values.get("attendance_days")
            if values.get("attendance_days") is not None
            else values.get("total_days")
        )
        if total_days is None and total_hours is not None:
            total_days = _decimal_text(Decimal(total_hours) / Decimal("8"))
        return total_hours, total_days

    values = items[0].values if isinstance(items[0].values, dict) else {}
    daily = values.get("daily") if isinstance(values.get("daily"), list) else []
    total_hours, total_days = snapshot_totals(values)
    history = [
        {
            "read_at": item.effective_at,
            "total_hours": snapshot_totals(item.values)[0],
            "total_days": snapshot_totals(item.values)[1],
            "source": "attendance_month",
        }
        for item in items
    ]
    return {
        "state": "AVAILABLE",
        "month": month.strftime("%Y-%m"),
        "total_hours": total_hours,
        "total_days": total_days,
        "read_at": items[0].effective_at,
        "daily": daily,
        "history": history,
        "source": "attendance_month",
    }
