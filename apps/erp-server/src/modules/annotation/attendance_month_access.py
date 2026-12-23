"""Owner responsibility and actual-actor permissions are separate intersections."""

from datetime import date

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404

from modules.hr.models import Person
from modules.hr.services import is_current_employee
from modules.iam.services import business_permissions_enabled, project_authorization_summary

from .attendance_access import SUBMIT, VIEW, authorization
from .attendance_pm_tenure import former_pm_project_ids
from .attendance_queries import month_date
from .models import AttendanceResponsibility, Project

MANAGE_SCOPE = "annotation.manage_attendance_scope"
VIEW_SUMMARY = "annotation.view_attendance_month_summary"
RECONCILE = "annotation.reconcile_attendance_duplicates"


def month_value(value):
    return value if isinstance(value, date) else month_date(value)


def month_authorization(actor):
    fresh, scopes, person_id = authorization(actor)
    if business_permissions_enabled():
        return fresh, scopes, person_id
    # New operations never expand old project permissions. Explicit Django grants
    # are supported in legacy mode, as are the existing superuser semantics.
    extra = (MANAGE_SCOPE, VIEW_SUMMARY, RECONCILE)
    scopes.update(project_authorization_summary(fresh, permission_codes=extra)["scopes"])
    return fresh, scopes, person_id


def require_operation(actor, code):
    fresh, scopes, _ = month_authorization(actor)
    if scopes.get(code) != "all":
        raise PermissionDenied
    return fresh


def responsibility_query(owner_pm_id, month):
    return AttendanceResponsibility.objects.filter(
        owner_pm_id=owner_pm_id, active=True, from_month__lte=month
    ).filter(Q(to_month__isnull=True) | Q(to_month__gte=month))


def authorized_targets(actor, owner_pm_id, month, *, submit=False):
    fresh, scopes, person_id = month_authorization(actor)
    owner = get_object_or_404(Person, pk=owner_pm_id)
    month = month_value(month)
    if submit and not is_current_employee(owner, allow_leaving=True):
        raise PermissionDenied
    code = SUBMIT if submit else VIEW
    scope = scopes.get(code, "none")
    if scope == "none":
        raise PermissionDenied
    responsibilities = list(
        responsibility_query(owner.pk, month)
        .select_related("project", "department")
        .prefetch_related("pa_delegates", "project__role_assignments")
    )
    # 当前 PM 的项目，加上此人任期覆盖本月、现已改派给别人的项目（前任 PM 口径）。
    projects = {
        p.pk: p
        for p in Project.objects.filter(
            Q(pm_id=owner.pk) | Q(pk__in=former_pm_project_ids(owner.pk, month))
        ).prefetch_related("role_assignments")
    }
    explicit = {}
    for row in responsibilities:
        key = ("PROJECT", row.project_id) if row.project_id else ("DEPARTMENT", row.department_id)
        explicit.setdefault(key, []).append(row)
        if row.project_id:
            projects[row.project_id] = row.project
    targets = {("PROJECT", pk): project for pk, project in projects.items()}
    targets.update(
        {("DEPARTMENT", r.department_id): r.department for r in responsibilities if r.department_id}
    )
    result = {}
    for key, obj in targets.items():
        if submit and key[0] == "DEPARTMENT" and obj.status != "ACTIVE":
            continue
        own = person_id == owner.pk
        delegated = person_id and any(
            person_id in {p.pk for p in r.pa_delegates.all()} for r in explicit.get(key, [])
        )
        project_pa = (
            key[0] == "PROJECT"
            and person_id
            and any(r.person_id == person_id and r.role == "PA" for r in obj.role_assignments.all())
        )
        operator = bool(own or delegated or project_pa)
        pa_reads = scopes.get("pa_read_projects")
        if not submit and scope == "self" and project_pa and pa_reads is not None:
            operator = bool(own or delegated or obj.pk in pa_reads)
        # Even all-scope submitters must be actual owners or target-specific PAs.
        permitted = operator and (scope in {"all", "self"})
        if not submit:
            permitted = permitted or (scopes.get(VIEW_SUMMARY) == "all" and scope == "all")
            permitted = permitted or (
                scope == "all_except_self" and not operator and scopes.get(VIEW_SUMMARY) == "all"
            )
        if permitted:
            result[key] = obj
    return fresh, owner, result


def require_month_access(actor, month, *, submit=False):
    fresh, owner, targets = authorized_targets(actor, month.owner_pm_id, month.month, submit=submit)
    if not targets:
        raise PermissionDenied
    return fresh, owner, targets


def target_filter(targets, prefix=""):
    return Q(**{prefix + "project_id__in": [pk for kind, pk in targets if kind == "PROJECT"]}) | Q(
        **{prefix + "department_id__in": [pk for kind, pk in targets if kind == "DEPARTMENT"]}
    )
