"""Invoice cumulative receipts and journal income share exactly one cash fact."""

import hashlib
from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.organization.services import lock_structure_mutation

from ...models.cash_journal import CashJournalOperation
from ...models.settlement import SettlementInvoice
from ...settlement_schemas import InvoiceReceiptRegister
from ..finance_projection import require_payload
from ..settlements import settlement_invoice_detail
from .cash_business_links import _income_rows, _received
from .cash_commands import cash_create_entry, command_hash, command_replay
from .cash_queries import _authorize

ZERO = Decimal("0.00")


def validate_cumulative_receipt(invoice, receivables, data):
    """Apply existing cumulative rules and calculate new-money deltas only."""
    if invoice.version != data["version"]:
        raise HttpError(409, "发票回款已变更，请刷新后重试")
    existing = {row.pk: _received(row) for row in receivables}
    cumulative = data["cumulative_amount"]
    previous = sum(existing.values(), ZERO)
    if cumulative < previous:
        raise HttpError(409, "回款调减规则尚待后续交付，当前只能登记新增实际回款")
    if cumulative > invoice.amount:
        raise HttpError(422, "累计回款不得超过发票应收金额")
    lines = data["allocations"]
    if len({line["receivable_id"] for line in lines}) != len(lines):
        raise HttpError(422, "不能重复选择同一验收应收")
    allocation_totals = {line["receivable_id"]: line["amount"] for line in lines}
    if not set(allocation_totals).issubset(existing):
        raise HttpError(422, "回款分项必须属于当前发票")
    if sum(allocation_totals.values(), ZERO) != cumulative:
        raise HttpError(422, "各验收累计分配合计必须等于整票累计回款")
    delta_lines = []
    for row in receivables:
        requested = allocation_totals.get(row.pk, ZERO)
        if requested < existing[row.pk]:
            raise HttpError(409, "本期不开放减少或转移已保存的验收回款分配")
        if requested > row.amount:
            raise HttpError(422, "验收累计分配不得超过本条应收金额")
        if requested > existing[row.pk]:
            delta_lines.append({"receivable_id": row.pk, "amount": requested - existing[row.pk]})
    return previous, delta_lines


@transaction.atomic
def register_invoice_receipt(actor, invoice_id, data):
    lock_structure_mutation()
    from .cash_balance import lock_cash_book

    lock_cash_book()
    actor = _authorize(actor, write=True, lock=True, operation="create")
    supplied = data
    data = validated(InvoiceReceiptRegister, data)
    if not data["payer"].strip() or not data["summary"].strip():
        raise HttpError(422, "付款人和摘要不能为空")
    if data["received_on"] > timezone.localdate():
        raise HttpError(422, "实际到账日期不能晚于今天")
    receivables = list(_income_rows(actor).filter(invoice_allocation__invoice_id=invoice_id))
    if not receivables:
        raise HttpError(404, "未找到可登记回款的发票")
    invoice = get_object_or_404(
        SettlementInvoice.objects.select_for_update(), pk=invoice_id, status="ISSUED"
    )
    owners = tuple(row.project.pm_id for row in receivables)
    receipt_data = {
        key: value
        for key, value in supplied.items()
        if key in {"cumulative_amount", "received_on", "allocations", "version", "idempotency_key"}
    }
    require_payload(
        actor,
        "receipt",
        receipt_data,
        owners=owners,
        aliases={"cumulative_amount": "amount"},
        protocol=("receivable_id",),
    )
    cash_data = {key: value for key, value in supplied.items() if key in {"payer", "summary"}}
    require_payload(actor, "cash", cash_data)
    # A partly visible invoice must never be paid through a concealed project.
    if len(receivables) != invoice.allocations.count():
        raise HttpError(404, "未找到可登记回款的发票")
    digest = command_hash({"operation": "invoice-receipt", "invoice_id": invoice_id, **data})
    replay = command_replay(actor, data["idempotency_key"], digest)
    if replay:
        return settlement_invoice_detail(actor, invoice_id)
    previous, delta_lines = validate_cumulative_receipt(invoice, receivables, data)
    cumulative = data["cumulative_amount"]
    entry_id = None
    if cumulative > previous:
        cash_key = (
            "invoice:"
            + hashlib.sha256(f"{invoice_id}:{data['idempotency_key']}".encode()).hexdigest()
        )
        result = cash_create_entry(
            actor,
            {
                "business_date": data["received_on"],
                **(
                    {"bank_account_id": data["bank_account_id"]}
                    if data.get("bank_account_id")
                    else {}
                ),
                "payer": data["payer"],
                "summary": data["summary"],
                "income": cumulative - previous,
                "allocations": delta_lines,
                "idempotency_key": cash_key,
            },
            source_kind="INVOICE_LEDGER",
        )
        entry_id = result["id"]
    CashJournalOperation.objects.create(
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
        invoice=invoice,
        entry_id=entry_id,
    )
    return settlement_invoice_detail(actor, invoice_id)
