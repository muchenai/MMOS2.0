"""Private contract archives; durable reservations precede all external writes."""

import hashlib
import logging
from datetime import timedelta
from pathlib import PurePath
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import F, Q
from django.http import FileResponse
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.finance_field_catalog import CONTRACT_FIELD_KEYS

from ..feishu.contract_client import ContractClient, ContractClientError
from ..models import ContractAttachment, ContractSource
from ..storage import save_owned_upload, validate_storage_key
from .contract_access import authorize_contract
from .file_locations import capture_file_storage, get_file_storage
from .file_validation import TYPES, _office, validate_upload

FIELDS = ("合同扫描件", "合同扫描件附件")
LIMIT = 20 * 1024 * 1024
MAX_ATTEMPTS = 4
LEASE = timedelta(minutes=15)
ERRORS = {
    "contract_attachment_permission": "附件读取权限不足，请管理员检查财务应用和多维表格授权",
    "contract_attachment_source_unavailable": "飞书附件暂不可用，请稍后重试",
    "contract_attachment_source_changed": "来源配置已变化，请重新同步合同后重试",
    "contract_attachment_limit": "文件超过归档大小限制（文档 20 MB，图片 2 MB）",
    "contract_attachment_empty": "来源附件为空，请检查飞书原件",
    "contract_attachment_invalid": "文件内容、类型或大小与来源不符，请检查飞书原件",
    "contract_attachment_type": "文件格式暂不支持归档，请检查飞书原件",
    "contract_attachment_storage": "文件存储暂不可用，请稍后重试",
    "contract_attachment_dispatch": "归档任务投递失败，请重试",
    "contract_attachment_exhausted": "归档自动重试已用尽，请手动重试",
}
logger = logging.getLogger(__name__)


def _identity(source):
    return {
        key: getattr(source, key)
        for key in ("tenant_key", "app_id", "base_id", "table_id", "view_id", "company_id")
    }


def _dispatch(pk):
    from ..tasks import archive_contract_attachment_task

    try:
        archive_contract_attachment_task.delay(pk)
    except Exception:
        ContractAttachment.objects.filter(
            pk=pk, status__in=["PENDING", "FAILED"], attempts__lt=MAX_ATTEMPTS
        ).update(
            status="FAILED", error_code="contract_attachment_dispatch", attempts=F("attempts") + 1
        )
        logger.warning("Contract attachment dispatch failed: attachment_id=%s", pk)


@transaction.atomic
def prepare_contract_attachments(contract_id, *, enqueue=True):
    # Cross-module reads only; the projection writer calls this public integration service.
    from modules.annotation.models import ContractReadRecord

    row = ContractReadRecord.objects.select_related("source").get(pk=contract_id)
    source = ContractSource.objects.select_for_update().get(pk=row.source_id)
    if source.deleted_at is not None:
        raise ValueError("contract_source_deleted")
    row.refresh_from_db()
    if row.company_id != source.company_id:
        raise ValueError("contract_source_invalid")
    if row.mapping_version != source.mapping_version:
        raise ValueError("contract_attachment_source_changed")
    rows = ContractAttachment.objects.filter(source=source, source_record_id=row.source_record_id)
    rows.update(current=False)
    wanted = []
    for field in FIELDS:
        field_id = row.field_status.get(field, {}).get("source_field_id")
        if not field_id:
            continue
        for item in row.snapshot.get(field) or []:
            attachment, _ = rows.get_or_create(
                source=source,
                source_record_id=row.source_record_id,
                field_id=field_id,
                file_token=item["token"],
                defaults={
                    "field": field,
                    "name": PurePath((item.get("name") or "attachment").replace("\\", "/")).name[
                        :255
                    ]
                    or "attachment",
                    "expected_size": item.get("size"),
                    "source_identity": _identity(source),
                },
            )
            attachment.current = True
            attachment.save(update_fields=["current", "updated_at"])
            wanted.append(attachment.pk)
            if enqueue and attachment.status == "PENDING":
                transaction.on_commit(lambda pk=attachment.pk: _dispatch(pk))
    return wanted


