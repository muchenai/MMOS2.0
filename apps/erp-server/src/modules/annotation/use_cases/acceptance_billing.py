"""Immutable billing handover and finance-only completion of V2 requests."""

import logging
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import business_permissions_enabled

from ..models.acceptance import AcceptanceBatch, AcceptanceEvent, AcceptanceStatus
from ..models.billing_requests import AcceptanceBillingRequest
from ..models.settlement import InvoiceAllocation, ReceiptAllocation
from .access import project_for_actor, visible_projects
from .billing_closure import sync_project_billing_closure
from .finance_projection import finance_read, require_search
from .project_read_authorization import ProjectReadAuthorization

logger = logging.getLogger(__name__)


def _allocated(batch):
    return InvoiceAllocation.objects.filter(batch=batch, invoice__status="ISSUED").aggregate(
        total=Sum("amount")
    )["total"] or Decimal("0.00")


def batch_finance_status(batch, request, *, amounts=None, adjustment_pending=None):
    if adjustment_pending is None:
        from ..models import QuotationAdjustment

        adjustment_pending = QuotationAdjustment.objects.filter(batch=batch, status="OPEN").exists()
    if amounts is None:
        invoiced = _allocated(batch)
        received = ReceiptAllocation.objects.filter(
            receivable__batch=batch,
            receivable__invoice_allocation__invoice__status="ISSUED",
            status="POSTED",
            receipt__status="POSTED",
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    else:
        invoiced, received = amounts
    invoice_status = (
        "PARTIAL"
        if request is None and invoiced
        else "NOT_APPLICABLE"
        if request is None
        else "COMPLETED"
        if request.status == "COMPLETED"
        else "PARTIAL"
        if invoiced
        else "PENDING"
    )
    if request is not None:
        target_amount = (
            request.current_target_amount
            if request.current_target_amount is not None
            else request.amount
        )
        if invoiced > target_amount:
            invoice_status = "ADJUSTMENT_PENDING"
    receipt_status = (
        "NOT_APPLICABLE"
        if not invoiced
        else "UNPAID"
        if not received
        else "PAID"
        if received >= invoiced
        else "PARTIAL"
    )
    return invoice_status, "ADJUSTMENT_PENDING" if adjustment_pending else receipt_status


def sync_billing_completion(batch):
    """Called with the project lock by finance ledger writes and by reads."""
    request = AcceptanceBillingRequest.objects.select_for_update().filter(batch=batch).first()
    if request is None:
        return request
    target_amount = (
        request.current_target_amount
        if request.current_target_amount is not None
        else request.amount
    )
    if target_amount == 0:
        _sync_group_finance_work(batch)
        sync_single_billing_work(request)
        return request
    completed = _allocated(batch) == target_amount
    target = "COMPLETED" if completed else "PENDING"
    if request.status != target:
        request.status = target
        request.completed_by = None
        request.completed_at = timezone.now() if completed else None
        request.save(update_fields=["status", "completed_by", "completed_at"])
    _sync_group_finance_work(batch)
    sync_single_billing_work(request)
    if request.status == "COMPLETED":
        from modules.hr import services as hr_services

        hr_services.terminate_project_recruitment_requests(project_id=batch.project_id)
    return request


def _sync_group_finance_work(batch):
    if batch.billing_application_members.exists():
        return
    from ..models.acceptance_groups import AcceptanceApprovalMember
    from .group_invoices import sync_group_invoice_work

    group_id = (
        AcceptanceApprovalMember.objects.filter(batch=batch)
        .values_list("group_id", flat=True)
        .first()
    )
    if group_id is not None:
        sync_group_invoice_work(group_id)


_UNFETCHED_ALLOCATION = object()


def single_billing_work_evidence(request, *, allocation=_UNFETCHED_ALLOCATION):
    """Same invoice facts as the group work item, for one acceptance."""
    from ..models.settlement import InvoiceAllocation
    from .acceptance_company import resolved_company_facts
    from .invoice_details import invoice_work_values

    customer, company_snapshot = resolved_company_facts(request)
    if allocation is _UNFETCHED_ALLOCATION:
        allocation = (
            InvoiceAllocation.objects.filter(batch_id=request.batch_id, invoice__status="ISSUED")
            .select_related("invoice")
            .first()
        )
    buyer = allocation or request
    return {
        "approval_group_id": None,
        "customer_id": request.customer_id,
        "total_amount": str(request.amount),
        "current_target_total_amount": str(
            request.current_target_amount
            if request.current_target_amount is not None
            else request.amount
        ),
        "member_count": 1,
        "members": [
            {
                **invoice_work_values(allocation.invoice if allocation else None),
                "company_id": customer.pk if customer else None,
                "company_snapshot": company_snapshot,
                "company_current_status": customer.status if customer else None,
                "billing_request_id": request.pk,
                "batch_id": request.batch_id,
                "project_id": request.project_id,
                "project_code": request.project_code,
                "project_name": request.project_name,
                "acceptance_no": request.acceptance_no,
                "amount": str(request.amount),
                "current_target_amount": str(
                    request.current_target_amount
                    if request.current_target_amount is not None
                    else request.amount
                ),
                "customer_name": request.customer_name,
                "customer_full_name": buyer.customer_full_name,
                "taxpayer_id": buyer.taxpayer_id,
                "invoice_project_name": buyer.invoice_project_name,
                "tax_classification_code": buyer.tax_classification_code,
                "payment_terms_days": allocation.invoice.company_snapshot.get("payment_terms_days")
                if allocation
                else getattr(customer, "payment_terms_days", None),
                "pm_name": request.pm_name,
                "status": request.status,
            }
        ],
    }


def sync_single_billing_work(request):
    """Synchronize a completed invoice or confirmed zero-amount disposition."""
    if request.batch.billing_application_members.exists():
        return None
    from ..models import ProjectWorkItem

    work = ProjectWorkItem.objects.filter(
        source_key=f"billing-request:{request.pk}:finance"
    ).first()
    if work is None or work.status == "RETIRED":
        return None
    target = "DONE" if request.status == "COMPLETED" else "OPEN"
    if work.status != target:
        work.status = target
        work.completed_at = timezone.now() if target == "DONE" else None
        work.evidence = single_billing_work_evidence(request)
        work.save(update_fields=["status", "completed_at", "evidence"])
        if target == "DONE":
            from .project_work_items import record_shared_completion

            allocation = (
                InvoiceAllocation.objects.filter(batch=request.batch, invoice__status="ISSUED")
                .select_related("invoice__actor")
                .order_by("-pk")
                .first()
            )
            record_shared_completion(
                work, request.completed_by or (allocation.invoice.actor if allocation else None)
            )
    else:
        evidence = single_billing_work_evidence(request)
        if work.evidence != evidence:
            work.evidence = evidence
            work.save(update_fields=["evidence"])
    return work


@transaction.atomic
def handoff_batch(actor, batch_id):
    pointer = get_object_or_404(AcceptanceBatch.objects.only("project_id"), pk=batch_id)
    project = project_for_actor(actor, pointer.project_id, lock=True)
    batch = get_object_or_404(
        AcceptanceBatch.objects.select_for_update(), pk=batch_id, project=project
    )
    if batch.workflow_version == 1 and batch.status == AcceptanceStatus.ACCEPTED:
        from .billing_applications import ensure_billing_snapshot

        return ensure_billing_snapshot(actor, batch)
    if batch.workflow_version != 2 or batch.status not in {
        AcceptanceStatus.PROCESSING,
        AcceptanceStatus.ACCEPTED,
    }:
        raise HttpError(409, "验收未进入财务交接")
    event = batch.events.filter(action="APPROVE").order_by("-id").first()
    if not event or not batch.approved_at or not batch.acceptance_no:
        raise HttpError(409, "验收审核事实不完整")
    if event.after.get("billing_application_required"):
        from .billing_applications import ensure_billing_snapshot

        return ensure_billing_snapshot(actor, batch)
    from .billing_applications import ensure_billing_snapshot

    request = ensure_billing_snapshot(actor, batch)
    if batch.billing_error_code:
        batch.billing_error_code = ""
        batch.save(update_fields=["billing_error_code"])
    if batch.status == AcceptanceStatus.PROCESSING:
        before = {"status": batch.status, "version": batch.version}
        batch.status = AcceptanceStatus.ACCEPTED
        batch.effective_at = timezone.now()
        batch.billing_error_code = ""
        batch.version += 1
        batch.save(
            update_fields=["status", "effective_at", "billing_error_code", "version", "updated_at"]
        )
        from .operations.recalculation import invalidate_acceptance_output

        invalidate_acceptance_output(batch, before["status"])
        AcceptanceEvent.objects.create(
            batch=batch,
            action="HANDOFF",
            before=before,
            after={
                "status": batch.status,
                "version": batch.version,
                "billing_request_id": request.pk,
            },
            recorded_by=actor,
        )
        if batch.is_final and project.status != "CLOSED":
            from .delivery import _transition

            _transition(
                actor, project, "CLOSED", "最终验收通过，项目结束", {"acceptance_id": batch.pk}
            )
    sync_project_billing_closure(actor, project.pk)
    return request


def try_handoff(actor, batch_id):
    try:
        handoff_batch(actor, batch_id)
    except Exception as exc:
        # Store only a safe category; exception text may contain sensitive data.
        from .acceptance_company import CompanySubjectConflict

        code = (
            "COMPANY_REVIEW_REQUIRED"
            if isinstance(exc, CompanySubjectConflict)
            else "HANDOFF_FAILED"
        )
        logger.warning("acceptance_handoff_failed batch_id=%s code=%s", batch_id, code)
        AcceptanceBatch.objects.filter(pk=batch_id).filter(
            Q(status=AcceptanceStatus.PROCESSING) | Q(status=AcceptanceStatus.ACCEPTED)
        ).update(billing_error_code=code)


def _read_billing_requests(
    actor, *, project_id=None, billing_request_id=None, offset=0, limit=50, search="", status=None
):
    authorization = ProjectReadAuthorization(actor)
    if not authorization.granular and not authorization.has_permission(
        actor, "annotation.view_settlement"
    ):
        raise PermissionDenied
    from .delivery import read_project_filter

    projects = visible_projects(actor, authorization=authorization).filter(
        read_project_filter(
            actor, "annotation.view_settlement_invoice", authorization=authorization
        )
    )
    from django.db.models import Exists, OuterRef

    from ..models import QuotationAdjustment

    rows = (
        AcceptanceBillingRequest.objects.filter(
            project__in=projects, batch__approval_group_member__isnull=True
        )
        .annotate(
            adjustment_pending=Exists(
                QuotationAdjustment.objects.filter(batch_id=OuterRef("batch_id"), status="OPEN")
            )
        )
        .select_related("batch", "project", "customer", "company")
    )
    if project_id is not None:
        rows = rows.filter(project_id=project_id)
    if billing_request_id is not None:
        rows = rows.filter(pk=billing_request_id)
    if search.strip():
        term = search.strip()
        rows = rows.filter(
            Q(project_code__icontains=term)
            | Q(project_name__icontains=term)
            | Q(customer_name__icontains=term)
            | Q(pm_name__icontains=term)
            | Q(acceptance_no__icontains=term)
        )
    summary = dict(
        rows.order_by().values("status").annotate(total=Count("pk")).values_list("status", "total")
    )
    summary["ALL"] = sum(summary.values())
    if status is not None:
        if status not in {"PENDING", "COMPLETED"}:
            raise HttpError(422, "开票事项状态不合法")
        rows = rows.filter(status=status)
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    count = rows.count()
    page = list(rows.order_by("-pk")[offset : offset + limit])
    from .acceptance_company import CompanyReadFacts

    company_facts = CompanyReadFacts(page)
    batch_ids = [row.batch_id for row in page]
    invoiced = dict(
        InvoiceAllocation.objects.filter(batch_id__in=batch_ids, invoice__status="ISSUED")
        .order_by()
        .values("batch_id")
        .annotate(total=Sum("amount"))
        .values_list("batch_id", "total")
    )
    received = dict(
        ReceiptAllocation.objects.filter(
            receivable__batch_id__in=batch_ids,
            receivable__invoice_allocation__invoice__status="ISSUED",
            status="POSTED",
            receipt__status="POSTED",
        )
        .order_by()
        .values("receivable__batch_id")
        .annotate(total=Sum("amount"))
        .values_list("receivable__batch_id", "total")
    )
    return {
        "count": count,
        "summary": summary,
        "items": [
            billing_request_out(
                row,
                actor,
                authorization=authorization,
                include_invoice_facts=billing_request_id is not None,
                company_facts=company_facts,
                amounts=(
                    invoiced.get(row.batch_id, Decimal("0.00")),
                    received.get(row.batch_id, Decimal("0.00")),
                ),
            )
            for row in page
        ],
    }


def billing_request_out(
    row, actor, *, authorization=None, amounts=None, include_invoice_facts=False, company_facts=None
):
    from .acceptance_company import resolved_company_facts
    from .settlement_access import operation_allowed

    company, _ = resolved_company_facts(row, facts=company_facts)
    invoice_status, receipt_status = batch_finance_status(
        row.batch, row, amounts=amounts, adjustment_pending=getattr(row, "adjustment_pending", None)
    )
    target_amount = (
        row.current_target_amount if row.current_target_amount is not None else row.amount
    )
    if target_amount == 0 and row.status == "COMPLETED":
        invoice_status = "NO_INVOICE_REQUIRED"
    granular = (
        authorization.granular if authorization is not None else business_permissions_enabled()
    )
    if granular and not operation_allowed(
        actor, row.project, "annotation.view_settlement_receipt", authorization=authorization
    ):
        receipt_status = "HIDDEN"
    return {
        "id": row.pk,
        "invoice_facts": single_billing_work_evidence(row)["members"][0]
        if include_invoice_facts
        else None,
        "batch_id": row.batch_id,
        "project_id": row.project_id,
        "customer_id": row.customer_id,
        "customer_name": row.customer_name,
        "customer_full_name": row.customer_full_name,
        "taxpayer_id": row.taxpayer_id,
        "invoice_project_name": row.invoice_project_name,
        "tax_classification_code": row.tax_classification_code,
        "payment_terms_days": company.payment_terms_days if company else None,
        "pm_name": row.pm_name,
        "project_code": row.project_code,
        "project_name": row.project_name,
        "acceptance_no": row.acceptance_no,
        "amount": row.amount,
        "current_target_amount": target_amount,
        "is_final": row.is_final,
        "period_start": row.period_start,
        "period_end": row.period_end,
        "approved_at": row.approved_at,
        "evidence_file_id": row.evidence_file_id,
        "status": row.status,
        "invoice_status": invoice_status,
        "receipt_status": receipt_status,
        "can_complete_zero": False,
        "created_at": row.created_at,
        "completed_at": row.completed_at,
    }


def _complete_zero_request(actor, row, *, project, reason):
    """Internal mutation on a locked request; callers authorize its locked project.

    Group callers discard the raw result. Only human entry points serialize a
    response, once, after all member mutations have succeeded.
    """
    target_amount = (
        row.current_target_amount if row.current_target_amount is not None else row.amount
    )
    if target_amount != 0 or row.status != "PENDING" or _allocated(row.batch_id) != 0:
        raise HttpError(409, "仅待处理的零金额事项可确认无需开票")
    row.status = "COMPLETED"
    row.completed_by = actor
    row.completed_at = timezone.now()
    row.save(update_fields=["status", "completed_by", "completed_at"])
    record_business_operation(
        actor=actor,
        action="acceptance.billing_zero_completed",
        object_type="acceptance_billing_request",
        object_id=row.pk,
        before={"status": "PENDING"},
        after={"status": "COMPLETED"},
        reason=reason,
    )
    sync_single_billing_work(row)
    sync_project_billing_closure(actor, project.pk)
    from modules.hr import services as hr_services

    hr_services.terminate_project_recruitment_requests(project_id=project.pk)
    return row


def _reopen_zero_request(actor, row, *, project, reason):
    """Reopen a ¥0 billing request when its mixed application's invoice is reversed."""
    locked = AcceptanceBillingRequest.objects.select_for_update().get(pk=row.pk)
    target_amount = (
        locked.current_target_amount if locked.current_target_amount is not None else locked.amount
    )
    if target_amount != 0 or locked.status != "COMPLETED" or _allocated(locked.batch_id) != 0:
        return locked
    locked.status = "PENDING"
    locked.completed_by = None
    locked.completed_at = None
    locked.save(update_fields=["status", "completed_by", "completed_at"])
    record_business_operation(
        actor=actor,
        action="acceptance.billing_zero_reopened",
        object_type="acceptance_billing_request",
        object_id=locked.pk,
        before={"status": "COMPLETED"},
        after={"status": "PENDING"},
        reason=reason,
    )
    sync_single_billing_work(locked)
    sync_project_billing_closure(actor, project.pk)
    return locked


@transaction.atomic
def complete_zero_request(actor, request_id, data):
    raise HttpError(409, "请通过 PMO 开票申请确认无需开票")


@finance_read("invoice")
def billing_requests(
    actor, *, project_id=None, billing_request_id=None, offset=0, limit=50, search="", status=None
):
    if search.strip():
        require_search(
            actor,
            "invoice",
            ("project_code", "project_name", "customer_name", "pm_name", "acceptance_no"),
            project_id=project_id,
        )
    if status is not None:
        require_search(actor, "invoice", ("status",), project_id=project_id)
    return _read_billing_requests(
        actor,
        project_id=project_id,
        billing_request_id=billing_request_id,
        offset=offset,
        limit=limit,
        search=search,
        status=status,
    )
