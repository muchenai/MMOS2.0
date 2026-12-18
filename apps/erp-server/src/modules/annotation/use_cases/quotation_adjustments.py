"""Live differences are projections; only evidenced cash handling consumes money."""

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import finance_authorization, require_finance_workspace
from modules.organization.services import lock_structure_mutation

from ..models import QuotationAdjustment, QuotationAdjustmentResolution
from ..models.settlement import InvoiceAllocation, ReceiptAllocation, SettlementReceipt
from ..quotation_amendment_schemas import QuotationAdjustmentResolve
from .access import check_url, project_for_actor
from .billing_closure import financial_status_allowed
from .quotation_amendment_queries import (
    capabilities,
    finance_visibility,
    require_permission,
    scope_allows,
)
from .quotation_cash import current_cash_by_receipt
from .quotation_finance_access import (
    can_resolve,
    finance_adjustment_out,
    resolution_access,
    transfer_access,
)
from .quotation_queries import quotation_authorization, quotation_project
from .quotations import fingerprint, lock_idempotency, serializable

ZERO = Decimal("0.00")


def outgoing_amount(receipt_id):
    return (
        QuotationAdjustmentResolution.objects.filter(receipt_id=receipt_id).aggregate(
            total=Sum("amount")
        )["total"]
        or ZERO
    )


def project_outgoing_amount(project_id):
    return (
        QuotationAdjustmentResolution.objects.filter(receipt__project_id=project_id).aggregate(
            total=Sum("amount")
        )["total"]
        or ZERO
    )


def adjustment_amounts(batch_ids):
    invoices = dict(
        InvoiceAllocation.objects.filter(batch_id__in=batch_ids, invoice__status="ISSUED")
        .values("batch_id")
        .annotate(total=Sum("amount"))
        .values_list("batch_id", "total")
    )
    received = dict(
        ReceiptAllocation.objects.filter(
            receivable__batch_id__in=batch_ids,
            status="POSTED",
            receipt__status="POSTED",
            receivable__invoice_allocation__invoice__status="ISSUED",
        )
        .values("receivable__batch_id")
        .annotate(total=Sum("amount"))
        .values_list("receivable__batch_id", "total")
    )
    return {pk: (invoices.get(pk, ZERO), received.get(pk, ZERO)) for pk in batch_ids}


def adjustment_out(actor, row, *, authorization=None, amounts=None, finance_context=None):
    authorization = authorization or quotation_authorization(actor)
    can_invoice, can_receipt = finance_visibility(authorization, row.project)
    invoice, received = (
        amounts if amounts is not None else adjustment_amounts([row.batch_id])[row.batch_id]
    )
    return dict(
        id=row.pk,
        project_id=row.project_id,
        amendment_id=row.amendment_id,
        batch_id=row.batch_id,
        version=row.version,
        status=row.status,
        target_amount=row.target_amount,
        invoiced_amount=invoice if can_invoice else None,
        received_amount=received if can_receipt else None,
        invoice_difference=row.target_amount - invoice if can_invoice else None,
        receipt_difference=row.target_amount - received if can_receipt else None,
        can_resolve=row.status == "OPEN"
        and financial_status_allowed(row.project)
        and scope_allows(authorization, "resolve_quotation_adjustment", row.project)
        and can_resolve(actor, row.project, context=finance_context),
        resolutions=[
            {
                key: getattr(item, key)
                for key in (
                    "id",
                    "method",
                    "amount",
                    "receipt_id",
                    "target_receipt_id",
                    "evidence_url",
                    "reference",
                    "reason",
                    "actor_id",
                    "created_at",
                )
            }
            for item in row.resolutions.all()
            if can_receipt
        ],
    )


