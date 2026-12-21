"""CLI-specific receipts reuse controlled file validation and durable reservations."""

import hashlib
import json
import re
from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.cli import CliError

from ..dto.cli_files import CLI_PROJECT_FILE_PURPOSES
from ..models import CliFileUpload, FileObject
from . import controlled_files
from .file_locations import get_file_storage
from .file_uploads import LEASE, MAX_ATTEMPTS, _authorize, _deadline, _referenced


def validate_key(key):
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", key):
        raise CliError("INVALID_IDEMPOTENCY_KEY", 422)
    return key


def projection(row):
    return dict(
        file_id=row.pk,
        project_id=row.project_id,
        original_name=row.original_name,
        content_type=row.content_type,
        size=row.size,
        purpose=row.purpose,
    )


def reserve_replay(actor, registration):
    receipt = CliFileUpload.objects.filter(
        actor=actor, idempotency_key=registration["idempotency_key"]
    ).first()
    if receipt is None:
        return None
    if receipt.digest != registration["digest"]:
        raise CliError("IDEMPOTENCY_CONFLICT", 409)
    row = receipt.file_object
    if row.status == "READY":
        if (
            row.purpose == "REQUIREMENT_ATTACHMENT"
            and row.owner_kind == "REQUIREMENT_STAGING"
            and row.created_at <= timezone.now() - timedelta(hours=24)
        ):
            raise CliError("UPLOAD_UNAVAILABLE", 409)
        return row
    if row.status == "UPLOAD_RESERVED":
        deadline = _deadline(row.details, "upload_expires_at")
        if deadline and deadline > timezone.now():
            raise CliError("EXECUTION_OUTCOME_UNKNOWN", 409)
    raise CliError("UPLOAD_UNAVAILABLE", 409)


