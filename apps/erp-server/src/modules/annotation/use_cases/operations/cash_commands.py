"""Versioned cash maintenance; no automatic import of legacy receipts."""

import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError
from pydantic import ValidationError

from modules.audit.services import record_business_operation

from ...cash_schemas import CashEntryCreate, CashEntryUpdate, CashEntryVoid
from ...models.cash_journal import CashJournalAllocation, CashJournalEntry, CashJournalRevision
from .cash_queries import _authorize, entry_snapshot, serialize_entry

FIELDS = ("business_date", "payer", "summary", "income", "expense", "is_opening", "remarks")


def _validate(schema, data, *, partial=False):
    try:
        return schema.model_validate(data).model_dump(exclude_unset=partial)
    except ValidationError:
        raise HttpError(422, "日记账日期、金额或字段值不合法") from None


def _allocations(entry, allocations):
    existing = {str(item.pk): item for item in entry.allocations.all()}
    retained = set()
    for allocation in allocations:
        identity = str(allocation["id"]) if allocation.get("id") else None
        if identity and (identity not in existing or identity in retained):
            raise HttpError(422, "业务分配标识不属于当前日记账或重复")
        values = {key: allocation[key] for key in ("category", "object_key", "amount")}
        if identity:
            row = existing[identity]
            for field, value in values.items():
                setattr(row, field, value)
            row.save(update_fields=list(values))
        else:
            row = CashJournalAllocation.objects.create(entry=entry, **values)
        retained.add(str(row.pk))
    entry.allocations.exclude(pk__in=retained).delete()


def _revision(entry, actor, action, *, reason="", before=None):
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
        before=before or {},
        after={"version": entry.version, "status": entry.status},
    )


def _check_version(entry, version):
    if entry.version != version:
        raise HttpError(409, "日记账已被修改，请重新读取后再保存")
    if entry.status != "ACTIVE":
        raise HttpError(409, "已作废日记账不能再修改")


@transaction.atomic
def cash_create_entry(actor, data):
    actor = _authorize(actor, write=True, lock=True)
    data = _validate(CashEntryCreate, data)
    digest = hashlib.sha256(
        json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()
    existing = CashJournalEntry.objects.filter(
        created_by=actor, idempotency_key=data["idempotency_key"]
    ).first()
    if existing:
        if existing.request_hash != digest:
            raise HttpError(409, "幂等标识已用于不同的日记账内容")
        return serialize_entry(existing, history=True)
    entry = CashJournalEntry.objects.create(
        **{field: data[field] for field in FIELDS},
        created_by=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
    )
    _allocations(entry, data["allocations"])
    _revision(entry, actor, "created")
    return serialize_entry(entry, history=True)


@transaction.atomic
def cash_update_entry(actor, entry_id, data):
    actor = _authorize(actor, write=True, lock=True)
    patch = _validate(CashEntryUpdate, data, partial=True)
    entry = get_object_or_404(CashJournalEntry.objects.select_for_update(), pk=entry_id)
    _check_version(entry, patch["version"])
    before = {"version": entry.version, "status": entry.status}
    combined = {field: patch.get(field, getattr(entry, field)) for field in FIELDS}
    _validate(CashEntryCreate, {**combined, "idempotency_key": entry.idempotency_key})
    for field, value in combined.items():
        setattr(entry, field, value)
    if "allocations" in patch:
        # Partial dumps retain only supplied fields; each allocation still gets its defaults.
        full_allocations = CashEntryUpdate.model_validate(data).model_dump()["allocations"]
        _allocations(entry, full_allocations)
    entry.version += 1
    entry.save(update_fields=[*FIELDS, "version", "updated_at"])
    _revision(entry, actor, "updated", before=before)
    return serialize_entry(entry, history=True)


@transaction.atomic
def cash_void_entry(actor, entry_id, data):
    actor = _authorize(actor, write=True, lock=True)
    data = _validate(CashEntryVoid, data)
    entry = get_object_or_404(CashJournalEntry.objects.select_for_update(), pk=entry_id)
    _check_version(entry, data["version"])
    before = {"version": entry.version, "status": entry.status}
    entry.status = "VOIDED"
    entry.version += 1
    entry.save(update_fields=["status", "version", "updated_at"])
    _revision(entry, actor, "voided", reason=data["reason"], before=before)
    return serialize_entry(entry, history=True)
