"""Durable per-occurrence original files; independent of money/project readiness."""

import hashlib
import json
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..dto.finance_approval_source import FinanceApprovalSourceError
from ..feishu.finance_approval_attachments import (
    MAX_ATTACHMENT_BYTES,
    download_attachment_bytes,
)
from ..feishu.finance_approval_client import FeishuFinanceApprovalClient
from ..models import FinanceApprovalRecord, PartTimeAttachmentArchive
from .finance_approval_source import _attachment_controls, _unique
from .finance_part_time_snapshot import part_time_source_snapshot


def _manifest(record_id, generation):
    snapshot = part_time_source_snapshot(record_id, generation=generation)
    if snapshot["status"] != "APPROVED" or not snapshot["completeness"].get("attachments"):
        raise FinanceApprovalSourceError("part_time_manifest_unavailable")
    return snapshot


def _item(snapshot, attachment_id):
    for item in snapshot["attachments"]:
        if item["occurrence_key"] == attachment_id:
            return item
    raise FinanceApprovalSourceError("part_time_attachment_missing")


def _stored_digest(archive):
    if archive.content_digest:
        return archive.content_digest
    if not archive.storage_name or not default_storage.exists(archive.storage_name):
        raise FinanceApprovalSourceError("part_time_attachment_changed")
    with default_storage.open(archive.storage_name, "rb") as handle:
        data = handle.read(MAX_ATTACHMENT_BYTES + 1)
    if not data or len(data) > MAX_ATTACHMENT_BYTES:
        raise FinanceApprovalSourceError("part_time_attachment_changed")
    return hashlib.sha256(data).hexdigest()


def _enqueue(record_id, attachment_id, generation, *, verify_source=False):
    from ..tasks import archive_part_time_attachment_task

    archive_part_time_attachment_task.delay(
        record_id,
        attachment_id,
        generation=generation,
        verify_source=verify_source,
    )


def _import(record_id, attachment_id, generation):
    from modules.annotation import services as annotation_services

    annotation_services.request_part_time_attachment_import(
        record_id, attachment_id, generation=generation
    )


def queue_part_time_attachments(record_id, *, generation, verify_source=False):
    with transaction.atomic():
        snapshot = _manifest(record_id, generation)
        for item in snapshot["attachments"]:
            archive, _ = PartTimeAttachmentArchive.objects.get_or_create(
                record_id=record_id,
                occurrence_key=item["occurrence_key"],
                defaults={"source_reference": item["source_reference"], "generation": generation},
            )
            should_verify = verify_source or archive.source_reference != item["source_reference"]
            transaction.on_commit(
                lambda key=item["occurrence_key"], check=should_verify: _enqueue(
                    record_id, key, generation, verify_source=check
                ),
                robust=True,
            )
    return len(snapshot["attachments"])


@sensitive_variables()
def _download(snapshot, saved):
    source = FeishuFinanceApprovalClient(
        definitions=settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS
    ).fetch_instance("PROJECT_PAYMENT", snapshot["source"]["instance_code"])
    if str(source.status).upper() != "APPROVED" or source.reverted:
        raise FinanceApprovalSourceError("part_time_source_changed")
    controls = json.loads(source.form_json, object_pairs_hook=_unique)
    matches = []
    for control in _attachment_controls(controls):
        if control.get("id") == saved.get("source_field_id") and isinstance(
            control.get("value"), list
        ):
            matches.extend(control["value"])
    ordinal = 0
    for item in snapshot["attachments"]:
        if item["occurrence_key"] == saved["occurrence_key"]:
            break
        if item.get("source_field_id") == saved.get("source_field_id"):
            ordinal += 1
    expected = sum(
        item.get("source_field_id") == saved.get("source_field_id")
        for item in snapshot["attachments"]
    )
    if len(matches) != expected:
        raise FinanceApprovalSourceError("part_time_attachment_changed")
    return download_attachment_bytes(matches[ordinal])