def quotation_adjustments(actor, project_id, *, offset=0, limit=50):
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    project = quotation_project(actor, project_id)
    authorization = quotation_authorization(actor)
    if not capabilities(actor, project, authorization=authorization)["can_view_adjustments"]:
        raise PermissionDenied
    rows = (
        QuotationAdjustment.objects.filter(project=project)
        .select_related("project")
        .prefetch_related("resolutions")
        .order_by("-pk")
    )
    count = rows.count()
    page = list(rows[offset : offset + limit])
    totals = adjustment_amounts([row.batch_id for row in page])
    finance_context = finance_authorization(actor)
    return dict(
        count=count,
        items=[
            adjustment_out(
                actor,
                row,
                authorization=authorization,
                amounts=totals[row.batch_id],
                finance_context=finance_context,
            )
            for row in page
        ],
    )


@transaction.atomic
def quotation_adjustment_resolution_context(actor, adjustment_id, *, search="", offset=0, limit=50):
    require_finance_workspace(actor)
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    lock_structure_mutation()
    pointer = get_object_or_404(QuotationAdjustment, pk=adjustment_id)
    project = quotation_project(actor, pointer.project_id, lock=True)
    require_permission(actor, project, "resolve_quotation_adjustment")
    row = (
        QuotationAdjustment.objects.select_for_update()
        .select_related("project")
        .get(pk=adjustment_id)
    )
    finance_context = require_finance_workspace(actor)
    field_access = resolution_access(actor, project, context=finance_context)
    from .access import visible_projects
    from .billing_closure import financial_status_filter
    from .project_read_authorization import ProjectReadAuthorization
    from .settlement_access import operation_allowed, operation_rows
    from .settlements import _unallocated

    authorization = ProjectReadAuthorization(actor)
    projects = (
        visible_projects(actor, authorization=authorization)
        .filter(financial_status_filter(), customer_id=project.customer_id)
        .exclude(pk=project.pk)
    )
    for code in ("annotation.create_settlement_receipt", "annotation.allocate_settlement_receipt"):
        try:
            projects = operation_rows(actor, projects, code, "pm_id", authorization=authorization)
        except PermissionDenied:
            projects = projects.none()
    transferable = []
    for target in projects:
        try:
            transfer_access(actor, target, context=finance_context)
            transferable.append(target.pk)
        except PermissionDenied:
            continue
    projects = (
        projects.filter(pk__in=transferable)
        if field_access["resolution_target_project"]["read"] == "full"
        else projects.none()
    )
    if search.strip():
        from django.db.models import Q

        projects = projects.filter(
            Q(project_name__icontains=search.strip()) | Q(project_code__icontains=search.strip())
        )
    receipts = (
        SettlementReceipt.objects.filter(
            project=project, status="POSTED", allocations__receivable__batch_id=row.batch_id
        )
        .distinct()
        .order_by("pk")
    )
    cash = current_cash_by_receipt(project.pk, row.batch_id)
    return dict(
        adjustment=finance_adjustment_out(
            adjustment_out(actor, row, finance_context=finance_context), field_access
        ),
        field_access=field_access,
        available_methods=["RECONCILE"]
        + (
            (["REFUND"] if _can_create_refund(actor) else [])
            + (
                ["TRANSFER_ADVANCE"]
                if field_access["resolution_target_project"]["editable"] and transferable
                else []
            )
            if field_access["resolution_receipt"]["editable"]
            and operation_allowed(
                actor,
                project,
                "annotation.allocate_settlement_receipt",
                authorization=authorization,
            )
            else []
        ),
        max_outgoing_amount=max(sum(cash.values(), ZERO) - row.target_amount, ZERO),
        receipt_count=receipts.count(),
        receipts=[
            dict(
                id=item.pk if field_access["resolution_receipt"]["read"] == "full" else None,
                field_access=field_access,
                reference=item.reference,
                amount=item.amount,
                available_amount=min(_unallocated(item), cash.get(item.pk, ZERO)),
            )
            for item in receipts[offset : offset + limit]
        ],
        transfer_project_count=projects.count(),
        transfer_projects=list(
            projects.order_by("project_code").values("project_code", "project_name", id=F("pk"))[
                offset : offset + limit
            ]
        ),
    )


