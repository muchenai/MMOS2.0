"""Versioned HR replacement of unregistered onboarding attachments."""

from contextlib import suppress
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..material_intake_form import MATERIAL_UPLOAD_FIELDS, MaterialIntakeForm, saved_material_check
from ..models import OnboardingMaterialAttachmentVersion, OnboardingMaterialCorrection
from .candidate_training import lock_local_candidate_updates
from .onboarding_access import permits_material_review
from .onboarding_material_corrections import (
    ATTACHMENT,
    _block_reason,
    _intake,
)


def _validate_file(field, uploaded):
    if field not in MATERIAL_UPLOAD_FIELDS:
        raise HttpError(422, "不支持的资料附件类型")
    form = MaterialIntakeForm()
    form._check_upload(field, uploaded)
    if form.errors:
        message = next(iter(form.errors.get(field, ["附件不符合资料表单要求"])))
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
    if expected_version < 0 or not reason.strip():
        raise HttpError(422, "请填写有效的版本号和更正原因")
    suffix = _validate_file(field, uploaded)
    lock_local_candidate_updates()
    intake, candidate = _intake(actor, intake_id, ATTACHMENT, lock=True)
    blocked = _block_reason(intake, candidate, lock=True)
    if blocked:
        raise HttpError(409, blocked)
    previous = OnboardingMaterialCorrection.objects.filter(
        intake=intake, category=ATTACHMENT, request_id=request_id
    ).first()
    if previous:
        after = previous.after if isinstance(previous.after, dict) else {}
        return {
            "field": after.get("field", field),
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
            request_hash=f"attachment:{field}:{next_version}",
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


def attachment_history(actor, intake_id: int, *, field: str):
    if field not in MATERIAL_UPLOAD_FIELDS:
        raise HttpError(422, "不支持的资料附件类型")
    intake, _ = _intake(actor, intake_id, ATTACHMENT)
    rows = (
        intake.attachment_versions.filter(field=field)
        .select_related("actor")
        .order_by("-version")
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
            for row in rows
        ],
    }
