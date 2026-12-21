"""Typed business links and per-project receipt projections of one cash fact."""

from decimal import Decimal

from django.db.models import Sum
from django.http import Http404
from ninja.errors import HttpError

from modules.iam.services import require_finance_workspace

from ...models.cash_journal import CashJournalAllocation
from ...models.settlement import (
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from ..finance_projection import FinanceProjection, require_search
from ..group_invoices import group_invoice_rows
from ..project_read_authorization import ProjectReadAuthorization
from ..settlement_access import operation_rows, require_operation
from ..settlements import with_paid_amount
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


def _candidate(projection, value, source_visibility):
    result = projection.row("cash", value)
    result["field_access"] = {key: dict(access) for key, access in result["field_access"].items()}
    for field, visible in source_visibility.items():
        if not visible:
            result["field_access"][field] = {
                "read": "hidden",
                "editable": False,
                "exportable": False,
            }
            result["label" if field == "business_label" else field] = None
    if not source_visibility.get("invoice_no", True):
        result["invoice_id"] = None
    return result


def cash_targets(actor, *, direction, search="", offset=0, limit=50):
    actor = _authorize(actor, write=True, operation="allocate")
    projection = FinanceProjection(actor)
    if direction == "expense":
        from modules.integration.services import list_finance_payment_targets

        if search.strip():
            require_search(
                actor, "cash", ("business_label", "approval_type"), context=projection.context
            )
        result = list_finance_payment_targets(actor, search=search, offset=offset, limit=limit)
        return {
            "total": result["total"],
            "field_access": projection.access("cash"),
            "items": [
                _candidate(
                    projection,
                    {
                        "id": row["id"],
                        "kind": "FINANCE_APPROVAL",
                        "label": row["label"],
                        "currency": row["currency"],
                        "available_amount": row["unpaid_amount"],
                        "approval_type": row["approval_type"],
                    },
                    {
                        "available_amount": row["field_access"]["unpaid_amount"]["read"] == "full",
                        "currency": row["field_access"]["currency"]["read"] == "full",
                        "approval_type": row["field_access"]["approval_type"]["read"] == "full",
                        "business_label": all(
                            row["field_access"][key]["read"] == "full"
                            for key in ("approval_type", "source_instance_code")
                        ),
                    },
                )
                for row in result["items"]
            ],
        }
    if direction != "income":
        raise HttpError(422, "收支方向无效")
    rows = _income_rows(actor).order_by("invoice_allocation__invoice_id", "pk")
    if search.strip():
        from django.db.models import Q

        require_search(
            actor,
            "cash",
            ("project_name", "project_code", "invoice_no", "business_label"),
            context=projection.context,
        )
        require_search(actor, "invoice", ("invoice_no", "project_code"), context=projection.context)
        require_search(
            actor, "receivable", ("project_name", "batch_title"), context=projection.context
        )
        rows = rows.filter(
            Q(project__project_name__icontains=search)
            | Q(project__project_code__icontains=search)
            | Q(invoice_allocation__invoice__invoice_no__icontains=search)
            | Q(batch__title__icontains=search)
        )
    items = []
    for row in with_paid_amount(rows)[offset : offset + limit]:
        source = projection.access("receivable", (row.project.pm_id,))
        invoice = projection.access("invoice", (row.project.pm_id,))
        cash = projection.access("cash")
        label_allowed = (
            invoice["invoice_no"]["read"] == "full"
            and all(source[key]["read"] == "full" for key in ("project_name", "batch_title"))
            and all(
                cash[key]["read"] == "full"
                for key in ("invoice_no", "project_name", "business_label")
            )
        )
        items.append(
            _candidate(
                projection,
                {
                    "id": row.pk,
                    "kind": "RECEIVABLE",
                    "project_name": row.project.project_name
                    if source["project_name"]["read"] == "full"
                    else None,
                    "label": (
                        f"{row.invoice_allocation.invoice.invoice_no} · "
                        f"{row.project.project_name} · {row.batch.title}"
                    )
                    if label_allowed
                    else None,
                    "invoice_id": row.invoice_allocation.invoice_id,
                    "invoice_no": row.invoice_allocation.invoice.invoice_no
                    if invoice["invoice_no"]["read"] == "full"
                    else None,
                    "currency": "CNY" if source["currency"]["read"] == "full" else None,
                    "available_amount": money(row.amount - row.paid_amount)
                    if source["outstanding_amount"]["read"] == "full"
                    else None,
                },
                {
                    "available_amount": source["outstanding_amount"]["read"] == "full",
                    "project_name": source["project_name"]["read"] == "full",
                    "currency": source["currency"]["read"] == "full",
                    "invoice_no": invoice["invoice_no"]["read"] == "full",
                    "business_label": label_allowed,
                },
            )
        )
    return {"total": rows.count(), "items": items, "field_access": projection.access("cash")}


def resolve_links(actor, lines, *, income, lock=True, allow_revoked=False):
    """Authorize every target even on replay; amounts are checked after replay detection."""
    targets, keys = [], set()
    invoice_ids = set()
    readable = context = None
    for line in lines:
        receivable_id, approval_id = line.get("receivable_id"), line.get("finance_approval_id")
        if bool(receivable_id) == bool(approval_id) or line.get("id"):
            raise HttpError(422, "每条关联必须选择一个有效业务对象，不能修改已保存关联")
        if (income and not receivable_id) or (not income and not approval_id):
            raise HttpError(422, "收入只关联已开票应收，支出只关联有效财务审批")
        key = (bool(receivable_id), receivable_id or approval_id)
        if key in keys:
            raise HttpError(422, "同一次登记不能重复选择相同业务对象")
        keys.add(key)
        if receivable_id:
            # Load readable targets and the finance context once, at the first
            # receivable line, so every line still fails in its original order.
            if readable is None:
                readable = _income_rows(actor).in_bulk(
                    {item.get("receivable_id") for item in lines if item.get("receivable_id")}
                )
            row = readable.get(receivable_id)
            if row is None:
                raise Http404("No SettlementReceivable matches the given query.")
            from ..finance_projection import require_payload

            context = context or require_finance_workspace(actor)
            require_payload(
                actor,
                "receipt",
                {"amount": line["amount"], "received_on": None},
                owners=(row.project.pm_id,),
                context=context,
            )
            invoice_ids.add(row.invoice_allocation.invoice_id)
            targets.append((line, row))
        else:
            from modules.integration.services import finance_payment_target_for_cash_write

            row = finance_payment_target_for_cash_write(
                actor, approval_id, lock=lock, allow_revoked=allow_revoked
            )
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
            if target["approval_type"] in {
                "PROJECT_PAYMENT",
                "EXPENSE_CLAIM",
                "CORPORATE_PAYMENT",
                "LOAN_REQUEST",
            }:
                remaining = target["unpaid_amount"]
                if remaining is None:
                    raise HttpError(409, "审批剩余可付金额未知，不能关联支出")
                if amount > Decimal(remaining):
                    raise HttpError(409, "实际付款不得超过审批剩余可付金额")
            continue
        if _received(target) + amount > target.amount:
            raise HttpError(409, "关联金额超过该验收应收未收金额")
        require_operation(actor, target.project, "annotation.create_settlement_receipt")
        require_operation(actor, target.project, "annotation.allocate_settlement_receipt")


def unprojected_income(entry):
    # Reversing an invoice allocation frees the project receipt, not the bank income.
    # Quotation outflows are already covered by that receipt's original amount.
    projected = entry.receipt_projections.filter(status="POSTED").aggregate(
        total=Sum("amount", default=ZERO)
    )["total"]
    returned = entry.returns.filter(
        status="ACTIVE", inclusion_state="POSTED", source_kind="ACTUAL_RETURN"
    ).aggregate(total=Sum("expense", default=ZERO))["total"]
    return entry.income - projected - returned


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
            from ..settlements import _unallocated

            receipt.amount += max(amount - _unallocated(receipt), ZERO)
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
    if invoices and unprojected_income(entry) < ZERO:
        raise HttpError(409, "资金已归属其他项目回款，请核对可重新分配金额")
    for invoice in SettlementInvoice.objects.filter(pk__in=invoices).order_by("pk"):
        invoice.version += 1
        invoice.save(update_fields=["version"])


def finance_approval_cash_totals(record_ids):
    return {
        row["finance_approval_id"]: row["total"]
        for row in CashJournalAllocation.objects.filter(
            is_active=True,
            finance_approval_id__in=record_ids,
            entry__status="ACTIVE",
            entry__inclusion_state="POSTED",
            entry__is_opening=False,
            entry__expense__gt=0,
        )
        .values("finance_approval_id")
        .annotate(total=Sum("amount"))
    }


def finance_approval_net_cash_totals(record_ids):
    totals = finance_approval_cash_totals(record_ids)
    returns = (
        CashJournalAllocation.objects.filter(
            is_active=True,
            finance_approval_id__in=record_ids,
            return_of__isnull=False,
            entry__status="ACTIVE",
            entry__inclusion_state="POSTED",
            entry__income__gt=0,
        )
        .values("finance_approval_id")
        .annotate(total=Sum("amount"))
    )
    for row in returns:
        key = row["finance_approval_id"]
        totals[key] = totals.get(key, ZERO) - row["total"]
    return totals


def finance_approval_loan_offset_totals(record_ids):
    from ...models.expense_loan_offset import ExpenseLoanOffset

    return {
        row["loan_allocation__finance_approval_id"]: row["total"]
        for row in ExpenseLoanOffset.objects.filter(
            loan_allocation__finance_approval_id__in=record_ids,
            loan_allocation__is_active=True,
            reversed_at__isnull=True,
        )
        .values("loan_allocation__finance_approval_id")
        .annotate(total=Sum("amount"))
    }
