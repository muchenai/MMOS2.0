"""Project-serialized settlement ledger commands and permission-scoped queries."""

import hashlib
import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import DecimalField, Exists, F, OuterRef, Prefetch, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    business_permissions_enabled,
    require_finance_workspace,
    user_display_names,
)
from modules.organization.services import lock_structure_mutation

from ..models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from ..project_status import ProjectStatus
from ..settlement_schemas import (
    SettlementAllocate,
    SettlementReverse,
)
from .access import check_url, project_for_actor, visible_projects
from .billing_closure import financial_status_allowed, sync_project_billing_closure
from .finance_projection import FinanceProjection, finance_read, require_payload, require_search
from .invoice_details import invoice_detail_lines, invoice_read_facts
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_allowed, operation_rows, require_operation

ZERO = Decimal("0.00")
FINANCIAL_PROJECT_STATUSES = {
    ProjectStatus.QUOTING,
    ProjectStatus.ESTABLISHED,
    ProjectStatus.OPERATING,
    ProjectStatus.PAUSED,
    ProjectStatus.DELIVERY_COMPLETED,
    ProjectStatus.ACCEPTING,
    ProjectStatus.SETTLING,
}


def _sum(rows):
    return rows.aggregate(total=Sum("amount"))["total"] or ZERO


def _actor(actor):
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    return actor


def _project(actor, project_id, permission_code):
    lock_structure_mutation()
    project = project_for_actor(actor, project_id, lock=True)
    require_operation(actor, project, permission_code)
    if not financial_status_allowed(project):
        raise HttpError(409, "仅报价、已立项、执行、最终验收或结算中的项目可登记或更正财务记录")
    return project


def _version(row, version):
    if row.version != version or row.status == "REVERSED":
        raise HttpError(409, "记录已变更或冲销，请刷新后重试")


def _audit(actor, row, action, reason=""):
    if isinstance(row, SettlementInvoice) and (row.group_id or row.billing_application_id):
        for project_id in sorted(
            set(
                (row.group if row.group_id else row.billing_application).members.values_list(
                    "batch__project_id", flat=True
                )
            )
        ):
            record_business_operation(
                actor=actor,
                action=action,
                object_type="project",
                object_id=project_id,
                before={},
                after={
                    "record_id": row.pk,
                    "record_type": type(row).__name__,
                    "version": row.version,
                    "status": row.status,
                    "evidence": {
                        "group_id": row.group_id,
                        "billing_application_id": row.billing_application_id,
                    },
                },
                reason=reason,
            )
        return
    record_business_operation(
        actor=actor,
        action=action,
        object_type="project",
        object_id=row.project_id,
        before={},
        after={
            "record_id": row.pk,
            "record_type": type(row).__name__,
            "version": row.version,
            "status": row.status,
        },
        reason=reason,
    )


def _hash(data):
    return hashlib.sha256(json.dumps(data, default=str, sort_keys=True).encode()).hexdigest()


def _replay(model, actor, data):
    row = model.objects.filter(actor=actor, idempotency_key=data["idempotency_key"]).first()
    if row and row.request_hash != _hash(data):
        raise HttpError(409, "幂等键已用于其他内容")
    return row


def _received(receivable):
    return _sum(receivable.receipt_allocations.filter(status="POSTED", receipt__status="POSTED"))


def _unallocated(receipt):
    from .quotation_adjustments import outgoing_amount

    return (
        receipt.amount
        - _sum(receipt.allocations.filter(status="POSTED"))
        - outgoing_amount(receipt.pk)
    )


def _document(row):
    return {
        name: getattr(row, name)
        for name in (
            "id",
            "project_id",
            "status",
            "version",
            "evidence_url",
            "reason",
            "reversal_evidence_url",
        )
    } | {
        "amount": str(row.amount),
        "currency": "CNY",
        "project_name": row.project.project_name
        if row.project_id
        else (
            f"{row.billing_application.customer.customer_name}"
            f" · 开票申请 #{row.billing_application_id}"
        )
        if row.billing_application_id
        else f"{row.group.customer.customer_name} · 验收组 #{row.group_id}",
    }


def _editable(actor, row, permission_code, *, authorization=None):
    return financial_status_allowed(row.project) and operation_allowed(
        actor, row.project, permission_code, authorization=authorization
    )


def _invoice_out(
    actor, row, *, authorization=None, lines=None, paid=None, names=None, company_facts=None
):
    from .company_history import historical_company_display
    from .group_invoices import can_reverse_group_invoice

    company_id, company_snapshot = historical_company_display(row, facts=company_facts)

    authorization = authorization or ProjectReadAuthorization(actor)
    if lines is None:
        lines = list(invoice_detail_lines().filter(invoice=row))
    if paid is None:
        paid = any(line.detail_received_amount > ZERO for line in lines)
    return _document(row) | {
        "company_id": company_id,
        "company_snapshot": company_snapshot,
        "group_id": row.group_id,
        "billing_application_id": row.billing_application_id,
        "invoice_no": row.invoice_no,
        "issued_on": row.issued_on,
        "invoice_file_id": row.invoice_file_id,
        "invoice_file_name": row.invoice_file.original_name if row.invoice_file_id else "",
        "invoice_type": row.invoice_type,
        "invoice_serial_number": row.invoice_serial_number,
        "quantity": str(row.quantity) if row.quantity is not None else None,
        "unit_price": str(row.unit_price) if row.unit_price is not None else None,
        "unit_price_source": row.unit_price_source,
        "is_tax_inclusive": row.is_tax_inclusive if row.is_tax_inclusive_verified else None,
        "tax_rate": str(row.tax_rate) if row.tax_rate is not None else None,
        "net_amount": str(row.net_amount) if row.net_amount is not None else None,
        "tax_amount": str(row.tax_amount) if row.tax_amount is not None else None,
        "confirmed_at": row.confirmed_at,
        "can_record_receipt": row.status == "ISSUED"
        and authorization.scopes.get("annotation.view_cash_journal") == "all"
        and (
            all(
                authorization.scopes.get(code) == "all"
                for code in ("annotation.create_cash_entry", "annotation.allocate_cash_entry")
            )
            if authorization.granular
            else authorization.scopes.get("annotation.manage_cash_journal") == "all"
        )
        and bool(lines)
        and all(
            operation_allowed(actor, line.batch.project, code, authorization=authorization)
            for line in lines
            for code in (
                "annotation.view_settlement_receivable",
                "annotation.create_settlement_receipt",
                "annotation.allocate_settlement_receipt",
            )
        ),
        "can_reverse": row.status == "ISSUED"
        and not paid
        and (
            can_reverse_group_invoice(actor, row, authorization=authorization)
            if row.group_id or row.billing_application_id
            else _editable(
                actor, row, "annotation.reverse_settlement_invoice", authorization=authorization
            )
        ),
        **invoice_read_facts(actor, row, lines, authorization, names=names),
    }


