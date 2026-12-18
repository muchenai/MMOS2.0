"""Pair existing cash legs without creating cash or changing account balances."""

from collections import Counter, defaultdict

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ...bank_schemas import BankCancelInput, BankTransferInput, BankTransferIntentInput
from ...models.banking import BankAccount, BankTransfer, BankTransferIntent
from ...models.cash_journal import CashJournalAllocation, CashJournalEntry
from ...models.settlement import SettlementReceipt
from ..operations.cash_balance import advance_cash_book
from ..operations.cash_commands import _revision, _validate
from .access import access, require_bank_action, require_fields
from .accounts import lock_banking, page, remember, replay


def transfer_ids():
    rows = BankTransfer.objects.filter(status="ACTIVE")
    return set(rows.values_list("outgoing_entry_id", flat=True)) | set(
        rows.values_list("incoming_entry_id", flat=True)
    )


def entry_transfer(entry):
    cache = getattr(entry, "_prefetched_objects_cache", {})
    if "outgoing_bank_transfers" in cache and "incoming_bank_transfers" in cache:
        return next(
            (
                row
                for key in ("outgoing_bank_transfers", "incoming_bank_transfers")
                for row in cache[key]
                if row.status == "ACTIVE"
            ),
            None,
        )
    return BankTransfer.objects.filter(
        Q(outgoing_entry=entry) | Q(incoming_entry=entry), status="ACTIVE"
    ).first()


def entry_transfer_intent(entry):
    cache = getattr(entry, "_prefetched_objects_cache", {})
    if "bank_transfer_intents" in cache:
        return next((row for row in cache["bank_transfer_intents"] if row.status == "ACTIVE"), None)
    return BankTransferIntent.objects.filter(entry=entry, status="ACTIVE").first()


def transfer_access(actor):
    from modules.iam.services import finance_field_access, require_finance_fields

    require_bank_action(actor, "transfer")
    require_fields(actor, ("name", "current_balance"), action="view")
    require_finance_fields(actor, "cash", ("business_date", "income", "expense"), action="view")
    cash_access = finance_field_access(actor, "cash")
    return {
        "account_label": access(actor)["name"],
        "amount": cash_access["income"],
        "business_date": cash_access["business_date"],
    }


def transfer_entry_out(entry):
    return dict(
        entry_id=entry.pk,
        entry_version=entry.version,
        account_id=entry.bank_account_id,
        account_label=entry.bank_account.name,
        amount=format(entry.income or entry.expense, ".2f"),
        direction="INCOME" if entry.income else "EXPENSE",
        business_date=entry.business_date,
    )


def intent_out(row, field_access):
    return dict(
        **transfer_entry_out(row.entry),
        id=row.pk,
        version=row.version,
        status=row.status,
        target_account_id=row.target_account_id,
        target_account_label=row.target_account.name,
        field_access=field_access,
    )


def transfer_out(row):
    return dict(
        id=row.pk,
        version=row.version,
        status=row.status,
        outgoing_entry_id=row.outgoing_entry_id,
        incoming_entry_id=row.incoming_entry_id,
    )


def eligible(row, *, require_company=True):
    return (
        row.status == "ACTIVE"
        and row.inclusion_state == "POSTED"
        and row.bank_account_id
        and (not require_company or row.bank_account.company_id is not None)
        and not row.is_opening
        and not row.original_entry_id
        and not row.allocations.filter(is_active=True).exists()
        and not row.returns.filter(status="ACTIVE").exists()
        and not row.receipt_projections.exists()
    )


