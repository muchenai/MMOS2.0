"""Attendance authorization is independent of generic project access."""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from modules.annotation.project_roles import is_project_operator, operator_filter
from modules.iam.models import User
from modules.iam.services import (
    active_person_id,
    business_authorization_summary,
    business_permissions_enabled,
    project_authorization_summary,
)

from .models import Project

VIEW = "annotation.view_monthly_attendance"
SUBMIT = "annotation.submit_monthly_attendance"
REVIEW = "annotation.review_monthly_attendance"


def authorization(actor):
    fresh = User.objects.filter(
        pk=getattr(actor, "pk", None),
        is_active=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).first()
    if not fresh:
        raise PermissionDenied
    granular = business_permissions_enabled()
    summary = (
        business_authorization_summary(fresh)
        if granular
        else project_authorization_summary(fresh, permission_codes=(VIEW, SUBMIT, REVIEW))
    )
    scopes = attendance_read_scopes(fresh, summary["scopes"], granular=granular)
    return fresh, scopes, active_person_id(fresh)


def attendance_read_scopes(fresh, scopes, *, granular):
    if granular and scopes.get(VIEW) == "self":
        from .use_cases.member_permissions import member_project_ids

        return {**scopes, "pa_read_projects": member_project_ids(fresh, "output_read")}
    return scopes


def allowed(project, scopes, person, code):
    scope = scopes.get(code, "none")
    own = is_project_operator(
        project,
        person,
        pa_project_ids=scopes.get("pa_read_projects") if code == VIEW and scope == "self" else None,
    )
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def attendance_self_filter(scopes, person, code, prefix=""):
    return operator_filter(
        person, prefix, pa_project_ids=scopes.get("pa_read_projects") if code == VIEW else None
    )


def attendance_project(actor, project_id, *, submit=False, lock=False, roster=False):
    fresh, scopes, person = authorization(actor)
    project = get_object_or_404(
        Project.objects.select_for_update() if lock else Project.objects, pk=project_id
    )
    code = SUBMIT if submit else VIEW
    permitted = allowed(project, scopes, person, code)
    if roster:
        permitted = permitted or allowed(project, scopes, person, SUBMIT)
    if not permitted:
        raise PermissionDenied
    return fresh, project