def _receipt_lines():
    # A grouped invoice must be fully unpaid before reversal, including its unchanged batches.
    adjusted = InvoiceAllocation.objects.filter(
        invoice_id=OuterRef("receivable__invoice_allocation__invoice_id"),
        batch__quotationadjustment__status="OPEN",
    )
    return (
        ReceiptAllocation.objects.select_related(
            "receivable__batch", "receivable__invoice_allocation__invoice"
        )
        .annotate(invoice_adjustment_open=Exists(adjusted))
        .order_by("pk")
    )


def _receipt_out(actor, row, *, authorization=None, lines=None, unallocated=None):
    authorization = authorization or ProjectReadAuthorization(actor)
    posted = row.status == "POSTED"
    if lines is None:
        lines = list(_receipt_lines().filter(receipt=row))
    bank_reversible = (
        row.cash_entry_id is not None
        and row.cash_entry.bank_account_id is not None
        and row.cash_entry.status == "ACTIVE"
        and row.cash_entry.inclusion_state == "POSTED"
        and authorization.scopes.get("annotation.view_cash_journal") == "all"
        and authorization.scopes.get(
            "annotation.allocate_cash_entry"
            if authorization.granular
            else "annotation.manage_cash_journal"
        )
        == "all"
        and all(
            operation_allowed(actor, row.project, code, authorization=authorization)
            for code in (
                "annotation.view_settlement_invoice",
                "annotation.view_settlement_receivable",
                "annotation.create_settlement_receipt",
                "annotation.allocate_settlement_receipt",
            )
        )
    )
    internal_reversible = (
        row.source_kind == "INTERNAL_TRANSFER"
        and row.cash_entry_id is None
        and operation_allowed(
            actor, row.project, "annotation.view_settlement_receivable", authorization=authorization
        )
    )
    reversible = (
        posted
        and _editable(
            actor, row, "annotation.reverse_settlement_allocation", authorization=authorization
        )
        and (bank_reversible or internal_reversible)
    )
    remaining = (_unallocated(row) if posted else ZERO) if unallocated is None else unallocated
    return _document(row) | {
        "cash_entry_id": row.cash_entry_id,
        "cash_amount": str(row.cash_entry.income)
        if row.cash_entry_id and authorization.scopes.get("annotation.view_cash_journal") == "all"
        else None,
        "reference": row.reference,
        "source_kind": row.source_kind,
        "received_on": row.received_on,
        "unallocated_amount": str(remaining),
        "can_allocate": (
            posted
            and row.source_kind == "INTERNAL_TRANSFER"
            and row.cash_entry_id is None
            and remaining > ZERO
            and _editable(
                actor, row, "annotation.allocate_settlement_receipt", authorization=authorization
            )
            and operation_allowed(
                actor,
                row.project,
                "annotation.view_settlement_receivable",
                authorization=authorization,
            )
        ),
        "can_reverse": False,
        "allocations": [
            {
                "id": line.pk,
                "receivable_id": line.receivable_id,
                "batch_title": line.receivable.batch.title,
                "invoice_no": line.receivable.invoice_allocation.invoice.invoice_no,
                "amount": str(line.amount),
                "status": line.status,
                "version": line.version,
                "reason": line.reason,
                "evidence_url": line.evidence_url,
                "can_reverse": reversible
                and line.status == "POSTED"
                and line.invoice_adjustment_open,
            }
            for line in lines
        ],
    }


def _receivable_out(row):
    received = row.paid_amount if hasattr(row, "paid_amount") else _received(row)
    outstanding = row.amount - received
    overdue = outstanding if row.due_date and row.due_date < timezone.localdate() else ZERO
    return {
        "id": row.pk,
        "project_id": row.project_id,
        "project_name": row.project.project_name,
        "batch_id": row.batch_id,
        "batch_title": row.batch.title,
        "invoice_id": row.invoice_allocation.invoice_id,
        "invoice_no": row.invoice_allocation.invoice.invoice_no,
        "currency": "CNY",
        "amount": str(row.amount),
        "due_date": row.due_date,
        "received_amount": str(received),
        "outstanding_amount": str(outstanding),
        "overdue_amount": str(overdue),
        "is_overdue": overdue > 0,
    }


def _list_rows(actor, model, search, project_id, permission_code, *, authorization=None):
    projects = operation_rows(
        actor,
        visible_projects(actor, authorization=authorization),
        permission_code,
        "pm_id",
        authorization=authorization,
    )
    # Scope intersection is intentional: finance privilege never widens project visibility.
    if model is SettlementInvoice:
        from .group_invoices import group_invoice_rows

        rows = (
            group_invoice_rows(actor, authorization=authorization, permission_code=permission_code)
            .select_related(
                "project", "group__customer", "billing_application__customer", "invoice_file"
            )
            .prefetch_related(
                "group__members__batch__project", "billing_application__members__batch__project"
            )
        )
    else:
        rows = model.objects.filter(project_id__in=projects.values("pk")).select_related("project")
    if project_id is not None:
        project = project_for_actor(actor, project_id, authorization=authorization)
        if not operation_allowed(actor, project, permission_code, authorization=authorization):
            raise PermissionDenied
        if model is SettlementInvoice:
            from ..models.acceptance_groups import AcceptanceApprovalMember

            group_ids = AcceptanceApprovalMember.objects.filter(
                batch__project_id=project_id
            ).values("group_id")
            rows = rows.filter(
                Q(project_id=project_id)
                | Q(group_id__in=group_ids)
                | Q(billing_application__members__batch__project_id=project_id)
            ).distinct()
        else:
            rows = rows.filter(project_id=project_id)
    if search.strip():
        query = Q(project__project_name__icontains=search.strip()) | Q(
            project__project_code__icontains=search.strip()
        )
        if model is SettlementInvoice:
            from ..models.acceptance_groups import AcceptanceApprovalMember

            groups = AcceptanceApprovalMember.objects.filter(
                Q(batch__project__project_name__icontains=search.strip())
                | Q(batch__project__project_code__icontains=search.strip())
            ).values("group_id")
            query |= (
                Q(group_id__in=groups)
                | Q(group__customer__customer_name__icontains=search.strip())
                | Q(billing_application__customer__customer_name__icontains=search.strip())
                | Q(
                    billing_application__members__batch__project__project_name__icontains=search.strip()
                )
                | Q(
                    billing_application__members__batch__project__project_code__icontains=search.strip()
                )
            )
        field = (
            "invoice_no"
            if model is SettlementInvoice
            else "reference"
            if model is SettlementReceipt
            else "invoice_allocation__invoice__invoice_no"
        )
        rows = rows.filter(query | Q(**{f"{field}__icontains": search.strip()}))
    return rows.distinct().order_by("-pk")


