from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import (
    active_person_id,
    project_authorization_summary,
    project_has_permission,
    project_permission_scope,
)

from ..models import Project
from ..project_status import TERMINAL_PROJECT_STATUSES, ProjectStatus


def manages_projects(actor):
    return actor.is_active and project_has_permission(actor, "annotation.manage_all_projects")


def require_pmo(actor):
    if not manages_projects(actor):
        raise PermissionDenied


def capabilities(actor):
    person_id = active_person_id(actor)
    authorization = project_authorization_summary(actor)
    scopes = authorization["scopes"]
    view_projects = scopes["annotation.view_project"] != "none"
    view_settlement = scopes["annotation.view_settlement"] != "none" and view_projects
    return {
        "can_view_settlement": view_settlement,
        "can_manage_settlement": scopes["annotation.manage_settlement"] != "none"
        and view_settlement,
        "can_record_receipt": scopes["annotation.record_receipt"] != "none" and view_settlement,
        "can_direct_create_project": bool(authorization["direct_eligibility"]),
        "can_view_projects": view_projects,
        "can_edit_projects": scopes["annotation.change_project"] != "none" and view_projects,
        "manage_all_projects": actor.is_active
        and scopes["annotation.manage_all_projects"] != "none",
        "manage_customers": scopes["annotation.manage_customers"] != "none",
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
    scope = project_permission_scope(actor, "annotation.view_project")
    if scope == "none":
        raise PermissionDenied
    person_id = active_person_id(actor)
    if scope == "all":
        return rows
    if scope == "all_except_self":
        return rows.exclude(pm_id=person_id) if person_id else rows
    return rows.filter(pm_id=person_id) if person_id else rows.none()


def project_for_actor(actor, project_id, *, lock=False):
    if lock:
        from modules.organization.services import lock_structure_mutation

        lock_structure_mutation()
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


def filter_project_list_search(rows, search):
    term = search.strip()
    if not term:
        return rows
    matching = (
        Q(project_name__icontains=term)
        | Q(project_code__icontains=term)
        | Q(customer__customer_name__icontains=term)
        | Q(pm__name__icontains=term)
        | Q(parent__project_name__icontains=term)
        | Q(requirement__name__icontains=term)
    )
    if term.isdecimal() and len(term) < 19:
        matching |= Q(requirement_id=int(term))
    return rows.filter(matching)


def project_snapshot(project):
    fields = (
        "project_name",
        "terminal",
        "customer_manager",
        "project_tag",
        "pa_id",
        "qa_lead_id",
        "deputy_pm_id",
        "mentor_pm_id",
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
        "risk_level",
        "started_on",
        "ended_on",
        "status",
        "version",
    )
    result = {field: getattr(project, field) for field in fields}
    for role in ("pa", "qa_lead", "deputy_pm", "mentor_pm"):
        person = getattr(project, role)
        result[f"{role}_name"] = person.name if person else ""
    return result


def project_result(actor, project):
    from .delivery import project_progress

    result = project_snapshot(project)
    progress = project_progress(actor, project)
    if progress["overdue_amount"] is not None:
        progress["overdue_amount"] = str(progress["overdue_amount"])
    result.update(progress)
    result.pop("parent_id")
    mutable = project.status not in TERMINAL_PROJECT_STATUSES and not project.is_legacy
    pmo = manages_projects(actor)
    can_edit = mutable and project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    )
    result.update(
        commercial_workflow_version=project.commercial_workflow_version,
        can_view_finance=project_has_permission(
            actor, "annotation.view_settlement", owner_person_id=project.pm_id
        ),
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
        can_edit=mutable
        and project_has_permission(
            actor, "annotation.change_project", owner_person_id=project.pm_id
        ),
        can_reassign=can_edit and pmo,
        can_void=can_edit and pmo and project.status == ProjectStatus.WAITING_TRIAL,
    )
    return result
