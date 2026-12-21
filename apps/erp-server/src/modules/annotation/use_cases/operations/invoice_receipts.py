"""Invoice cumulative receipts and journal income share exactly one cash fact."""

import hashlib
from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.organization.services import lock_structure_mutation

from ...models.cash_journal import CashJournalEntry, CashJournalOperation
from ...models.settlement import SettlementInvoice
from ...settlement_schemas import InvoiceReceiptRegister
from ..finance_projection import require_payload, require_search
from ..settlements import settlement_invoice_detail
from .cash_business_links import _income_rows, _received
from .cash_commands import cash_append_allocations, cash_create_entry, command_hash, command_replay
from .cash_queries import UNALLOCATED_FIELDS, _authorize, _rows, returned_unallocated_cash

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


def receipt_income_source(actor, data, amount, *, lock):
    entry_id = data["cash_entry_id"]
    if (entry_id is None) != (data["cash_entry_version"] is None):
        raise HttpError(422, "请选择已有收入及其版本")
    if entry_id and (data["confirm_new_income"] or amount <= ZERO or not data["bank_account_id"]):
        raise HttpError(422, "关联已有收入须指定银行账户和新增回款，不能同时新增流水")
    if not amount or data["confirm_new_income"]:
        return None
    require_search(actor, "cash", ("bank_account_id", "business_date", *UNALLOCATED_FIELDS))
    entries = CashJournalEntry.objects.filter(
        bank_account_id=data["bank_account_id"],
        business_date=data["received_on"],
        income__gt=ZERO,
        expense=ZERO,
        status="ACTIVE",
        inclusion_state="POSTED",
        original_entry__isnull=True,
        is_opening=False,
    ).exclude(source_kind="LEGACY")
    if entry_id:
        _authorize(actor, write=True, operation="allocate")
        if lock:
            entries = entries.select_for_update()
        return get_object_or_404(entries, pk=entry_id)
    # An existing bank credit (or multiple partial credits on the same account/day)
    # can cover this invoice. Match available cash, not just a single gross row,
    # using the journal's return/transfer facts.
    candidates = _rows(include_source=False).filter(
        pk__in=entries.values("pk"),
        cash_transfer_id__isnull=True,
        cash_transfer_intent=False,
    )
    available_total = ZERO
    positive_count = 0
    for entry in candidates:
        allocated = sum((line.amount for line in entry.allocations.all()), ZERO)
        available = entry.income - allocated - returned_unallocated_cash(entry)
        if available >= amount:
            raise HttpError(409, "同账户同日已有可分配收入，请关联已有收入或确认新增一笔交易")
        if available > ZERO:
            available_total += available
            positive_count += 1
    if positive_count > 1 and available_total >= amount:
        raise HttpError(
            409,
            "同账户同日已有多笔可组合分配收入合计可覆盖本次回款，"
            "请分次关联已有收入或确认新增一笔交易",
        )
    return None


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
    # Preserve fingerprints created before the optional income selection was introduced.
    intent = data.copy()
    for key in ("cash_entry_id", "cash_entry_version", "confirm_new_income"):
        if not intent[key]:
            del intent[key]
    digest = command_hash({"operation": "invoice-receipt", "invoice_id": invoice_id, **intent})
    replay = command_replay(actor, data["idempotency_key"], digest)
    if replay:
        return settlement_invoice_detail(actor, invoice_id)
    previous, delta_lines = validate_cumulative_receipt(invoice, receivables, data)
    cumulative = data["cumulative_amount"]
    entry_id = None
    source = receipt_income_source(actor, data, cumulative - previous, lock=True)
    if cumulative > previous:
        cash_key = (
            "invoice:"
            + hashlib.sha256(f"{invoice_id}:{data['idempotency_key']}".encode()).hexdigest()
        )
        if source:
            result = cash_append_allocations(
                actor,
                source.pk,
                {
                    "version": data["cash_entry_version"],
                    "allocations": delta_lines,
                    "idempotency_key": cash_key,
                },
            )
        else:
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
