"""Refresh authorized page facts without rewriting persisted work-item evidence."""

from collections import defaultdict

from django.db.models import Q

from ..models import AcceptanceBillingRequest
from ..models.acceptance_groups import AcceptanceGroupHandoff
from ..models.settlement import InvoiceAllocation


def invoice_todo_evidence(page):
    from ..models import BillingApplication
    from .acceptance_billing import single_billing_work_evidence
    from .acceptance_group_handoff import group_work_evidence
    from .billing_applications import application_work_evidence

    applications = {
        app.finance_work_item_id: application_work_evidence(app)
        for app in BillingApplication.objects.filter(
            finance_work_item_id__in=[
                row.pk for row in page if row.kind == "BILLING_APPLICATION_FINANCE"
            ]
        )
    }
    groups = {
        handoff.finance_work_item_id: handoff.group
        for handoff in AcceptanceGroupHandoff.objects.filter(
            finance_work_item_id__in=[
                row.pk for row in page if row.kind == "ACCEPTANCE_GROUP_FINANCE"
            ]
        ).select_related("group")
    }
    singles = {}
    for row in page:
        if row.kind != "ACCEPTANCE_BILLING_FINANCE":
            continue
        identifier = row.source_key.removeprefix("billing-request:").removesuffix(":finance")
        if identifier.isdecimal():
            singles[row.pk] = int(identifier)
    if not groups and not singles:
        return applications
    requests = list(
        AcceptanceBillingRequest.objects.filter(
            Q(batch__approval_group_member__group_id__in=[group.pk for group in groups.values()])
            | Q(pk__in=singles.values())
        )
        .select_related("customer", "company", "batch__approval_group_member")
        .order_by("batch_id")
    )
    confirmed = {
        allocation.batch_id: allocation
        for allocation in InvoiceAllocation.objects.filter(
            batch_id__in=[request.batch_id for request in requests], invoice__status="ISSUED"
        ).select_related("invoice")
    }
    by_group = defaultdict(list)
    by_id = {}
    for request in requests:
        member = getattr(request.batch, "approval_group_member", None)
        if member is not None:
            by_group[member.group_id].append(request)
        by_id[request.pk] = request
    evidence = {
        work_id: group_work_evidence(group, requests=by_group[group.pk], confirmed=confirmed)
        for work_id, group in groups.items()
    }
    for work_id, request_id in singles.items():
        request = by_id.get(request_id)
        if request is not None:
            evidence[work_id] = single_billing_work_evidence(
                request, allocation=confirmed.get(request.batch_id)
            )
    return evidence | applications
