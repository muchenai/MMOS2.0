"""Shared month parameters and the scoped project effective-attendance projection."""

import re
from datetime import date

from ninja.errors import HttpError

from modules.iam.services import user_display_names

from .attendance_clock import SHANGHAI, attendance_now


def month_date(month):
    try:
        result = date.fromisoformat(month + "-01")
        if result.strftime("%Y-%m") != month:
            raise ValueError
        return result
    except (ValueError, TypeError):
        raise HttpError(422, "统计月格式无效") from None


def selectable_months(*, at=None):
    now = (at if at is not None else attendance_now()).astimezone(SHANGHAI).date().replace(day=1)
    previous = (
        now.replace(year=now.year - 1, month=12)
        if now.month == 1
        else now.replace(month=now.month - 1)
    )
    return [now.strftime("%Y-%m"), previous.strftime("%Y-%m")]


def pagination(query):
    offset = query.get("offset", 0)
    limit = query.get("limit", 20)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    return offset, limit


def effective_project_attendance(actor, project_id, month, query):
    from .metric_people import attendance_category_fields
    from .use_cases.access import project_for_actor
    from .use_cases.project_metric_attendance import modern_metric_attendance

    month = month_date(month)
    person_scope = query.get("person_scope") or "all"
    project_for_actor(actor, project_id)
    rows = modern_metric_attendance(actor, project_id, month, person_scope)
    if key := query.get("person_key"):
        match = re.fullmatch(r"person:([1-9][0-9]{0,18})", key)
        rows = rows.filter(person_id=int(match[1])) if match else rows.none()
    if role := query.get("role"):
        rows = rows.filter(row__role=role)
    offset, limit = pagination(query)
    selected = list(
        rows.select_related("row__change").order_by("person_id", "pk")[offset : offset + limit]
    )
    names = user_display_names(item.row.change.actor_id for item in selected)
    return {
        "count": rows.count(),
        "items": [
            {
                "id": item.pk,
                "person_key": f"person:{item.person_id}",
                "employee_no": item.row.employee_no,
                "name": item.row.name,
                "role": item.row.role,
                "values": item.values,
                "submission_id": item.row.change_id,
                "submitted_at": item.submitted_at,
                "effective_at": item.effective_at,
                "source_kind": item.row.change.kind,
                "source_snapshot": {},
                "actor_id": item.row.change.actor_id,
                "actor_name": names.get(item.row.change.actor_id, "姓名未维护"),
                "row_id": item.row_id,
                "version": item.version,
                "can_edit": False,
                "edit_reason": "",
                **attendance_category_fields(item),
            }
            for item in selected
        ],
    }
