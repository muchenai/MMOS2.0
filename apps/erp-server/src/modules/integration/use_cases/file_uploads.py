"""Committed upload ownership, short publication transactions, and bounded recovery."""

import hashlib
import logging
from datetime import datetime, timedelta
from pathlib import PurePath
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from ..models import CliFileUpload, FileMigrationItem, FileObject
from ..storage import OwnedUploadConflict, save_owned_upload, validate_storage_key
from .file_locations import capture_file_storage, get_file_storage

LEASE = timedelta(minutes=15)
MAX_ATTEMPTS = 5
RECOVERABLE = {"UPLOAD_RESERVED", "UPLOAD_CLEANUP_PENDING", "UPLOAD_CLEANED"}
logger = logging.getLogger(__name__)


def _fresh_actor(actor, *, lock):
    users = get_user_model().objects
    if lock:
        users = users.select_for_update()
    current = users.filter(pk=actor.pk, is_active=True).first()
    if current is None:
        raise PermissionDenied("当前用户不可执行文件操作")
    return current


def _authorize(actor, owner_kind, owner_reference, purpose):
    from .controlled_files import _owner

    actor = _fresh_actor(
        actor, lock=owner_kind in {"POSITION_COST_IMPORT", "PAYROLL_SOCIAL_RECEIPT"}
    )
    _owner(
        actor,
        owner_kind=owner_kind,
        owner_reference=owner_reference,
        purpose=purpose,
        write=True,
        lock=True,
    )
    return actor


def _ready_replay(actor, *, owner_kind, owner_reference, purpose, checksum, size):
    if owner_kind != "POSITION_COST_IMPORT":
        return None
    row = FileObject.objects.filter(
        status="READY",
        owner_kind=owner_kind,
        owner_reference=owner_reference,
        purpose=purpose,
    ).first()
    if row and (row.uploader_id != actor.pk or row.checksum != checksum or row.size != size):
        raise HttpError(409, "该归属已保存不同的文件内容")
    return row


