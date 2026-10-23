"""V2 closure from accepted batches and invoicing; never use receipts as a gate."""

from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum

from ..models import AcceptanceBatch, AcceptanceBillingRequest, Project
from ..models.settlement import InvoiceAllocation


def financial_status_allowed(project):
    from .settlements import FINANCIAL_PROJECT_STATUSES

    return (
        project.status in FINANCIAL_PROJECT_STATUSES
        or (project.flow_revision >= 7 and project.status in {"STAGE_DELIVERED", "FINAL_DELIVERED"})
        or (project.status == "CLOSED" and project.commercial_workflow_version == 2)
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
    )


@transaction.atomic
def sync_project_billing_closure(actor, project_id):
    """Write commands call this while holding the project lock; reads never close projects."""
    from .delivery import _transition

    project = Project.objects.select_for_update().get(pk=project_id)
    if project.flow_revision >= 7 or project.is_legacy or project.commercial_workflow_version != 2:
        return
    if project.status not in {"DELIVERY_COMPLETED", "CLOSED"}:
        return
    batches = list(AcceptanceBatch.objects.filter(project=project).exclude(status="VOIDED"))
    finals = [b for b in batches if b.is_final and b.status == "ACCEPTED" and b.effective_at]
    if len(finals) != 1:
        return
    requests = {r.batch_id: r for r in AcceptanceBillingRequest.objects.filter(project=project)}
    invoiced = dict(
        InvoiceAllocation.objects.filter(batch__project=project, invoice__status="ISSUED")
        .values("batch_id")
        .annotate(total=Sum("amount"))
        .values_list("batch_id", "total")
    )
    complete = True
    for batch in batches:
        request = requests.get(batch.pk)
        if (
            batch.workflow_version != 2
            or batch.status != "ACCEPTED"
            or not batch.effective_at
            or request is None
            or request.status != "COMPLETED"
        ):
            complete = False
            break
        target = (
            request.current_target_amount
            if request.current_target_amount is not None
            else request.amount
        )
        if invoiced.get(batch.pk, Decimal("0.00")) != target or (
            target == 0 and (not request.completed_by_id or not request.completed_at)
        ):
            complete = False
            break
    target_status = "CLOSED" if complete else "DELIVERY_COMPLETED"
    if project.status == target_status:
        return
    _transition(
        actor,
        project,
        target_status,
        "最终验收及全部有效批次开票完成，项目结束" if complete else "开票条件不再满足，恢复待开票",
        {
            "trigger": "billing_completion",
            "final_acceptance_id": finals[0].pk,
            "acceptance_ids": [batch.pk for batch in batches],
        },
    )
