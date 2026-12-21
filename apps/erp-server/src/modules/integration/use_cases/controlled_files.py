"""Storage operations are separated from the short authorization/DB transaction."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import PurePath
from time import monotonic
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import FileObject
from ..storage import validate_storage_key
from .file_locations import get_file_storage
from .file_previews import inspect_preview, preview_response
from .file_validation import validate_upload

PURPOSES = {"EVIDENCE", "ACCEPTANCE", "PROFIT", "OUTPUT", "SIGNING", "INVOICE"}
COST_PURPOSES = {"POSITION_COST_IMPORT_SOURCE", "POSITION_COST_IMPORT_CONTENT"}
SOCIAL_RECEIPT_PURPOSES = {"SOCIAL_SECURITY_RECEIPT"}
INVOICE_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
}
INVOICE_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def _project(actor, project_id, *, purpose, write=False, lock=False, file_id=None):
    from modules.annotation.services import project_file_access

    return project_file_access(
        actor, project_id, purpose=purpose, write=write, lock=lock, file_id=file_id
    )


def _audit(actor, row, action):
    record_business_operation(
        actor=actor,
        action=action,
        object_type="controlled_file",
        object_id=row.pk,
        after={
            "project_id": row.project_id,
            "owner_kind": row.owner_kind,
            "owner_reference": row.owner_reference,
            "purpose": row.purpose,
            "size": row.size,
            "content_type": row.content_type,
        },
    )


def upload_file(actor, project_id, purpose, upload, *, cli_registration=None):
    _project(actor, project_id, purpose=purpose, write=True)
    if purpose not in PURPOSES:
        raise HttpError(422, "文件用途不合法")
    if purpose == "OUTPUT" and PurePath(upload.name).suffix.lower() not in {".csv", ".xlsx"}:
        raise HttpError(422, "产出文件必须为 CSV 或 XLSX")
    data, content_type, extension = validate_upload(upload)
    if purpose != "OUTPUT" and extension == ".csv":
        raise HttpError(422, "CSV 仅允许用于产出文件")
    if purpose == "EVIDENCE" and not content_type.startswith("image/"):
        raise HttpError(422, "验收截图必须为图片")
    if purpose == "INVOICE" and (
        content_type not in INVOICE_TYPES or extension not in INVOICE_EXTENSIONS
    ):
        raise HttpError(422, "发票文件须为 PDF 或常见图片格式")
    return store_owned_file(
        actor,
        owner_kind="PROJECT",
        owner_reference=str(project_id),
        purpose=purpose,
        data=data,
        original_name=upload.name,
        content_type=content_type,
        cli_registration=cli_registration,
    )


def canonical_owner_reference(owner_kind, owner_reference):
    reference = str(owner_reference)
    if owner_kind == "REQUIREMENT_STAGING" and len(reference) <= 64:
        return reference
    if owner_kind in {"PROJECT", "PAYROLL_SOCIAL_RECEIPT"}:
        if (
            not reference.isascii()
            or not reference.isdecimal()
            or int(reference) <= 0
            or len(reference) > 64
        ):
            raise HttpError(422, "文件归属不合法")
        return str(int(reference))
    if owner_kind == "POSITION_COST_IMPORT":
        try:
            return str(UUID(reference))
        except (ValueError, AttributeError):
            raise HttpError(422, "文件归属不合法") from None
    raise HttpError(422, "文件归属或用途不合法")


def _owner(actor, *, owner_kind, owner_reference, purpose, write=False, lock=False, file_id=None):
    reference = canonical_owner_reference(owner_kind, owner_reference)
    if owner_kind == "REQUIREMENT_STAGING" and purpose == "REQUIREMENT_ATTACHMENT" and write:
        from modules.annotation.services import authorize_requirement_upload

        return authorize_requirement_upload(actor, reference)
    if owner_kind == "PROJECT" and purpose in PURPOSES:
        return _project(
            actor,
            int(reference),
            purpose=purpose,
            write=write,
            lock=lock,
            file_id=file_id,
        )
    if owner_kind == "POSITION_COST_IMPORT" and purpose in COST_PURPOSES:
        from modules.payroll import services as payroll

        access = getattr(payroll, "position_cost_import_file_access", None)
        if access is None:
            raise PermissionDenied("文件归属授权服务未启用")
        return access(actor, reference, write=write, purpose=purpose)
    if owner_kind == "PAYROLL_SOCIAL_RECEIPT" and purpose in SOCIAL_RECEIPT_PURPOSES:
        from modules.payroll import services as payroll

        access = getattr(payroll, "social_security_receipt_file_access", None)
        if access is None:
            raise PermissionDenied("文件归属授权服务未启用")
        return access(actor, reference, write=write, purpose=purpose)
    raise HttpError(422, "文件归属或用途不合法")


def upload_social_security_receipt(actor, task_id: int, upload):
    """受控上传社保增减员回执凭证（仅允许 PDF 或常见图片格式，经统一 FileObject 存储）。"""
    reference = canonical_owner_reference("PAYROLL_SOCIAL_RECEIPT", task_id)
    _owner(
        actor,
        owner_kind="PAYROLL_SOCIAL_RECEIPT",
        owner_reference=reference,
        purpose="SOCIAL_SECURITY_RECEIPT",
        write=True,
    )
    data, content_type, extension = validate_upload(upload)
    if content_type not in INVOICE_TYPES or extension not in INVOICE_EXTENSIONS:
        raise HttpError(422, "社保办理回执凭证仅支持 PDF、PNG、JPG、WEBP 格式")
    return store_owned_file(
        actor,
        owner_kind="PAYROLL_SOCIAL_RECEIPT",
        owner_reference=reference,
        purpose="SOCIAL_SECURITY_RECEIPT",
        data=data,
        original_name=upload.name,
        content_type=content_type,
    )


def store_owned_file(
    actor,
    *,
    owner_kind,
    owner_reference,
    purpose,
    data: bytes,
    original_name: str,
    content_type: str,
    cli_registration=None,
):
    from .file_uploads import store_owned_file as execute

    return execute(
        actor,
        owner_kind=owner_kind,
        owner_reference=owner_reference,
        purpose=purpose,
        data=data,
        original_name=original_name,
        content_type=content_type,
        cli_registration=cli_registration,
    )


def cleanup_unpublished_files(*, limit=100):
    from .file_uploads import cleanup_unpublished_files as execute

    return execute(limit=limit)


@dataclass(frozen=True)
class _FileReferenceProof:
    actor_id: int
    file_id: int
    project_id: int
    purpose: str
    write: bool
    fingerprint: str
    expires_at: float


def _file_fingerprint(row):
    return hashlib.sha256(
        json.dumps(
            {
                key: getattr(row, key)
                for key in (
                    "id",
                    "status",
                    "storage_key",
                    "storage_backend",
                    "storage_location",
                    "owner_kind",
                    "owner_reference",
                    "project_id",
                    "purpose",
                    "checksum",
                    "size",
                    "content_type",
                    "original_name",
                    "uploader_id",
                )
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _authorized_file_reference(actor, file_id, *, project_id, purpose, write, row=None):
    if row is None:
        row = get_object_or_404(FileObject, pk=file_id, status="READY")
    elif row.status != "READY":
        # A locked prefetch must answer exactly like the READY lookup (404 "Not Found"), yet
        # stay an HttpError so callers that bind files reject cleanup-requested rows.
        raise HttpError(404, "Not Found")
    if (
        row.owner_kind != "PROJECT"
        or row.project_id != project_id
        or (purpose is not None and row.purpose != purpose)
    ):
        raise HttpError(422, "文件与项目或用途不匹配")
    _project(actor, project_id, purpose=row.purpose, write=write, file_id=row.pk)
    validate_storage_key(row.storage_key)
    return row


def inspect_file_reference(actor, file_id, *, project_id, purpose=None, write=True, lock=False):
    """Authorize database metadata and return a safe binding without storage IO."""
    rows = FileObject.objects.select_for_update() if lock else FileObject.objects.all()
    row = get_object_or_404(rows, pk=file_id, status="READY")
    row = _authorized_file_reference(
        actor, file_id, project_id=project_id, purpose=purpose, write=write, row=row
    )
    return {"file_id": row.pk, "fingerprint": _file_fingerprint(row)}


def prepare_file_reference(actor, file_id, *, project_id, purpose=None, write=True):
    """Authorize and probe before entering the caller's business transaction."""
    row = _authorized_file_reference(
        actor,
        file_id,
        project_id=project_id,
        purpose=purpose,
        write=write,
    )
    fingerprint = _file_fingerprint(row)
    if not get_file_storage(row).exists(row.storage_key):
        raise HttpError(422, "凭证存储对象不存在，请重新上传")
    return _FileReferenceProof(
        actor.pk,
        row.pk,
        project_id,
        row.purpose,
        write,
        fingerprint,
        monotonic() + 60,
    )


