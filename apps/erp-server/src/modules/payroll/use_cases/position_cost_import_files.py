"""Private CSV evidence, immutable attempts and short financial publication."""

import hashlib
import json
from pathlib import PurePath
from uuid import NAMESPACE_URL, UUID, uuid5

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import user_display_names
from modules.integration import services as files

from ..models import PositionCostImportArchive
from .position_cost_access import authorize
from .position_cost_projection import cost_response, require_cost_input, require_cost_original

SOURCE = "POSITION_COST_IMPORT_SOURCE"
CONTENT = "POSITION_COST_IMPORT_CONTENT"
MAX_BYTES = 1024 * 1024
CODES = ("payroll.view_position_costs", "payroll.import_position_costs")


def position_cost_import_file_access(actor, archive_id, *, write=False, purpose=None):
    lock = connection.in_atomic_block
    actor, company_id = authorize(actor, *CODES, lock=lock)
    if write:
        require_cost_input(actor)
    elif purpose is not None:
        require_cost_original(actor, purpose)
    try:
        archive_id = UUID(str(archive_id))
    except (ValueError, TypeError, AttributeError):
        raise HttpError(422, "导入归档编号无效") from None
    rows = PositionCostImportArchive.objects
    if lock:
        rows = rows.select_for_update()
    row = get_object_or_404(rows, pk=archive_id)
    if write:
        require_cost_input(actor)
    elif purpose is not None:
        require_cost_original(actor, purpose)
    own_scope = row.actor_id == actor.pk and row.company_id == company_id
    if (write and not own_scope) or (not write and company_id is not None and not own_scope):
        raise PermissionDenied
    if purpose is not None and (
        purpose not in {SOURCE, CONTENT} or (purpose == SOURCE) != (row.status == "SOURCE")
    ):
        raise PermissionDenied
    return row


def _store(actor, archive, *, purpose, data, name):
    try:
        return files.store_owned_file(
            actor,
            owner_kind="POSITION_COST_IMPORT",
            owner_reference=str(archive.pk),
            purpose=purpose,
            data=data,
            original_name=name,
            content_type="text/csv",
        )
    except (HttpError, PermissionDenied):
        raise
    except Exception:
        raise HttpError(503, "文件归档暂不可用，请保留内容后重试") from None


def _content_bytes(content):
    try:
        data = content.encode("utf-8")
    except (AttributeError, UnicodeError):
        raise HttpError(422, "CSV 内容须为 UTF-8 文本") from None
    if not data or len(data) > MAX_BYTES:
        raise HttpError(422, "CSV 内容须为 1 MiB 以内的非空文本")
    return data


@cost_response("import", page=False)
def upload_position_cost_import_file(actor, upload, *, durable=True):
    actor, company_id = authorize(actor, *CODES)
    require_cost_input(actor)
    if PurePath(upload.name.replace("\\", "/")).suffix.lower() != ".csv":
        raise HttpError(422, "请选择 CSV 文件")
    data = upload.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise HttpError(422, "CSV 文件须为 1 MiB 以内的非空文件")
    try:
        data.decode("utf-8-sig")
    except UnicodeError:
        raise HttpError(422, "CSV 文件须使用 UTF-8 编码") from None
    with transaction.atomic(durable=durable):
        actor, current_scope = authorize(actor, *CODES, lock=True)
        require_cost_input(actor)
        if current_scope != company_id:
            raise PermissionDenied
        archive = PositionCostImportArchive.objects.create(
            actor=actor,
            company_id=company_id,
            status="SOURCE",
            content_checksum=hashlib.sha256(data).hexdigest(),
        )
    stored = _store(actor, archive, purpose=SOURCE, data=data, name=upload.name)
    with transaction.atomic():
        archive = position_cost_import_file_access(actor, archive.pk, write=True, purpose=SOURCE)
        archive.original_file = stored
        archive.save(update_fields=["original_file", "updated_at"])
    return dict(
        archive_id=str(archive.pk), original_file_id=stored.pk, original_name=stored.original_name
    )


def _links(archive):
    return dict(
        archive_id=str(archive.pk),
        original_file_id=archive.original_file_id,
        submitted_file_id=archive.submitted_file_id,
    )


def _result(actor, content, *, apply, preview_digest=None, validate_preview=False):
    from .position_cost_maintenance import _import
    from .position_costs import parse_position_cost_csv

    result = _import(
        actor,
        content,
        apply=apply,
        source_reference="页面导入",
        preview_digest=preview_digest,
        validate_preview=validate_preview,
    )
    rows = parse_position_cost_csv(content)
    return dict(
        preview=result.preview,
        created_count=result.created_count,
        unchanged_count=result.unchanged_count,
        missing_count=sum(row.daily_cost is None for row in rows),
        total_count=len(rows),
        digest=result.digest,
    )