def _validation(name, data):
    extension = PurePath(name).suffix.lower()
    if extension in {".doc", ".wps"}:
        if not data.startswith((b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"{\\rtf")):
            raise ValueError("contract_attachment_invalid")
        return "application/octet-stream", False
    if extension not in TYPES or extension == ".csv":
        raise ValueError("contract_attachment_type")
    if extension in {".docx", ".xlsx"}:
        # Historical originals may reference templates or linked workbooks. Archive
        # them unchanged, never execute relationships or offer inline rendering.
        if not data or len(data) > TYPES[extension][1]:
            raise ValueError("contract_attachment_limit")
        try:
            _office(data, extension, allow_external_relationships=True)
        except Exception:
            raise ValueError("contract_attachment_invalid") from None
        return "application/octet-stream", False
    try:
        _, content_type, _ = validate_upload(ContentFile(data, name=name))
    except HttpError:
        raise ValueError("contract_attachment_invalid") from None
    return content_type, content_type in {
        "application/pdf",
        "image/jpeg",
        "image/png",
        "image/webp",
    }


def _verify_archive(row, storage, limit):
    """Verify the exact reservation even if the original Feishu object disappeared."""
    digest = hashlib.sha256()
    size = 0
    with storage.open(row.storage_key, "rb") as stored:
        while chunk := stored.read(65536):
            size += len(chunk)
            if size > limit:
                raise ValueError("contract_attachment_invalid")
            digest.update(chunk)
    if size != row.size or digest.hexdigest() != row.checksum:
        raise ValueError("contract_attachment_invalid")


def _publish_archive(row, lease):
    with transaction.atomic(durable=True):
        source = ContractSource.objects.select_for_update().get(pk=row.source_id)
        current = ContractAttachment.objects.select_for_update().get(pk=row.pk)
        if current.lease_token != lease or current.lease_until <= timezone.now():
            return current.status
        if source.deleted_at is not None or _identity(source) != current.source_identity:
            raise ValueError("contract_attachment_source_changed")
        current.status, current.error_code = "READY", ""
        current.lease_token = current.lease_until = None
        current.save()
    return "READY"


def archive_contract_attachment(attachment_id):
    """Bounded idempotent worker. Failed/uncertain objects remain owned for reconciliation."""
    with transaction.atomic(durable=True):
        source_id = (
            ContractAttachment.objects.filter(pk=attachment_id)
            .values_list("source_id", flat=True)
            .first()
        )
        source = ContractSource.objects.select_for_update().filter(pk=source_id).first()
        if source is None or source.deleted_at is not None:
            return "SKIPPED"
        row = (
            ContractAttachment.objects.select_for_update(of=("self",))
            .select_related("source")
            .get(pk=attachment_id)
        )
        if row.status == "READY":
            return "READY"
        if row.status == "RUNNING" and row.lease_until and row.lease_until > timezone.now():
            return "RUNNING"
        if row.attempts >= MAX_ATTEMPTS:
            row.status, row.error_code = "FAILED", "contract_attachment_exhausted"
            row.save()
            return "FAILED"
        row.status, row.lease_token, row.lease_until = "RUNNING", uuid4(), timezone.now() + LEASE
        row.attempts += 1
        row.save()
        lease = row.lease_token
    try:
        if _identity(row.source) != row.source_identity:
            raise ValueError("contract_attachment_source_changed")
        extension = PurePath(row.name).suffix.lower()
        limit = TYPES.get(extension, (None, LIMIT))[1]
        if row.storage_key:
            storage = get_file_storage(row)
            validate_storage_key(row.storage_key)
            if storage.exists(row.storage_key):
                _verify_archive(row, storage, limit)
                return _publish_archive(row, lease)
        if row.expected_size is not None and row.expected_size > limit:
            raise ValueError("contract_attachment_limit")
        data = ContractClient(row.source).download_attachment(
            row.file_token, row.field_id, row.source_record_id, max_bytes=limit
        )
        if row.expected_size is not None and len(data) != row.expected_size:
            raise ValueError("contract_attachment_invalid")
        content_type, preview_safe = _validation(row.name, data)
        checksum = hashlib.sha256(data).hexdigest()
        with transaction.atomic(durable=True):
            current = ContractAttachment.objects.select_for_update().get(pk=row.pk)
            if current.lease_token != lease or current.lease_until <= timezone.now():
                return current.status
            if current.storage_key:
                if current.checksum != checksum or current.size != len(data):
                    raise ValueError("contract_attachment_invalid")
            else:
                current.storage_backend, current.storage_location = capture_file_storage()
                current.storage_key = f"contract-attachments/{uuid4().hex}{extension}"
                current.checksum, current.size = checksum, len(data)
                current.content_type, current.preview_safe = content_type, preview_safe
                current.save()
            row = current
        storage = get_file_storage(row)
        validate_storage_key(row.storage_key)
        if not storage.exists(row.storage_key):
            upload = ContentFile(data, name=row.name)
            upload.content_type = row.content_type
            save_owned_upload(storage, row.storage_key, upload)
        _verify_archive(row, storage, limit)
        return _publish_archive(row, lease)
    except Exception as exc:
        code = (
            str(exc)
            if isinstance(exc, (ValueError, ContractClientError)) and str(exc) in ERRORS
            else "contract_attachment_storage"
        )
        ContractAttachment.objects.filter(pk=attachment_id, lease_token=lease).update(
            status="FAILED", error_code=code, lease_token=None, lease_until=None
        )
        logger.warning(
            "Contract attachment archive failed: attachment_id=%s code=%s", attachment_id, code
        )
        return "FAILED"


