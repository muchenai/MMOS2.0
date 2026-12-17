"""Scheduling requires both a dedicated IAM grant and a live project relationship."""

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef

from modules.annotation.models import AcceptanceBatch, Project
from modules.annotation.project_roles import is_project_operator, operator_filter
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
    from modules.iam.services import active_user

    fresh = active_user(actor)
    if fresh is None:
        raise PermissionDenied
    return fresh


def readable_schedule_projects(scope, person_id):
    projects = Project.objects.annotate(
        has_final=Exists(
            AcceptanceBatch.objects.filter(
                project_id=OuterRef("pk"), is_final=True, status="ACCEPTED"
            )
        )
    )
    if scope == "all":
        return projects
    if scope == "self":
        return projects.filter(operator_filter(person_id))
    if scope == "all_except_self":
        return projects.exclude(operator_filter(person_id))
    raise PermissionDenied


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