def _invoice_read_rows(actor, authorization, *, search="", project_id=None):
    rows = _list_rows(
        actor,
        SettlementInvoice,
        search,
        project_id,
        "annotation.view_settlement_invoice",
        authorization=authorization,
    )
    paid = ReceiptAllocation.objects.filter(
        receivable__invoice_allocation__invoice_id=OuterRef("pk"),
        status="POSTED",
        receipt__status="POSTED",
    )
    return rows.annotate(has_posted_payment=Exists(paid)).prefetch_related(
        Prefetch(
            "allocations",
            queryset=invoice_detail_lines(),
            to_attr="list_allocations",
        )
    )


def _read_settlement_invoices(
    actor, *, search="", project_search="", project_id=None, offset=0, limit=50
):
    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    rows = _invoice_read_rows(actor, authorization, search=search, project_id=project_id)
    term = project_search.strip()
    if term:
        from ..models.acceptance_groups import AcceptanceApprovalMember

        # Multi-project headers have no project_id; search their authorized members too.
        groups = AcceptanceApprovalMember.objects.filter(
            Q(batch__project__project_name__icontains=term)
            | Q(batch__project__project_code__icontains=term)
        ).values("group_id")
        rows = rows.filter(
            Q(project__project_name__icontains=term)
            | Q(project__project_code__icontains=term)
            | Q(group_id__in=groups)
            | Q(billing_application__members__batch__project__project_name__icontains=term)
            | Q(billing_application__members__batch__project__project_code__icontains=term)
        ).distinct()
    count = rows.count()
    page = list(rows[offset : offset + limit])
    from .acceptance_company import CompanyReadFacts

    company_facts = CompanyReadFacts(page)
    names = user_display_names(row.confirmed_by_id for row in page)
    return {
        "count": count,
        "items": [
            _invoice_out(
                actor,
                row,
                authorization=authorization,
                lines=row.list_allocations,
                paid=row.has_posted_payment,
                names=names,
                company_facts=company_facts,
            )
            for row in page
        ],
    }


def _read_settlement_invoice_detail(actor, invoice_id):
    """Deep links intersect the same project and invoice scopes as the ledger."""
    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    row = get_object_or_404(_invoice_read_rows(actor, authorization), pk=invoice_id)
    return _invoice_out(
        actor,
        row,
        authorization=authorization,
        lines=row.list_allocations,
        paid=row.has_posted_payment,
        names=user_display_names([row.confirmed_by_id]),
    )


def _receipt_read_rows(actor, authorization, *, search="", project_id=None):
    return (
        _list_rows(
            actor,
            SettlementReceipt,
            search,
            project_id,
            "annotation.view_settlement_receipt",
            authorization=authorization,
        )
        .select_related("cash_entry")
        .prefetch_related(
            "outgoing_adjustments",
            Prefetch(
                "allocations",
                queryset=_receipt_lines(),
                to_attr="list_allocations",
            ),
        )
    )


def _receipt_read_out(actor, row, authorization):
    return _receipt_out(
        actor,
        row,
        authorization=authorization,
        lines=row.list_allocations,
        unallocated=row.amount
        - sum((item.amount for item in row.outgoing_adjustments.all()), ZERO)
        - sum((line.amount for line in row.list_allocations if line.status == "POSTED"), ZERO)
        if row.status == "POSTED"
        else ZERO,
    )


def _filter_project_keyword(rows, keyword):
    term = keyword.strip()
    if term:
        rows = rows.filter(
            Q(project__project_name__icontains=term) | Q(project__project_code__icontains=term)
        )
    return rows


def _read_settlement_receipts(
    actor, *, search="", project_search="", project_id=None, status=None, offset=0, limit=50
):
    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    rows = _receipt_read_rows(actor, authorization, search=search, project_id=project_id)
    rows = _filter_project_keyword(rows, project_search)
    if status:
        # Filtered before counting so the pager total matches the chosen status.
        rows = rows.filter(status=status)
    return {
        "count": rows.count(),
        "items": [
            _receipt_read_out(actor, row, authorization) for row in rows[offset : offset + limit]
        ],
    }


def _read_settlement_receipt_detail(actor, receipt_id):
    """Resolve one current receipt without introducing any cash-ledger side effect."""
    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    row = get_object_or_404(_receipt_read_rows(actor, authorization), pk=receipt_id)
    return _receipt_read_out(actor, row, authorization)


def with_paid_amount(rows):
    """Sum posted allocations per receivable without multiplying the outer rows."""
    paid = (
        ReceiptAllocation.objects.filter(
            receivable_id=OuterRef("pk"), status="POSTED", receipt__status="POSTED"
        )
        .order_by()
        .values("receivable_id")
        .annotate(total=Sum("amount"))
        .values("total")
    )
    money = DecimalField(max_digits=18, decimal_places=2)
    return rows.annotate(
        paid_amount=Coalesce(Subquery(paid, output_field=money), Value(ZERO), output_field=money)
    )


def _read_settlement_receivables(
    actor,
    *,
    search="",
    project_search="",
    project_id=None,
    outstanding_only=False,
    overdue_only=False,
    offset=0,
    limit=50,
):
    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    rows = (
        _list_rows(
            actor,
            SettlementReceivable,
            search,
            project_id,
            "annotation.view_settlement_receivable",
            authorization=authorization,
        )
        .filter(invoice_allocation__invoice__status="ISSUED")
        .select_related("batch", "invoice_allocation__invoice")
    )
    rows = with_paid_amount(_filter_project_keyword(rows, project_search))
    if outstanding_only or overdue_only:
        rows = rows.filter(amount__gt=F("paid_amount"))
    if overdue_only:
        rows = rows.filter(due_date__lt=timezone.localdate())
    return {
        "count": rows.count(),
        "items": [_receivable_out(row) for row in rows[offset : offset + limit]],
    }


