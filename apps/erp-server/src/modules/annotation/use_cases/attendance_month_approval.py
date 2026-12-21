from django.db.models import Exists, OuterRef, Q

from ..attendance_access import REVIEW
from ..attendance_month_access import month_authorization, require_month_access, target_filter
from ..models import AttendanceMonthChange, AttendanceMonthRow, Project
from ..project_roles import operator_filter


def attendance_month_task_scope(actor, *, review=False, authorization_snapshot=None):
    fresh, scopes, person = authorization_snapshot or month_authorization(actor)
    changes = AttendanceMonthChange.objects.all()
    if not review:
        return changes.filter(actor=fresh).values("pk")
    scope = scopes.get(REVIEW, "none")
    if scope == "none":
        return changes.none().values("pk")
    changes = changes.exclude(actor=fresh).exclude(month__owner_pm_id=person)
    if scope != "all":
        owned = Project.objects.filter(operator_filter(person)).values("pk")
        invalid = AttendanceMonthRow.objects.filter(change_id=OuterRef("pk"), errors=[])
        if scope == "self":
            invalid = invalid.filter(Q(department__isnull=False) | ~Q(project_id__in=owned))
        elif scope == "all_except_self":
            invalid = invalid.filter(project_id__in=owned)
        else:
            return changes.none().values("pk")
        changes = changes.annotate(invalid_review_target=Exists(invalid)).filter(
            invalid_review_target=False
        )
    return changes.values("pk")


def attendance_month_history_allowed(actor, change_id):
    change = AttendanceMonthChange.objects.select_related("month").filter(pk=change_id).first()
    if not change:
        return False
    _, _, targets = require_month_access(actor, change.month)
    # The decision covers the whole batch, including any comments concerning multiple targets.
    rows = change.rows.filter(errors=[])
    return rows.exists() and not rows.exclude(target_filter(targets)).exists()


def attendance_month_review_request_detail(actor, change_id):
    from .attendance_month_changes import attendance_month_change_detail

    return attendance_month_change_detail(actor, change_id)
