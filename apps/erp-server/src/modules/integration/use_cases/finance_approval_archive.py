"""Durable per-occurrence original files; independent of money/project readiness."""

import hashlib
import json
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage, default_storage
from django.db import transaction
from django.db.models import Count, Exists, F, IntegerField, OuterRef, Q, Subquery, Value
from django.db.models.expressions import RawSQL
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..dto.finance_approval_source import FinanceApprovalSourceError
from ..feishu.finance_approval_attachments import (
    MAX_ATTACHMENT_BYTES,
    download_attachment_bytes,
)
from ..feishu.finance_approval_client import FeishuFinanceApprovalClient
from ..models import FinanceApprovalRecord, PartTimeAttachmentArchive
from ..storage import OwnedUploadConflict, save_owned_upload
from .finance_approval_source import _attachment_controls, _unique
from .finance_part_time_snapshot import part_time_source_snapshot, source_config_hash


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


_PARSED_IMPORT_STATES = ("PARSED", "PARTIAL", "FORMAT_ERROR")


def _attachment_needs_import(archive_id, generation):
    from modules.annotation.models import PartTimeSettlementImport

    return not PartTimeSettlementImport.objects.filter(
        attachment_id=archive_id,
        state__in=_PARSED_IMPORT_STATES,
        match_state="SUCCEEDED",
        generation=generation,
    ).exists()


def _import(record_id, attachment_id, generation):
    from modules.annotation import services as annotation_services

    annotation_services.request_part_time_attachment_import(
        record_id, attachment_id, generation=generation
    )


def queue_part_time_attachments(
    record_id, *, generation, verify_source=False, skip_completed=False
):
    queued = 0
    with transaction.atomic():
        snapshot = _manifest(record_id, generation)
        for item in snapshot["attachments"]:
            archive, _ = PartTimeAttachmentArchive.objects.get_or_create(
                record_id=record_id,
                occurrence_key=item["occurrence_key"],
                defaults={"source_reference": item["source_reference"], "generation": generation},
            )
            should_verify = verify_source or archive.source_reference != item["source_reference"]
            if skip_completed and (
                (
                    archive.state == "ARCHIVED"
                    and not should_verify
                    and not _attachment_needs_import(archive.pk, generation)
                )
                or archive.error_code == "part_time_attachment_changed"
            ):
                continue
            queued += 1
            transaction.on_commit(
                lambda key=item["occurrence_key"], check=should_verify: _enqueue(
                    record_id, key, generation, verify_source=check
                ),
                robust=True,
            )
    return queued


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


def _read_storage_digest(storage_name):
    with default_storage.open(storage_name, "rb") as handle:
        existing = handle.read(MAX_ATTACHMENT_BYTES + 1)
    if not existing or len(existing) > MAX_ATTACHMENT_BYTES:
        raise FinanceApprovalSourceError("part_time_storage_collision")
    return hashlib.sha256(existing).hexdigest()


