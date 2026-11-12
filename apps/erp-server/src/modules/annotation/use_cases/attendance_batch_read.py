"""Fenced batch reading and recoverable finite dispatch; no I/O under database locks."""

from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from modules.integration import services as integration

from ..models import AttendanceBatch, AttendanceBatchRow
from .attendance_batches import _submit_auth, save_preview
from .monthly_attendance import (
    ACTIVE,
    FIELDS,
    MAX_ATTEMPTS,
    _raw_value,
    _reserve_dispatch,
    _terminal_failure,
)


def _locked(batch_id):
    return get_object_or_404(
        AttendanceBatch.objects.select_for_update(of=("self",)).select_related("actor"), pk=batch_id
    )


def _result(batch):
    return dict(id=batch.pk, read_status=batch.read_status, error_code=batch.error_code)


def read_attendance_batch(batch_id):
    now, token = timezone.now(), str(uuid4())
    with transaction.atomic():
        batch = _locked(batch_id)
        if batch.read_status not in ACTIVE or (
            batch.read_status == "RUNNING"
            and batch.lease_expires_at
            and batch.lease_expires_at > now
        ):
            return _result(batch)
        try:
            _submit_auth(batch.actor)
        except PermissionDenied:
            _terminal_failure(batch, "authorization_revoked")
            return _result(batch)
        if batch.attempt >= MAX_ATTEMPTS:
            _terminal_failure(batch, "retry_exhausted")
            return _result(batch)
        batch.read_status, batch.lease_token = "RUNNING", token
        batch.attempt += 1
        batch.lease_expires_at = now + timedelta(minutes=5)
        batch.save(update_fields=["read_status", "attempt", "lease_token", "lease_expires_at"])
    try:
        snapshot = integration.read_attendance_sheet_source(
            integration.ProjectTableLocator(**batch.source_snapshot["locator"])
        )
        if (
            not snapshot.complete
            or snapshot.errors
            or not snapshot.revision
            or not snapshot.content_digest
        ):
            raise integration.ProjectTableSourceError("incomplete_source")
        positions = [row.source_row for row in snapshot.rows]
        if (
            any(type(pos) is not int or pos < 1 for pos in positions)
            or len(set(positions)) != len(positions)
            or not {"员工编号", "成员", "项目编号", "项目名称"}.issubset(snapshot.headers)
        ):
            raise integration.ProjectTableSourceError("invalid_source_rows")
        rows = [
            AttendanceBatchRow(
                batch=batch,
                source_row=row.source_row,
                raw_values=_raw_value(
                    {
                        FIELDS[k]: value
                        for k, value in row.values.items()
                        if k in FIELDS and k in snapshot.headers
                    }
                ),
            )
            for row in snapshot.rows
        ]
    except Exception as error:
        with transaction.atomic():
            batch = _locked(batch_id)
            if batch.lease_token != token:
                return _result(batch)
            missing = [
                c
                for c in getattr(error, "missing_columns", ())
                if c in integration.ATTENDANCE_COLUMNS
            ]
            if missing:
                batch.missing_columns = missing
                _terminal_failure(batch, "missing_columns")
                return _result(batch)
            if batch.attempt >= MAX_ATTEMPTS:
                _terminal_failure(batch, "source_read_failed")
            else:
                batch.read_status, batch.error_code = "QUEUED", "source_read_failed"
                batch.lease_token, batch.lease_expires_at = "", None
                batch.dispatch_status, batch.dispatch_token, batch.dispatched_at = "READY", "", None
                batch.save()
            return _result(batch)
    with transaction.atomic():
        batch = _locked(batch_id)
        if batch.lease_token != token:
            return _result(batch)
        try:
            auth = _submit_auth(batch.actor)
        except PermissionDenied:
            _terminal_failure(batch, "authorization_revoked")
            return _result(batch)
        AttendanceBatchRow.objects.bulk_create(rows)
        batch.source_snapshot.update(
            revision=snapshot.revision,
            content_digest=snapshot.content_digest,
            read_at=timezone.now().isoformat(),
        )
        batch.missing_columns = [
            c for c in integration.ATTENDANCE_COLUMNS if c not in snapshot.headers
        ]
        batch.read_status, batch.error_code = "SUCCEEDED", ""
        batch.finished_at = timezone.now()
        batch.lease_token, batch.lease_expires_at = "", None
        save_preview(batch, auth, {})
        if not batch.valid_count:
            _terminal_failure(batch, "no_valid_rows")
        return _result(batch)


def enqueue_attendance_batch(batch_id, dispatch_token=None):
    from ..tasks import read_attendance_batch_task

    with transaction.atomic():
        batch = _locked(batch_id)
        if batch.read_status != "QUEUED":
            return False
        if dispatch_token is None:
            if batch.dispatch_status in {"RESERVED", "SENDING", "SENT"}:
                return False
            dispatch_token = _reserve_dispatch(batch, timezone.now())
        if (
            not dispatch_token
            or batch.dispatch_token != dispatch_token
            or batch.dispatch_status != "RESERVED"
        ):
            return False
        batch.dispatch_status = "SENDING"
        batch.save(update_fields=["dispatch_status"])
    try:
        read_attendance_batch_task.delay(batch_id)
        state = "SENT"
    except Exception:
        state = "FAILED"
    AttendanceBatch.objects.filter(
        pk=batch_id, read_status="QUEUED", dispatch_token=dispatch_token, dispatch_status="SENDING"
    ).update(dispatch_status=state)
    return state == "SENT"


def recover_attendance_batches(*, limit=100, stale_seconds=300):
    if (
        type(limit) is not int
        or not 1 <= limit <= 100
        or type(stale_seconds) is not int
        or stale_seconds < 0
    ):
        raise ValueError("Invalid attendance recovery bounds")
    now = timezone.now()
    cutoff = now - timedelta(seconds=stale_seconds)
    ids = list(
        AttendanceBatch.objects.filter(
            Q(read_status="QUEUED") & (Q(dispatched_at__isnull=True) | Q(dispatched_at__lte=cutoff))
            | Q(read_status="RUNNING", lease_expires_at__lte=now)
        )
        .order_by("created_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    count = 0
    for pk in ids:
        with transaction.atomic():
            batch = _locked(pk)
            if batch.read_status == "RUNNING":
                if not batch.lease_expires_at or batch.lease_expires_at > now:
                    continue
                if batch.attempt >= MAX_ATTEMPTS:
                    _terminal_failure(batch, "retry_exhausted")
                    continue
                batch.read_status, batch.lease_token, batch.lease_expires_at = "QUEUED", "", None
                batch.save(update_fields=["read_status", "lease_token", "lease_expires_at"])
            if (
                batch.read_status != "QUEUED"
                or batch.dispatched_at
                and batch.dispatched_at > cutoff
            ):
                continue
            token = _reserve_dispatch(batch, now)
            if token:
                transaction.on_commit(
                    lambda pk=pk, token=token: enqueue_attendance_batch(pk, token)
                )
                count += 1
    return count
