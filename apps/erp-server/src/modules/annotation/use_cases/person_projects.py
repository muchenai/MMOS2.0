"""Read-only project associations for the HR person detail page."""

from django.db.models import Q
from django.utils import timezone

from modules.hr.models import Person

from ..models import ProjectMember, ProjectRoleAssignment
from ..project_status import TERMINAL_PROJECT_STATUSES
from .access import visible_projects


def person_project_associations(actor, person_id):
    person = Person.objects.filter(pk=person_id).only("status", "employment_status").first()
    current_person = bool(
        person
        and person.status == "ACTIVE"
        and person.employment_status != Person.EmploymentStatus.LEFT
    )
    projects = (
        visible_projects(actor)
        .filter(
            Q(pm_id=person_id)
            | Q(deputy_pm_id=person_id)
            | Q(mentor_pm_id=person_id)
            | Q(members__person_id=person_id)
            | Q(role_assignments__person_id=person_id)
        )
        .distinct()
    )
    rows = []
    for project in projects.select_related("pm").order_by("project_id"):
        roles = []
        project_is_current = project.status not in TERMINAL_PROJECT_STATUSES
        has_current_role = False
        if project.pm_id == person_id:
            roles.append("项目负责人")
            has_current_role = project_is_current
        if project.deputy_pm_id == person_id:
            roles.append("代理 PM")
            has_current_role = project_is_current
        if project.mentor_pm_id == person_id:
            roles.append("带教 PM")
            has_current_role = project_is_current
        if (
            ProjectMember.objects.filter(
                project=project,
                person_id=person_id,
                status="ACTIVE",
            )
            .filter(Q(exited_at__isnull=True) | Q(exited_at__gt=timezone.now()))
            .exists()
        ):
            roles.append("项目成员")
            has_current_role = project_is_current
        project_roles = list(
            ProjectRoleAssignment.objects.filter(project=project, person_id=person_id).values_list(
                "role", flat=True
            )
        )
        roles.extend(project_roles)
        has_current_role |= project_is_current and bool(project_roles)
        rows.append(
            {
                "project_id": project.pk,
                "project_code": project.project_code,
                "project_name": project.project_name,
                "project_status": project.status,
                "project_manager": project.pm.name if project.pm_id else None,
                "delivery_line": project.business_type or None,
                "roles": sorted(set(roles)),
                "source": "项目关系",
                "membership_status": (
                    "CURRENT" if current_person and has_current_role else "HISTORICAL"
                ),
            }
        )
    return rows