def validate_file_reference(
    actor,
    file_id,
    *,
    project_id,
    purpose=None,
    write=True,
    prepared=None,
):
    rows = (
        FileObject.objects.select_for_update()
        if connection.in_atomic_block
        else FileObject.objects.all()
    )
    current = rows.filter(pk=file_id).first()
    if prepared is not None and (
        not isinstance(prepared, _FileReferenceProof)
        or current is None
        or prepared.actor_id != actor.pk
        or prepared.file_id != file_id
        or prepared.project_id != project_id
        or prepared.write != write
        or prepared.purpose != current.purpose
        or (purpose is not None and prepared.purpose != purpose)
        or prepared.expires_at < monotonic()
        or prepared.fingerprint != _file_fingerprint(current)
    ):
        raise HttpError(409, "文件已更新或校验已失效，请重新提交")
    row = _authorized_file_reference(
        actor,
        file_id,
        project_id=project_id,
        purpose=purpose,
        write=write,
        row=current,
    )
    if prepared is None and row.purpose in {"SIGNING", "INVOICE"}:
        if connection.in_atomic_block:
            raise HttpError(409, "请先完成文件存储校验后重新提交")
        if not get_file_storage(row).exists(row.storage_key):
            raise HttpError(422, "凭证存储对象不存在，请重新上传")
    return row


