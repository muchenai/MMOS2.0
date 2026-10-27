"""Domain-owned work is completed by saved business evidence, never by viewing."""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils import timezone

from modules.iam.services import active_person_id

from ..models.project_flow import ProjectStartupLink, ProjectWorkItem
from .access import visible_projects
from .settlement_access import operation_rows


def ensure_startup_work_items(project):
    for kind, label in [("MANAGEMENT", "项目管理表"), ("OUTPUT", "产出表")]:
        link = ProjectStartupLink.objects.filter(project=project, kind=kind).first()
        item, _ = ProjectWorkItem.objects.get_or_create(
            source_key=f"startup:{project.pk}:{kind}",
            defaults={
                "project": project,
                "kind": f"STARTUP_{kind}",
                "assignee_id": project.pm_id,
                "title": f"提交{label}链接",
            },
        )
        if link and item.status != "DONE":
            item.status = "DONE"
            item.completed_at = timezone.now()
            item.evidence = {"link_id": link.pk}
            item.save(update_fields=["status", "completed_at", "evidence"])
        elif item.status == "OPEN" and item.assignee_id != project.pm_id:
            item.assignee_id = project.pm_id
            item.save(update_fields=["assignee"])


def project_work_items(actor, *, offset=0, limit=20):
    projects = visible_projects(actor)
    person_id = active_person_id(actor)
    allowed = Q(pk__in=[])
    if person_id:
        allowed |= Q(audience="PM", project__pm_id=person_id)
    try:
        managed = operation_rows(actor, projects, "annotation.view_project_notifications", "pm_id")
        allowed |= Q(project__in=managed, audience__in=["PM", "PMO"])
    except PermissionDenied:
        pass
    from ..models import AcceptanceGroupHandoff
    from .acceptance_groups import scoped_group_rows

    group_kinds = ["ACCEPTANCE_GROUP_FINANCE", "ACCEPTANCE_GROUP_EXCEPTION"]
    allowed = allowed & ~Q(kind__in=group_kinds)
    try:
        finance_groups = scoped_group_rows(actor, finance=True)
        allowed |= Q(
            pk__in=AcceptanceGroupHandoff.objects.filter(group__in=finance_groups).values(
                "finance_work_item_id"
            ),
            audience="FINANCE",
        )
    except PermissionDenied:
        pass
    try:
        retry_groups = scoped_group_rows(actor, operation="annotation.retry_acceptance_billing")
        allowed |= Q(
            pk__in=AcceptanceGroupHandoff.objects.filter(group__in=retry_groups).values(
                "exception_work_item_id"
            ),
            audience="PMO",
        )
    except PermissionDenied:
        pass
    rows = (
        ProjectWorkItem.objects.filter(project__in=projects)
        .filter(allowed)
        .select_related("project")
    )
    operating_kinds = {"OPERATING_RECONCILE", "OPERATING_STAFFING"}
    if rows.filter(kind__in=operating_kinds).exists():
        from .operations.work_items import operating_issue_projects

        rows = rows.filter(
            ~Q(kind__in=operating_kinds) | Q(project__in=operating_issue_projects(actor))
        )
    rows = rows.order_by("-status", "-id")
    return {
        "count": rows.count(),
        "items": [
            {
                "id": row.pk,
                "project_id": row.project_id,
                "project_name": row.project.project_name,
                "kind": row.kind,
                "title": row.title,
                "status": row.status,
                "created_at": row.created_at,
                "completed_at": row.completed_at,
                "target_url": _operating_target(row)
                if row.kind in {"OPERATING_RECONCILE", "OPERATING_STAFFING"}
                else f"/finance-groups/{row.evidence['approval_group_id']}"
                if row.kind == "ACCEPTANCE_GROUP_FINANCE"
                else f"/acceptance-groups/{row.evidence['approval_group_id']}"
                if row.kind == "ACCEPTANCE_GROUP_EXCEPTION"
                else f"/trials/{row.project_id}"
                if row.kind == "TRIAL_REVIEW"
                else f"/projects/{row.project_id}",
            }
            for row in rows[offset : offset + limit]
        ],
    }


def _operating_target(row):
    from .operations.work_items import issue_result

    return issue_result(row)["target_url"]
