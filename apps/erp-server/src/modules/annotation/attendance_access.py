"""Attendance authorization is independent of generic project access."""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from modules.annotation.project_roles import is_project_operator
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
    return fresh, summary["scopes"], active_person_id(fresh)


def allowed(project, scopes, person, code):
    scope = scopes.get(code, "none")
    own = is_project_operator(project, person)
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def attendance_project(actor, project_id):
    fresh, scopes, person = authorization(actor)
    project = get_object_or_404(Project, pk=project_id)
    if not allowed(project, scopes, person, VIEW):
        raise PermissionDenied
    return fresh, project
