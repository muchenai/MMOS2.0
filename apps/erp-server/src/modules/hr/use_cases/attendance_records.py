"""Person-scoped reads use the same authorization as the existing attendance tab."""

from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.iam.services import business_read_scope

from ..models import Person


def require_attendance_person(actor, person_id):
    scope = business_read_scope(actor, "hr.view_people")
    if not Person.objects.filter(scope.people_filter(), pk=person_id).exists():
        raise PermissionDenied


def attendance_approval_records(actor, person_id, *, kind, date_from, date_to, offset=0, limit=20):
    from modules.integration.services import person_attendance_approvals

    require_attendance_person(actor, person_id)
    if date_from > date_to:
        raise HttpError(422, "请选择有效的日期区间")
    return person_attendance_approvals(
        actor,
        person_id,
        kind=kind,
        date_from=date_from,
        date_to=date_to,
        offset=offset,
        limit=limit,
    )


def attendance_daily_records(actor, person_id, *, date_from, date_to):
    from modules.annotation import services as annotation
    from modules.annotation.models import AttendanceMonthEffective
    from modules.integration.models import FeishuPersonalAttendanceRead

    require_attendance_person(actor, person_id)
    if date_from > date_to:
        raise HttpError(422, "请选择有效的日期区间")
    start, end = date_from.replace(day=1), date_to.replace(day=1)
    months = set(
        FeishuPersonalAttendanceRead.objects.filter(
            person_id=person_id, month__range=(start, end)
        ).values_list("month", flat=True)
    )
    months.update(
        AttendanceMonthEffective.objects.filter(
            person_id=person_id, is_removed=False, month__month__range=(start, end)
        ).values_list("month__month", flat=True)
    )
    daily = {}
    errors = []
    last_read = None
    available = False
    for month in sorted(months):
        snapshot = annotation.person_attendance(actor, person_id, month)
        available |= snapshot.get("state") == "AVAILABLE"
        for row in snapshot.get("daily", []):
            key = row.get("date")
            if isinstance(key, str) and date_from.isoformat() <= key <= date_to.isoformat():
                daily[key] = row
        if snapshot.get("failure_reason"):
            errors.append(
                {"month": month.strftime("%Y-%m"), "error_code": snapshot["failure_reason"]}
            )
        if snapshot.get("read_at"):
            last_read = max(last_read or snapshot["read_at"], snapshot["read_at"])
    return {
        "date_from": date_from,
        "date_to": date_to,
        "state": "AVAILABLE" if available else "FAILED" if errors else "NOT_CONNECTED",
        "read_at": last_read,
        "daily": [daily[key] for key in sorted(daily)],
        "read_errors": errors,
    }
