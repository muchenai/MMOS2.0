"""Scoped, read-only personnel options for current project roles."""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from ninja.errors import HttpError

from ..project_status import TERMINAL_PROJECT_STATUSES
from .access import editable_project_fields, project_for_actor
from .application_people import eligible_people
from .project_read_authorization import ProjectReadAuthorization


def project_people_options(actor, project_id, *, search="", offset=0, limit=20):
    authorization = ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, authorization=authorization)
    if project.status in TERMINAL_PROJECT_STATUSES:
        raise HttpError(409, "项目不可编辑")
    if "pa_ids" not in editable_project_fields(actor, project, authorization):
        raise PermissionDenied
    people = (
        eligible_people()
        .filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("person_id")
    )
    return {
        "count": people.count(),
        "items": [
            {"id": person.pk, "label": f"{person.name} · {person.employee_no}"}
            for person in people[offset : offset + limit]
        ],
    }
