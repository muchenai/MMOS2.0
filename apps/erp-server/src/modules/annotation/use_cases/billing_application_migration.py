"""Reviewable legacy handoff conversion; no edits to approvals, invoices or allocations."""

from django.db import transaction
from ninja.errors import HttpError

from ..models import AcceptanceApprovalGroup, AcceptanceBatch, AcceptanceEvent, BillingApplication
from .acceptance_billing import _allocated, handoff_batch
from .acceptance_company import resolved_company_facts
from .access import project_for_actor
from .billing_applications import (
    MANAGE,
    _retire_legacy_work,
    billing_application_create,
    billing_company_matches,
    current_target,
    legacy_confirmation_source,
)
from .settlement_access import require_operation


def reconcile_billing_applications(actor, *, apply=False):
    groups = AcceptanceApprovalGroup.objects.filter(billing_application__isnull=True).order_by("pk")
    report = {"apply": apply, "groups": [], "singles": []}
    for group in groups:
        batches = list(
            AcceptanceBatch.objects.filter(approval_group_member__group=group).order_by("pk")
        )
        item = _describe(
            batches,
            legacy_group_id=group.pk,
            explicit_group=not group.idempotency_key.startswith("single:"),
        )
        report["groups"].append(item)
        if apply and item["disposition"] == "READY":
            _convert(actor, batches, item, group=group)
        elif apply and item["disposition"] in {"WAIT_PMO", "MANUAL_REMAINDER"}:
            _prepare_for_pmo(actor, batches)
    singles = AcceptanceBatch.objects.filter(
        status__in=["ACCEPTED", "PROCESSING"],
        approval_group_member__isnull=True,
        billing_application_members__isnull=True,
    ).order_by("pk")
    for batch in singles:
        item = _describe([batch])
        report["singles"].append(item)
        if apply and item["disposition"] in {"WAIT_PMO", "MANUAL_REMAINDER"}:
            _prepare_for_pmo(actor, [batch])
    return report


def _describe(batches, *, legacy_group_id=None, explicit_group=False):
    issued_values = {batch.pk: _allocated(batch) for batch in batches}
    issued = {pk: str(amount) for pk, amount in issued_values.items()}
    targets = {
        batch.pk: current_target(batch.billing_request)
        if hasattr(batch, "billing_request")
        else batch.amount
        for batch in batches
    }
    complete = all(
        issued_values[batch.pk] == targets[batch.pk]
        if targets[batch.pk] > 0
        else getattr(getattr(batch, "billing_request", None), "status", None) == "COMPLETED"
        for batch in batches
    )
    reserved = any(
        batch.billing_application_members.filter(active=True).exists() for batch in batches
    )
    needs_review = not _reviewed_company_ready(batches, legacy_group_id=legacy_group_id) or any(
        batch.workflow_version == 1 and legacy_confirmation_source(batch) is None
        for batch in batches
    )
    return {
        "legacy_group_id": legacy_group_id,
        "batch_ids": [batch.pk for batch in batches],
        "issued_amounts": issued,
        "disposition": "ALREADY_RESERVED"
        if reserved
        else "KEEP_INVOICED"
        if complete
        else "REVIEW_REQUIRED"
        if needs_review
        else "MANUAL_REMAINDER"
        if any(issued_values.values())
        else "READY"
        if explicit_group
        else "WAIT_PMO",
        "application_id": None,
    }


def _reviewed_company_ready(batches, *, legacy_group_id=None):
    company_ids = set()
    for batch in batches:
        company, snapshot = resolved_company_facts(batch)
        if (
            company is None
            or company.status != "ACTIVE"
            or snapshot.get("company_id") != company.pk
            or snapshot.get("customer_id") != company.customer_id
            or batch.project.company_id != company.pk
            or batch.project.customer_id != company.customer_id
        ):
            return False
        company_ids.add(company.pk)
        request = getattr(batch, "billing_request", None)
        if request is not None and not billing_company_matches(request, company):
            return False
    if len(company_ids) != 1:
        return False
    if legacy_group_id is not None:
        group = AcceptanceApprovalGroup.objects.get(pk=legacy_group_id)
        company, snapshot = resolved_company_facts(group)
        if (
            company is None
            or company.pk not in company_ids
            or snapshot.get("company_id") != company.pk
            or snapshot.get("customer_id") != company.customer_id
        ):
            return False
    return True


@transaction.atomic
def _prepare_for_pmo(actor, batches):
    if actor is None:
        raise HttpError(422, "执行迁移必须指定具有 PMO 安排权限的操作人")
    for project_id in sorted({batch.project_id for batch in batches}):
        require_operation(actor, project_for_actor(actor, project_id, lock=True), MANAGE)
    for batch in batches:
        handoff_batch(actor, batch.pk)
        if not batch.events.filter(action="BILLING_WAIT_PMO").exists():
            AcceptanceEvent.objects.create(
                batch=batch,
                recorded_by=actor,
                action="BILLING_WAIT_PMO",
                reason="历史单笔验收转待 PMO 安排",
                after={"billing_application_required": True},
            )
    _retire_legacy_work([batch.pk for batch in batches])


@transaction.atomic
def _convert(actor, batches, item, *, group=None):
    if actor is None:
        raise HttpError(422, "执行迁移必须指定具有 PMO 安排权限的操作人")
    # Legacy groups keep their exact membership. Partial invoices are explicitly
    # reported for PMO review; normal creation safely snapshots only the remainder.
    for batch in batches:
        handoff_batch(actor, batch.pk)
        batch.refresh_from_db()
    value = billing_application_create(
        actor,
        {
            "items": [{"acceptance_id": batch.pk, "version": batch.version} for batch in batches],
            "idempotency_key": f"legacy-group:{group.pk}"
            if group
            else f"legacy-single:{batches[0].pk}",
            "reason": "迁移历史未开票安排，保留原审批事实",
        },
    )
    if group:
        BillingApplication.objects.filter(pk=value["id"]).update(legacy_group=group)
    item["application_id"] = value["id"]
