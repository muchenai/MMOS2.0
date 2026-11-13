"""Typed business links and per-project receipt projections of one cash fact."""

from decimal import Decimal

from django.db.models import Sum
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ...models.cash_journal import CashJournalAllocation
from ...models.settlement import (
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from ..group_invoices import group_invoice_rows
from ..project_read_authorization import ProjectReadAuthorization
from ..settlement_access import operation_rows, require_operation
from .cash_queries import _authorize, money

ZERO = Decimal("0.00")


def _received(receivable):
    return (
        receivable.receipt_allocations.filter(status="POSTED", receipt__status="POSTED").aggregate(
            total=Sum("amount")
        )["total"]
        or ZERO
    )


def _income_rows(actor):
    authorization = ProjectReadAuthorization(actor)
    rows = SettlementReceivable.objects.select_related(
        "project", "batch", "invoice_allocation__invoice"
    )
    readable_invoices = group_invoice_rows(actor, authorization=authorization).values("pk")
    rows = rows.filter(invoice_allocation__invoice_id__in=readable_invoices)
    for code in (
        "annotation.view_settlement_invoice",
        "annotation.view_settlement_receivable",
        "annotation.create_settlement_receipt",
        "annotation.allocate_settlement_receipt",
    ):
        rows = operation_rows(actor, rows, code, "project__pm_id", authorization=authorization)
    return rows.filter(invoice_allocation__invoice__status="ISSUED")


def cash_targets(actor, *, direction, search="", offset=0, limit=50):
    actor = _authorize(actor, write=True, operation="allocate")
    if direction == "expense":
        from modules.integration.services import list_finance_payment_targets

        result = list_finance_payment_targets(actor, search=search, offset=offset, limit=limit)
        return {
            "total": result["total"],
            "items": [
                {
                    "id": row["id"],
                    "kind": "FINANCE_APPROVAL",
                    "label": row["label"],
                    "currency": row["currency"],
                    "available_amount": row["unpaid_amount"],
                    "approval_type": row["approval_type"],
                }
                for row in result["items"]
            ],
        }
    if direction != "income":
        raise HttpError(422, "收支方向无效")
    rows = _income_rows(actor).order_by("invoice_allocation__invoice_id", "pk")
    if search:
        from django.db.models import Q

        rows = rows.filter(
            Q(project__project_name__icontains=search)
            | Q(project__project_code__icontains=search)
            | Q(invoice_allocation__invoice__invoice_no__icontains=search)
            | Q(batch__title__icontains=search)
        )
    return {
        "total": rows.count(),
        "items": [
            {
                "id": row.pk,
                "kind": "RECEIVABLE",
                "project_name": row.project.project_name,
                "label": (
                    f"{row.invoice_allocation.invoice.invoice_no} · "
                    f"{row.project.project_name} · {row.batch.title}"
                ),
                "invoice_id": row.invoice_allocation.invoice_id,
                "invoice_no": row.invoice_allocation.invoice.invoice_no,
                "currency": "CNY",
                "available_amount": money(row.amount - _received(row)),
            }
            for row in rows[offset : offset + limit]
        ],
    }


def resolve_links(actor, lines, *, income, lock=True):
    """Authorize every target even on replay; amounts are checked after replay detection."""
    targets, keys = [], set()
    invoice_ids = set()
    for line in lines:
        receivable_id, approval_id = line.get("receivable_id"), line.get("finance_approval_id")
        if bool(receivable_id) == bool(approval_id) or line.get("id"):
            raise HttpError(422, "每条关联必须选择一个有效业务对象，不能修改已保存关联")
        if (income and not receivable_id) or (not income and not approval_id):
            raise HttpError(422, "收入只关联已开票应收，常规支出只关联三类财务审批")
        key = (bool(receivable_id), receivable_id or approval_id)
        if key in keys:
            raise HttpError(422, "同一次登记不能重复选择相同业务对象")
        keys.add(key)
        if receivable_id:
            row = get_object_or_404(_income_rows(actor), pk=receivable_id)
            invoice_ids.add(row.invoice_allocation.invoice_id)
            targets.append((line, row))
        else:
            from modules.integration.services import finance_payment_target

            row = finance_payment_target(actor, approval_id, lock=lock)
            if row["currency"] != "CNY":
                raise HttpError(422, "本期仅支持人民币收支，外币审批不能关联人民币日记账")
            targets.append((line, row))
    if lock:
        # All writers take the structure advisory lock before entering this helper.
        list(
            SettlementInvoice.objects.select_for_update().filter(pk__in=invoice_ids).order_by("pk")
        )
        list(
            SettlementReceivable.objects.select_for_update()
            .filter(pk__in=[row.pk for _, row in targets if not isinstance(row, dict)])
            .order_by("pk")
        )
    return targets


def validate_links(actor, targets):
    """Check authorized targets and balances without creating cash facts."""
    for line, target in targets:
        amount = line["amount"]
        if amount <= ZERO:
            raise HttpError(422, "关联金额必须大于零")
        if isinstance(target, dict):
            continue
        if _received(target) + amount > target.amount:
            raise HttpError(409, "关联金额超过该验收应收未收金额")
        require_operation(actor, target.project, "annotation.create_settlement_receipt")
        require_operation(actor, target.project, "annotation.allocate_settlement_receipt")


def write_links(actor, entry, targets):
    validate_links(actor, targets)
    invoices = set()
    for line, target in targets:
        amount = line["amount"]
        if isinstance(target, dict):
            CashJournalAllocation.objects.create(
                entry=entry,
                finance_approval_id=target["id"],
                amount=amount,
                category=target["approval_type"],
                object_key=f"finance-approval/{target['id']}",
            )
            continue
        receipt = (
            SettlementReceipt.objects.select_for_update()
            .filter(cash_entry=entry, project_id=target.project_id)
            .first()
        )
        if receipt:
            receipt.amount += amount
            receipt.version += 1
            receipt.save(update_fields=["amount", "version"])
        else:
            receipt = SettlementReceipt.objects.create(
                cash_entry=entry,
                project_id=target.project_id,
                actor=actor,
                amount=amount,
                received_on=entry.business_date,
                reference=f"CASH-{entry.pk}-{target.project_id}",
                evidence_url="",
                idempotency_key=f"cash-projection:{entry.pk}:{target.project_id}",
                request_hash=entry.request_hash,
            )
        ReceiptAllocation.objects.create(
            receipt=receipt, receivable=target, amount=amount, actor=actor
        )
        CashJournalAllocation.objects.create(
            entry=entry,
            receivable=target,
            amount=amount,
            category="INVOICE",
            object_key=f"receivable/{target.pk}",
        )
        invoices.add(target.invoice_allocation.invoice_id)
    for invoice in SettlementInvoice.objects.filter(pk__in=invoices).order_by("pk"):
        invoice.version += 1
        invoice.save(update_fields=["version"])


def finance_approval_cash_totals(record_ids):
    return {
        row["finance_approval_id"]: row["total"]
        for row in CashJournalAllocation.objects.filter(
            finance_approval_id__in=record_ids,
            entry__status="ACTIVE",
            entry__is_opening=False,
            entry__expense__gt=0,
        )
        .values("finance_approval_id")
        .annotate(total=Sum("amount"))
    }
