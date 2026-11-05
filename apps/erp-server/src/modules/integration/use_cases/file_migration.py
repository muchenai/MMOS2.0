"""Inventory first, exact-key copy, full readback, then fenced location publication."""

import hashlib
import os
import stat
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta
from pathlib import PurePosixPath
from types import SimpleNamespace
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.base import File
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.iam.services import interactive_login_forbidden, person_access_ended

from ..models import FileMigrationBatch, FileMigrationItem, FileObject, ProjectIncentiveAttachment
from ..storage import OwnedUploadConflict, save_owned_upload, validate_storage_key
from ..storage_profiles import legacy_media_root, migration_target_location, profile_digest
from .file_locations import get_file_storage

LEASE = timedelta(minutes=15)
RENEW_INTERVAL = timedelta(minutes=1)
ORPHAN_EXTENSIONS = {".csv", ".xlsx", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".docx"}
SAFE_ERRORS = {
    "source_missing",
    "source_unsafe",
    "source_changed",
    "source_metadata_invalid",
    "target_content_conflict",
    "registered_metadata_changed",
    "orphan_now_registered",
    "migration_lease_stale",
    "file_storage_profile_changed",
    "source_profile_changed",
}


def _outside_transaction():
    if connection.in_atomic_block:
        raise ValueError("file_migration_outer_transaction")


def _actor(actor, *, lock=False):
    users = get_user_model().objects
    if lock:
        users = users.select_for_update()
    current = users.filter(
        pk=getattr(actor, "pk", None),
        is_active=True,
        is_superuser=True,
        is_integration_principal=False,
    ).first()
    if (
        current is None
        or interactive_login_forbidden(current.pk)
        or person_access_ended(current.pk)
    ):
        raise PermissionDenied("file_migration_permission_denied")
    return current


def _uuid(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("file_migration_id_invalid") from None


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024)
    )


def _root():
    root = legacy_media_root()
    for path in (root, *root.parents):
        if _linked(path.lstat()):
            raise ValueError("source_unsafe")
    if not root.is_dir():
        raise ValueError("source_missing")
    return root.resolve(strict=True)


def _source_profile(root):
    return profile_digest({"kind": "legacy_media_root", "path": os.path.normcase(str(root))})


def _safe_path(root, key):
    try:
        validate_storage_key(key)
    except Exception:
        raise ValueError("source_unsafe") from None
    path = root
    for part in key.split("/"):
        path = path / part
        info = path.lstat()
        if _linked(info):
            raise ValueError("source_unsafe")
    if not stat.S_ISREG(info.st_mode) or not path.resolve(strict=True).is_relative_to(root):
        raise ValueError("source_unsafe")
    return path


def _stat_identity(info):
    # Windows stat/fstat disagree on ctime semantics. Content is independently hashed.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@contextmanager
def _open_source(root, key):
    try:
        path = _safe_path(root, key)
        before = _stat_identity(path.stat())
        descriptor = os.open(
            path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        )
        with os.fdopen(descriptor, "rb") as stream:
            if _stat_identity(os.fstat(stream.fileno())) != before:
                raise ValueError("source_changed")
            _safe_path(root, key)
            yield stream
            if (
                _stat_identity(os.fstat(stream.fileno())) != before
                or _stat_identity(_safe_path(root, key).stat()) != before
            ):
                raise ValueError("source_changed")
    except FileNotFoundError:
        raise ValueError("source_missing") from None


def _hash(stream):
    checksum, size = hashlib.sha256(), 0
    while chunk := stream.read(1024 * 1024):
        checksum.update(chunk)
        size += len(chunk)
    return size, checksum.hexdigest()


def _snapshot(row):
    fields = [
        "pk",
        "status",
        "storage_key",
        "storage_backend",
        "storage_location",
        "size",
        "checksum",
    ]
    if isinstance(row, FileObject):
        fields += ["uploader_id", "project_id", "owner_kind", "owner_reference", "purpose"]
    else:
        fields += ["source_id", "generation", "instance_code", "group", "identity", "current"]
    return {field: getattr(row, field) for field in fields}


def _registered_rows():
    return (
        FileObject.objects.exclude(storage_key__isnull=True).exclude(storage_key=""),
        ProjectIncentiveAttachment.objects.exclude(storage_key=""),
    )


def _registered(key):
    lookup = "storage_key__iexact" if os.name == "nt" else "storage_key"
    return any(query.filter(**{lookup: key}).exists() for query in _registered_rows())


