"""V2 closure from effective final acceptance, independent of invoicing and receipts."""

from django.db import transaction
from django.db.models import Q

from ..models import AcceptanceBatch, Project


def _v2_final_projects():
    return AcceptanceBatch.objects.filter(
        workflow_version=2, is_final=True, status="ACCEPTED", effective_at__isnull=False
    ).values("project_id")


def financial_status_allowed(project):
    from .settlements import FINANCIAL_PROJECT_STATUSES

    return (
        project.status in FINANCIAL_PROJECT_STATUSES
        or (project.flow_revision >= 7 and project.status in {"STAGE_DELIVERED", "FINAL_DELIVERED"})
        or (
            project.status == "CLOSED"
            and (
                project.commercial_workflow_version == 2
                or _v2_final_projects().filter(project_id=project.pk).exists()
            )
        )
    )


def financial_status_filter(prefix=""):
    from .settlements import FINANCIAL_PROJECT_STATUSES

    return (
        Q(**{prefix + "status__in": FINANCIAL_PROJECT_STATUSES})
        | Q(
            **{
                prefix + "flow_revision__gte": 7,
                prefix + "status__in": ["STAGE_DELIVERED", "FINAL_DELIVERED"],
            }
        )
        | Q(**{prefix + "status": "CLOSED", prefix + "commercial_workflow_version": 2})
        | Q(**{prefix + "status": "CLOSED", prefix + "pk__in": _v2_final_projects()})
    )


@transaction.atomic
def sync_project_billing_closure(actor, project_id):
    """Write commands call this while holding the project lock; reads never close projects."""
    from .delivery import _transition

    project = Project.objects.select_for_update().get(pk=project_id)
    if project.flow_revision >= 7:
        from .stage_invoice_lifecycle import sync_stage_invoice_status

        sync_stage_invoice_status(actor, project.pk)
        return
    if project.is_legacy or project.commercial_workflow_version != 2:
        return
    if project.status not in {"DELIVERY_COMPLETED", "CLOSED"}:
        return
    batches = list(AcceptanceBatch.objects.filter(project=project).exclude(status="VOIDED"))
    finals = [b for b in batches if b.is_final and b.status == "ACCEPTED" and b.effective_at]
    if len(finals) != 1:
        return
    if project.status == "CLOSED":
        return
    _transition(
        actor,
        project,
        "CLOSED",
        "最终验收通过，项目结束",
        {
            "trigger": "final_acceptance_completion",
            "final_acceptance_id": finals[0].pk,
        },
    )


@transaction.atomic
def reconcile_final_acceptance_closure(actor, project_id, *, version):
    """Explicit, permission-checked repair for approved historical V2 projects."""
    from ninja.errors import HttpError

    from .access import project_for_actor
    from .settlement_access import require_operation

    project = project_for_actor(actor, project_id, lock=True)
    require_operation(actor, project, "annotation.close_project")
    if project.version != version:
        raise HttpError(409, "项目已更新，请重新核对")
    sync_project_billing_closure(actor, project.pk)
    from modules.hr import services as hr_services

    hr_services.terminate_project_recruitment_requests(project_id=project.pk)
    project.refresh_from_db()
    return {"project_id": project.pk, "status": project.status, "version": project.version}