def bank_transfer_candidates(actor, *, entry_id=None, offset=0, limit=50):
    fields = transfer_access(actor)
    page(offset, limit)
    anchor = get_object_or_404(CashJournalEntry, pk=entry_id) if entry_id is not None else None
    scope = Q()
    if anchor is not None:
        # Scope before counting/pagination: never scan unrelated pair combinations.
        scope = Q(pk=anchor.pk) | (
            Q(income=anchor.expense, expense=0)
            if anchor.expense
            else Q(expense=anchor.income, income=0)
        )
    rows = list(
        CashJournalEntry.objects.filter(
            scope,
            status="ACTIVE",
            inclusion_state="POSTED",
            bank_account__company_id__isnull=False,
            is_opening=False,
            original_entry__isnull=True,
        )
        .alias(
            has_allocations=Exists(
                CashJournalAllocation.objects.filter(is_active=True, entry_id=OuterRef("pk"))
            ),
            has_returns=Exists(
                CashJournalEntry.objects.filter(original_entry_id=OuterRef("pk"), status="ACTIVE")
            ),
            has_receipts=Exists(SettlementReceipt.objects.filter(cash_entry_id=OuterRef("pk"))),
            is_paired=Exists(
                BankTransfer.objects.filter(
                    Q(outgoing_entry_id=OuterRef("pk")) | Q(incoming_entry_id=OuterRef("pk")),
                    status="ACTIVE",
                )
            ),
        )
        .filter(has_allocations=False, has_returns=False, has_receipts=False, is_paired=False)
        .select_related("bank_account")
        .only(
            "pk",
            "version",
            "bank_account",
            "bank_account__name",
            "bank_account__company_id",
            "income",
            "expense",
            "business_date",
        )
        .order_by("pk")
    )
    outgoing = [r for r in rows if r.expense]
    incoming = [r for r in rows if r.income]
    if anchor is not None:
        if anchor.expense:
            outgoing = [r for r in outgoing if r.pk == anchor.pk]
        else:
            incoming = [r for r in incoming if r.pk == anchor.pk]
    intents = list(
        BankTransferIntent.objects.filter(status="ACTIVE")
        .select_related("entry__bank_account", "target_account")
        .order_by("id")
    )
    targets = {row.entry_id: row.target_account_id for row in intents}
    entries = [row for row in rows if row.pk not in targets]
    incoming_by_amount = defaultdict(list)
    unrestricted, unrestricted_account = Counter(), Counter()
    restricted, restricted_account = Counter(), Counter()
    for row in incoming:
        key = (row.bank_account.company_id, row.income)
        incoming_by_amount[key].append(row)
        target = targets.get(row.pk)
        if target is None:
            unrestricted[key] += 1
            unrestricted_account[key, row.bank_account_id] += 1
        else:
            restricted[key, target] += 1
            restricted_account[key, target, row.bank_account_id] += 1

    # Count whole outgoing groups before paging, without constructing the Cartesian product.
    groups = []
    for row in outgoing:
        target = targets.get(row.pk)
        amount, account = (row.bank_account.company_id, row.expense), row.bank_account_id
        count = (
            unrestricted_account[amount, target] + restricted_account[amount, account, target]
            if target is not None
            else unrestricted[amount]
            - unrestricted_account[amount, account]
            + restricted[amount, account]
            - restricted_account[amount, account, account]
        )
        groups.append((row, count))
    total = sum(count for _, count in groups)
    pairs, remaining = [], offset
    for outgoing_row, count in groups:
        if remaining >= count:
            remaining -= count
            continue
        for incoming_row in incoming_by_amount[
            outgoing_row.bank_account.company_id, outgoing_row.expense
        ]:
            if (
                outgoing_row.bank_account_id == incoming_row.bank_account_id
                or targets.get(outgoing_row.pk, incoming_row.bank_account_id)
                != incoming_row.bank_account_id
                or targets.get(incoming_row.pk, outgoing_row.bank_account_id)
                != outgoing_row.bank_account_id
            ):
                continue
            if remaining:
                remaining -= 1
                continue
            pairs.append(
                dict(
                    outgoing_entry_id=outgoing_row.pk,
                    incoming_entry_id=incoming_row.pk,
                    outgoing_version=outgoing_row.version,
                    incoming_version=incoming_row.version,
                    outgoing_account_label=outgoing_row.bank_account.name,
                    incoming_account_label=incoming_row.bank_account.name,
                    amount=format(outgoing_row.expense, ".2f"),
                    outgoing_date=outgoing_row.business_date,
                    incoming_date=incoming_row.business_date,
                )
            )
            if len(pairs) == limit:
                break
        if len(pairs) == limit:
            break
    transfers = BankTransfer.objects.filter(status="ACTIVE").order_by("id")
    if anchor is not None:
        entries = [row for row in entries if row.pk == anchor.pk]
        intents = [row for row in intents if row.entry_id == anchor.pk]
        transfers = transfers.filter(Q(outgoing_entry=anchor) | Q(incoming_entry=anchor))
    return dict(
        items=pairs,
        count=total,
        field_access=fields,
        entries=[
            transfer_entry_out(row)
            for row in (entries if anchor else entries[offset : offset + limit])
        ],
        entries_count=len(entries),
        intents=[
            intent_out(row, fields)
            for row in (intents if anchor else intents[offset : offset + limit])
        ],
        intents_count=len(intents),
        transfers=[transfer_out(r) for r in transfers],
    )


@transaction.atomic
def bank_transfer_create(actor, data):
    transfer_access(actor)
    book = lock_banking()
    data = _validate(BankTransferInput, data)
    digest, previous = replay(actor, data, "transfer")
    if previous:
        return transfer_out(BankTransfer.objects.get(pk=previous["id"]))
    rows = {
        r.pk: r
        for r in CashJournalEntry.objects.select_for_update()
        .filter(pk__in=[data["outgoing_entry_id"], data["incoming_entry_id"]])
        .order_by("pk")
    }
    o = rows.get(data["outgoing_entry_id"])
    i = rows.get(data["incoming_entry_id"])
    if not o or not i:
        raise HttpError(404, "流水不存在")
    if (
        not eligible(o)
        or not eligible(i)
        or o.version != data["outgoing_version"]
        or i.version != data["incoming_version"]
        or not o.expense
        or o.expense != i.income
        or o.bank_account_id == i.bank_account_id
        or o.bank_account.company_id != i.bank_account.company_id
        or entry_transfer(o)
        or entry_transfer(i)
    ):
        raise HttpError(409, "流水已变更或不能配对")
    intents = list(
        BankTransferIntent.objects.select_for_update()
        .filter(entry_id__in=[o.pk, i.pk], status="ACTIVE")
        .order_by("pk")
    )
    if any(
        intent.target_account_id
        != (i.bank_account_id if intent.entry_id == o.pk else o.bank_account_id)
        for intent in intents
    ):
        raise HttpError(409, "配对账户与在途标记不一致")
    result = BankTransfer.objects.create(outgoing_entry=o, incoming_entry=i, actor=actor)
    for intent in intents:
        intent.status = "PAIRED"
        intent.transfer = result
        intent.version += 1
        intent.save(update_fields=["status", "transfer", "version"])
    for entry in (o, i):
        entry.version += 1
        entry.save(update_fields=["version", "updated_at"])
        _revision(entry, actor, "transfer_paired")
    advance_cash_book(book)
    remember(actor, data, digest, {"id": result.pk})
    return transfer_out(result)


