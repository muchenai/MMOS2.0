"""Public imported-cash write boundary; raw bank rows remain in the import module."""

from datetime import datetime
from decimal import Decimal

from django.db import transaction
from ninja.errors import HttpError

from ...models.cash_journal import CashJournalEntry
from ..operations.cash_balance import advance_cash_book
from ..operations.cash_commands import _revision, command_hash
from .access import require_bank_action
from .accounts import bank_account_for_cash, lock_banking
from .transfers import entry_transfer, entry_transfer_intent


@transaction.atomic
def post_bank_import_entry(
    actor,
    *,
    account,
    transaction_at,
    income,
    expense,
    counterparty_name,
    summary,
    transaction_reference,
    source_key,
):
    require_bank_action(actor, "post")
    book = lock_banking()
    day = transaction_at.date() if isinstance(transaction_at, datetime) else transaction_at
    account = bank_account_for_cash(actor, account.pk, day, allow_before_opening=True)
    if (
        not isinstance(income, Decimal)
        or not isinstance(expense, Decimal)
        or income < 0
        or expense < 0
        or bool(income) == bool(expense)
    ):
        raise HttpError(422, "银行金额无效")
    from modules.iam.services import require_finance_fields

    require_finance_fields(
        actor, "cash", ("business_date", "income", "expense", "payer", "summary"), action="edit"
    )
    digest = command_hash(
        dict(
            account=account.pk,
            date=day,
            income=income,
            expense=expense,
            payer=counterparty_name,
            summary=summary,
            reference=transaction_reference,
        )
    )
    key = "bank-import:" + source_key
    if len(key) > 128:
        key = "bank-import:" + command_hash(source_key)
    previous = CashJournalEntry.objects.filter(created_by=actor, idempotency_key=key).first()
    if previous:
        if previous.request_hash != digest:
            raise HttpError(409, "银行入账标识冲突")
        return previous
    row = CashJournalEntry.objects.create(
        bank_account=account,
        business_date=day,
        payer=counterparty_name,
        summary=summary or "银行流水",
        income=income,
        expense=expense,
        purpose="UNCLASSIFIED",
        source_kind="BANK_IMPORT",
        inclusion_state="POSTED",
        created_by=actor,
        idempotency_key=key,
        request_hash=digest,
        reference_scope=f"bank-account:{account.pk}" if transaction_reference else "",
        transaction_reference=transaction_reference,
    )
    _revision(row, actor, "bank_posted")
    advance_cash_book(book)
    return row


@transaction.atomic
def cancel_bank_import_entry(actor, entry):
    require_bank_action(actor, "cancel")
    book = lock_banking()
    entry = CashJournalEntry.objects.select_for_update().get(pk=entry.pk)
    if (
        entry.source_kind != "BANK_IMPORT"
        or entry.allocations.filter(is_active=True).exists()
        or entry.receipt_projections.exists()
        or entry.returns.filter(status="ACTIVE").exists()
        or entry.original_entry_id
        or entry_transfer(entry)
        or entry_transfer_intent(entry)
    ):
        raise HttpError(409, "银行流水已有业务影响，不能撤销")
    if entry.status == "VOIDED":
        return entry
    if entry.bank_account.status == "CLOSED":
        raise HttpError(409, "账户已关闭，不能撤销入账")
    entry.status = "VOIDED"
    entry.version += 1
    entry.save(update_fields=["status", "version", "updated_at"])
    _revision(entry, actor, "bank_cancelled")
    advance_cash_book(book)
    return entry