def _save_immutable_bytes(storage_name, data, digest):
    try:
        stored = save_owned_upload(default_storage, storage_name, ContentFile(data))
        if stored != storage_name:
            raise FinanceApprovalSourceError("part_time_storage_collision")
        return storage_name
    except OwnedUploadConflict:
        if _read_storage_digest(storage_name) != digest:
            raise FinanceApprovalSourceError("part_time_storage_collision") from None
        return storage_name
    except ValueError as exc:
        if str(exc) != "file_storage_backend_unsupported" or not isinstance(
            default_storage, InMemoryStorage
        ):
            raise
        if default_storage.exists(storage_name):
            if _read_storage_digest(storage_name) != digest:
                raise FinanceApprovalSourceError("part_time_storage_collision") from None
            return storage_name
        stored = default_storage.save(storage_name, ContentFile(data))
        if stored != storage_name:
            raise FinanceApprovalSourceError("part_time_storage_collision") from None
        return storage_name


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
        source_check_required = (
            verify_source or source_changed or (not was_archived and bool(archive.content_digest))
        )
        if archive.state == "ARCHIVED" and not source_check_required:
            if _attachment_needs_import(archive.pk, generation):
                transaction.on_commit(
                    lambda: _import(record_id, attachment_id, generation), robust=True
                )
            return
        now = timezone.now()
        if archive.lease_until and archive.lease_until > now:
            return
        if was_archived:
            archive.attempts = 0
        if archive.attempts >= 4:
            return
        existing_storage_name = archive.storage_name
        existing_digest = archive.content_digest
        archive.state, archive.lease, archive.lease_until = (
            "DOWNLOADING",
            token,
            now + timedelta(minutes=5),
        )
        archive.attempts += 1
        archive.save()
    try:
        if (
            existing_storage_name
            and default_storage.exists(existing_storage_name)
            and not source_check_required
        ):
            with default_storage.open(existing_storage_name, "rb") as handle:
                data = handle.read(MAX_ATTACHMENT_BYTES + 1)
            if not data or len(data) > MAX_ATTACHMENT_BYTES:
                raise FinanceApprovalSourceError("finance_approval_attachment_too_large")
            digest = hashlib.sha256(data).hexdigest()
            if existing_digest and digest != existing_digest:
                raise FinanceApprovalSourceError("part_time_attachment_changed")
            target_storage_name = existing_storage_name
        else:
            data = _download(snapshot, saved)
            if not data or len(data) > MAX_ATTACHMENT_BYTES:
                raise FinanceApprovalSourceError("finance_approval_attachment_too_large")
            digest = hashlib.sha256(data).hexdigest()
            if (
                source_check_required
                and (existing_digest or was_archived)
                and digest != _stored_digest(archive)
            ):
                raise FinanceApprovalSourceError("part_time_attachment_changed")
            if (
                existing_storage_name
                and (existing_digest or was_archived)
                and default_storage.exists(existing_storage_name)
            ):
                target_storage_name = existing_storage_name
            else:
                target_storage_name = f"part-time-approvals/{record_id}/{archive.pk}/{digest}.bin"
                _save_immutable_bytes(target_storage_name, data, digest)
        with transaction.atomic():
            _manifest(record_id, generation)
            current = PartTimeAttachmentArchive.objects.select_for_update().get(pk=archive.pk)
            if current.lease != token:
                return
            current.storage_name = target_storage_name
            current.source_reference = saved["source_reference"]
            current.state, current.content_digest, current.byte_count = (
                "ARCHIVED",
                digest,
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
    from modules.annotation.models import PartTimeSettlementImport

    from .finance_approval_access import finance_configs

    if not 1 <= limit <= 100:
        raise ValueError("invalid_limit")
    definition_code = getattr(settings, "FEISHU_FINANCE_APPROVAL_DEFINITIONS", {}).get(
        "PROJECT_PAYMENT"
    )
    if not definition_code:
        return 0
    now = timezone.now()
    archive_count = Coalesce(
        Subquery(
            PartTimeAttachmentArchive.objects.filter(record_id=OuterRef("pk"))
            .values("record_id")
            .annotate(total=Count("pk"))
            .values("total")[:1],
            output_field=IntegerField(),
        ),
        Value(0),
    )
    manifest_count = RawSQL(
        "CASE WHEN jsonb_typeof(approved_snapshot->'attachments') = 'array' "
        "THEN jsonb_array_length(approved_snapshot->'attachments') ELSE 0 END",
        [],
        output_field=IntegerField(),
    )
    needs_missing_archive = Q(manifest_count__gt=F("archive_count"))
    needs_archive = Exists(
        PartTimeAttachmentArchive.objects.filter(
            record_id=OuterRef("pk"),
            attempts__lt=4,
        )
        .exclude(state="ARCHIVED")
        .exclude(error_code="part_time_attachment_changed")
        .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
    )
    needs_missing_import = Exists(
        PartTimeAttachmentArchive.objects.filter(
            record_id=OuterRef("pk"),
            state="ARCHIVED",
            parttimesettlementimport__isnull=True,
        )
    )
    parse_retryable = (
        ~Q(state__in=_PARSED_IMPORT_STATES)
        & Q(attempts__lt=4)
        & (Q(parse_lease_until__isnull=True) | Q(parse_lease_until__lte=now))
    )
    match_retryable = (
        Q(state__in=_PARSED_IMPORT_STATES)
        & Q(match_attempts__lt=4)
        & (Q(match_lease_until__isnull=True) | Q(match_lease_until__lte=now))
    )
    needs_import_or_match = Exists(
        PartTimeSettlementImport.objects.filter(
            attachment__record_id=OuterRef("pk"),
            attachment__state="ARCHIVED",
        ).filter(
            parse_retryable
            | (match_retryable & ~Q(match_state="SUCCEEDED"))
            | ((parse_retryable | match_retryable) & ~Q(generation=OuterRef("approved_generation")))
        )
    )
    records = (
        FinanceApprovalRecord.objects.filter(
            approval_type="PROJECT_PAYMENT",
            conclusion="APPROVED",
            approved_generation__gt=0,
            config__in=finance_configs(),
            app_id=F("config__app_id"),
            tenant_key=F("config__tenant__tenant_key"),
            source_approval_code=definition_code,
            approved_config_version=F("config__version"),
            approved_config_hash=source_config_hash(),
            approved_snapshot__completeness__attachments=True,
        )
        .exclude(source_instance_code="")
        .annotate(archive_count=archive_count, manifest_count=manifest_count)
        .filter(
            needs_missing_archive | needs_archive | needs_missing_import | needs_import_or_match
        )
        .order_by("updated_at", "pk")
    )
    count = 0
    scanned = 0
    max_scan = limit * 5
    for record in records.iterator(chunk_size=limit):
        if count >= limit or scanned >= max_scan:
            break
        scanned += 1
        try:
            queued = queue_part_time_attachments(
                record.pk, generation=record.approved_generation, skip_completed=True
            )
        except FinanceApprovalSourceError:
            continue
        if queued:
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
