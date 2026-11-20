"""Scoped attendance projections, with wage values confined to authorized responses."""

from datetime import date
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.annotation.project_roles import operator_filter
from modules.iam.services import user_display_names

from .attendance_access import REVIEW, SUBMIT, VIEW, allowed, attendance_project, authorization
from .attendance_clock import attendance_now
from .models import MonthlyAttendanceSubmission, Project

SHANGHAI = ZoneInfo("Asia/Shanghai")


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


def submission_result(s, names=None, tasks=None):
    from modules.approval.services import current_business_task

    names = names if names is not None else user_display_names([s.actor_id, s.reviewer_id])
    task = (
        current_business_task(approval_type="PROJECT_MONTHLY_ATTENDANCE", object_id=s.pk)
        if tasks is None
        else None
    )
    return {
        k: getattr(s, k)
        for k in (
            "id",
            "project_id",
            "actor_id",
            "submitted_at",
            "source_kind",
            "source_snapshot",
            "read_status",
            "approval_status",
            "late",
            "valid_count",
            "error_count",
            "missing_columns",
            "error_code",
            "finished_at",
            "version",
            "kind",
            "reviewer_id",
            "reviewed_at",
            "review_reason",
        )
    } | {
        "month": s.month.strftime("%Y-%m"),
        "actor_name": names.get(s.actor_id, "姓名未维护"),
        "reviewer_name": names.get(s.reviewer_id, "") if s.reviewer_id else "",
        "todo_id": tasks.get(s.pk) if tasks is not None else task.pk if task else None,
    }


def row_result(r, *, actor=None, auth=None, context=None):
    from .use_cases.attendance_edits import edit_reason

    reason = edit_reason(actor, r, auth=auth, context=context) if actor else "permission_denied"
    return {
        k: getattr(r, k)
        for k in (
            "id",
            "ordinal",
            "person_key",
            "employee_no",
            "name",
            "role",
            "values",
            "raw_values",
            "errors",
            "updated",
            "effective_at",
            "replaces_id",
            "source_record_key",
        )
    } | {"version": r.submission.version, "can_edit": not reason, "edit_reason": reason}


def row_results(actor, rows, *, auth=None):
    from .use_cases.attendance_edits import edit_projection_context

    rows = list(rows)
    auth = auth or authorization(actor)
    context = edit_projection_context(rows)
    return [row_result(r, actor=actor, auth=auth, context=context) for r in rows]


def pagination(query):
    offset = query.get("offset", 0)
    limit = query.get("limit", 20)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    return offset, limit


def monthly_attendance_detail(actor, submission_id):
    s = get_object_or_404(
        MonthlyAttendanceSubmission.objects.select_related("project"), pk=submission_id
    )
    auth = authorization(actor)
    if not allowed(s.project, auth[1], auth[2], VIEW):
        raise PermissionDenied
    return detail_result(actor, s, auth=auth)


def detail_result(actor, s, *, auth=None):
    auth = auth or authorization(actor)
    return submission_result(s) | dict(
        can_view_submission=allowed(s.project, auth[1], auth[2], VIEW),
        roster_snapshot=s.roster_snapshot,
        rows=row_results(
            actor, s.rows.select_related("submission__project").order_by("ordinal")[:100], auth=auth
        ),
        row_count=s.rows.count(),
    )


def monthly_attendance_rows(actor, submission_id, query):
    s = get_object_or_404(
        MonthlyAttendanceSubmission.objects.select_related("project"), pk=submission_id
    )
    auth = authorization(actor)
    if not allowed(s.project, auth[1], auth[2], VIEW):
        raise PermissionDenied
    offset, limit = pagination(query)
    rows = s.rows.select_related("submission__project").order_by("ordinal")
    if query.get("errors_only"):
        rows = rows.exclude(errors=[])
    return dict(
        count=rows.count(),
        items=row_results(actor, rows[offset : offset + limit], auth=auth),
    )