def _authorized_rows(actor, contract_id):
    from modules.annotation.services import authorize_contract_attachment

    identity = authorize_contract_attachment(actor, contract_id)
    return ContractAttachment.objects.filter(
        source_id=identity["source_id"],
        source_record_id=identity["source_record_id"],
        source_identity=identity["source_identity"],
    ), identity


def _original_access(actor, row, *, access=None):
    from modules.iam.services import finance_field_access

    access = access if access is not None else finance_field_access(actor, "contract")
    key = CONTRACT_FIELD_KEYS.get(row.field)
    if key is None or not access[key]["exportable"]:
        raise PermissionDenied
    return access


def _metadata(row, contract_id, can_retry, access):
    prefix = f"/api/v1/annotation-projects/contracts/{contract_id}/attachments/{row.pk}"
    ready = row.status == "READY" and bool(row.storage_key)
    result = {
        "id": row.pk,
        "field": row.field,
        "field_key": CONTRACT_FIELD_KEYS[row.field],
        "field_access": access,
        "name": row.name,
        "size": row.size if row.size is not None else row.expected_size,
        "content_type": row.content_type,
        "status": row.status,
        "error_code": row.error_code,
        "error_message": ERRORS.get(row.error_code, ""),
        "current": row.current,
        "download_url": prefix if ready else None,
        "preview_url": prefix + "?preview=true" if ready and row.preview_safe else None,
        "can_retry": can_retry and row.status == "FAILED",
    }
    if not access[CONTRACT_FIELD_KEYS[row.field]]["exportable"]:
        for key in (
            "name",
            "size",
            "content_type",
            "status",
            "error_code",
            "error_message",
            "download_url",
            "preview_url",
        ):
            result[key] = None
    return result


def contract_attachment_metadata(actor, contract_id):
    from modules.iam.services import finance_field_access

    rows, identity = _authorized_rows(actor, contract_id)
    can_retry = False
    try:
        _, company = authorize_contract(actor, "integration.retry_contract_sync")
        can_retry = (company is None or company == identity["company_id"]) and rows.filter(
            source__deleted_at__isnull=True
        ).exists()
    except PermissionDenied:
        pass
    access = finance_field_access(actor, "contract")
    return [
        _metadata(row, contract_id, can_retry, access)
        for row in rows.filter(Q(current=True) | Q(status="READY")).order_by(
            "field", "-current", "pk"
        )
        if row.field in CONTRACT_FIELD_KEYS and access[CONTRACT_FIELD_KEYS[row.field]]["exportable"]
    ]