@transaction.atomic
def bank_transfer_cancel(actor, transfer_id, data):
    transfer_access(actor)
    book = lock_banking()
    data = _validate(BankCancelInput, data)
    if not data["reason"].strip():
        raise HttpError(422, "请填写撤销原因")
    digest, previous = replay(actor, data, f"transfer_cancel:{transfer_id}")
    row = get_object_or_404(BankTransfer.objects.select_for_update(), pk=transfer_id)
    if previous:
        return transfer_out(row)
    if row.version != data["version"] or row.status != "ACTIVE":
        raise HttpError(409, "转账已变更")
    entries = list(
        CashJournalEntry.objects.select_for_update()
        .filter(pk__in=[row.outgoing_entry_id, row.incoming_entry_id])
        .order_by("pk")
    )
    # Pairs created before company binding remain reversible.
    if any(not eligible(e, require_company=False) for e in entries):
        raise HttpError(409, "流水已有业务关联")
    row.status = "CANCELLED"
    row.version += 1
    row.reason = data["reason"]
    row.save()
    for intent in BankTransferIntent.objects.select_for_update().filter(
        transfer=row, status="PAIRED"
    ):
        intent.status = "ACTIVE"
        intent.transfer = None
        intent.version += 1
        intent.save(update_fields=["status", "transfer", "version"])
    for entry in entries:
        entry.version += 1
        entry.save(update_fields=["version", "updated_at"])
        _revision(entry, actor, "transfer_unpair")
    advance_cash_book(book)
    remember(actor, data, digest, {"id": row.pk})
    return transfer_out(row)


@transaction.atomic
def bank_transfer_intent_create(actor, data):
    fields = transfer_access(actor)
    book = lock_banking()
    data = _validate(BankTransferIntentInput, data)
    digest, previous = replay(actor, data, "transfer_intent")
    if previous:
        return intent_out(
            BankTransferIntent.objects.select_related("entry__bank_account", "target_account").get(
                pk=previous["id"]
            ),
            fields,
        )
    entry = get_object_or_404(
        CashJournalEntry.objects.select_for_update(of=("self",)).select_related("bank_account"),
        pk=data["entry_id"],
    )
    target = get_object_or_404(
        BankAccount.objects.select_for_update().select_related("bank"),
        pk=data["target_account_id"],
    )
    if (
        entry.version != data["entry_version"]
        or not eligible(entry)
        or entry_transfer(entry)
        or entry_transfer_intent(entry)
        or target.pk == entry.bank_account_id
        or not target.company_id
        or target.company_id != entry.bank_account.company_id
        or target.status != "ACTIVE"
        or not target.bank.is_active
    ):
        raise HttpError(409, "流水或对方账户不能标记在途")
    result = BankTransferIntent.objects.create(entry=entry, target_account=target, actor=actor)
    entry.version += 1
    entry.save(update_fields=["version", "updated_at"])
    _revision(entry, actor, "in_transit")
    advance_cash_book(book)
    remember(actor, data, digest, {"id": result.pk})
    return intent_out(result, fields)


@transaction.atomic
def bank_transfer_intent_cancel(actor, intent_id, data):
    fields = transfer_access(actor)
    book = lock_banking()
    data = _validate(BankCancelInput, data)
    if not data["reason"].strip():
        raise HttpError(422, "请填写撤销原因")
    digest, previous = replay(actor, data, f"transfer_intent_cancel:{intent_id}")
    row = get_object_or_404(
        BankTransferIntent.objects.select_for_update(of=("self",)).select_related(
            "entry__bank_account", "target_account"
        ),
        pk=intent_id,
    )
    if previous:
        return intent_out(row, fields)
    if row.version != data["version"] or row.status != "ACTIVE":
        raise HttpError(409, "在途记录已变更")
    entry = CashJournalEntry.objects.select_for_update().get(pk=row.entry_id)
    row.status = "CANCELLED"
    row.reason = data["reason"]
    row.version += 1
    row.save(update_fields=["status", "reason", "version"])
    entry.version += 1
    entry.save(update_fields=["version", "updated_at"])
    row.entry = entry
    _revision(entry, actor, "transit_cancel", reason=data["reason"])
    advance_cash_book(book)
    remember(actor, data, digest, {"id": row.pk})
    return intent_out(row, fields)
