"""Legacy unbound stage status. Company-bound acceptance and finance stay separate."""

from django.db import transaction

from ..models import AcceptanceBatch, Project


def outstanding_stage_acceptances(project):
    return AcceptanceBatch.objects.filter(
        project=project,
        company__isnull=True,
        is_final=False,
        status="ACCEPTED",
        effective_at__isnull=False,
    ).exclude(billing_request__status="COMPLETED")


@transaction.atomic
def sync_stage_invoice_status(actor, project_id):
    from .delivery import _transition

    project = Project.objects.select_for_update().get(pk=project_id)
    if project.flow_revision < 7 or project.status not in {"OPERATING", "STAGE_DELIVERED"}:
        return
    # Never allow an older phase invoice to undo an effective final acceptance.
    if AcceptanceBatch.objects.filter(
        project=project, is_final=True, status="ACCEPTED", effective_at__isnull=False
    ).exists():
        return
    accepted = list(
        AcceptanceBatch.objects.filter(
            project=project,
            company__isnull=True,
            is_final=False,
            status="ACCEPTED",
            effective_at__isnull=False,
        ).values_list("pk", flat=True)
    )
    if not accepted:
        return
    pending = list(outstanding_stage_acceptances(project).values_list("pk", flat=True))
    target = "STAGE_DELIVERED" if pending else "OPERATING"
    if target == project.status:
        return
    _transition(
        actor,
        project,
        target,
        "阶段验收通过，等待财务开票" if pending else "阶段验收关联开票全部完成，恢复进行中",
        {
            "trigger": "stage_invoice_lifecycle",
            "acceptance_ids": accepted,
            "pending_acceptance_ids": pending,
        },
    )