def download_contract_attachment(actor, contract_id, attachment_id, *, preview=False):
    rows, identity = _authorized_rows(actor, contract_id)
    row = rows.filter(pk=attachment_id, status="READY").first()
    if row is None:
        raise HttpError(404, "合同附件不存在或尚未归档")
    _original_access(actor, row)
    if preview and not row.preview_safe:
        raise HttpError(422, "此文件仅支持下载")
    try:
        validate_storage_key(row.storage_key)
        stream = get_file_storage(row).open(row.storage_key, "rb")
    except Exception:
        raise HttpError(409, "附件存储暂不可用，请稍后重试") from None
    try:
        current_rows, current_identity = _authorized_rows(actor, contract_id)
        _original_access(actor, row)
        if (
            identity != current_identity
            or not current_rows.filter(
                pk=row.pk, status="READY", storage_key=row.storage_key, checksum=row.checksum
            ).exists()
        ):
            raise HttpError(409, "合同附件已变更，请刷新")
        record_business_operation(
            actor=actor,
            action="contract.attachment_previewed" if preview else "contract.attachment_downloaded",
            object_type="contract_attachment",
            object_id=row.pk,
            after={"contract_id": contract_id, "size": row.size},
        )
        response = FileResponse(
            stream,
            as_attachment=not preview,
            filename=row.name,
            content_type=row.content_type if preview else "application/octet-stream",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox; default-src 'none'"
        return response
    except Exception:
        stream.close()
        raise


@transaction.atomic
def retry_contract_attachment(actor, contract_id, attachment_id, *, enqueue=True):
    rows, identity = _authorized_rows(actor, contract_id)
    actor, company = authorize_contract(actor, "integration.retry_contract_sync")
    if company is not None and identity["company_id"] != company:
        raise PermissionDenied
    source_id = rows.filter(pk=attachment_id).values_list("source_id", flat=True).first()
    source = ContractSource.objects.select_for_update().filter(pk=source_id).first()
    if source is None or source.deleted_at is not None:
        raise PermissionDenied
    row = rows.select_for_update().filter(pk=attachment_id, current=True).first()
    if row is None:
        raise HttpError(404, "合同附件不存在")
    if row.status == "FAILED":
        row.status, row.error_code, row.attempts = "PENDING", "", 0
        row.save()
        record_business_operation(
            actor=actor,
            action="contract.attachment_retried",
            object_type="contract_attachment",
            object_id=row.pk,
            after={"contract_id": contract_id},
        )
        if enqueue:
            transaction.on_commit(lambda: _dispatch(row.pk))
    from modules.iam.services import finance_field_access

    return _metadata(row, contract_id, True, finance_field_access(actor, "contract"))


def backfill_contract_attachments(actor, *, source_id, limit=1000, after_id=0, execute=False):
    from modules.annotation.models import ContractReadRecord

    actor, company = authorize_contract(actor, "integration.sync_contracts")
    source = ContractSource.objects.get(pk=source_id)
    if source.deleted_at is not None:
        raise PermissionDenied
    if company is not None and source.company_id != company:
        raise PermissionDenied
    if (
        type(limit) is not int
        or not 1 <= limit <= 1000
        or type(after_id) is not int
        or after_id < 0
    ):
        raise ValueError("contract_query_invalid")
    ids = list(
        ContractReadRecord.objects.filter(
            source=source, company_id=source.company_id, pk__gt=after_id
        )
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    report = {
        "contracts": len(ids),
        "attachments": 0,
        "ready": 0,
        "failed": 0,
        "last_id": ids[-1] if ids else after_id,
    }
    record_business_operation(
        actor=actor,
        action="contract.attachments_backfill_requested",
        object_type="contract_source",
        object_id=source_id,
        after={"limit": limit, "after_id": after_id},
    )
    for contract_id in ids:
        _, company = authorize_contract(actor, "integration.sync_contracts")
        source.refresh_from_db()
        if company is not None and source.company_id != company:
            raise PermissionDenied
        attachment_ids = prepare_contract_attachments(contract_id, enqueue=not execute)
        report["attachments"] += len(attachment_ids)
        for attachment_id in attachment_ids:
            row = ContractAttachment.objects.get(pk=attachment_id)
            if row.status == "FAILED":
                retry_contract_attachment(actor, contract_id, row.pk, enqueue=not execute)
            if execute:
                status = archive_contract_attachment(attachment_id)
                report["ready"] += status == "READY"
                report["failed"] += status == "FAILED"
    record_business_operation(
        actor=actor,
        action="contract.attachments_backfilled",
        object_type="contract_source",
        object_id=source_id,
        after=report,
    )
    return report


def recover_contract_attachments(*, limit=100):
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("contract_query_invalid")
    ContractAttachment.objects.filter(
        status="RUNNING", lease_until__lte=timezone.now(), attempts__gte=MAX_ATTEMPTS
    ).update(
        status="FAILED",
        error_code="contract_attachment_exhausted",
        lease_token=None,
        lease_until=None,
    )
    ids = list(
        ContractAttachment.objects.filter(
            Q(status="PENDING")
            | Q(status="RUNNING", lease_until__lte=timezone.now())
            | Q(
                status="FAILED",
                error_code__in=[
                    "contract_attachment_storage",
                    "contract_attachment_source_unavailable",
                    "contract_attachment_dispatch",
                ],
            ),
            attempts__lt=MAX_ATTEMPTS,
            current=True,
            source__deleted_at__isnull=True,
        )
        .order_by("updated_at")
        .values_list("pk", flat=True)[:limit]
    )
    for pk in ids:
        _dispatch(pk)
    return len(ids)