def _invoice_write_result(actor, row, *, finance_context=None):
    # Construct only after the locked authorization and mutation have completed.
    value = _invoice_out(actor, row, authorization=ProjectReadAuthorization(actor))
    return FinanceProjection(actor, context=finance_context, value=value).result("invoice", value)


def _receipt_write_result(actor, row):
    from .quotation_adjustments import outgoing_amount

    authorization = ProjectReadAuthorization(actor)
    lines = list(_receipt_lines().filter(receipt=row))
    unallocated = (
        row.amount
        - sum((line.amount for line in lines if line.status == "POSTED"), ZERO)
        - outgoing_amount(row.pk)
        if row.status == "POSTED"
        else ZERO
    )
    return _receipt_out(
        actor, row, authorization=authorization, lines=lines, unallocated=unallocated
    )


def validate_invoice_create(project, data, *, lock=False):
    """Validate the existing legacy invoice rule with optional batch row locks."""
    from ..models.acceptance import AcceptanceBatch

    if project.flow_revision >= 7:
        raise HttpError(409, "新版项目请从财务验收组开票事项登记发票")
    lines = data["allocations"]
    if len({line["batch_id"] for line in lines}) != len(lines):
        raise HttpError(422, "同一发票不能重复分配验收批次")
    if sum((line["amount"] for line in lines), ZERO) != data["amount"]:
        raise HttpError(422, "发票分配合计必须等于票面金额")
    if SettlementInvoice.objects.filter(invoice_no=data["invoice_no"]).exists():
        raise HttpError(409, "发票号码已登记")
    if project.customer.status != "ACTIVE":
        raise HttpError(409, "客户已停用，不能再生成新的开票业务")
    if SettlementInvoice.objects.filter(
        invoice_file_id=data["invoice_file_id"], status="ISSUED"
    ).exists():
        raise HttpError(409, "该发票文件已关联有效发票，请核对")
    from ..invoice_money import invoice_detail_values

    try:
        details = invoice_detail_values(data)
        terms = project.customer.payment_terms_days
        due_date = data["issued_on"] + timedelta(days=terms) if terms is not None else None
    except (ValueError, OverflowError) as exc:
        raise HttpError(422, f"开票资料无效：{exc}") from None
    locked_batches = {}
    buyer_snapshots = {}
    rows = AcceptanceBatch.objects.select_for_update() if lock else AcceptanceBatch.objects.all()
    for line in sorted(lines, key=lambda item: item["batch_id"]):
        batch = get_object_or_404(rows, pk=line["batch_id"], project=project)
        allocated = _sum(InvoiceAllocation.objects.filter(batch=batch, invoice__status="ISSUED"))
        request = getattr(batch, "billing_request", None)
        target = (
            request.current_target_amount
            if request is not None and request.current_target_amount is not None
            else batch.amount
        )
        if batch.status != "ACCEPTED" or allocated or line["amount"] != target:
            raise HttpError(409, "验收未生效、已有发票或开票金额不等于当前应开票金额")
        locked_batches[batch.pk] = batch
        buyer = request if request is not None else project.customer
        snapshot = {
            key: getattr(buyer, key).strip()
            for key in (
                "customer_full_name",
                "taxpayer_id",
                "invoice_project_name",
                "tax_classification_code",
            )
        }
        if not snapshot["customer_full_name"] or not snapshot["taxpayer_id"]:
            raise HttpError(422, "请补录客户购买方名称和税号后确认开票")
        buyer_snapshots[batch.pk] = snapshot
    return locked_batches, buyer_snapshots, details, due_date


def settlement_create_invoice(actor, data):
    actor = _actor(actor)
    require_finance_workspace(actor)
    raise HttpError(409, "旧登记入口已停用，请从 PMO 提交的开票申请登记发票")


@transaction.atomic
def settlement_create_receipt(actor, data):
    from .operations.cash_queries import _authorize

    _authorize(actor, write=True, operation="create")
    raise HttpError(409, "请从发票台账登记累计回款，或从日记账登记实际收入并关联发票")


@transaction.atomic
def settlement_allocate_receipt(actor, receipt_id, data):
    actor = _actor(actor)
    require_finance_workspace(actor)
    lock_structure_mutation()
    actor = _actor(actor)
    context = require_finance_workspace(actor)
    scoped = SettlementReceipt.objects.all()
    try:
        scoped = operation_rows(
            actor, scoped, "annotation.view_settlement_receipt", "project__pm_id"
        ).filter(project__is_legacy=False)
    except PermissionDenied:
        scoped = scoped.none()
    reference = scoped.filter(pk=receipt_id).first()
    if (
        reference is None
        or reference.source_kind != "INTERNAL_TRANSFER"
        or reference.cash_entry_id is not None
    ):
        from .operations.cash_queries import _authorize

        _authorize(actor, write=True, operation="allocate")
        raise HttpError(409, "请在来源日记账详情追加业务关联；历史独立收款须先核对来源")
    supplied = data
    project = _project(actor, reference.project_id, "annotation.allocate_settlement_receipt")
    require_operation(actor, project, "annotation.view_settlement_receivable")
    data = validated(SettlementAllocate, supplied)
    require_payload(
        actor,
        "receipt",
        supplied,
        owners=(project.pm_id,),
        protocol=("receivable_id",),
        context=context,
    )
    row = SettlementReceipt.objects.select_for_update().get(pk=receipt_id)
    if row.source_kind != "INTERNAL_TRANSFER" or row.cash_entry_id is not None:
        raise HttpError(409, "请在来源日记账详情追加业务关联；历史独立收款须先核对来源")
    _version(row, data["version"])
    lines = data["allocations"]
    if len({line["receivable_id"] for line in lines}) != len(lines):
        raise HttpError(422, "一次分配不能重复指定应收")
    if sum((line["amount"] for line in lines), ZERO) > _unallocated(row):
        raise HttpError(409, "分配金额超过未分配到账金额")
    batches = {}
    invoice_ids = set()
    for line in sorted(lines, key=lambda item: item["receivable_id"]):
        receivable = get_object_or_404(
            SettlementReceivable.objects.select_for_update(of=("self",)).select_related(
                "batch", "invoice_allocation__invoice"
            ),
            pk=line["receivable_id"],
            project=project,
        )
        if receivable.invoice_allocation.invoice.status != "ISSUED":
            raise HttpError(409, "对应发票已冲销，不能分配回款")
        if line["amount"] > receivable.amount - _received(receivable):
            raise HttpError(409, "分配金额超过应收未收余额")
        ReceiptAllocation.objects.create(
            receipt=row,
            receivable=receivable,
            amount=line["amount"],
            actor=actor,
            status="POSTED",
        )
        batches[receivable.batch_id] = receivable.batch
        invoice_ids.add(receivable.invoice_allocation.invoice_id)
    for invoice in (
        SettlementInvoice.objects.select_for_update().filter(pk__in=invoice_ids).order_by("pk")
    ):
        invoice.version += 1
        invoice.save(update_fields=["version"])
    row.version += 1
    row.save(update_fields=["version"])
    from .acceptance_billing import sync_billing_completion

    for batch in batches.values():
        if batch.workflow_version == 2:
            sync_billing_completion(batch)
    sync_project_billing_closure(actor, project.pk)
    _audit(actor, row, "settlement.receipt_allocated")
    value = _receipt_write_result(actor, row)
    return FinanceProjection(actor, context=context, value=value).result("receipt", value)