def _download_row(actor, file_id, *, allowed_project_purposes):
    rows = FileObject.objects.filter(pk=file_id, status="READY")
    if allowed_project_purposes is not None:
        rows = rows.filter(owner_kind="PROJECT", purpose__in=allowed_project_purposes)
    row = get_object_or_404(rows)
    _owner(
        actor,
        owner_kind=row.owner_kind,
        owner_reference=str(row.project_id) if row.owner_kind == "PROJECT" else row.owner_reference,
        purpose=row.purpose,
        file_id=row.pk,
    )
    return row


def _preview(actor, file_id, *, allowed_project_purposes):
    row = _download_row(actor, file_id, allowed_project_purposes=allowed_project_purposes)
    validate_storage_key(row.storage_key)
    storage = get_file_storage(row)
    if not storage.exists(row.storage_key):
        raise HttpError(404, "文件不存在，请联系管理员核查")
    with storage.open(row.storage_key, "rb") as stream:
        data, info = inspect_preview(stream, name=row.original_name, size=row.size)
    current = _download_row(actor, file_id, allowed_project_purposes=allowed_project_purposes)
    if _file_fingerprint(row) != _file_fingerprint(current):
        raise HttpError(409, "文件已更新，请重新打开")
    return row, data, info


def file_info(actor, file_id, *, allowed_project_purposes=None):
    row, _data, info = _preview(actor, file_id, allowed_project_purposes=allowed_project_purposes)
    _audit(actor, row, "file.info_read")
    return info


def download_file(actor, file_id, *, preview=False, allowed_project_purposes=None):
    if preview:
        row, data, info = _preview(
            actor, file_id, allowed_project_purposes=allowed_project_purposes
        )
        response = preview_response(data, info)
        _audit(actor, row, "file.previewed")
        return response
    row = _download_row(actor, file_id, allowed_project_purposes=allowed_project_purposes)
    validate_storage_key(row.storage_key)
    storage = get_file_storage(row)
    if not storage.exists(row.storage_key):
        raise HttpError(404, "文件不存在，请联系管理员核查")
    stream = storage.open(row.storage_key, "rb")
    try:
        current = _download_row(actor, file_id, allowed_project_purposes=allowed_project_purposes)
        if _file_fingerprint(row) != _file_fingerprint(current):
            raise HttpError(409, "文件已更新，请重新打开")
        _audit(actor, row, "file.downloaded")
        response = FileResponse(
            stream,
            as_attachment=True,
            filename=row.original_name,
            content_type=row.content_type,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except Exception:
        stream.close()
        raise
