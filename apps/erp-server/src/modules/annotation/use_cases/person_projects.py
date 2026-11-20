"""Read-only project associations for the HR person detail page."""

from django.db.models import Q

from ..models import ProjectMember, ProjectRoleAssignment
from .access import visible_projects


def person_project_associations(actor, person_id):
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
        if project.pm_id == person_id:
            roles.append("项目负责人")
        if project.deputy_pm_id == person_id:
            roles.append("代理 PM")
        if project.mentor_pm_id == person_id:
            roles.append("带教 PM")
        if ProjectMember.objects.filter(
            project=project, person_id=person_id, status="ACTIVE"
        ).exists():
            roles.append("项目成员")
        roles.extend(
            ProjectRoleAssignment.objects.filter(project=project, person_id=person_id).values_list(
                "role", flat=True
            )
        )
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
            }
        )
    return rows