def _write_reference(actor, model, pk, read_code):
    # Keep legacy errors unchanged; granular hidden IDs look exactly like absent IDs.
    lock_structure_mutation()
    rows = model.objects.all()
    if business_permissions_enabled():
        relation = "receipt__project" if model is ReceiptAllocation else "project"
        try:
            rows = operation_rows(actor, rows, read_code, relation + "__pm_id").filter(
                **{relation + "__is_legacy": False}
            )
        except PermissionDenied:
            rows = rows.none()
    return get_object_or_404(rows, pk=pk)


def validate_invoice_reverse(row, data):
    """Reject paid, changed or reversed invoices before applying the existing reversal."""
    if ReceiptAllocation.objects.filter(
        receivable__invoice_allocation__invoice=row, status="POSTED", receipt__status="POSTED"
    ).exists():
        raise HttpError(409, "请先冲销关联回款分配")
    _version(row, data["version"])
    check_url(data["evidence_url"])


def _reverse_document(actor, row, data):
    validate_invoice_reverse(row, data)
    row.status = "REVERSED"
    row.version += 1
    row.reason = data["reason"]
    row.reversal_evidence_url = data["evidence_url"]
    row.reversed_by = actor
    row.reversed_at = timezone.now()
    row.save()
    _audit(actor, row, "settlement.record_reversed", data["reason"])


@transaction.atomic
def settlement_reverse_invoice(actor, invoice_id, data):
    actor = _actor(actor)
    require_finance_workspace(actor)
    supplied = data
    data = validated(SettlementReverse, data)
    if SettlementInvoice.objects.filter(pk=invoice_id, billing_application__isnull=False).exists():
        from .billing_application_invoices import reverse_billing_application_invoice

        return reverse_billing_application_invoice(actor, invoice_id, data)
    if SettlementInvoice.objects.filter(pk=invoice_id, group__isnull=False).exists():
        from .group_invoices import reverse_group_invoice

        return reverse_group_invoice(actor, invoice_id, data)
    reference = _write_reference(
        actor, SettlementInvoice, invoice_id, "annotation.view_settlement_invoice"
    )
    project = _project(actor, reference.project_id, "annotation.reverse_settlement_invoice")
    require_payload(
        actor,
        "invoice",
        supplied,
        owners=(project.pm_id,),
        aliases={"evidence_url": "reversal_evidence_url"},
    )
    row = SettlementInvoice.objects.select_for_update().get(pk=invoice_id)
    _reverse_document(actor, row, data)
    from .acceptance_billing import sync_billing_completion

    for allocation in row.allocations.select_related("batch"):
        if allocation.batch.workflow_version == 2:
            sync_billing_completion(allocation.batch)
    sync_project_billing_closure(actor, row.project_id)
    return _invoice_write_result(actor, row)


@transaction.atomic
def settlement_reverse_receipt(actor, receipt_id, data):
    from .operations.cash_queries import _authorize

    _authorize(actor, write=True, operation="create")
    raise HttpError(409, "本期不开放独立冲销回款；回款更正须由统一资金入口处理")


