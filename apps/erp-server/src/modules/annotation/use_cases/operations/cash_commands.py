"""Atomic cash facts and versioned, auditable business allocation commands."""

import hashlib
import json
from decimal import Decimal

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError
from pydantic import ValidationError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ...cash_schemas import (
    CashAllocationAppend,
    CashAllocationChange,
    CashAllocationUnlink,
    CashEntryCreate,
)
from ...models.cash_journal import (
    CashJournalAllocation,
    CashJournalEntry,
    CashJournalOperation,
    CashJournalRevision,
)
from ..finance_projection import finance_read, require_payload
from .cash_balance import advance_cash_book, lock_cash_book, today
from .cash_business_links import resolve_links, write_links
from .cash_queries import _authorize, entry_snapshot, returned_unallocated_cash, serialize_entry

ZERO = Decimal("0.00")
FIELDS = (
    "bank_account_id",
    "business_date",
    "payer",
    "summary",
    "income",
    "expense",
    "remarks",
    "purpose",
    "evidence_reference",
    "transaction_reference",
    "reference_scope",
)


def _validate(schema, data):
    try:
        return schema.model_validate(data).model_dump()
    except ValidationError:
        raise HttpError(422, "日记账日期、金额、收付款人或业务关联无效") from None


def command_hash(data):
    return hashlib.sha256(
        json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()


def command_replay(actor, key, digest):
    previous = CashJournalOperation.objects.filter(actor=actor, idempotency_key=key).first()
    if previous and previous.request_hash != digest:
        raise HttpError(409, "请求标识已用于另一项财务操作")
    return previous


def _revision(entry, actor, action, *, before=None, reason=""):
    CashJournalRevision.objects.create(
        entry=entry,
        version=entry.version,
        actor=actor,
        action=action,
        reason=reason,
        snapshot=entry_snapshot(entry),
    )
    record_business_operation(
        actor=actor,
        action=f"cash_journal.{action}",
        object_type="cash_journal",
        object_id=entry.pk,
        before={k: v for k, v in (before or {}).items() if k in {"version", "status"}},
        after={"version": entry.version, "status": entry.status},
    )


def _date_and_total(data, *, amount):
    if data.get("business_date", today()) > today():
        raise HttpError(422, "实际收付款日期不能晚于今天")
    total = sum((line["amount"] for line in data["allocations"]), ZERO)
    if data["allocations"] and (
        total <= ZERO or any(line["amount"] <= ZERO for line in data["allocations"])
    ):
        raise HttpError(422, "每条关联金额必须大于零")
    if total > amount:
        raise HttpError(422, "关联合计不能超过本条实际收付或剩余未关联金额")


@finance_read("cash", refresh=True)
@transaction.atomic
def cash_create_entry(actor, data, *, source_kind="MANUAL", _inherited_reference=None):
    lock_structure_mutation()
    book = lock_cash_book()
    actor = _authorize(actor, write=True, lock=True, operation="create")
    supplied = data
    if _inherited_reference is not None:
        data = {**data, **_inherited_reference}
    data = _validate(CashEntryCreate, data)
    require_payload(actor, "cash", supplied, protocol=("currency",))
    digest = command_hash({"operation": "create", **data})
    if data["allocations"]:
        _authorize(actor, write=True, operation="allocate")
    targets = resolve_links(actor, data["allocations"], income=data["income"] > ZERO)
    previous = command_replay(actor, data["idempotency_key"], digest)
    if previous:
        return serialize_entry(previous.entry, history=True, actor=actor)
    if CashJournalEntry.objects.filter(
        created_by=actor, idempotency_key=data["idempotency_key"]
    ).exists():
        raise HttpError(409, "该请求标识已用于历史日记账，请使用新的请求标识")
    if (
        data["transaction_reference"]
        and CashJournalEntry.objects.filter(
            status="ACTIVE",
            reference_scope=data["reference_scope"],
            transaction_reference=data["transaction_reference"],
        ).exists()
    ):
        raise HttpError(409, "同一来源的交易参考号已登记")
    from ..banking.accounts import bank_account_for_cash

    bank_account_for_cash(actor, data["bank_account_id"], data["business_date"])
    _date_and_total(data, amount=data["income"] or data["expense"])
    entry = CashJournalEntry.objects.create(
        **{field: data[field] for field in FIELDS},
        created_by=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
        source_kind=source_kind,
        inclusion_state="POSTED",
    )
    write_links(actor, entry, targets)
    _revision(entry, actor, "created")
    CashJournalOperation.objects.create(
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
        entry=entry,
    )
    advance_cash_book(book)
    return serialize_entry(entry, history=True, actor=actor)


def validate_append(entry, data):
    if entry.version != data["version"] or entry.status != "ACTIVE" or entry.is_opening:
        raise HttpError(409, "日记账已变更或不能追加关联，请刷新后重试")
    from ..banking.transfers import entry_transfer, entry_transfer_intent

    if entry_transfer(entry) or entry_transfer_intent(entry):
        raise HttpError(409, "内部转账不能关联经营业务")
    allocated = (
        entry.allocations.filter(is_active=True).aggregate(total=Sum("amount"))["total"] or ZERO
    )
    _date_and_total(
        data,
        amount=max(
            (entry.income or entry.expense) - allocated - returned_unallocated_cash(entry), ZERO
        ),
    )


@finance_read("cash", refresh=True)
@transaction.atomic
def cash_append_allocations(actor, entry_id, data):
    lock_structure_mutation()
    lock_cash_book()
    actor = _authorize(actor, write=True, lock=True, operation="allocate")
    require_payload(actor, "cash", data)
    data = _validate(CashAllocationAppend, data)
    entry = get_object_or_404(CashJournalEntry.objects.select_for_update(), pk=entry_id)
    if (
        entry.source_kind == "LEGACY"
        or entry.original_entry_id
        or entry.inclusion_state != "POSTED"
    ):
        raise HttpError(409, "历史日记账的来源与业务关联尚未核对，当前仅保留查询")
    digest = command_hash({"operation": "append", "entry_id": entry_id, **data})
    targets = resolve_links(actor, data["allocations"], income=entry.income > ZERO)
    if not entry.bank_account_id and any(
        isinstance(target, dict) and target["approval_type"] == "PROJECT_PAYMENT"
        for _, target in targets
    ):
        raise HttpError(409, "项目付款必须关联已归属银行账户的支出")
    previous = command_replay(actor, data["idempotency_key"], digest)
    if previous:
        return serialize_entry(entry, history=True, actor=actor)
    validate_append(entry, data)
    before = {"version": entry.version, "status": entry.status}
    write_links(actor, entry, targets)
    entry.version += 1
    entry.save(update_fields=["version", "updated_at"])
    _revision(entry, actor, "allocated", before=before)
    CashJournalOperation.objects.create(
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
        entry=entry,
    )
    return serialize_entry(entry, history=True, actor=actor)


def cash_update_entry(actor, entry_id, data):
    _authorize(actor, write=True, operation="create")
    raise HttpError(409, "本期不开放日记账整行更改，请使用已确认的业务更正入口")


def cash_void_entry(actor, entry_id, data):
    _authorize(actor, write=True, operation="create")
    raise HttpError(409, "本期不开放日记账独立作废，请使用已确认的业务更正入口")


@finance_read("cash", refresh=True)
@transaction.atomic
def cash_change_allocation(actor, entry_id, allocation_id, data):
    return _change_allocation(actor, entry_id, allocation_id, data, unlink=False)


@finance_read("cash", refresh=True)
@transaction.atomic
def cash_unlink_allocation(actor, entry_id, allocation_id, data):
    return _change_allocation(actor, entry_id, allocation_id, data, unlink=True)


def _change_allocation(actor, entry_id, allocation_id, supplied, *, unlink):
    # Same global lock order as append/refund/offset writers, including replays.
    lock_structure_mutation()
    lock_cash_book()
    actor = _authorize(actor, write=True, lock=True, operation="allocate")
    require_payload(actor, "cash", supplied)
    data = _validate(CashAllocationUnlink if unlink else CashAllocationChange, supplied)
    entry = get_object_or_404(CashJournalEntry.objects.select_for_update(), pk=entry_id)
    if not entry.bank_account_id:
        raise HttpError(409, "关联更正须使用已归属银行账户的支出")
    allocation = get_object_or_404(
        CashJournalAllocation.objects.select_for_update(), pk=allocation_id, entry=entry
    )
    if not allocation.finance_approval_id or allocation.return_of_id:
        raise HttpError(409, "仅原支出审批分配支持更正或解除")
    old_line = dict(finance_approval_id=allocation.finance_approval_id, amount=allocation.amount)
    require_payload(actor, "cash", {"allocations": [old_line]})
    from modules.integration.services import require_cash_approval_release

    require_cash_approval_release(actor, allocation.finance_approval_id)
    lines = (
        []
        if unlink
        else [dict(finance_approval_id=data["finance_approval_id"], amount=data["amount"])]
    )
    resolve_links(actor, lines, income=False)
    digest = command_hash(
        dict(
            operation="unlink" if unlink else "change",
            entry_id=entry_id,
            allocation_id=str(allocation_id),
            **data,
        )
    )
    previous = command_replay(actor, data["idempotency_key"], digest)
    if previous:
        return serialize_entry(entry, history=True, actor=actor)
    if (
        not allocation.is_active
        or entry.source_kind == "LEGACY"
        or entry.original_entry_id
        or entry.inclusion_state != "POSTED"
        or entry.expense <= ZERO
    ):
        raise HttpError(409, "该支出或关联不能更正，请刷新后重试")
    returned = (
        allocation.cash_returns.filter(
            is_active=True, entry__status="ACTIVE", entry__inclusion_state="POSTED"
        ).aggregate(total=Sum("amount"))["total"]
        or ZERO
    )
    from .expense_loan_offsets import loan_allocation_offset_totals

    reserved = loan_allocation_offset_totals([allocation.pk]).get(allocation.pk, ZERO)
    dependent = returned + reserved
    if dependent and (
        unlink
        or data["finance_approval_id"] != allocation.finance_approval_id
        or data["amount"] < dependent
    ):
        raise HttpError(409, "更正会破坏已有退款或抵扣引用，请先处理原引用")
    before = {"version": entry.version, "status": entry.status}
    allocation.is_active = False
    allocation.save(update_fields=["is_active"])
    validate_append(entry, dict(version=data["version"], allocations=lines))
    # Re-resolve after release so same-target changes use the shared quota.
    # Rollback restores the old active row if validation or persistence fails.
    targets = resolve_links(actor, lines, income=False)
    if dependent:
        from .cash_business_links import validate_links

        validate_links(actor, targets)
        allocation.amount = data["amount"]
        allocation.is_active = True
        allocation.save(update_fields=["amount", "is_active"])
    else:
        write_links(actor, entry, targets)
    entry.version += 1
    entry.save(update_fields=["version", "updated_at"])
    _revision(
        entry,
        actor,
        "unlinked" if unlink else "changed",
        before=before,
        reason=data["reason"].strip(),
    )
    CashJournalOperation.objects.create(
        actor=actor, idempotency_key=data["idempotency_key"], request_hash=digest, entry=entry
    )
    return serialize_entry(entry, history=True, actor=actor)