def cli_upload_file(
    actor,
    *,
    project_id,
    purpose,
    upload,
    idempotency_key,
    operation_revision,
    grant_id=None,
    request_id="",
):
    key = validate_key(idempotency_key)
    if operation_revision != "1":
        raise CliError("CONTRACT_MISMATCH", 409)
    if purpose == "REQUIREMENT_ATTACHMENT":
        if project_id is not None:
            raise CliError("INVALID_PARAMS", 422)
        from .requirement_files import stage_requirement_file

        return projection(
            stage_requirement_file(
                actor,
                upload,
                "CLI",
                cli_registration={
                    "idempotency_key": key,
                    "grant_id": grant_id,
                    "request_id": request_id,
                },
            )
        )
    if not project_id or purpose not in CLI_PROJECT_FILE_PURPOSES:
        raise CliError("INVALID_PARAMS", 422)
    # Decode once using the same bounded validation as browser uploads.
    from .file_validation import validate_upload

    data, _content_type, _extension = validate_upload(upload)
    upload.seek(0)
    digest = hashlib.sha256(
        json.dumps(
            dict(
                revision=operation_revision,
                project_id=project_id,
                purpose=purpose,
                checksum=hashlib.sha256(data).hexdigest(),
                size=len(data),
                name=upload.name,
            ),
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    row = controlled_files.upload_file(
        actor,
        project_id,
        purpose,
        upload,
        cli_registration=dict(
            idempotency_key=key, digest=digest, grant_id=grant_id, request_id=request_id
        ),
    )
    return projection(row)


def cli_upload_result(actor, idempotency_key):
    receipt = CliFileUpload.objects.filter(
        actor=actor, idempotency_key=validate_key(idempotency_key)
    ).first()
    if receipt is None:
        return {"status": "NOT_OBSERVED"}
    row = receipt.file_object
    if row.purpose == "REQUIREMENT_ATTACHMENT":
        from modules.annotation.services import authorize_requirement_upload

        authorize_requirement_upload(actor, "CLI")
    else:
        controlled_files._project(actor, row.project_id, purpose=row.purpose, write=True)
    if row.status == "READY":
        return {"status": "SUCCEEDED", "result": projection(row)}
    deadline = _deadline(row.details, "upload_expires_at")
    status = (
        "UPLOADING"
        if row.status == "UPLOAD_RESERVED" and deadline and deadline > timezone.now()
        else row.status
    )
    return {"status": status}


CLEANUP_STATES = {"REQUESTED", "DELETING", "DELETE_FAILED", "DELETED"}


def discover_cli_file_cleanup_candidates(*, limit=100):
    ids = list(
        CliFileUpload.objects.filter(
            file_object__owner_kind="PROJECT",
            status__in=["READY", "CANDIDATE"],
            ready_at__lte=timezone.now() - timedelta(hours=24),
        )
        .order_by("updated_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    for pk in ids:
        snapshot = CliFileUpload.objects.get(pk=pk)
        with transaction.atomic():
            row = FileObject.objects.select_for_update().get(pk=snapshot.file_object_id)
            receipt = CliFileUpload.objects.select_for_update().get(pk=pk)
            if receipt.status not in {"READY", "CANDIDATE"}:
                continue
            receipt.status = (
                "CANDIDATE" if row.status == "READY" and not _referenced(row) else "READY"
            )
            receipt.save(update_fields=["status", "updated_at"])
    return len(ids)


def my_cli_file_cleanup_candidates(actor):
    result = []
    for receipt in (
        CliFileUpload.objects.filter(actor=actor, status__in=["CANDIDATE", *CLEANUP_STATES])
        .select_related("file_object")
        .order_by("pk")
    ):
        row = receipt.file_object
        try:
            controlled_files._project(actor, row.project_id, purpose=row.purpose, write=True)
        except (PermissionDenied, Http404, HttpError):
            continue
        if receipt.status == "CANDIDATE" and (row.status != "READY" or _referenced(row)):
            continue
        result.append(
            {
                **projection(row),
                "status": receipt.status,
                "ready_at": receipt.ready_at,
                "confirmed_at": receipt.confirmed_at,
                "error_code": receipt.error_code,
            }
        )
    return result


def _locked_receipt(actor, file_id):
    registration = (
        CliFileUpload.objects.filter(actor=actor, file_object_id=file_id)
        .select_related("file_object")
        .first()
    )
    if registration is None:
        raise Http404
    snapshot = registration.file_object
    _authorize(actor, "PROJECT", str(snapshot.project_id), snapshot.purpose)
    row = FileObject.objects.select_for_update().get(pk=file_id)
    receipt = CliFileUpload.objects.select_for_update().filter(actor=actor, file_object=row).first()
    if receipt is None:
        raise Http404
    return row, receipt


def confirm_cli_file_cleanup(actor, file_id):
    from ..tasks import execute_cli_file_cleanup as task

    with transaction.atomic():
        row, receipt = _locked_receipt(actor, file_id)
        if receipt.status in CLEANUP_STATES:
            return {"file_id": file_id, "status": receipt.status}
        if (
            receipt.status != "CANDIDATE"
            or row.status != "READY"
            or not receipt.ready_at
            or receipt.ready_at > timezone.now() - timedelta(hours=24)
            or _referenced(row)
        ):
            raise HttpError(409, "文件尚不可清理或已被引用")
        row.status = "CLI_DELETE_REQUESTED"
        row.save(update_fields=["status", "updated_at"])
        receipt.status = "REQUESTED"
        receipt.confirmed_at = timezone.now()
        receipt.save(update_fields=["status", "confirmed_at", "updated_at"])
        controlled_files._audit(actor, row, "file.cli_cleanup_confirmed")
        transaction.on_commit(lambda: task.delay(receipt.pk), robust=True)
        return {"file_id": file_id, "status": receipt.status}


def execute_cli_file_cleanup(receipt_id):
    snapshot = CliFileUpload.objects.select_related("actor", "file_object").get(pk=receipt_id)
    claim = uuid4().hex
    with transaction.atomic(durable=True):
        try:
            row, receipt = _locked_receipt(snapshot.actor, snapshot.file_object_id)
        except (PermissionDenied, Http404, HttpError):
            # Revocation blocks the side effect. Bound retries remain observable.
            receipt = CliFileUpload.objects.select_for_update().get(pk=receipt_id)
            if (
                receipt.status in {"REQUESTED", "DELETING", "DELETE_FAILED"}
                and receipt.attempts < MAX_ATTEMPTS
            ):
                receipt.status = "DELETE_FAILED"
                receipt.attempts += 1
                receipt.error_code = "AUTHORIZATION_REVOKED"
                receipt.save(update_fields=["status", "attempts", "error_code", "updated_at"])
            return
        if (
            receipt.status not in {"REQUESTED", "DELETING", "DELETE_FAILED"}
            or not receipt.confirmed_at
            or receipt.attempts >= MAX_ATTEMPTS
            or receipt.lease_until
            and receipt.lease_until > timezone.now()
        ):
            return
        if _referenced(row) or row.status != "CLI_DELETE_REQUESTED":
            receipt.status = "DELETE_FAILED"
            receipt.error_code = "FILE_PROTECTED"
            receipt.attempts = MAX_ATTEMPTS
            receipt.save(update_fields=["status", "error_code", "attempts", "updated_at"])
            return
        receipt.status = "DELETING"
        receipt.attempts += 1
        receipt.claim = claim
        receipt.lease_until = timezone.now() + LEASE
        receipt.save(update_fields=["status", "attempts", "claim", "lease_until", "updated_at"])
    error = ""
    try:
        get_file_storage(row).delete(row.storage_key)
    except Exception:
        error = "STORAGE_DELETE_FAILED"
    with transaction.atomic(durable=True):
        row = FileObject.objects.select_for_update().get(pk=snapshot.file_object_id)
        receipt = CliFileUpload.objects.select_for_update().get(pk=receipt_id)
        if receipt.claim != claim:
            return
        receipt.status = "DELETE_FAILED" if error else "DELETED"
        receipt.error_code = error
        receipt.lease_until = None
        receipt.save(update_fields=["status", "error_code", "lease_until", "updated_at"])
        if not error:
            row.status = "DELETED"
            row.save(update_fields=["status", "updated_at"])
            controlled_files._audit(snapshot.actor, row, "file.cli_deleted")


def recover_cli_file_cleanup(*, limit=100):
    CliFileUpload.objects.filter(
        status="DELETING", attempts__gte=MAX_ATTEMPTS, lease_until__lte=timezone.now()
    ).update(status="DELETE_FAILED", error_code="RETRIES_EXHAUSTED")
    for pk in (
        CliFileUpload.objects.filter(
            Q(lease_until__isnull=True) | Q(lease_until__lte=timezone.now()),
            status__in=["REQUESTED", "DELETING", "DELETE_FAILED"],
            attempts__lt=MAX_ATTEMPTS,
        )
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    ):
        execute_cli_file_cleanup(pk)
