"""Storage operations are separated from the short authorization/DB transaction."""

import hashlib
import logging
from pathlib import PurePath
from uuid import uuid4

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import FileObject
from .file_validation import validate_upload

PURPOSES = {"EVIDENCE", "ACCEPTANCE", "PROFIT", "OUTPUT", "SIGNING", "INVOICE"}
INVOICE_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
}
INVOICE_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
logger = logging.getLogger(__name__)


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
            "purpose": row.purpose,
            "size": row.size,
            "content_type": row.content_type,
        },
    )


def upload_file(actor, project_id, purpose, upload):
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
    name = PurePath(upload.name.replace("\\", "/")).name[:255]
    key = default_storage.save(f"controlled/{uuid4().hex}{extension}", ContentFile(data))
    try:
        with transaction.atomic():
            _project(actor, project_id, purpose=purpose, write=True, lock=True)
            row = FileObject.objects.create(
                status="READY",
                storage_key=key,
                original_name=name,
                content_type=content_type,
                size=len(data),
                checksum=hashlib.sha256(data).hexdigest(),
                uploader=actor,
                project_id=project_id,
                purpose=purpose,
            )
            _audit(actor, row, "file.uploaded")
            return row
    except Exception:
        try:
            default_storage.delete(key)
        except Exception:
            logger.error("controlled_file_cleanup_failed")
        raise


def validate_file_reference(actor, file_id, *, project_id, purpose=None, write=True):
    row = get_object_or_404(FileObject, pk=file_id, status="READY")
    if row.project_id != project_id or (purpose is not None and row.purpose != purpose):
        raise HttpError(422, "文件与项目或用途不匹配")
    _project(actor, project_id, purpose=row.purpose, write=write, file_id=row.pk)
    if purpose in {"SIGNING", "INVOICE"} and not default_storage.exists(row.storage_key):
        raise HttpError(422, "凭证存储对象不存在，请重新上传")
    return row


def download_file(actor, file_id, *, preview=False):
    row = get_object_or_404(FileObject, pk=file_id, status="READY")
    _project(actor, row.project_id, purpose=row.purpose, file_id=row.pk)
    if preview and (
        row.purpose != "SIGNING"
        or row.content_type not in {"image/png", "image/jpeg", "image/webp", "application/pdf"}
    ):
        raise HttpError(422, "该文件不支持在线预览，请下载查看")
    if not default_storage.exists(row.storage_key):
        raise HttpError(404, "文件不存在，请联系管理员核查")
    stream = default_storage.open(row.storage_key, "rb")
    try:
        _audit(actor, row, "file.previewed" if preview else "file.downloaded")
        response = FileResponse(
            stream,
            as_attachment=not preview,
            filename=row.original_name,
            content_type=row.content_type,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        if preview:
            response["Content-Security-Policy"] = "sandbox; default-src 'none'"
        return response
    except Exception:
        stream.close()
        raise