@transaction.atomic
def settlement_reverse_allocation(actor, allocation_id, data):
    from ..models.cash_journal import CashJournalEntry
    from .acceptance_billing import sync_billing_completion
    from .operations.cash_balance import lock_cash_book
    from .operations.cash_business_links import _income_rows
    from .operations.cash_commands import _revision
    from .operations.cash_queries import _authorize

    actor = _actor(actor)
    context = require_finance_workspace(actor)
    lock_structure_mutation()
    lock_cash_book()
    rows = operation_rows(
        actor, _receipt_lines(), "annotation.view_settlement_receipt", "receipt__project__pm_id"
    )
    bank_source = Q(
        receipt__cash_entry__bank_account__isnull=False,
        receipt__cash_entry__status="ACTIVE",
        receipt__cash_entry__inclusion_state="POSTED",
    )
    internal_source = Q(
        receipt__source_kind="INTERNAL_TRANSFER",
        receipt__cash_entry__isnull=True,
    )
    line = (
        rows.select_for_update(of=("self",))
        .filter(
            bank_source | internal_source,
            pk=allocation_id,
            invoice_adjustment_open=True,
            receipt__project__is_legacy=False,
            receipt__status="POSTED",
        )
        .first()
    )
    if not line:
        raise HttpError(409, "仅待处理报价差额的银行回款或内部转入预收款可冲销分配")
    receipt = SettlementReceipt.objects.select_for_update().get(pk=line.receipt_id)
    is_internal = receipt.source_kind == "INTERNAL_TRANSFER" and receipt.cash_entry_id is None
    if not is_internal:
        actor = _authorize(actor, write=True, lock=True, operation="allocate")
    project = _project(actor, receipt.project_id, "annotation.reverse_settlement_allocation")
    if is_internal:
        require_operation(actor, project, "annotation.view_settlement_receivable")
        debt = get_object_or_404(
            SettlementReceivable.objects.select_for_update(of=("self",)).select_related(
                "batch", "invoice_allocation__invoice"
            ),
            pk=line.receivable_id,
            project=project,
        )
    else:
        debt = get_object_or_404(_income_rows(actor), pk=line.receivable_id, project=project)
    require_payload(
        actor,
        "receipt",
        data,
        owners=(project.pm_id,),
        aliases={"evidence_url": "reversal_evidence_url"},
        context=context,
    )
    if not is_internal:
        require_payload(
            actor,
            "cash",
            {"allocations": [{"receivable_id": debt.pk, "amount": line.amount}]},
            context=context,
        )
    data = validated(SettlementReverse, data)
    _version(line, data["version"])
    check_url(data["evidence_url"])
    entry = None
    cash_line = None
    if not is_internal:
        entry = CashJournalEntry.objects.select_for_update().get(pk=receipt.cash_entry_id)
        cash_line = (
            entry.allocations.select_for_update()
            .filter(is_active=True, receivable=debt, amount=line.amount)
            .order_by("pk")
            .first()
        )
        if not cash_line:
            raise HttpError(409, "回款与日记账分配不一致，请核对原流水")
    invoice = SettlementInvoice.objects.select_for_update().get(
        pk=debt.invoice_allocation.invoice_id
    )
    line.status = "REVERSED"
    line.version += 1
    line.reason = data["reason"]
    line.evidence_url = data["evidence_url"]
    line.reversed_by = actor
    line.reversed_at = timezone.now()
    line.save()
    if entry is not None and cash_line is not None:
        cash_line.is_active = False
        cash_line.save(update_fields=["is_active"])
        before = {"version": entry.version, "status": entry.status}
        entry.version += 1
        entry.save(update_fields=["version", "updated_at"])
        _revision(entry, actor, "unlinked", before=before, reason=data["reason"])
    for document in (receipt, invoice):
        document.version += 1
        document.save(update_fields=["version"])
    _audit(actor, receipt, "settlement.record_reversed", data["reason"])
    if debt.batch.workflow_version == 2:
        sync_billing_completion(debt.batch)
    sync_project_billing_closure(actor, project.pk)
    value = _receipt_write_result(actor, receipt)
    return FinanceProjection(actor, context=context, value=value).result("receipt", value)


def settlement_batch_totals(project):
    result = {}
    paid = (
        ReceiptAllocation.objects.filter(
            receivable_id=OuterRef("pk"), status="POSTED", receipt__status="POSTED"
        )
        .order_by()
        .values("receivable_id")
        .annotate(total=Sum("amount"))
        .values("total")
    )
    money = DecimalField(max_digits=18, decimal_places=2)
    rows = SettlementReceivable.objects.filter(
        project=project, invoice_allocation__invoice__status="ISSUED"
    ).annotate(
        paid_amount=Coalesce(Subquery(paid, output_field=money), Value(ZERO), output_field=money)
    )
    for row in rows:
        received = row.paid_amount
        outstanding = row.amount - received
        totals = result.setdefault(
            row.batch_id,
            dict(
                invoiced_amount=ZERO,
                received_amount=ZERO,
                outstanding_amount=ZERO,
                overdue_amount=ZERO,
            ),
        )
        totals["invoiced_amount"] += row.amount
        totals["received_amount"] += received
        totals["outstanding_amount"] += outstanding
        if row.due_date and row.due_date < timezone.localdate():
            totals["overdue_amount"] += outstanding
    return result


def settlement_project_totals(project):
    totals = dict(
        invoiced_amount=ZERO,
        received_amount=ZERO,
        outstanding_amount=ZERO,
        overdue_amount=ZERO,
        unallocated_amount=ZERO,
    )
    for batch in settlement_batch_totals(project).values():
        for key, amount in batch.items():
            totals[key] += amount
    totals["unallocated_amount"] = sum(
        (
            _unallocated(row)
            for row in SettlementReceipt.objects.filter(project=project, status="POSTED")
        ),
        ZERO,
    )
    return totals


@finance_read("invoice")
def settlement_invoices(
    actor, *, search="", project_search="", project_id=None, offset=0, limit=50
):
    if project_search.strip():
        # A matched invoice can include other projects; an anchor must not relax field scope.
        require_search(actor, "invoice", ("project_name", "project_code"))
    if search.strip():
        require_search(
            actor,
            "invoice",
            ("project_name", "project_code", "invoice_no", "customer_name"),
            project_id=project_id,
        )
    return _read_settlement_invoices(
        actor,
        search=search,
        project_search=project_search,
        project_id=project_id,
        offset=offset,
        limit=limit,
    )


@finance_read("invoice")
def settlement_invoice_detail(actor, invoice_id):
    return _read_settlement_invoice_detail(actor, invoice_id)


@finance_read("receipt")
def settlement_receipts(
    actor, *, search="", project_search="", project_id=None, status=None, offset=0, limit=50
):
    if status not in (None, "POSTED", "REVERSED"):
        raise HttpError(422, "回款状态无效")
    if project_search.strip():
        require_search(actor, "receipt", ("project_name",), project_id=project_id)
        require_search(actor, "invoice", ("project_code",), project_id=project_id)
    if search.strip():
        require_search(actor, "receipt", ("project_name", "reference"), project_id=project_id)
        require_search(actor, "invoice", ("project_code",), project_id=project_id)
    if status:
        # A hidden status must not become an oracle through the result count.
        require_search(actor, "receipt", ("status",), project_id=project_id)
    return _read_settlement_receipts(
        actor,
        search=search,
        project_search=project_search,
        project_id=project_id,
        status=status,
        offset=offset,
        limit=limit,
    )


@finance_read("receipt")
def settlement_receipt_detail(actor, receipt_id):
    return _read_settlement_receipt_detail(actor, receipt_id)


@finance_read("receivable")
def settlement_receivables(
    actor,
    *,
    search="",
    project_search="",
    project_id=None,
    outstanding_only=False,
    overdue_only=False,
    offset=0,
    limit=50,
):
    if project_search.strip():
        require_search(actor, "receivable", ("project_name",), project_id=project_id)
        require_search(actor, "invoice", ("project_code",), project_id=project_id)
    if search.strip():
        require_search(actor, "receivable", ("project_name", "invoice_no"), project_id=project_id)
        require_search(actor, "invoice", ("project_code",), project_id=project_id)
    if outstanding_only:
        require_search(actor, "receivable", ("outstanding_amount",), project_id=project_id)
    if overdue_only:
        require_search(actor, "receivable", ("overdue_amount",), project_id=project_id)
    return _read_settlement_receivables(
        actor,
        search=search,
        project_search=project_search,
        project_id=project_id,
        outstanding_only=outstanding_only,
        overdue_only=overdue_only,
        offset=offset,
        limit=limit,
    )


