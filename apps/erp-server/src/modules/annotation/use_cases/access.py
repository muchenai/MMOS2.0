from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import active_person_id

from ..models import Project
from ..project_status import TERMINAL_PROJECT_STATUSES, ProjectStatus


def manages_projects(actor):
    return actor.is_active and actor.has_perm("annotation.manage_all_projects")


def require_pmo(actor):
    if not manages_projects(actor):
        raise PermissionDenied


def capabilities(actor):
    person_id = active_person_id(actor)
    pmo = manages_projects(actor)
    return {
        "can_view_projects": pmo or bool(person_id and actor.has_perm("annotation.view_project")),
        "can_edit_projects": pmo
        or bool(
            person_id
            and actor.has_perm("annotation.change_project")
            and actor.has_perm("annotation.view_project")
        ),
        "manage_all_projects": pmo,
        "manage_customers": actor.has_perm("annotation.manage_customers"),
        "manage_people": actor.has_perm("hr.manage_people"),
        "manage_organization": actor.has_perm("organization.manage_structure"),
        "manage_assignments": actor.has_perm("hr.manage_assignment"),
        "manage_directory_sync": all(
            actor.has_perm(permission)
            for permission in (
                "hr.manage_people",
                "hr.manage_assignment",
                "organization.manage_structure",
            )
        ),
        "manage_person_links": actor.has_perm("iam.manage_person_links"),
        "view_permission_management": actor.is_active
        and (actor.is_superuser or actor.has_perm("iam.view_permission_management")),
        "manage_permission_management": actor.is_active and actor.is_superuser,
        "person_id": person_id,
    }


def visible_projects(actor):
    if not actor.is_active:
        raise PermissionDenied
    rows = Project.objects.filter(is_legacy=False)
    if manages_projects(actor):
        return rows
    if not actor.has_perm("annotation.view_project"):
        raise PermissionDenied
    person_id = active_person_id(actor)
    return rows.filter(pm_id=person_id) if person_id else rows.none()


def project_for_actor(actor, project_id, *, lock=False):
    rows = visible_projects(actor)
    if lock:
        rows = rows.select_for_update()
    return get_object_or_404(rows, pk=project_id)


def check_version(project, version):
    if project.is_legacy or project.status in TERMINAL_PROJECT_STATUSES:
        raise HttpError(409, "历史未回填或已作废记录不可操作")
    if project.version != version:
        raise HttpError(409, "记录已更新，请刷新后重试")


def check_dates(start, end):
    if start and end and end < start:
        raise HttpError(422, "结束日期不能早于开始日期")


def check_url(url):
    if not url:
        return
    try:
        URLValidator(schemes=["https", "http"])(url)
    except ValidationError:
        raise HttpError(422, "文档链接须为有效 HTTP(S) 地址") from None


def search_projects(query, search):
    return query.filter(Q(project_name__icontains=search) | Q(project_code__icontains=search))


def project_snapshot(project):
    fields = (
        "project_name",
        "project_code",
        "requirement_id",
        "purpose",
        "customer_id",
        "parent_id",
        "pm_id",
        "remarks",
        "management_document_url",
        "key_progress",
        "business_type",
        "confidentiality_level",
        "started_on",
        "ended_on",
        "status",
        "version",
    )
    return {field: getattr(project, field) for field in fields}


def project_result(actor, project):
    result = project_snapshot(project)
    result.pop("parent_id")
    mutable = project.status not in TERMINAL_PROJECT_STATUSES and not project.is_legacy
    pmo = manages_projects(actor)
    result.update(
        project_id=project.pk,
        requirement_name=project.requirement.name,
        customer_name=project.customer.customer_name,
        pm_name=project.pm.name,
        parent={
            "project_code": project.parent.project_code,
            "project_name": project.parent.project_name,
        }
        if project.parent_id
        else None,
        created_at=project.created_at,
        updated_at=project.updated_at,
        can_edit=mutable and (pmo or actor.has_perm("annotation.change_project")),
        can_reassign=mutable and pmo,
        can_void=mutable and pmo and project.status == ProjectStatus.WAITING_TRIAL,
    )
    return result
