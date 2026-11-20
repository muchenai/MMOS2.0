"""Scheduling requires both a dedicated IAM grant and a live project relationship."""

from django.core.exceptions import PermissionDenied

from modules.annotation.models import Project
from modules.annotation.project_roles import is_project_operator
from modules.iam.models import User
from modules.iam.services import (
    active_person_id,
    business_permission_scope,
    require_business_permission,
)

ACTIONS = (
    "read",
    "release",
    "request",
    "confirm",
    "change",
    "return",
    "leave",
    "extract",
    "recheck",
)


def active_schedule_actor(actor):
    fresh = User.objects.filter(
        pk=getattr(actor, "pk", None),
        is_active=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).first()
    if fresh is None:
        raise PermissionDenied
    return fresh


def personnel_schedule_project(actor, project_id, represented_pm_id, action):
    if action not in ACTIONS:
        raise PermissionDenied
    fresh = active_schedule_actor(actor)
    person_id = active_person_id(fresh)
    permission = f"annotation.{action}_personnel_schedule"
    if action != "read":
        if not represented_pm_id or person_id is None:
            raise PermissionDenied
        require_business_permission(fresh, permission, owner_person_id=person_id)
    project = Project.objects.get(pk=project_id)
    operator = is_project_operator(project, person_id)
    if action != "read":
        if project.pm_id != represented_pm_id or not operator:
            raise PermissionDenied
        return fresh, project
    owner_id = person_id if operator else project.pm_id
    if owner_id is None:
        if business_permission_scope(fresh, permission) not in {"all", "all_except_self"}:
            raise PermissionDenied
    else:
        require_business_permission(fresh, permission, owner_person_id=owner_id)
    return fresh, project
