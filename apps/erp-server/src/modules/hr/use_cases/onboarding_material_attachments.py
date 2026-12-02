"""Versioned HR replacement of unregistered onboarding attachments."""

from contextlib import suppress
from hashlib import sha256
from json import dumps
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Max
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..material_intake_form import (
    MATERIAL_UPLOAD_FIELDS,
    MaterialIntakeForm,
    material_attachment_path_valid,
    saved_material_check,
)
from ..models import OnboardingMaterialAttachmentVersion, OnboardingMaterialCorrection
from .candidate_training import lock_local_candidate_updates
from .onboarding_access import permits_material_review
from .onboarding_material_corrections import (
    ATTACHMENT,
    _block_reason,
    _in_correction_scope,
    _intake,
    _source_candidate,
)


def _validate_file(field, uploaded):
    if field not in MATERIAL_UPLOAD_FIELDS:
        raise HttpError(422, "不支持的资料附件类型")
    form = MaterialIntakeForm(data={}, files={field: uploaded})
    form.fields[field].required = False
    form.is_valid()
    if form.errors.get(field):
        message = form.errors[field][0]
        raise HttpError(422, str(message))
    suffix = PurePosixPath(uploaded.name or "").suffix.lower()
    if suffix not in MATERIAL_UPLOAD_FIELDS[field]:
        raise HttpError(422, "附件格式不符合资料表单要求")
    return suffix


@transaction.atomic
@sensitive_variables()
def correct_material_attachment(
    actor,
    intake_id: int,
    *,
    field: str,
    expected_version: int,
    reason: str,
    request_id: UUID,
    uploaded,
):
    if not permits_material_review(actor):
        raise PermissionDenied
    reason = reason.strip()
    if expected_version < 0 or not 1 <= len(reason) <= 300:
        raise HttpError(422, "请填写有效的版本号和更正原因")
    suffix = _validate_file(field, uploaded)
    lock_local_candidate_updates()
    intake, candidate = _intake(actor, intake_id, ATTACHMENT, lock=True)
    blocked = _block_reason(intake, candidate, lock=True)
    if blocked:
        raise HttpError(409, blocked)
    digest = sha256()
    for chunk in uploaded.chunks():
        digest.update(chunk)
    uploaded.seek(0)
    request_hash = sha256(
        dumps([field, expected_version, reason, digest.hexdigest()], ensure_ascii=False).encode()
    ).hexdigest()
    previous = intake.contact_corrections.filter(request_id=request_id).first()
    if previous:
        after = previous.after if isinstance(previous.after, dict) else {}
        legacy_request = f"attachment:{field}:{expected_version + 1}"
        if (
            previous.category != ATTACHMENT
            or previous.actor_id != actor.pk
            or previous.request_hash not in {legacy_request, request_hash}
            or previous.reason != reason
        ):
            raise HttpError(409, "该请求编号已用于其他更正，请重新读取资料")
        return {
            "field": field,
            "version": int(after.get("attachment_version", 0)),
            "material_check": previous.material_check,
        }
    versions = intake.attachment_versions.filter(field=field).order_by("-version")
    latest = versions.first()
    current_version = latest.version if latest else 0
    if current_version != expected_version:
        raise HttpError(409, "附件已被更正，请重新读取最新版本")
    paths = dict(intake.attachment_paths) if isinstance(intake.attachment_paths, dict) else {}
    old_path = paths.get(field)
    saved_path = default_storage.save(
        f"hr/onboarding-materials/{intake.pk}/corrections/{field}/{uuid4().hex}{suffix}",
        uploaded,
    )
    try:
        if not material_attachment_path_valid(intake.pk, field, saved_path):
            raise HttpError(409, "无法建立有效的附件版本")
        next_version = current_version + 1
        paths[field] = saved_path
        intake.attachment_paths = paths
        intake.contact_version += 1
        intake.save(update_fields=["attachment_paths", "contact_version"])
        check = saved_material_check(intake)
        OnboardingMaterialAttachmentVersion.objects.create(
            intake=intake,
            field=field,
            version=next_version,
            storage_path=saved_path,
            original_name=(uploaded.name or "")[:255],
            content_type=(uploaded.content_type or "")[:128],
            size=uploaded.size,
            actor=actor,
            reason=reason.strip(),
        )
        OnboardingMaterialCorrection.objects.create(
            intake=intake,
            category=ATTACHMENT,
            version=intake.contact_version,
            request_id=request_id,
            request_hash=request_hash,
            actor=actor,
            reason=reason.strip(),
            before={"field": field, "path": old_path, "attachment_version": current_version},
            after={"field": field, "path": saved_path, "attachment_version": next_version},
            material_check=check,
        )
        record_business_operation(
            actor=actor,
            action="onboarding.material_attachment_corrected",
            object_type="onboarding_material_intake",
            object_id=intake.pk,
            before={"field": field, "attachment_version": current_version},
            after={"field": field, "attachment_version": next_version},
            reason=reason.strip(),
        )
        from ..services import schedule_formal_onboarding_registration

        schedule_formal_onboarding_registration(intake.receipt.onboarding_id)
        return {"field": field, "version": next_version, "material_check": check}
    except Exception:
        with suppress(OSError):
            default_storage.delete(saved_path)
        raise


def attachment_correction_access(actor, intake):
    candidate = _source_candidate(intake)
    if not _in_correction_scope(actor, intake, candidate, ATTACHMENT):
        return None
    versions = {
        row["field"]: row["latest"]
        for row in intake.attachment_versions.order_by()
        .values("field")
        .annotate(latest=Max("version"))
    }
    return {
        "blocked_reason": _block_reason(intake, candidate),
        "fields": [
            {"key": field, "version": versions.get(field, 0)} for field in MATERIAL_UPLOAD_FIELDS
        ],
    }


def attachment_history(actor, intake_id: int, *, field: str, offset=0):
    if field not in MATERIAL_UPLOAD_FIELDS:
        raise HttpError(422, "不支持的资料附件类型")
    intake, _ = _intake(actor, intake_id, ATTACHMENT)
    rows = (
        intake.attachment_versions.filter(field=field).select_related("actor").order_by("-version")
    )
    return {
        "count": rows.count(),
        "items": [
            {
                "version": row.version,
                "reason": row.reason,
                "created_at": row.created_at,
                "actor_id": row.actor_id,
                "actor_name": row.actor.get_full_name() or row.actor.get_username(),
                "changes": [{"label": field, "before": None, "after": "已替换"}],
            }
            for row in rows[offset : offset + 20]
        ],
    }