def _audit(actor, batch, action, **values):
    record_business_operation(
        actor=actor,
        action=action,
        object_type="file_migration",
        object_id=actor.pk,
        after={"batch_id": str(batch.pk), **values},
    )


def _item(batch, kind, path, row=None):
    identity = profile_digest([kind, row.pk if row else path])
    values = {"batch": batch, "identity": identity, "kind": kind, "source_path": path}
    if row:
        field = "file_object" if kind == "FILE_OBJECT" else "incentive_attachment"
        values[field] = row
        values.update(
            source_snapshot=_snapshot(row),
            expected_size=row.size,
            expected_checksum=row.checksum,
            target_key=path,
        )
    return FileMigrationItem(**values)


def _inventory_registered(batch, root, row, kind):
    item = _item(batch, kind, row.storage_key, row)
    if row.status != "READY":
        item.state, item.error_code = "EXCLUDED", "registered_nonready"
    elif row.storage_backend == "TOS":
        item.state = "ALREADY_TOS"
    else:
        try:
            if row.storage_backend not in {"LEGACY", "LOCAL"} or row.storage_location != {}:
                raise ValueError("source_metadata_invalid")
            if row.size is None or len(row.checksum) != 64:
                raise ValueError("source_metadata_invalid")
            with _open_source(root, row.storage_key) as stream:
                if _hash(stream) != (row.size, row.checksum):
                    raise ValueError("source_changed")
        except Exception as error:
            item.state, item.error_code = "BLOCKED", _error_code(error)
    item.save()


def _scan(root, directory=None):
    directory = root if directory is None else directory
    with os.scandir(directory) as entries:
        for entry in entries:
            path = directory / entry.name
            relative = path.relative_to(root).as_posix()
            info = entry.stat(follow_symlinks=False)
            if _linked(info):
                yield relative, False
            elif stat.S_ISDIR(info.st_mode):
                yield from _scan(root, path)
            else:
                yield relative, stat.S_ISREG(info.st_mode)


def _error_code(error):
    if isinstance(error, ValueError) and str(error) in SAFE_ERRORS:
        return str(error)
    return "file_migration_io_failed"


def create_file_migration_inventory(actor):
    _outside_transaction()
    actor = _actor(actor)
    root, target = _root(), migration_target_location()
    batch = FileMigrationBatch.objects.create(
        actor=actor, source_profile=_source_profile(root), target_location=target
    )
    known = set()
    try:
        for kind, rows in zip(
            ("FILE_OBJECT", "INCENTIVE_ATTACHMENT"), _registered_rows(), strict=True
        ):
            for row in rows.iterator():
                known.add(os.path.normcase(row.storage_key))
                _inventory_registered(batch, root, row, kind)
        for path, regular in _scan(root):
            if os.path.normcase(path) in known or _registered(path):
                continue
            item = _item(batch, "UNREGISTERED", path)
            suffix = PurePosixPath(path).suffix.lower()
            if not regular or suffix not in ORPHAN_EXTENSIONS:
                item.state = "BLOCKED"
                item.error_code = "unregistered_type_unapproved" if regular else "source_unsafe"
            else:
                try:
                    with _open_source(root, path) as stream:
                        item.expected_size, item.expected_checksum = _hash(stream)
                    path_hash = hashlib.sha256(path.encode()).hexdigest()
                    item.target_key = (
                        f"legacy-unregistered/{path_hash}/{item.expected_checksum}{suffix}"
                    )
                except Exception as error:
                    item.state, item.error_code = "BLOCKED", _error_code(error)
            item.save()
        with transaction.atomic():
            actor = _actor(actor, lock=True)
            batch.state = "READY"
            batch.save(update_fields=["state", "updated_at"])
            _audit(actor, batch, "file_migration.inventoried", item_count=batch.items.count())
    except Exception:
        FileMigrationBatch.objects.filter(pk=batch.pk).update(
            state="FAILED", error_code="inventory_incomplete"
        )
        raise
    return _finish(actor, batch.pk)


def _batch(actor, batch_id, *, validate_profile=True):
    actor = _actor(actor)
    batch = FileMigrationBatch.objects.get(pk=_uuid(batch_id), actor=actor)
    if validate_profile:
        if batch.state in {"INVENTORYING", "FAILED"}:
            raise ValueError("file_migration_inventory_incomplete")
        if batch.target_location != migration_target_location():
            raise ValueError("file_storage_profile_changed")
        if batch.source_profile != _source_profile(_root()):
            raise ValueError("source_profile_changed")
    return batch