def _attempt_id(actor, company_id, source, checksum, preview_digest):
    identity = [
        "mmos-position-cost-import-v1",
        actor.pk,
        company_id,
        str(source.pk) if source else None,
        checksum,
        preview_digest,
    ]
    return uuid5(NAMESPACE_URL, json.dumps(identity, separators=(",", ":")))


def _completed(actor, attempt_id):
    if not PositionCostImportArchive.objects.filter(pk=attempt_id, status="COMPLETED").exists():
        return None
    return position_cost_import_file_access(actor, attempt_id, write=True).result


@cost_response("import", page=False)
def import_position_costs(
    actor, *, content, apply=False, preview_digest=None, archive_id=None, durable=True
):
    actor, company_id = authorize(actor, *CODES)
    require_cost_input(actor)
    data = _content_bytes(content)
    checksum = hashlib.sha256(data).hexdigest()
    supplied = (
        position_cost_import_file_access(actor, archive_id, write=True) if archive_id else None
    )
    if not apply:
        result = _result(actor, content, apply=False)
        return {**result, **(_links(supplied) if supplied else {})}
    if not isinstance(preview_digest, str) or not preview_digest:
        raise HttpError(422, "请先预览导入内容")
    if supplied and supplied.status != "SOURCE":
        if supplied.content_checksum != checksum or supplied.preview_digest != preview_digest:
            raise HttpError(409, "归档已绑定其他提交，请重新选择原件或使用纯文本导入")
        source = supplied.source_archive
        attempt_id = supplied.pk
    else:
        source = supplied
        if source and not source.original_file_id:
            raise HttpError(409, "原件尚未上传完成")
        attempt_id = _attempt_id(actor, company_id, source, checksum, preview_digest)
    completed = _completed(actor, attempt_id)
    if completed is not None:
        return completed
    try:
        _result(actor, content, apply=False, preview_digest=preview_digest, validate_preview=True)
    except HttpError:
        # A simultaneous request can finish between the replay check and preview.
        completed = _completed(actor, attempt_id)
        if completed is not None:
            return completed
        raise
    with transaction.atomic(durable=durable):
        actor, current_scope = authorize(actor, *CODES, lock=True)
        require_cost_input(actor)
        if current_scope != company_id:
            raise PermissionDenied
        if source:
            source = position_cost_import_file_access(actor, source.pk, write=True, purpose=SOURCE)
        archive, _ = PositionCostImportArchive.objects.get_or_create(
            pk=attempt_id,
            defaults=dict(
                actor=actor,
                company_id=company_id,
                source_archive=source,
                original_file_id=source.original_file_id if source else None,
                content_checksum=checksum,
                preview_digest=preview_digest,
            ),
        )
    stored = _store(actor, archive, purpose=CONTENT, data=data, name="submitted.csv")
    with transaction.atomic():
        archive = position_cost_import_file_access(actor, archive.pk, write=True, purpose=CONTENT)
        if archive.status == "COMPLETED":
            return archive.result
        archive.submitted_file = stored
        archive.status = "STORED"
        archive.save(update_fields=["submitted_file", "status", "updated_at"])
    with transaction.atomic():
        archive = position_cost_import_file_access(actor, archive.pk, write=True, purpose=CONTENT)
        if archive.status == "COMPLETED":
            return archive.result
        result = _result(actor, content, apply=True, preview_digest=preview_digest)
        archive.result = {**result, **_links(archive)}
        archive.status = "COMPLETED"
        archive.save(update_fields=["result", "status", "updated_at"])
        return archive.result


@cost_response("archive", page=True, read_only=True)
def list_position_cost_import_archives(actor, *, offset=0, limit=20):
    from .position_cost_maintenance import _pagination

    actor, company_id = authorize(actor, *CODES)
    _pagination(offset, limit)
    rows = PositionCostImportArchive.objects.filter(status="COMPLETED")
    if company_id is not None:
        rows = rows.filter(actor=actor, company_id=company_id)
    total = rows.count()
    page = list(
        rows.select_related("original_file").order_by("-created_at", "-pk")[offset : offset + limit]
    )
    names = user_display_names(row.actor_id for row in page)
    return dict(
        items=[
            dict(
                id=str(row.pk),
                original_name=row.original_file.original_name if row.original_file else None,
                created_at=row.created_at.isoformat(),
                actor_name=names[row.actor_id],
                original_file_id=row.original_file_id,
                submitted_file_id=row.submitted_file_id,
            )
            for row in page
        ],
        total=total,
        offset=offset,
        limit=limit,
    )
