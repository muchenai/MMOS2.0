"""Atomic cash facts; saved business links are append-only and idempotent."""

import hashlib
import json
from decimal import Decimal

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ...cash_schemas import CashAllocationAppend, CashEntryCreate
from ...models.cash_journal import CashJournalEntry, CashJournalOperation, CashJournalRevision
from ..finance_projection import finance_read, require_payload
from .cash_business_links import resolve_links, write_links
from .cash_queries import _authorize, entry_snapshot, serialize_entry

ZERO = Decimal("0.00")
FIELDS = ("business_date", "payer", "summary", "income", "expense", "remarks")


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


def _revision(entry, actor, action, *, before=None):
    CashJournalRevision.objects.create(
        entry=entry,
        version=entry.version,
        actor=actor,
        action=action,
        snapshot=entry_snapshot(entry),
    )
    record_business_operation(
        actor=actor,
        action=f"cash_journal.{action}",
        object_type="cash_journal",
        object_id=entry.pk,
        before=before or {},
        after={"version": entry.version, "status": entry.status},
    )


def _date_and_total(data, *, amount):
    if data.get("business_date", timezone.localdate()) > timezone.localdate():
        raise HttpError(422, "实际收付款日期不能晚于今天")
    total = sum((line["amount"] for line in data["allocations"]), ZERO)
    if total <= ZERO or any(line["amount"] <= ZERO for line in data["allocations"]):
        raise HttpError(422, "每条关联金额必须大于零")
    if total > amount:
        raise HttpError(422, "关联合计不能超过本条实际收付或剩余未关联金额")


@finance_read("cash", refresh=True)
@transaction.atomic
def cash_create_entry(actor, data, *, source_kind="MANUAL"):
    lock_structure_mutation()
    actor = _authorize(actor, write=True, lock=True, operation="create")
    supplied = data
    data = _validate(CashEntryCreate, data)
    require_payload(actor, "cash", supplied)
    digest = command_hash({"operation": "create", **data})
    targets = resolve_links(actor, data["allocations"], income=data["income"] > ZERO)
    previous = command_replay(actor, data["idempotency_key"], digest)
    if previous:
        return serialize_entry(previous.entry, history=True, actor=actor)
    if CashJournalEntry.objects.filter(
        created_by=actor, idempotency_key=data["idempotency_key"]
    ).exists():
        raise HttpError(409, "该请求标识已用于历史日记账，请使用新的请求标识")
    _date_and_total(data, amount=data["income"] or data["expense"])
    entry = CashJournalEntry.objects.create(
        **{field: data[field] for field in FIELDS},
        created_by=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
        source_kind=source_kind,
    )
    write_links(actor, entry, targets)
    _revision(entry, actor, "created")
    CashJournalOperation.objects.create(
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
        entry=entry,
    )
    return serialize_entry(entry, history=True, actor=actor)


@finance_read("cash", refresh=True)
@transaction.atomic
def cash_append_allocations(actor, entry_id, data):
    lock_structure_mutation()
    actor = _authorize(actor, write=True, lock=True, operation="allocate")
    require_payload(actor, "cash", data)
    data = _validate(CashAllocationAppend, data)
    entry = get_object_or_404(CashJournalEntry.objects.select_for_update(), pk=entry_id)
    if entry.source_kind == "LEGACY":
        raise HttpError(409, "历史日记账的来源与业务关联尚未核对，当前仅保留查询")
    digest = command_hash({"operation": "append", "entry_id": entry_id, **data})
    targets = resolve_links(actor, data["allocations"], income=entry.income > ZERO)
    previous = command_replay(actor, data["idempotency_key"], digest)
    if previous:
        return serialize_entry(entry, history=True, actor=actor)
    if entry.version != data["version"] or entry.status != "ACTIVE" or entry.is_opening:
        raise HttpError(409, "日记账已变更或不能追加关联，请刷新后重试")
    allocated = entry.allocations.aggregate(total=Sum("amount"))["total"] or ZERO
    _date_and_total(data, amount=(entry.income or entry.expense) - allocated)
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
