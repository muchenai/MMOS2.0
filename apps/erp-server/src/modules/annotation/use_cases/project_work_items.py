"""Domain-owned work is completed by saved business evidence, never by viewing."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.iam.services import active_person_id

from ..models.project_flow import ProjectStartupLink, ProjectWorkItem
from .access import visible_projects
from .settlement_access import operation_rows


def reconcile_startup_work_items(*, apply=False):
    """Explicit maintenance only: never change project state or submit links."""
    from modules.organization.services import lock_structure_mutation

    from ..models import Project

    report = {"projects": 0, "missing": 0, "applied": apply}
    with transaction.atomic():
        if apply:
            lock_structure_mutation()
        projects = Project.objects.filter(
            is_legacy=False, flow_revision=7, status="WAITING_START", pm_id__isnull=False
        )
        if apply:
            projects = projects.select_for_update()
        for project in projects:
            report["projects"] += 1
            report["missing"] += sum(
                not ProjectWorkItem.objects.filter(
                    source_key=f"startup:{project.pk}:{kind}"
                ).exists()
                for kind in ("MANAGEMENT", "OUTPUT")
            )
            if apply:
                ensure_startup_work_items(project)
    return report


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


def pending_startup_rows(actor):
    """Personal actionable work; supervisor visibility never implies ownership."""
    from .project_startup import _can_submit

    person_id = active_person_id(actor)
    if not person_id or not actor.is_active:
        return ProjectWorkItem.objects.none()
    try:
        projects = visible_projects(actor)
    except PermissionDenied:
        return ProjectWorkItem.objects.none()
    rows = ProjectWorkItem.objects.filter(
        project__in=projects,
        project__pm_id=person_id,
        project__flow_revision=7,
        project__status="WAITING_START",
        audience="PM",
        status="OPEN",
        kind__in=["STARTUP_MANAGEMENT", "STARTUP_OUTPUT"],
    )
    first = rows.select_related("project").first()
    # All candidates have the same owner/status/revision, hence identical authority.
    if first is None or not _can_submit(actor, first.project):
        return rows.none()
    # A saved link is the source of truth even if asynchronous reconciliation lags.
    for kind in ("MANAGEMENT", "OUTPUT"):
        rows = rows.exclude(
            kind=f"STARTUP_{kind}",
            project_id__in=ProjectStartupLink.objects.filter(kind=kind).values("project_id"),
        )
    return rows


def pending_startup_count(actor):
    return pending_startup_rows(actor).count()


def project_work_items(actor, *, offset=0, limit=20, pending_startup=False):
    if pending_startup:
        return _work_page(pending_startup_rows(actor), offset=offset, limit=limit)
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
    return _work_page(rows, offset=offset, limit=limit)


def _work_page(rows, *, offset, limit):
    rows = rows.select_related("project").order_by("-status", "-id")
    return {
        "count": rows.count(),
        "items": [
            {
                "id": row.pk,
                "project_id": row.project_id,
                "project_name": row.project.project_name,
                "project_code": row.project.project_code,
                "kind": row.kind,
                "title": row.title,
                "status": row.status,
                "created_at": row.created_at,
                "completed_at": row.completed_at,
                "target_url": f"/finance-groups/{row.evidence['approval_group_id']}"
                if row.kind == "ACCEPTANCE_GROUP_FINANCE"
                else f"/acceptance-groups/{row.evidence['approval_group_id']}"
                if row.kind == "ACCEPTANCE_GROUP_EXCEPTION"
                else f"/trials/{row.project_id}"
                if row.kind == "TRIAL_REVIEW"
                else f"/projects/{row.project_id}/startup/{row.kind.removeprefix('STARTUP_')}"
                if row.kind in {"STARTUP_MANAGEMENT", "STARTUP_OUTPUT"}
                else f"/projects/{row.project_id}",
            }
            for row in rows[offset : offset + limit]
        ],
    }