def effective_project_attendance(actor, project_id, month, query):
    from .metric_people import attendance_category_fields
    from .use_cases.project_metric_attendance import legacy_metric_attendance

    selected_month = month_date(month)
    person_scope = query.get("person_scope") or "all"
    if getattr(settings, "ATTENDANCE_MONTH_ENABLED", False):
        return _modern_effective_project_attendance(
            actor, project_id, selected_month, query, person_scope
        )
    if query.get("person_scope") is not None:
        from .use_cases.access import project_for_actor

        project_for_actor(actor, project_id)
    auth = authorization(actor)
    project = get_object_or_404(Project, pk=project_id)
    if not allowed(project, auth[1], auth[2], VIEW):
        raise PermissionDenied
    offset, limit = pagination(query)
    rows = (
        legacy_metric_attendance(project_id, selected_month, person_scope)
        .select_related("row__submission__project")
        .order_by("person_key", "role", "pk")
    )
    if query.get("person_key"):
        rows = rows.filter(person_key=query["person_key"])
    if query.get("role"):
        rows = rows.filter(role=query["role"])
    page = list(rows[offset : offset + limit])
    names = user_display_names(e.row.submission.actor_id for e in page)
    items = []
    flags = row_results(actor, [e.row for e in page], auth=auth)
    for e, row_flags in zip(page, flags, strict=True):
        r = e.row
        s = r.submission
        items.append(
            dict(
                id=e.pk,
                person_key=e.person_key,
                employee_no=r.employee_no,
                name=r.name,
                role=e.role,
                values=e.values,
                submission_id=s.pk,
                submitted_at=s.submitted_at,
                effective_at=e.effective_at,
                source_kind=s.source_kind,
                source_snapshot=s.source_snapshot,
                actor_id=s.actor_id,
                actor_name=names.get(s.actor_id, "姓名未维护"),
                row_id=r.pk,
                **attendance_category_fields(e),
                **{k: row_flags[k] for k in ("version", "can_edit", "edit_reason")},
            )
        )
    return dict(count=rows.count(), items=items)


def _modern_effective_project_attendance(actor, project_id, month, query, person_scope):
    from .metric_people import attendance_category_fields
    from .use_cases.access import project_for_actor
    from .use_cases.project_metric_attendance import modern_metric_attendance

    project_for_actor(actor, project_id)
    rows = modern_metric_attendance(actor, project_id, month, person_scope)
    if key := query.get("person_key"):
        if not key.startswith("person:") or not key[7:].isdigit() or len(key[7:]) > 18:
            rows = rows.none()
        else:
            rows = rows.filter(person_id=int(key[7:]))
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


def _submission_page(rows):
    from modules.approval.services import business_task_ids

    rows = list(rows)
    names = user_display_names(i for s in rows for i in (s.actor_id, s.reviewer_id))
    tasks = business_task_ids(
        approval_type="PROJECT_MONTHLY_ATTENDANCE", object_ids=[s.pk for s in rows]
    )
    return [submission_result(s, names, tasks) for s in rows]


def monthly_attendance_history(actor, project_id, month, query):
    attendance_project(actor, project_id)
    offset, limit = pagination(query)
    rows = MonthlyAttendanceSubmission.objects.filter(
        project_id=project_id, month=month_date(month)
    ).order_by("-submitted_at", "-pk")
    if query.get("person_key"):
        rows = rows.filter(rows__person_key=query["person_key"]).distinct()
    return dict(count=rows.count(), items=_submission_page(rows[offset : offset + limit]))