def verify_part_time_attachment_content(record, snapshot):
    """Compare every already archived attachment with the current source bytes."""
    if (
        record.approval_type != "PROJECT_PAYMENT"
        or not record.approved_generation
        or snapshot.get("conclusion") != "APPROVED"
        or not snapshot.get("source_completeness", {}).get("attachments", True)
    ):
        return
    frozen = part_time_source_snapshot(record.pk, generation=record.approved_generation)
    previous = frozen.get("attachments", [])
    current = snapshot.get("attachments", [])
    if not previous:
        return
    if len(previous) != len(current):
        raise FinanceApprovalSourceError("part_time_attachment_changed")
    current_snapshot = deepcopy(frozen)
    current_snapshot["attachments"] = []
    archives = {
        archive.occurrence_key: archive
        for archive in PartTimeAttachmentArchive.objects.filter(record_id=record.pk).filter(
            Q(state="ARCHIVED") | Q(storage_name__gt="") | Q(content_digest__gt="")
        )
    }
    for index, (old, item) in enumerate(zip(previous, current, strict=True), 1):
        if old.get("source_field_id") != item.get("source_field_id"):
            raise FinanceApprovalSourceError("part_time_attachment_changed")
        occurrence_key = old.get("occurrence_key") or f"{record.pk}:attachment:{index}"
        current_snapshot["attachments"].append({**item, "occurrence_key": occurrence_key})
        archive = archives.get(occurrence_key)
        if archive is None:
            continue
        expected_digest = _stored_digest(archive)
        data = _download(current_snapshot, current_snapshot["attachments"][-1])
        if hashlib.sha256(data).hexdigest() != expected_digest:
            raise FinanceApprovalSourceError("part_time_attachment_changed")


def archive_part_time_attachment(record_id, attachment_id, *, generation, verify_source=False):
    token = uuid4()
    with transaction.atomic():
        snapshot = _manifest(record_id, generation)
        saved = _item(snapshot, attachment_id)
        archive, _ = PartTimeAttachmentArchive.objects.select_for_update().get_or_create(
            record_id=record_id,
            occurrence_key=attachment_id,
            defaults={"generation": generation, "source_reference": saved["source_reference"]},
        )
        was_archived = archive.state == "ARCHIVED"
        source_changed = archive.source_reference != saved["source_reference"]
        source_check_required = verify_source or source_changed
        if archive.state == "ARCHIVED" and not source_check_required:
            transaction.on_commit(
                lambda: _import(record_id, attachment_id, generation), robust=True
            )
            return
        now = timezone.now()
        if archive.attempts >= 4 or archive.lease_until and archive.lease_until > now:
            return
        archive.state, archive.lease, archive.lease_until = (
            "DOWNLOADING",
            token,
            now + timedelta(minutes=5),
        )
        archive.attempts += 1
        if not archive.storage_name:
            archive.storage_name = f"part-time-approvals/{record_id}/{archive.pk}/{uuid4().hex}.bin"
        archive.save()
    try:
        # The reserved path survives a crash between storage write and DB publication.
        if default_storage.exists(archive.storage_name) and not source_check_required:
            with default_storage.open(archive.storage_name, "rb") as handle:
                data = handle.read(MAX_ATTACHMENT_BYTES + 1)
        else:
            data = _download(snapshot, saved)
            digest = hashlib.sha256(data).hexdigest()
            if (
                source_check_required
                and (archive.content_digest or was_archived)
                and digest != _stored_digest(archive)
            ):
                raise FinanceApprovalSourceError("part_time_attachment_changed")
            storage_exists = default_storage.exists(archive.storage_name)
            if storage_exists and not (archive.content_digest or was_archived):
                default_storage.delete(archive.storage_name)
                storage_exists = False
            if not storage_exists:
                stored = default_storage.save(archive.storage_name, ContentFile(data))
                if stored != archive.storage_name:
                    raise FinanceApprovalSourceError("part_time_storage_collision")
        if not data or len(data) > MAX_ATTACHMENT_BYTES:
            raise FinanceApprovalSourceError("finance_approval_attachment_too_large")
        with transaction.atomic():
            _manifest(record_id, generation)
            current = PartTimeAttachmentArchive.objects.select_for_update().get(pk=archive.pk)
            if current.lease != token:
                return
            current.source_reference = saved["source_reference"]
            current.state, current.content_digest, current.byte_count = (
                "ARCHIVED",
                hashlib.sha256(data).hexdigest(),
                len(data),
            )
            current.lease = current.lease_until = None
            current.error_code = ""
            current.generation = generation
            current.save()
            transaction.on_commit(
                lambda: _import(record_id, attachment_id, generation), robust=True
            )
    except Exception as error:
        code = (
            error.code
            if isinstance(error, FinanceApprovalSourceError)
            else "part_time_archive_failed"
        )
        PartTimeAttachmentArchive.objects.filter(pk=archive.pk, lease=token).update(
            state="FAILED", error_code=code, lease=None, lease_until=None, updated_at=timezone.now()
        )