def _owned_reservation(row):
    try:
        token = row.details["upload_token"]
        if UUID(token).hex != token:
            return False
        expected_key = f"controlled/{token}{PurePath(row.original_name).suffix.lower()}"
        return (
            row.storage_backend in {"LOCAL", "TOS"}
            and row.storage_key == expected_key
            and row.uploader_id is not None
            and row.size is not None
            and len(row.checksum) == 64
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def _deadline(details, key):
    try:
        value = datetime.fromisoformat(details[key])
        return value if timezone.is_aware(value) else None
    except (KeyError, TypeError, ValueError):
        return None


def _referenced(row):
    # Migration accounting keeps its FK and receipt after cleanup; it is not a
    # business consumer. Every other relation still protects the file.
    return any(
        relation.related_model._base_manager.filter(**{relation.field.attname: row.pk}).exists()
        for relation in FileObject._meta.related_objects
        if not (
            relation.related_model in {FileMigrationItem, CliFileUpload}
            and relation.field.name == "file_object"
        )
    )


def _reserve(
    actor, *, owner_kind, owner_reference, purpose, data, name, content_type, cli_registration=None
):
    checksum = hashlib.sha256(data).hexdigest()
    with transaction.atomic(durable=True):
        actor = _authorize(actor, owner_kind, owner_reference, purpose)
        replay = _ready_replay(
            actor,
            owner_kind=owner_kind,
            owner_reference=owner_reference,
            purpose=purpose,
            checksum=checksum,
            size=len(data),
        )
        if replay:
            return replay
        if cli_registration:
            from .cli_files import reserve_replay

            replay = reserve_replay(actor, cli_registration)
            if replay:
                return replay
        backend, location = capture_file_storage()
        token = uuid4().hex
        key = f"controlled/{token}{PurePath(name).suffix.lower()}"
        validate_storage_key(key)
        row = FileObject.objects.create(
            status="UPLOAD_RESERVED",
            storage_key=key,
            original_name=name,
            content_type=content_type,
            size=len(data),
            checksum=checksum,
            uploader=actor,
            project_id=int(owner_reference) if owner_kind == "PROJECT" else None,
            purpose=purpose,
            storage_backend=backend,
            storage_location=location,
            owner_kind=owner_kind,
            owner_reference=owner_reference,
            details={
                "upload_token": token,
                "upload_expires_at": (timezone.now() + LEASE).isoformat(),
                "cleanup_attempts": 0,
            },
        )
        if cli_registration:
            CliFileUpload.objects.create(actor=actor, file_object=row, **cli_registration)
        return row


def _publish(actor, reservation):
    from .controlled_files import _audit, _file_fingerprint

    with transaction.atomic(durable=True):
        actor = _authorize(
            actor,
            reservation.owner_kind,
            reservation.owner_reference,
            reservation.purpose,
        )
        replay = _ready_replay(
            actor,
            owner_kind=reservation.owner_kind,
            owner_reference=reservation.owner_reference,
            purpose=reservation.purpose,
            checksum=reservation.checksum,
            size=reservation.size,
        )
        row = FileObject.objects.select_for_update().get(pk=reservation.pk)
        if replay:
            if row.pk != replay.pk and row.status in RECOVERABLE:
                row.status = "UPLOAD_CLEANUP_PENDING"
                row.save(update_fields=["status", "updated_at"])
            return replay
        expires = _deadline(row.details, "upload_expires_at")
        if (
            row.status != "UPLOAD_RESERVED"
            or not expires
            or expires <= timezone.now()
            or row.details.get("upload_token") != reservation.details["upload_token"]
            or _file_fingerprint(row) != _file_fingerprint(reservation)
        ):
            raise HttpError(409, "上传已失效，请重新提交")
        row.status = "READY"
        row.save(update_fields=["status", "updated_at"])
        CliFileUpload.objects.filter(file_object=row).update(
            status="READY", ready_at=timezone.now()
        )
        _audit(actor, row, "file.uploaded")
        return row


def _request_cleanup(reservation, *, conflict=False):
    with transaction.atomic(durable=True):
        row = FileObject.objects.select_for_update().filter(pk=reservation.pk).first()
        if not row or row.status == "READY" or not _owned_reservation(row):
            return False
        if row.details.get("upload_token") != reservation.details["upload_token"]:
            return False
        if row.status == "UPLOAD_KEY_CONFLICT":
            return False
        if _referenced(row):
            row.status = "UPLOAD_PROTECTED"
        elif conflict:
            # Existing bytes may belong to someone else. Never delete this key.
            row.status = "UPLOAD_KEY_CONFLICT"
        else:
            # A late writer can arrive after a cleanup probe. Keep the durable
            # tombstone and give this newly observed write its own bounded retry.
            if row.status == "UPLOAD_CLEANED":
                row.details["cleanup_attempts"] = 0
            row.status = "UPLOAD_CLEANUP_PENDING"
        row.save(update_fields=["status", "details", "updated_at"])
        return row.status == "UPLOAD_CLEANUP_PENDING"


def _cleanup_safely(reservation, *, conflict=False):
    try:
        if _request_cleanup(reservation, conflict=conflict):
            _cleanup_ids([reservation.pk])
    except Exception:
        # The reservation was committed before IO, including when DB queries
        # cannot currently establish whether publication committed successfully.
        logger.error("controlled_file_cleanup_deferred", extra={"file_id": reservation.pk})


def store_owned_file(
    actor,
    *,
    owner_kind,
    owner_reference,
    purpose,
    data,
    original_name,
    content_type,
    cli_registration=None,
):
    from .controlled_files import canonical_owner_reference

    reference = canonical_owner_reference(owner_kind, owner_reference)
    name = PurePath(original_name.replace("\\", "/")).name[:255]
    if not name or not content_type or len(content_type) > 100 or not isinstance(data, bytes):
        raise HttpError(422, "文件内容或名称不合法")
    reservation = _reserve(
        actor,
        owner_kind=owner_kind,
        owner_reference=reference,
        purpose=purpose,
        data=data,
        name=name,
        content_type=content_type,
        cli_registration=cli_registration,
    )
    if reservation.status == "READY":
        return reservation
    # capture_file_storage initialized the lazy storage. Pin that same actual
    # write instance so settings changes cannot move this reserved upload.
    storage = default_storage._wrapped
    content = ContentFile(data, name=name)
    content.content_type = content_type
    try:
        saved = save_owned_upload(storage, reservation.storage_key, content)
        if saved != reservation.storage_key:
            raise RuntimeError("reserved_upload_key_changed")
        result = _publish(actor, reservation)
    except OwnedUploadConflict:
        _cleanup_safely(reservation, conflict=True)
        raise HttpError(409, "上传键已存在，请重新提交") from None
    except Exception:
        _cleanup_safely(reservation)
        raise
    if result.pk != reservation.pk:
        _cleanup_safely(reservation)
    return result


def _cleanup_ids(ids):
    report = {"deleted": 0, "failed": 0}
    for pk in ids:
        now = timezone.now()
        claim = uuid4().hex
        with transaction.atomic(durable=True):
            row = FileObject.objects.select_for_update().filter(pk=pk).first()
            if (
                not row
                or row.status not in RECOVERABLE
                or not _owned_reservation(row)
                or row.details.get("cleanup_attempts", MAX_ATTEMPTS) >= MAX_ATTEMPTS
            ):
                continue
            if row.status == "UPLOAD_RESERVED":
                expires = _deadline(row.details, "upload_expires_at")
                if not expires or expires > now:
                    continue
            if row.status == "UPLOAD_CLEANED":
                verify = _deadline(row.details, "cleanup_verify_after")
                if not verify or verify > now:
                    continue
            claimed = _deadline(row.details, "cleanup_claim_expires_at")
            if claimed and claimed > now:
                continue
            if _referenced(row):
                row.status = "UPLOAD_PROTECTED"
                row.save(update_fields=["status", "updated_at"])
                continue
            row.status = "UPLOAD_CLEANUP_PENDING"
            row.details = {
                **row.details,
                "cleanup_claim": claim,
                "cleanup_claim_expires_at": (now + LEASE).isoformat(),
                "cleanup_attempts": row.details["cleanup_attempts"] + 1,
            }
            row.save(update_fields=["status", "details", "updated_at"])
        failed = False
        try:
            validate_storage_key(row.storage_key)
            get_file_storage(row).delete(row.storage_key)
        except Exception:
            failed = True
        with transaction.atomic(durable=True):
            current = FileObject.objects.select_for_update().get(pk=pk)
            if (
                current.status != "UPLOAD_CLEANUP_PENDING"
                or current.details.get("cleanup_claim") != claim
            ):
                continue
            current.details.pop("cleanup_claim", None)
            current.details.pop("cleanup_claim_expires_at", None)
            current.details["cleanup_last_attempt_at"] = timezone.now().isoformat()
            if failed:
                current.details["cleanup_error"] = "storage_delete_failed"
                report["failed"] += 1
                logger.error("controlled_file_cleanup_failed", extra={"file_id": pk})
            else:
                current.status = "UPLOAD_CLEANED"
                current.details["cleanup_verify_after"] = (timezone.now() + LEASE).isoformat()
                current.details.pop("cleanup_error", None)
                report["deleted"] += 1
            current.save(update_fields=["status", "details", "updated_at"])
    return report


def cleanup_unpublished_files(*, limit=100):
    now = timezone.now().isoformat()
    ids = list(
        FileObject.objects.filter(
            Q(status="UPLOAD_CLEANUP_PENDING")
            | Q(status="UPLOAD_RESERVED", details__upload_expires_at__lte=now)
            | Q(status="UPLOAD_CLEANED", details__cleanup_verify_after__lte=now),
            storage_backend__in=["LOCAL", "TOS"],
            details__cleanup_attempts__lt=MAX_ATTEMPTS,
        )
        .order_by("pk")
        .values_list("pk", flat=True)[: min(max(int(limit), 0), 100)]
    )
    return _cleanup_ids(ids)