def monthly_attendance_projects(actor, query):
    _, scopes, person = authorization(actor)
    offset, limit = pagination(query)
    projects = Project.objects.prefetch_related("role_assignments")
    own = operator_filter(person)
    visible = Q(pk__in=[])
    for code in (VIEW, SUBMIT):
        scope = scopes.get(code, "none")
        if scope == "all":
            visible = Q()
            break
        if scope == "self":
            from .attendance_access import attendance_self_filter

            visible |= attendance_self_filter(scopes, person, code)
        elif scope == "all_except_self":
            visible |= ~own
    projects = projects.filter(visible)
    if query.get("search"):
        projects = projects.filter(
            Q(project_code__icontains=query["search"]) | Q(project_name__icontains=query["search"])
        )
    return dict(
        count=projects.count(),
        items=[
            dict(
                project_id=p.pk,
                project_code=p.project_code,
                project_name=p.project_name,
                can_submit=allowed(p, scopes, person, SUBMIT),
                can_read=allowed(p, scopes, person, VIEW),
            )
            for p in projects.order_by("project_code", "pk")[offset : offset + limit]
        ],
    )


def monthly_attendance_capabilities(actor):
    _, scopes, _ = authorization(actor)
    return dict(
        can_read=scopes.get(VIEW, "none") != "none",
        can_submit=scopes.get(SUBMIT, "none") != "none",
        can_review=scopes.get(REVIEW, "none") != "none",
        selectable_months=selectable_months(),
    )


def monthly_attendance_submissions(actor, query):
    from django.db.models import Case, CharField, Count, F, Value, When

    _, scopes, person = authorization(actor)
    scope = scopes.get(VIEW, "none")
    if scope == "none":
        raise PermissionDenied
    offset, limit = pagination(query)
    own = operator_filter(person, "project__")
    rows = MonthlyAttendanceSubmission.objects.all()
    if scope == "self":
        from .attendance_access import attendance_self_filter

        rows = rows.filter(attendance_self_filter(scopes, person, VIEW, "project__"))
    elif scope == "all_except_self":
        rows = rows.exclude(own)
    if query.get("project_id"):
        rows = rows.filter(project_id=query["project_id"])
    if query.get("month"):
        rows = rows.filter(month=month_date(query["month"]))
    if query.get("search"):
        search = query["search"]
        rows = rows.filter(
            Q(project__project_code__icontains=search)
            | Q(project__project_name__icontains=search)
            | Q(project__pm__name__icontains=search)
        )
    for key, choices in (
        ("read_status", {"QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED"}),
        ("approval_status", {"NOT_REQUIRED", "PENDING_REVIEW", "APPROVED", "REJECTED"}),
    ):
        if query.get(key):
            if query[key] not in choices:
                raise HttpError(422, "状态筛选无效")
            rows = rows.filter(**{key: query[key]})
    rows = rows.annotate(
        row_count=Count("rows", distinct=True),
        current_effective_count=Count("rows__effectivemonthlyattendance", distinct=True),
        previously_effective_count=Count(
            "rows", filter=Q(rows__effective_at__isnull=False), distinct=True
        ),
    )
    rows = rows.annotate(
        effective_status=Case(
            When(
                current_effective_count=0, previously_effective_count__gt=0, then=Value("REPLACED")
            ),
            When(current_effective_count=0, then=Value("NOT_EFFECTIVE")),
            When(current_effective_count=F("row_count"), then=Value("ALL_EFFECTIVE")),
            default=Value("PARTIALLY_EFFECTIVE"),
            output_field=CharField(),
        )
    )
    if query.get("effective_status"):
        if query["effective_status"] not in {
            "REPLACED",
            "NOT_EFFECTIVE",
            "ALL_EFFECTIVE",
            "PARTIALLY_EFFECTIVE",
        }:
            raise HttpError(422, "生效状态筛选无效")
        rows = rows.filter(effective_status=query["effective_status"])
    count = rows.count()
    selected = list(
        rows.select_related("project__pm").order_by("-submitted_at", "-pk")[offset : offset + limit]
    )
    items = _submission_page(selected)
    for item, s in zip(items, selected, strict=True):
        item.update(
            project_code=s.project.project_code,
            project_name=s.project.project_name,
            pm_name=s.project.pm.name if s.project.pm else "",
            row_count=s.row_count,
            current_effective_count=s.current_effective_count,
            previously_effective_count=s.previously_effective_count,
            effective_status=s.effective_status,
            can_view_submission=True,
        )
    return dict(count=count, items=items)