def read_part_time_attachment(record_id, attachment_id, *, generation):
    with transaction.atomic():
        snapshot = _manifest(record_id, generation)
        _item(snapshot, attachment_id)
        archive = PartTimeAttachmentArchive.objects.get(
            record_id=record_id, occurrence_key=attachment_id, state="ARCHIVED"
        )
        with default_storage.open(archive.storage_name, "rb") as handle:
            data = handle.read(MAX_ATTACHMENT_BYTES + 1)
        if (
            len(data) != archive.byte_count
            or hashlib.sha256(data).hexdigest() != archive.content_digest
        ):
            raise FinanceApprovalSourceError("part_time_archive_corrupt")
        return data


def recover_part_time_attachments(*, limit=100):
    if not 1 <= limit <= 100:
        raise ValueError("invalid_limit")
    records = FinanceApprovalRecord.objects.filter(
        approval_type="PROJECT_PAYMENT", conclusion="APPROVED", approved_generation__gt=0
    ).order_by("updated_at", "pk")
    count = 0
    for record in records.iterator():
        if count >= limit:
            break
        try:
            queue_part_time_attachments(record.pk, generation=record.approved_generation)
        except FinanceApprovalSourceError:
            continue
        FinanceApprovalRecord.objects.filter(pk=record.pk).update(updated_at=timezone.now())
        count += 1
    return count


@transaction.atomic
def retry_part_time_processing(actor, record_id, *, version):
    from django.shortcuts import get_object_or_404
    from ninja.errors import HttpError

    from modules.annotation.services import (
        lock_finance_settlement,
        queue_part_time_approval_cost,
        reset_part_time_cost_failures,
        reset_part_time_import_failures,
    )

    from .finance_approval_access import actor_for_finance, finance_record_rows

    actor = actor_for_finance(actor, write=True)
    pointer = get_object_or_404(finance_record_rows(actor), pk=record_id)
    lock_finance_settlement()
    snapshot = part_time_source_snapshot(record_id, generation=pointer.approved_generation)
    if snapshot["status"] != "APPROVED":
        raise FinanceApprovalSourceError("part_time_source_ineligible")
    record = FinanceApprovalRecord.objects.get(pk=record_id)
    if type(version) is not int or version != record.version:
        raise HttpError(409, "记录已更新")
    PartTimeAttachmentArchive.objects.filter(record=record).filter(
        Q(state="FAILED") | Q(state="DOWNLOADING", lease_until__lte=timezone.now())
    ).update(attempts=0, error_code="", state="PENDING", lease=None, lease_until=None)
    reset_part_time_import_failures(record.pk)
    reset_part_time_cost_failures(record.pk)
    record.version += 1
    record.save(update_fields=["version", "updated_at"])
    transaction.on_commit(
        lambda: queue_part_time_approval_cost(record.pk, generation=snapshot["generation"]),
        robust=True,
    )
    if snapshot["completeness"].get("attachments"):
        transaction.on_commit(
            lambda: queue_part_time_attachments(record.pk, generation=snapshot["generation"]),
            robust=True,
        )
    return {"id": record.pk, "version": record.version}
