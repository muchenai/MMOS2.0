"""Temporary, employee-owned source materials and immutable requirement originals."""

import hashlib
from datetime import timedelta

import httpx
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from ..models import FileObject
from ..work_experience_provider import PaddleOCRClient, ResumeError
from .controlled_files import _audit
from .file_locations import get_file_storage
from .file_previews import inspect_preview, preview_response
from .file_uploads import _referenced, store_owned_file
from .file_validation import validate_upload

LEASE = timedelta(hours=24)
PURPOSE = "REQUIREMENT_ATTACHMENT"
STAGING = "REQUIREMENT_STAGING"


def stage_requirement_file(actor, upload, reference, *, cli_registration=None):
    from modules.annotation.services import authorize_requirement_upload

    authorize_requirement_upload(actor, reference)
    data, content_type, _ = validate_upload(upload, requirement=True)
    if cli_registration is not None:
        cli_registration["digest"] = hashlib.sha256(
            b"requirement:" + upload.name.encode() + b"\0" + data
        ).hexdigest()
    return store_owned_file(
        actor,
        owner_kind=STAGING,
        owner_reference=reference,
        purpose=PURPOSE,
        data=data,
        content_type=content_type,
        original_name=upload.name,
        cli_registration=cli_registration,
    )


def _staged(actor, ids, *, lock=False):
    if not ids or len(ids) > 10 or len(ids) != len(set(ids)):
        raise HttpError(422, "请选择 1 至 10 个不重复的需求附件")
    query = FileObject.objects.filter(
        pk__in=ids,
        owner_kind=STAGING,
        uploader=actor,
        purpose=PURPOSE,
        status="READY",
        created_at__gt=timezone.now() - LEASE,
    ).order_by("pk")
    rows = {r.pk: r for r in (query.select_for_update() if lock else query)}
    for pk in ids:
        if pk not in rows:
            raise HttpError(422, f"附件 {pk} 已过期、未就绪或不属于当前用户")
    if sum(r.size for r in rows.values()) > 50 * 1024 * 1024:
        raise HttpError(422, "单次附件总量超过 50 MB")
    return [rows[pk] for pk in ids]


def _bound(pk, application_id=None):
    visible = (
        Q(owner_reference=str(pk), details__application_id__isnull=True) if pk else Q(pk__in=[])
    )
    if application_id:
        # Application supplements follow the application even when a reviewer changes its source.
        visible |= Q(
            details__application_id=application_id, owner_reference=f"APP:{application_id}"
        )
    return FileObject.objects.filter(
        visible,
        owner_kind="REQUIREMENT",
        purpose=PURPOSE,
        status="READY",
    )


def list_requirement_files(pk, *, application_id=None):
    return [
        {
            "file_id": r.pk,
            "name": r.original_name,
            "content_type": r.content_type,
            "size": r.size,
            "attachment_role": r.details["attachment_role"],
            "source_channel": r.details["source_channel"],
            "is_ocr_source": r.details["is_ocr_source"],
            "sort_order": r.details["sort_order"],
            "uploaded_by": r.uploader_id,
            "created_at": r.created_at,
        }
        for r in _bound(pk, application_id).order_by("details__sort_order", "pk")
    ]


def _receipt_basis(actor, rows):
    return {"actor": actor.pk, "images": [[r.pk, r.checksum] for r in rows]}


