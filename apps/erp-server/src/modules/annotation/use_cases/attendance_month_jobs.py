"""Bounded recoverable reads; network I/O never holds month locks."""

from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.integration import services as integration

from ..attendance_month_access import require_month_access
from ..attendance_values import FIELDS, raw_value
from ..models import AttendanceMonthChange


def enqueue_change(change_id):
    from ..tasks import read_attendance_month_change_task
    from .attendance_month_changes import _change_lock

    with transaction.atomic():
        change = _change_lock(change_id)
        if change.status != "QUEUED" or change.dispatch_status not in {"READY", "FAILED"}:
            return False
        token = str(uuid4())
        change.dispatch_token = token
        change.dispatch_status = "SENDING"
        change.dispatch_attempt += 1
        change.dispatched_at = timezone.now()
        change.save(
            update_fields=["dispatch_token", "dispatch_status", "dispatch_attempt", "dispatched_at"]
        )
    try:
        read_attendance_month_change_task.delay(change_id)
        status = "SENT"
    except Exception:
        status = "FAILED"
    AttendanceMonthChange.objects.filter(
        pk=change_id, status="QUEUED", dispatch_token=token
    ).update(dispatch_status=status)
    return status == "SENT"


def read_change(change_id):
    from .attendance_month_changes import _audit, _change_lock, _save_preview

    now, token = timezone.now(), str(uuid4())
    with transaction.atomic():
        change = _change_lock(change_id)
        if (
            change.status not in {"QUEUED", "RUNNING"}
            or change.status == "RUNNING"
            and change.lease_expires_at
            and change.lease_expires_at > now
        ):
            return {"id": change.pk, "status": change.status}
        try:
            require_month_access(change.actor, change.month, submit=True)
        except (PermissionDenied, HttpError):
            change.status = "FAILED"
            change.error_code = "authorization_revoked"
            change.finished_at = now
            change.save()
            return {"id": change.pk, "status": change.status}
        if change.attempt >= 3:
            change.status = "FAILED"
            change.error_code = "retry_exhausted"
            change.finished_at = now
            change.save(update_fields=["status", "error_code", "finished_at"])
            return {"id": change.pk, "status": change.status}
        change.status = "RUNNING"
        change.attempt += 1
        change.lease_token = token
        change.lease_expires_at = now + timedelta(minutes=5)
        change.save()
    source_rows = None
    error = ""
    header_errors = []
    try:
        snapshot = integration.read_attendance_sheet_source(
            integration.ProjectTableLocator(**change.source_snapshot["locator"])
        )
        if (
            not snapshot.complete
            or snapshot.errors
            or not snapshot.revision
            or not snapshot.content_digest
        ):
            raise ValueError("incomplete_source")
        if (
            set(snapshot.headers) != set(integration.ATTENDANCE_COLUMNS)
            or len(snapshot.headers) != 11
        ):
            raise ValueError("invalid_attendance_headers")
        if len(snapshot.rows) > 10000:
            raise ValueError("source_too_large")
        positions = [r.source_row for r in snapshot.rows]
        if any(type(p) is not int or p < 1 for p in positions) or len(set(positions)) != len(
            positions
        ):
            raise ValueError("invalid_source_rows")
        source_rows = [
            (r.source_row, raw_value({FIELDS[k]: v for k, v in r.values.items() if k in FIELDS}))
            for r in snapshot.rows
        ]
    except Exception as exc:
        safe = {
            "incomplete_source",
            "invalid_attendance_headers",
            "source_permission_denied",
            "source_too_large",
            "invalid_source_rows",
            "missing_attendance_columns",
            "attendance_headers_not_found",
            "ambiguous_attendance_headers",
        }
        candidate = getattr(exc, "code", None) or str(exc)
        error = candidate if candidate in safe else "source_read_failed"
        if error == "missing_attendance_columns" and isinstance(
            exc, integration.ProjectTableSourceError
        ):
            header_errors = integration.attendance_header_error_columns(exc.missing_columns)
    with transaction.atomic():
        change = _change_lock(change_id)
        if (
            change.lease_token != token
            or not change.lease_expires_at
            or change.lease_expires_at <= timezone.now()
            or change.status != "RUNNING"
        ):
            return {"id": change.pk, "status": change.status}
        try:
            require_month_access(change.actor, change.month, submit=True)
        except (PermissionDenied, HttpError):
            error = "authorization_revoked"
        if error:
            transient = error == "source_read_failed" and change.attempt < 3
            change.status = "QUEUED" if transient else "FAILED"
            change.error_code = error
            change.missing_columns = header_errors if error == "missing_attendance_columns" else []
            change.lease_token = ""
            change.lease_expires_at = None
            change.dispatch_status = "READY"
            change.dispatched_at = None
            change.finished_at = timezone.now()
            change.version += 1
            change.save()
        else:
            change.source_snapshot.update(
                revision=str(snapshot.revision),
                content_digest=snapshot.content_digest,
                read_at=timezone.now().isoformat(),
            )
            _save_preview(change, source_rows)
        _audit(change.actor, change, "attendance.month_read")
        return {"id": change.pk, "status": change.status}


def recover_attendance_month_changes(*, limit=100):
    from .attendance_month_changes import _change_lock

    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid recovery limit")
    now = timezone.now()
    cutoff = now - timedelta(minutes=5)
    ids = list(
        AttendanceMonthChange.objects.filter(
            Q(status="RUNNING", lease_expires_at__lte=now)
            | Q(status="QUEUED", dispatched_at__lte=cutoff)
            | Q(status="QUEUED", dispatched_at__isnull=True)
        )
        .order_by("submitted_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    count = 0
    for pk in ids:
        with transaction.atomic():
            change = _change_lock(pk)
            if (
                change.status == "RUNNING"
                and change.lease_expires_at
                and change.lease_expires_at > now
                or change.status not in {"RUNNING", "QUEUED"}
            ):
                continue
            if change.status == "QUEUED" and change.dispatched_at and change.dispatched_at > cutoff:
                continue
            if change.attempt >= 3 or change.dispatch_attempt >= 6:
                change.status = "FAILED"
                change.error_code = "retry_exhausted"
                change.finished_at = now
            else:
                change.status = "QUEUED"
                change.dispatch_status = "READY"
                change.lease_token = ""
                change.lease_expires_at = None
                transaction.on_commit(lambda pk=pk: enqueue_change(pk))
                count += 1
            change.save()
    return count
