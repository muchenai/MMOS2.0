"""Domain-owned work is completed by saved business evidence, never by viewing."""

from django.core.exceptions import PermissionDenied
from django.db.models import OuterRef, Q, Subquery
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

    # Finance-only to-dos never leak into the PM/PMO projection below.
    group_kinds = [
        "ACCEPTANCE_GROUP_FINANCE",
        "ACCEPTANCE_GROUP_EXCEPTION",
        "ACCEPTANCE_BILLING_FINANCE",
    ]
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
        from .billing_finance_scope import single_billing_work_rows

        allowed |= Q(pk__in=single_billing_work_rows(actor), audience="FINANCE")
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
        .annotate(
            handoff_error=Subquery(
                AcceptanceGroupHandoff.objects.filter(exception_work_item_id=OuterRef("pk")).values(
                    "error_code"
                )[:1]
            )
        )
    )
    rows = rows.order_by("-status", "-id")
    return {
        "count": rows.count(),
        "items": [_work_item_out(row) for row in rows[offset : offset + limit]],
    }


INVOICE_WORK_KINDS = {"ACCEPTANCE_GROUP_FINANCE", "ACCEPTANCE_BILLING_FINANCE"}


def _work_item_out(row):
    """Invoice to-dos carry every field finance must see inline, not behind a drawer."""
    evidence = row.evidence or {}
    output = {
        "id": row.pk,
        "project_id": row.project_id,
        "project_name": row.project.project_name,
        "kind": row.kind,
        "title": row.title,
        "status": row.status,
        "created_at": row.created_at,
        "completed_at": row.completed_at,
        "audience": row.audience,
        "target_url": _target_url(row),
        "error_code": (row.handoff_error or "") if row.kind == "ACCEPTANCE_GROUP_EXCEPTION" else "",
    }
    if row.kind in INVOICE_WORK_KINDS:
        output["acceptance_task"] = True
        output["customer_id"] = evidence.get("customer_id")
        output["total_amount"] = evidence.get("total_amount")
        output["member_count"] = evidence.get("member_count", 0)
        output["members"] = evidence.get("members", [])
    else:
        output["acceptance_task"] = False
    return output


def _target_url(row):
    if row.kind == "ACCEPTANCE_GROUP_FINANCE":
        return f"/finance-groups/{row.evidence['approval_group_id']}"
    if row.kind == "ACCEPTANCE_GROUP_EXCEPTION":
        return f"/acceptance-groups/{row.evidence['approval_group_id']}"
    if row.kind == "ACCEPTANCE_BILLING_FINANCE":
        return "/billing-requests"
    if row.kind == "TRIAL_REVIEW":
        return f"/trials/{row.project_id}"
    return f"/projects/{row.project_id}"
