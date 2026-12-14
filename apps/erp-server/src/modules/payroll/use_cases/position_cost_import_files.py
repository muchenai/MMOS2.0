"""Private CSV evidence, immutable attempts and short financial publication."""

import hashlib
import json
from pathlib import PurePath
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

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


def _archive_id(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise HttpError(422, "导入归档编号无效") from None


def position_cost_import_file_access(actor, archive_id, *, write=False, purpose=None):
    lock = connection.in_atomic_block
    actor, company_id = authorize(actor, *CODES, lock=lock)
    if write:
        require_cost_input(actor)
    elif purpose is not None:
        require_cost_original(actor, purpose)
    archive_id = _archive_id(archive_id)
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
def upload_position_cost_import_file(actor, upload, *, source_id=None):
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
    checksum = hashlib.sha256(data).hexdigest()
    with transaction.atomic(durable=True):
        actor, current_scope = authorize(actor, *CODES, lock=True)
        require_cost_input(actor)
        if current_scope != company_id:
            raise PermissionDenied
        archive, created = PositionCostImportArchive.objects.get_or_create(
            pk=source_id or uuid4(),
            defaults=dict(
                actor=actor, company_id=company_id, status="SOURCE", content_checksum=checksum
            ),
        )
        if not created:
            archive = position_cost_import_file_access(
                actor, archive.pk, write=True, purpose=SOURCE
            )
            if archive.content_checksum != checksum:
                raise HttpError(409, "该归档已绑定其他文件内容")
            if archive.original_file_id:
                return _source_result(archive)
    stored = _store(actor, archive, purpose=SOURCE, data=data, name=upload.name)
    with transaction.atomic():
        archive = position_cost_import_file_access(actor, archive.pk, write=True, purpose=SOURCE)
        archive.original_file = stored
        archive.save(update_fields=["original_file", "updated_at"])
        return _source_result(archive)


def _source_result(archive):
    return dict(
        archive_id=str(archive.pk),
        original_file_id=archive.original_file_id,
        original_name=archive.original_file.original_name,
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


def _is_completed(actor, attempt_id):
    if not PositionCostImportArchive.objects.filter(pk=attempt_id, status="COMPLETED").exists():
        return False
    position_cost_import_file_access(actor, attempt_id, write=True)
    return True


def prepare_position_cost_import(actor, *, content, preview_digest, archive_id=None):
    """保存可恢复的提交文件。岗位成本只在后续发布事务中写入。"""
    actor, company_id = authorize(actor, *CODES)
    require_cost_input(actor)
    data = _content_bytes(content)
    checksum = hashlib.sha256(data).hexdigest()
    supplied = (
        position_cost_import_file_access(actor, archive_id, write=True) if archive_id else None
    )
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
    if _is_completed(actor, attempt_id):
        return attempt_id
    try:
        _result(actor, content, apply=False, preview_digest=preview_digest, validate_preview=True)
    except HttpError:
        # A simultaneous request can finish between the replay check and preview.
        if _is_completed(actor, attempt_id):
            return attempt_id
        raise
    with transaction.atomic(durable=True):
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
        if archive.status in {"STORED", "COMPLETED"}:
            return attempt_id
    stored = _store(actor, archive, purpose=CONTENT, data=data, name="submitted.csv")
    with transaction.atomic():
        archive = position_cost_import_file_access(actor, archive.pk, write=True, purpose=CONTENT)
        if archive.status != "COMPLETED":
            archive.submitted_file = stored
            archive.status = "STORED"
            archive.save(update_fields=["submitted_file", "status", "updated_at"])
    return attempt_id


@cost_response("import", page=False)
def import_position_costs(
    actor, *, content, apply=False, preview_digest=None, archive_id=None, prepared_archive_id=None
):
    if not apply:
        actor, _ = authorize(actor, *CODES)
        require_cost_input(actor)
        _content_bytes(content)
        supplied = (
            position_cost_import_file_access(actor, archive_id, write=True) if archive_id else None
        )
        result = _result(actor, content, apply=False)
        return {**result, **(_links(supplied) if supplied else {})}
    attempt_id = prepared_archive_id or prepare_position_cost_import(
        actor, content=content, preview_digest=preview_digest, archive_id=archive_id
    )
    with transaction.atomic():
        archive = position_cost_import_file_access(actor, attempt_id, write=True, purpose=CONTENT)
        source_id = _archive_id(archive_id) if archive_id else None
        if (
            archive.status not in {"COMPLETED", "STORED"}
            or archive.preview_digest != preview_digest
            or archive.content_checksum != hashlib.sha256(_content_bytes(content)).hexdigest()
            or source_id not in {archive.pk, archive.source_archive_id}
        ):
            raise HttpError(409, "导入归档与本次提交不匹配")
        if archive.status == "COMPLETED":
            return archive.result
        result = _result(actor, content, apply=True, preview_digest=preview_digest)
        archive.result = {**result, **_links(archive)}
        archive.status = "COMPLETED"
        archive.save(update_fields=["result", "status", "updated_at"])
        return archive.result


@cost_response("import", page=False)
def position_cost_import_receipt(actor, archive_id, *, source):
    archive = position_cost_import_file_access(
        actor, archive_id, write=True, purpose=SOURCE if source else CONTENT
    )
    if source and archive.original_file_id:
        return _source_result(archive)
    if not source and archive.status == "COMPLETED":
        return archive.result
    raise HttpError(409, "导入归档尚未完成")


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