def _fields_full(projection, resource, fields, owners):
    access = projection.access(resource, owners)
    return all(access[field]["read"] == "full" for field in fields)


def _owner_total(projection, resource, fields, owners, totals):
    """Total only the owners whose figures are fully readable, as the list would show them.

    ``owners`` covers every visible row before period or status filters, so whether a
    total is partial never reveals a hidden date, status or amount. A ``frozenset`` key
    holds a figure shared by several owners; it counts only when all of them are readable,
    as the list intersects their access for that row.
    """
    ready = {owner for owner in owners if _fields_full(projection, resource, fields, (owner,))}
    if not owners:
        person = projection.context.person_id
        # No visible row: zero is only honest if some project's figures would be readable.
        # A negated person id stands for "someone else" under an all-except-self scope.
        probes = (None,) if person is None else (None, person, -person)
        if not any(_fields_full(projection, resource, fields, (owner,)) for owner in probes):
            return None, False
    elif not ready:
        return None, False
    total = sum(
        (
            value
            for key, value in totals.items()
            if (key <= ready if isinstance(key, frozenset) else key in ready)
        ),
        ZERO,
    )
    return str(total), ready != owners


def _visible_owners(rows):
    return set(rows.order_by().values_list("project__pm_id", flat=True).distinct())


RECEIPT_SUMMARY_FIELDS = ("amount", "received_on", "status", "source_kind")
OUTSTANDING_FIELDS = ("amount", "received_amount", "outstanding_amount")
OVERDUE_FIELDS = ("outstanding_amount", "due_date", "overdue_amount")
PENDING_INVOICE_FIELDS = ("amount", "status")
ISSUED_INVOICE_FIELDS = ("amount", "issued_on", "status")
REVERSED_INVOICE_FIELDS = ("amount", "status")
# Every bucket splits the outstanding total by due date, so all of them need both.
AGING_FIELDS = OUTSTANDING_FIELDS + ("due_date", "overdue_amount")
# Days past due; a receivable without a due date is not overdue, as in the list.
AGING_BUCKETS = (("current", 0), ("1_30", 30), ("31_60", 60), ("61_90", 90), ("over_90", None))
TREND_MONTHS = 12


def _next_month(month_start):
    return (month_start + timedelta(days=32)).replace(day=1)


def _recent_months(today, count):
    """The first day of the last ``count`` calendar months, ending with this one."""
    months = [today.replace(day=1)]
    while len(months) < count:
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    return months[::-1]


def _invoice_facts(actor, authorization):
    """Each listed invoice keyed by every project owner its row is projected for.

    Owners mirror FinanceProjection.owners: the project, every member of the billing
    application and every allocated batch; a row with none of them belongs to nobody.
    """
    from ..models import BillingApplicationMember

    rows = _list_rows(
        actor,
        SettlementInvoice,
        "",
        None,
        "annotation.view_settlement_invoice",
        authorization=authorization,
    ).prefetch_related(None)
    invoices = list(
        rows.order_by().values_list(
            "pk",
            "project_id",
            "project__pm_id",
            "billing_application_id",
            "status",
            "issued_on",
            "reversed_at",
            "amount",
        )
    )
    owners = {pk: set() for pk, *_ in invoices}
    for pk, owner in InvoiceAllocation.objects.filter(invoice_id__in=owners).values_list(
        "invoice_id", "batch__project__pm_id"
    ):
        owners[pk].add(owner)
    application_owners = {}
    for application_id, owner in BillingApplicationMember.objects.filter(
        application_id__in={row[3] for row in invoices if row[3]}
    ).values_list("application_id", "batch__project__pm_id"):
        application_owners.setdefault(application_id, set()).add(owner)
    facts = []
    for pk, project_id, owner, application_id, status, issued_on, reversed_at, amount in invoices:
        if project_id is not None:
            owners[pk].add(owner)
        owners[pk].update(application_owners.get(application_id, ()))
        facts.append((frozenset(owners[pk] or {None}), status, issued_on, reversed_at, amount))
    return facts


def settlement_invoice_summary(actor):
    """待开票 plus this month's issued and reversed invoices, over the rows the lists show.

    An invoice reversed this month leaves 本月已开票 and appears under 本月已冲销 instead.
    Each figure belongs to every project owner its row is projected for.
    """
    from .invoice_matters import pending_matter_totals

    actor = _actor(actor)
    projection = FinanceProjection(actor, context=require_finance_workspace(actor))
    authorization = ProjectReadAuthorization(actor)
    invoices = _invoice_facts(actor, authorization)
    today = timezone.localdate()
    month_start = today.replace(day=1)
    next_month = _next_month(month_start)
    pending, visible = pending_matter_totals(actor, authorization)
    issued, reversed_ = {}, {}
    for key, status, issued_on, reversed_at, amount in invoices:
        visible.update(key)
        if status == "ISSUED" and month_start <= issued_on < next_month:
            issued[key] = issued.get(key, ZERO) + amount
        elif (
            status == "REVERSED"
            and reversed_at is not None
            and month_start <= timezone.localdate(reversed_at) < next_month
        ):
            reversed_[key] = reversed_.get(key, ZERO) + amount
    pending_amount, pending_partial = _owner_total(
        projection, "invoice", PENDING_INVOICE_FIELDS, visible, pending
    )
    issued_amount, issued_partial = _owner_total(
        projection, "invoice", ISSUED_INVOICE_FIELDS, visible, issued
    )
    reversed_amount, reversed_partial = _owner_total(
        projection, "invoice", REVERSED_INVOICE_FIELDS, visible, reversed_
    )
    return {
        "pending_amount": pending_amount,
        "month_issued_amount": issued_amount,
        "month_reversed_amount": reversed_amount,
        "partial": pending_partial or issued_partial or reversed_partial,
        "as_of": today,
    }