@transaction.atomic
def quotation_adjustment_resolve(actor, adjustment_id, data):
    require_finance_workspace(actor)
    lock_structure_mutation()
    from .operations.cash_balance import lock_cash_book

    lock_cash_book()
    payload = validated(QuotationAdjustmentResolve, data)
    if payload["business_date"] is not None and payload["method"] != "REFUND":
        raise HttpError(422, "仅真实退款填写实际资金日期")
    pointer = get_object_or_404(QuotationAdjustment, pk=adjustment_id)
    # Cross-project transfers lock both projects in the same ascending order.
    target_id = payload["target_project_id"]
    projects = {
        pk: project_for_actor(actor, pk, lock=True)
        for pk in sorted({pointer.project_id} | ({target_id} if target_id else set()))
    }
    project = projects[pointer.project_id]
    quotation_project(actor, project.pk)
    require_permission(actor, project, "resolve_quotation_adjustment")
    lock_idempotency(actor, payload["idempotency_key"], "adjustment")
    digest = fingerprint({"adjustment_id": adjustment_id, **payload})
    previous = QuotationAdjustmentResolution.objects.filter(
        actor=actor, idempotency_key=payload["idempotency_key"]
    ).first()
    row = (
        QuotationAdjustment.objects.select_for_update()
        .select_related("project")
        .get(pk=adjustment_id)
    )
    finance_context = require_finance_workspace(actor)
    field_access = resolution_access(actor, project, data=payload, context=finance_context)
    if target_id:
        transfer_access(actor, projects[target_id], context=finance_context)
    if previous:
        if previous.request_hash != digest:
            raise HttpError(409, "幂等键已用于其他处理")
        return finance_adjustment_out(
            adjustment_out(actor, row, finance_context=finance_context), field_access
        )
    if not financial_status_allowed(project):
        raise HttpError(409, "当前项目不允许处理财务差额")
    if row.status != "OPEN" or row.version != payload["version"]:
        raise HttpError(409, "差额已更新，请刷新")
    check_url(payload["evidence_url"])
    if QuotationAdjustmentResolution.objects.filter(reference=payload["reference"]).exists():
        raise HttpError(409, "处理凭证流水号已登记")
    invoice, received = adjustment_amounts([row.batch_id])[row.batch_id]
    cash = current_cash_by_receipt(project.pk, row.batch_id)
    cash_basis = sum(cash.values(), ZERO)
    from .settlements import _unallocated

    receipt = None
    target_receipt = None
    if payload["method"] == "RECONCILE":
        if payload["amount"] != 0 or payload["receipt_id"] or target_id:
            raise HttpError(422, "核对完成不登记资金金额")
        if invoice != row.target_amount or received != row.target_amount:
            raise HttpError(409, "请先通过原财务流程完成票款更正及分配，目标与实际票款仍不一致")
        if any(
            _unallocated(item) != 0
            for item in SettlementReceipt.objects.filter(project=project, status="POSTED")
        ):
            raise HttpError(409, "仍有未分配到账款，须完成分配或登记真实退款/转预收")
        row.status = "RESOLVED"
    else:
        from .settlement_access import require_operation

        require_operation(actor, project, "annotation.allocate_settlement_receipt")
        if not payload["receipt_id"] or payload["amount"] <= 0:
            raise HttpError(422, "实际资金处理须指定收款及正金额")
        receipt = get_object_or_404(
            SettlementReceipt.objects.select_for_update(),
            pk=payload["receipt_id"],
            project=project,
            status="POSTED",
        )
        if not ReceiptAllocation.objects.filter(
            receipt=receipt, receivable__batch_id=row.batch_id
        ).exists():
            raise HttpError(409, "收款与本验收批次无关联")
        excess = max(cash_basis - row.target_amount, ZERO)
        if payload["amount"] > min(excess, cash.get(receipt.pk, ZERO), _unallocated(receipt)):
            raise HttpError(409, "处理金额超过多收差额或未分配余额；请先冲销对应分配")
        if payload["method"] == "TRANSFER_ADVANCE":
            if not target_id or target_id == project.pk:
                raise HttpError(422, "转预收必须选择另一个同客户项目")
            target = projects[target_id]
            if target.customer_id != project.customer_id or not financial_status_allowed(target):
                raise HttpError(409, "转入项目须同客户且未终止")
            require_operation(actor, target, "annotation.create_settlement_receipt")
            require_operation(actor, target, "annotation.allocate_settlement_receipt")
            target_receipt = SettlementReceipt.objects.create(
                project=target,
                amount=payload["amount"],
                actor=actor,
                evidence_url=payload["evidence_url"],
                reason=payload["reason"],
                received_on=timezone.localdate(),
                reference="INTERNAL:" + digest,
                idempotency_key="quotation-transfer:"
                + str(row.pk)
                + ":"
                + payload["idempotency_key"][:80],
                request_hash=digest,
                source_kind="INTERNAL_TRANSFER",
            )
        elif target_id:
            raise HttpError(422, "退款不可指定转入项目")
        receipt.version += 1
        receipt.save(update_fields=["version"])
    cash_entry_id = None
    if payload["method"] == "REFUND":
        from .operations.cash_adjustments import quotation_refund_cash

        cash_entry_id = quotation_refund_cash(actor, receipt, payload, digest)
    resolution = QuotationAdjustmentResolution.objects.create(
        adjustment=row,
        method=payload["method"],
        amount=payload["amount"],
        receipt=receipt,
        target_receipt=target_receipt,
        evidence_url=payload["evidence_url"],
        reference=payload["reference"],
        reason=payload["reason"],
        actor=actor,
        idempotency_key=payload["idempotency_key"],
        request_hash=digest,
        facts=serializable(
            dict(
                cash_entry_id=cash_entry_id,
                invoiced_amount=invoice,
                received_amount=received,
                target_amount=row.target_amount,
                cash_basis=cash_basis,
                source_cash_basis=cash.get(receipt.pk) if receipt else None,
            )
        ),
    )
    if target_receipt and receipt.cash_entry_id:
        # The advance consumes released income without creating another bank movement.
        from ..models.cash_journal import CashJournalEntry
        from .finance_projection import require_payload
        from .operations.cash_commands import _revision
        from .operations.cash_queries import _authorize

        _authorize(actor, write=True, operation="allocate")
        require_payload(actor, "cash", {"amount": resolution.amount})
        original = CashJournalEntry.objects.select_for_update().get(pk=receipt.cash_entry_id)
        if original.status != "ACTIVE" or original.inclusion_state != "POSTED":
            raise HttpError(409, "原资金流水尚未核实，不能转预收")
        original.allocations.create(
            amount=resolution.amount,
            category="TRANSFER_ADVANCE",
            object_key=f"quotation-resolution/{resolution.pk}",
        )
        before = {"version": original.version, "status": original.status}
        original.version += 1
        original.save(update_fields=["version", "updated_at"])
        _revision(original, actor, "allocated", before=before, reason=resolution.reason)
    row.version += 1
    row.save(update_fields=["version", "status"])
    record_business_operation(
        actor=actor,
        action="quotation_adjustment.resolve",
        object_type="quotation_adjustment",
        object_id=row.pk,
        before={},
        after={
            "resolution_id": resolution.pk,
            "method": resolution.method,
            "amount": str(resolution.amount),
            "target_receipt_id": resolution.target_receipt_id,
        },
        reason=payload["reason"],
    )
    from .acceptance_billing import sync_billing_completion

    sync_billing_completion(row.batch)
    from .billing_closure import sync_project_billing_closure

    sync_project_billing_closure(actor, row.project_id)
    return finance_adjustment_out(
        adjustment_out(actor, row, finance_context=finance_context), field_access
    )


def _can_create_refund(actor):
    from ..use_cases.finance_projection import FinanceProjection
    from .operations.cash_queries import _authorize

    try:
        _authorize(actor, write=True, operation="create")
        fields = FinanceProjection(actor).access("cash")
        return all(
            fields[k]["editable"]
            for k in ("business_date", "payer", "summary", "expense", "evidence_reference")
        )
    except PermissionDenied:
        return False