def _row(item, *, lock=False):
    model, pk = (
        (FileObject, item.file_object_id)
        if item.file_object_id
        else (ProjectIncentiveAttachment, item.incentive_attachment_id)
    )
    if pk is None:
        return None
    query = model.objects.select_for_update() if lock else model.objects
    return query.get(pk=pk)


def _matches_transition(row, item, backend, location):
    expected = {**item.source_snapshot, "storage_backend": backend, "storage_location": location}
    return _snapshot(row) == expected


def register_local_file_locations(actor, batch_id):
    _outside_transaction()
    batch = _batch(actor, batch_id)
    root = _root()
    for item in batch.items.filter(state__in=["PENDING", "FAILED"]):
        if item.kind == "UNREGISTERED":
            continue
        try:
            with _open_source(root, item.source_path) as stream:
                if _hash(stream) != (item.expected_size, item.expected_checksum):
                    raise ValueError("source_changed")
            _batch(actor, batch.pk)
            with transaction.atomic():
                current_actor = _actor(actor, lock=True)
                current = FileMigrationItem.objects.select_for_update().get(pk=item.pk)
                if current.state not in {"PENDING", "FAILED"}:
                    continue
                row = _row(current, lock=True)
                if _snapshot(row) != current.source_snapshot and not _matches_transition(
                    row, current, "LOCAL", {}
                ):
                    raise ValueError("registered_metadata_changed")
                if row.storage_backend == "LEGACY":
                    row.storage_backend, row.storage_location = "LOCAL", {}
                    row.save(update_fields=["storage_backend", "storage_location", "updated_at"])
                current.source_snapshot = _snapshot(row)
                current.state, current.error_code = "PENDING", ""
                current.save(update_fields=["source_snapshot", "state", "error_code", "updated_at"])
                _audit(current_actor, batch, "file_migration.registered", item_id=str(current.pk))
        except PermissionDenied:
            raise
        except Exception as error:
            FileMigrationItem.objects.filter(pk=item.pk, state__in=["PENDING", "FAILED"]).update(
                state="FAILED", error_code=_error_code(error)
            )
    return _finish(actor, batch.pk)


def _claim(actor, item_id):
    with transaction.atomic():
        _actor(actor, lock=True)
        item = (
            FileMigrationItem.objects.select_for_update(skip_locked=True).filter(pk=item_id).first()
        )
        if item is None or item.state in {"SUCCEEDED", "ALREADY_TOS", "BLOCKED", "EXCLUDED"}:
            return None
        if item.state == "COPYING" and item.lease_until and item.lease_until > timezone.now():
            return None
        item.state, item.error_code = "COPYING", ""
        item.attempts += 1
        item.lease_token, item.lease_until = uuid4(), timezone.now() + LEASE
        item.save()
        return item


def _validate_row(item):
    row = _row(item)
    if row is None:
        if _registered(item.source_path):
            raise ValueError("orphan_now_registered")
    elif _snapshot(row) != item.source_snapshot and not _matches_transition(
        row, item, "TOS", item.batch.target_location
    ):
        raise ValueError("registered_metadata_changed")


def _lease_progress(item):
    """Renew progressing work at most once per interval, fencing after taking the row lock."""
    next_renewal = timezone.now()

    def progress():
        nonlocal next_renewal
        if timezone.now() < next_renewal:
            return
        with transaction.atomic():
            current = FileMigrationItem.objects.select_for_update().get(pk=item.pk)
            now = timezone.now()
            if (
                current.state != "COPYING"
                or current.lease_token != item.lease_token
                or current.lease_until is None
                or current.lease_until <= now
            ):
                raise ValueError("migration_lease_stale")
            current.lease_until = now + LEASE
            current.save(update_fields=["lease_until", "updated_at"])
        next_renewal = now + RENEW_INTERVAL

    return progress


class _ProgressFile(File):
    """Retain Django/SDK file semantics while checking progress around stream reads."""

    def __init__(self, stream, name, progress):
        super().__init__(stream, name=name)
        self._progress = progress

    def read(self, size=-1):
        self._progress()
        chunk = self.file.read(size)
        self._progress()
        return chunk