def settlement_receipt_summary(actor):
    """This month's posted bank receipts; internal advance transfers would count cash twice."""
    actor = _actor(actor)
    projection = FinanceProjection(actor, context=require_finance_workspace(actor))
    rows = _list_rows(
        actor,
        SettlementReceipt,
        "",
        None,
        "annotation.view_settlement_receipt",
        authorization=ProjectReadAuthorization(actor),
    )
    today = timezone.localdate()
    month_start = today.replace(day=1)
    next_month = _next_month(month_start)
    totals = dict(
        rows.filter(
            status="POSTED",
            source_kind="BANK_RECEIPT",
            received_on__gte=month_start,
            received_on__lt=next_month,
        )
        .order_by()
        .values("project__pm_id")
        .annotate(total=Sum("amount"))
        .values_list("project__pm_id", "total")
    )
    amount, partial = _owner_total(
        projection, "receipt", RECEIPT_SUMMARY_FIELDS, _visible_owners(rows), totals
    )
    return {"month_received_amount": amount, "partial": partial, "as_of": today}


def _receivable_balances(actor):
    """Owners of every listed receivable, and each still-unpaid balance with its due date."""
    rows = _list_rows(
        actor,
        SettlementReceivable,
        "",
        None,
        "annotation.view_settlement_receivable",
        authorization=ProjectReadAuthorization(actor),
    ).filter(invoice_allocation__invoice__status="ISSUED")
    paid = (
        ReceiptAllocation.objects.filter(
            receivable_id=OuterRef("pk"), status="POSTED", receipt__status="POSTED"
        )
        .order_by()
        .values("receivable_id")
        .annotate(total=Sum("amount"))
        .values("total")
    )
    money = DecimalField(max_digits=18, decimal_places=2)
    facts = rows.annotate(
        paid_amount=Coalesce(Subquery(paid, output_field=money), Value(ZERO), output_field=money)
    ).values_list("project__pm_id", "amount", "paid_amount", "due_date")
    owners, balances = set(), []
    for owner, amount, paid_amount, due_date in facts:
        owners.add(owner)
        if amount - paid_amount > 0:
            balances.append((owner, amount - paid_amount, due_date))
    return owners, balances


def settlement_receivable_summary(actor):
    """Outstanding and overdue amounts over the same rows as the receivable list."""
    actor = _actor(actor)
    projection = FinanceProjection(actor, context=require_finance_workspace(actor))
    owners, balances = _receivable_balances(actor)
    today = timezone.localdate()
    outstanding, overdue = {}, {}
    for owner, left, due_date in balances:
        outstanding[owner] = outstanding.get(owner, ZERO) + left
        if due_date and due_date < today:
            overdue[owner] = overdue.get(owner, ZERO) + left
    outstanding_amount, outstanding_partial = _owner_total(
        projection, "receivable", OUTSTANDING_FIELDS, owners, outstanding
    )
    overdue_amount, overdue_partial = _owner_total(
        projection, "receivable", OVERDUE_FIELDS, owners, overdue
    )
    return {
        "outstanding_amount": outstanding_amount,
        "overdue_amount": overdue_amount,
        "partial": outstanding_partial or overdue_partial,
        "as_of": today,
    }


def _aging_bucket(due_date, today):
    late = (today - due_date).days if due_date else 0
    return next(key for key, days in AGING_BUCKETS if days is None or late <= days)


def settlement_receivable_aging(actor):
    """The outstanding total split by days past due; the buckets add up to 应收待收."""
    actor = _actor(actor)
    projection = FinanceProjection(actor, context=require_finance_workspace(actor))
    owners, balances = _receivable_balances(actor)
    today = timezone.localdate()
    buckets = {key: {} for key, _days in AGING_BUCKETS}
    for owner, left, due_date in balances:
        bucket = buckets[_aging_bucket(due_date, today)]
        bucket[owner] = bucket.get(owner, ZERO) + left
    # Every bucket shares the owners and fields, so they are withheld or partial together.
    totals = {
        key: _owner_total(projection, "receivable", AGING_FIELDS, owners, values)
        for key, values in buckets.items()
    }
    return {
        "buckets": [{"key": key, "amount": amount} for key, (amount, _partial) in totals.items()],
        "partial": any(partial for _amount, partial in totals.values()),
        "as_of": today,
    }


def settlement_billing_trend(actor):
    """Issued invoices against posted bank receipts per month, as the ledgers' cards count them.

    Each series needs its own list permission; a series the actor cannot list stays null.
    """
    actor = _actor(actor)
    projection = FinanceProjection(actor, context=require_finance_workspace(actor))
    authorization = ProjectReadAuthorization(actor)
    try:
        invoices = _invoice_facts(actor, authorization)
    except PermissionDenied:
        invoices = None
    try:
        receipts = _list_rows(
            actor,
            SettlementReceipt,
            "",
            None,
            "annotation.view_settlement_receipt",
            authorization=authorization,
        )
    except PermissionDenied:
        receipts = None
    if invoices is None and receipts is None:
        raise PermissionDenied
    today = timezone.localdate()
    months = _recent_months(today, TREND_MONTHS)
    start, end = months[0], _next_month(months[-1])
    issued = {month: {} for month in months}
    received = {month: {} for month in months}
    invoice_owners = set()
    for key, status, issued_on, _reversed_at, amount in invoices or ():
        invoice_owners.update(key)
        if status == "ISSUED" and start <= issued_on < end:
            totals = issued[issued_on.replace(day=1)]
            totals[key] = totals.get(key, ZERO) + amount
    receipt_owners = set()
    if receipts is not None:
        receipt_owners = _visible_owners(receipts)
        # DISTINCT must retain separate receipts even when date, PM and amount match.
        for _receipt_id, owner, received_on, amount in (
            receipts.filter(
                status="POSTED",
                source_kind="BANK_RECEIPT",
                received_on__gte=start,
                received_on__lt=end,
            )
            .order_by()
            .values_list("pk", "project__pm_id", "received_on", "amount")
        ):
            totals = received[received_on.replace(day=1)]
            totals[owner] = totals.get(owner, ZERO) + amount
    partial, rows = False, []
    for month in months:
        issued_amount = received_amount = None
        if invoices is not None:
            issued_amount, missing = _owner_total(
                projection, "invoice", ISSUED_INVOICE_FIELDS, invoice_owners, issued[month]
            )
            partial = partial or missing
        if receipts is not None:
            received_amount, missing = _owner_total(
                projection, "receipt", RECEIPT_SUMMARY_FIELDS, receipt_owners, received[month]
            )
            partial = partial or missing
        rows.append(
            {
                "month": month.strftime("%Y-%m"),
                "issued_amount": issued_amount,
                "received_amount": received_amount,
            }
        )
    return {"months": rows, "partial": partial, "as_of": today}