def recognize_requirement_images(actor, file_ids):
    from modules.annotation.services import authorize_requirement_upload

    authorize_requirement_upload(actor, "CLI")
    rows = _staged(actor, file_ids)
    for row in rows:
        if row.owner_reference != "CLI" or not row.content_type.startswith("image/"):
            raise HttpError(422, f"附件 {row.pk} 不是命令行上传的图片")
    results = []
    with httpx.Client() as client:
        engine = PaddleOCRClient(
            client,
            settings.WORK_EXPERIENCE_OCR_URL,
            settings.WORK_EXPERIENCE_OCR_API_KEY,
            settings.WORK_EXPERIENCE_OCR_TIMEOUT,
        )
        for row in rows:
            with get_file_storage(row).open(row.storage_key, "rb") as stream:
                try:
                    text = engine.recognize(stream.read(), is_pdf=False)
                except ResumeError as exc:
                    raise HttpError(422, f"附件 {row.pk} 识别失败，请重试或手填") from exc
            if not text.strip():
                raise HttpError(422, f"附件 {row.pk} 未识别到文字")
            suggestions = {}
            for line in text.splitlines():
                label, _, value = line.replace("：", ":").partition(":")
                field = {
                    "需求名称": "name",
                    "业务类型": "business_type",
                    "计价方式": "pricing_method",
                    "密级标记": "confidentiality_level",
                    "人员画像": "personnel_profile",
                }.get(label.strip())
                if field and value.strip():
                    suggestions[field] = value.strip()
            results.append({"file_id": row.pk, "raw_text": text, "suggestions": suggestions})
    with transaction.atomic():
        locked = _staged(actor, file_ids, lock=True)
        for row, result in zip(locked, results, strict=True):
            row.details["ocr_meta"] = result
            row.save(update_fields=["details", "updated_at"])
            _audit(actor, row, "requirement.ocr_extracted")
    return {
        "images": results,
        "ocr_receipt": signing.dumps(_receipt_basis(actor, rows), salt=PURPOSE),
    }


@transaction.atomic
def bind_requirement_files(
    actor, requirement_id, ids, *, application_id, supplement, ocr_source_file_ids, ocr_receipt
):
    rows = _staged(actor, ids, lock=True)
    existing = list(_bound(requirement_id, application_id).values_list("size", flat=True))
    count = len(existing)
    if count + len(rows) > 10:
        raise HttpError(422, "每条需求最多 10 个附件")
    if sum(existing) + sum(r.size for r in rows) > 50 * 1024 * 1024:
        raise HttpError(422, "单次附件总量超过 50 MB")
    images = {r.pk: r for r in rows if "ocr_meta" in r.details}
    if images or ocr_source_file_ids or ocr_receipt:
        try:
            expected = signing.loads(ocr_receipt, salt=PURPOSE, max_age=LEASE)
        except signing.BadSignature as exc:
            raise HttpError(422, "识别回执无效或过期") from exc
        if (
            not images
            or set(ocr_source_file_ids) != set(images)
            or expected != _receipt_basis(actor, [images[pk] for pk in ocr_source_file_ids])
        ):
            missing = [pk for pk, _ in expected["images"] if pk not in images]
            raise HttpError(
                422, f"识别回执与原图不匹配，请核对附件 {missing or ocr_source_file_ids}"
            )
    for order, row in enumerate(rows, start=count + 1):
        allowed = {"NEW", f"APP:{application_id}"} if application_id else {"WEB", "CLI"}
        if row.owner_reference not in allowed:
            raise HttpError(422, f"附件 {row.pk} 不属于本次申请")
        row.details.update(
            attachment_role="SUPPLEMENT" if supplement else "ORIGINAL",
            source_channel="CLI_OCR"
            if row.pk in images
            else "CLI"
            if row.owner_reference == "CLI"
            else "WEB",
            is_ocr_source=row.pk in images,
            sort_order=order,
        )
        if supplement and application_id:
            row.details["application_id"] = application_id
        row.owner_kind = "REQUIREMENT"
        row.owner_reference = (
            f"APP:{application_id}" if supplement and application_id else str(requirement_id)
        )
        row.save(update_fields=["details", "owner_kind", "owner_reference", "updated_at"])


def read_requirement_file(actor, requirement_id, file_id, *, preview, application_id=None):
    row = get_object_or_404(_bound(requirement_id, application_id), pk=file_id)
    stream = get_file_storage(row).open(row.storage_key, "rb")
    if preview:
        with stream:
            data, info = inspect_preview(
                stream, name=row.original_name, size=row.size, pixel_limit=32000000
            )
        response = preview_response(data, info)
    else:
        response = FileResponse(
            stream, as_attachment=True, filename=row.original_name, content_type=row.content_type
        )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    _audit(actor, row, "file.previewed" if preview else "file.downloaded")
    return response


@transaction.atomic
def expire_staged_files(limit):
    rows = (
        FileObject.objects.select_for_update(skip_locked=True)
        .filter(
            owner_kind=STAGING,
            status="READY",
            purpose=PURPOSE,
            created_at__lte=timezone.now() - LEASE,
        )
        .order_by("created_at")[:limit]
    )
    for row in rows:
        if not _referenced(row):
            row.status = "EXPIRED"
            row.save(update_fields=["status", "updated_at"])