def _copy(item, root, storage):
    _validate_row(item)
    expected = item.expected_size, item.expected_checksum
    progress = _lease_progress(item)
    with _open_source(root, item.source_path) as source:
        stream = _ProgressFile(source, item.target_key, progress)
        if _hash(stream) != expected:
            raise ValueError("source_changed")
        stream.seek(0)
        try:
            save_owned_upload(storage, item.target_key, stream)
        except OwnedUploadConflict:
            pass
        except Exception:
            # An acknowledged failure can still have stored the complete object.
            # Readback is the only acceptable proof of the intended target bytes.
            progress()
            if not storage.exists(item.target_key):
                raise
        with storage.open(item.target_key, "rb") as remote:
            if _hash(_ProgressFile(remote, item.target_key, progress)) != expected:
                raise ValueError("target_content_conflict")
        stream.seek(0)
        if _hash(stream) != expected:
            raise ValueError("source_changed")


def _publish(actor, batch, item):
    # All path and network validation is outside the short publication transaction.
    _batch(actor, batch.pk)
    with transaction.atomic():
        actor = _actor(actor, lock=True)
        current = FileMigrationItem.objects.select_for_update().get(pk=item.pk)
        if (
            current.state != "COPYING"
            or current.lease_token != item.lease_token
            or current.lease_until <= timezone.now()
        ):
            raise ValueError("migration_lease_stale")
        row = _row(current, lock=True)
        if row is None:
            if _registered(item.source_path):
                raise ValueError("orphan_now_registered")
        else:
            if _snapshot(row) != current.source_snapshot and not _matches_transition(
                row, current, "TOS", batch.target_location
            ):
                raise ValueError("registered_metadata_changed")
            row.storage_backend, row.storage_location = "TOS", batch.target_location
            row.save(update_fields=["storage_backend", "storage_location", "updated_at"])
        current.state, current.error_code = "SUCCEEDED", ""
        current.lease_token = current.lease_until = None
        current.save()
        _audit(actor, batch, "file_migration.copied", item_id=str(current.pk), kind=current.kind)


def run_file_migration(actor, batch_id, *, limit=100, item_id=None):
    _outside_transaction()
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("file_migration_limit_invalid")
    batch = _batch(actor, batch_id)
    root = _root()
    storage = get_file_storage(
        SimpleNamespace(storage_backend="TOS", storage_location=batch.target_location)
    )
    query = batch.items.filter(
        Q(state__in=["PENDING", "FAILED"]) | Q(state="COPYING", lease_until__lte=timezone.now())
    )
    if item_id is not None:
        selected = _uuid(item_id)
        if not batch.items.filter(pk=selected).exists():
            raise ValueError("file_migration_item_invalid")
        query = query.filter(pk=selected)
    ids = list(query.order_by("created_at", "pk").values_list("pk", flat=True)[:limit])
    for pk in ids:
        _batch(actor, batch.pk)
        item = _claim(actor, pk)
        if item is None:
            continue
        try:
            _copy(item, root, storage)
            _publish(actor, batch, item)
        except PermissionDenied:
            raise
        except Exception as error:
            FileMigrationItem.objects.filter(
                pk=item.pk, state="COPYING", lease_token=item.lease_token
            ).update(
                state="FAILED", error_code=_error_code(error), lease_token=None, lease_until=None
            )
    return _finish(actor, batch.pk)


def file_migration_status(actor, batch_id):
    batch = _batch(actor, batch_id, validate_profile=False)
    items = list(batch.items.order_by("created_at", "pk"))
    counts = dict(Counter(item.state for item in items))
    state = batch.state
    if state not in {"INVENTORYING", "FAILED"}:
        unfinished = any(
            item.state not in {"SUCCEEDED", "ALREADY_TOS", "EXCLUDED"} for item in items
        )
        state = "PARTIAL" if unfinished else "COMPLETE"
    return {
        "batch_id": str(batch.pk),
        "state": state,
        "counts": counts,
        "items": [
            {
                "id": str(item.pk),
                "kind": item.kind,
                "source_path": item.source_path,
                "target_key": item.target_key,
                "expected_size": item.expected_size,
                "expected_checksum": item.expected_checksum,
                "file_id": item.file_object_id,
                "incentive_attachment_id": item.incentive_attachment_id,
                "state": item.state,
                "error_code": item.error_code,
                "attempts": item.attempts,
            }
            for item in items
        ],
    }


def _finish(actor, batch_id):
    with transaction.atomic():
        batch = FileMigrationBatch.objects.select_for_update().get(pk=batch_id)
        result = file_migration_status(actor, batch.pk)
        batch.state, batch.counts = result["state"], result["counts"]
        batch.save(update_fields=["state", "counts", "updated_at"])
    return result
