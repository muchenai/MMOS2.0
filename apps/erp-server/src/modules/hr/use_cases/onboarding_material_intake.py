"""Issue and consume single-submission material links without exposing credentials in URLs."""

from contextlib import suppress
from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import CharField, OuterRef, Q, Subquery
from django.db.models.functions import Cast
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.integration import services as integration_services

from ..material_intake_form import (
    BANK_FIELDS,
    MATERIAL_UPLOAD_FIELDS,
    MaterialIntakeForm,
    effective_material_fields,
    saved_material_check,
)
from ..models import (
    Candidate,
    OnboardingMaterialAttachmentVersion,
    OnboardingMaterialCorrection,
    OnboardingMaterialIntake,
    OnboardingMaterialOfferSource,
    OnboardingMaterialReceipt,
    PendingOnboarding,
)
from .candidate_sample_supplement import _authorize, lock_local_candidate_updates
from .candidate_training import (
    _is_formal,
    _local_candidates,
    _training_scope,
    recruitment_number_verified,
)
from .formal_candidate_intake import formal_training_scope_confirmed
from .onboarding_access import (
    can_access_submitted_bank_field,
    permits_material_delete,
    permits_material_review,
    permits_offer_material_issuance,
    readable_material_attachments,
)
from .onboarding_material_attachments import attachment_correction_access
from .onboarding_material_corrections import BANK, EDUCATION, PERSONAL, correction_access
from .onboarding_material_matching import (
    _save_match,
    receive_verified_onboarding_material,
    reconcile_onboarding_material,
)
from .person_bank_accounts import bank_summary_text

# 入职资料填写页链接长期有效（2026-12-01 需求），不再按 7 天过期。
# None 表示不写入过期时间；expires_at 为空即视为永久有效。
LINK_AGE: timedelta | None = None


def _unexpired():
    """有效链接条件：未设过期时间（长期有效），或过期时间尚未到。"""
    return Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())


@transaction.atomic
@sensitive_variables()
def issue_material_link(actor, candidate_id):
    _authorize(actor, "hr.change_candidate")
    if _training_scope(actor) is not None:
        raise PermissionDenied
    lock_local_candidate_updates()
    candidate = _local_candidates().filter(pk=candidate_id, status="ACTIVE").first()
    if candidate is None:
        raise HttpError(404, "未找到候选人")
    if _is_formal(candidate) and not permits_offer_material_issuance(actor):
        raise PermissionDenied
    number = candidate.details.get("recruitment_number")
    if (
        not number
        or not recruitment_number_verified(candidate)
        or Candidate.objects.filter(status="ACTIVE", details__recruitment_number=number)
        .exclude(pk=candidate.pk)
        .exists()
    ):
        raise HttpError(409, "请先核验唯一招聘编号")
    return _issue_material_link(actor, number=number, candidate=candidate)


@transaction.atomic
def record_verified_material_offer_source(
    *, source_key, recruitment_number, issuer, allow_reassignment=False
):
    """Called only by an integration after checking the provider record and issuer ownership."""
    key = source_key.strip()
    number = (recruitment_number or "").strip()
    if not key or len(key) > 255 or len(number) > 128:
        raise ValueError("Invalid verified onboarding offer reference")
    lock_local_candidate_updates()
    source, created = OnboardingMaterialOfferSource.objects.get_or_create(
        source_key=key, defaults={"recruitment_number": number, "issuer": issuer}
    )
    if not created and source.issuer_id != issuer.pk:
        if not allow_reassignment:
            raise ValueError("Verified onboarding offer already belongs to a different issuer")
        OnboardingMaterialIntake.objects.filter(
            offer_source=source, submitted_at__isnull=True
        ).filter(_unexpired()).update(expires_at=timezone.now())
        source.issuer = issuer
        source.save(update_fields=["issuer"])
    if not source.is_active:
        source.is_active = True
        source.save(update_fields=["is_active"])
    old_number = source.recruitment_number
    if old_number != number:
        if OnboardingMaterialIntake.objects.filter(
            Q(receipt__bound_person__isnull=False) | Q(receipt__onboarding__person__isnull=False),
            offer_source=source,
        ).exists():
            raise ValueError("Verified offer linked to a registered person requires HR review")
        source.recruitment_number = number
        source.save(update_fields=["recruitment_number"])
        for intake in OnboardingMaterialIntake.objects.filter(offer_source=source).select_related(
            "receipt"
        ):
            intake.recruitment_number = number
            intake.save(update_fields=["recruitment_number"])
            if intake.receipt_id:
                receipt = intake.receipt
                receipt.recruitment_number = number
                receipt.save(update_fields=["recruitment_number", "updated_at"])
                if not number:
                    _save_match(receipt, issue="missing_number")
        reconcile_onboarding_material(old_number)
    reconcile_onboarding_material(number)
    return source.pk


@transaction.atomic
def apply_verified_material_offer_snapshot(prefix, records):
    """Apply one complete source snapshot. Unknown issuers cannot retain link access."""
    lock_local_candidate_updates()
    known = set()
    review = 0
    for key, number, issuer in records:
        if issuer is None:
            review += 1
            continue
        try:
            source_id = record_verified_material_offer_source(
                source_key=key, recruitment_number=number, issuer=issuer, allow_reassignment=True
            )
        except ValueError:
            review += 1
            continue
        known.add(source_id)

    removed = OnboardingMaterialOfferSource.objects.filter(
        source_key__startswith=prefix, is_active=True
    ).exclude(pk__in=known)
    numbers = set(removed.values_list("recruitment_number", flat=True))
    now = timezone.now()
    OnboardingMaterialIntake.objects.filter(
        offer_source__in=removed, submitted_at__isnull=True
    ).filter(_unexpired()).update(expires_at=now)
    deactivated = removed.update(is_active=False)
    for number in numbers:
        reconcile_onboarding_material(number)
    return {"synced": len(known), "needs_review": review, "deactivated": deactivated}


def material_offer_sources(actor, *, search):
    if not permits_offer_material_issuance(actor):
        raise PermissionDenied
    submitted = OnboardingMaterialIntake.objects.filter(
        offer_source_id=OuterRef("pk"), submitted_at__isnull=False
    ).order_by("-pk")
    return list(
        OnboardingMaterialOfferSource.objects.filter(
            issuer=actor,
            is_active=True,
            source_key__icontains=search,
        )
        .exclude(source_key__startswith="manual:")
        .annotate(submitted_at=Subquery(submitted.values("submitted_at")[:1]))
        .order_by("-pk")
        .values("id", "source_key", "submitted_at")[:25]
    )


@transaction.atomic
def issue_manual_material_link(actor):
    """Create a real unbound intake link for the HR direct-entry form."""
    if not permits_offer_material_issuance(actor):
        raise PermissionDenied
    source, _ = OnboardingMaterialOfferSource.objects.get_or_create(
        source_key=f"manual:{actor.pk}",
        defaults={"recruitment_number": "", "issuer": actor, "is_active": True},
    )
    if source.issuer_id != actor.pk or source.recruitment_number or not source.is_active:
        source.issuer = actor
        source.recruitment_number = ""
        source.is_active = True
        source.save(update_fields=["issuer", "recruitment_number", "is_active"])
    return _issue_material_link(actor, number="", reusable=True, offer_source=source)


@transaction.atomic
def issue_offer_material_link(actor, source_id):
    if not permits_offer_material_issuance(actor):
        raise PermissionDenied
    lock_local_candidate_updates()
    source = OnboardingMaterialOfferSource.objects.filter(
        pk=source_id, issuer=actor, is_active=True
    ).first()
    if source is None:
        raise HttpError(404, "未找到可发放链接的 Offer 来源")
    return _issue_material_link(actor, number=source.recruitment_number, offer_source=source)


@sensitive_variables()
def _issue_material_link(actor, *, number, reusable=False, **binding):
    """发放一次性链接。

    reusable 用于通用手工入口：它不属于单个办理，可被多人反复提交，
    因此不能用"已有提交"来锁死。
    """
    now = timezone.now()
    previous = OnboardingMaterialIntake.objects.filter(**binding)
    if not reusable and previous.filter(submitted_at__isnull=False).exists():
        raise HttpError(409, "该办理已提交资料，请由人事核对")
    if not reusable:
        previous.filter(submitted_at__isnull=True).filter(_unexpired()).update(expires_at=now)
    token = token_urlsafe(32)
    intake = OnboardingMaterialIntake.objects.create(
        **binding,
        recruitment_number=number,
        token_digest=sha256(token.encode()).hexdigest(),
        issued_by=actor,
        expires_at=None if LINK_AGE is None else now + LINK_AGE,
    )
    record_business_operation(
        actor=actor,
        action="onboarding.material_link_issued",
        object_type="onboarding_material_intake",
        object_id=intake.pk,
        after={"candidate_id": intake.candidate_id, "offer_source_id": intake.offer_source_id},
    )
    return {
        "path": f"{reverse('onboarding-material-intake')}#{token}",
        "expires_at": intake.expires_at,
    }


@sensitive_variables()
def exchange_material_link(token):
    if len(token) != 43 or not token.isascii():
        return None
    return (
        OnboardingMaterialIntake.objects.filter(token_digest=sha256(token.encode()).hexdigest())
        .filter(_unexpired())
        .values_list("pk", flat=True)
        .first()
    )


def material_intake_for_session(intake_id):
    return OnboardingMaterialIntake.objects.filter(pk=intake_id).filter(_unexpired()).first()


class MaterialIntakeUnavailable(ValueError):
    pass


@sensitive_variables()
def submit_material_intake(intake_id, fields, files):
    saved_files = {}
    try:
        with transaction.atomic():
            lock_local_candidate_updates()
            intake = (
                OnboardingMaterialIntake.objects.select_for_update()
                .filter(pk=intake_id)
                .filter(_unexpired())
                .first()
            )
            if intake is None:
                raise MaterialIntakeUnavailable
            if intake.submitted_at:
                return
            for field, file in files.items():
                suffix = (
                    "pdf"
                    if file.content_type == "application/pdf"
                    else "png"
                    if file.content_type == "image/png"
                    else "jpg"
                )
                saved_files[field] = default_storage.save(
                    f"hr/onboarding-materials/{intake.pk}/{uuid4().hex}.{suffix}", file
                )
            intake.receipt = receive_verified_onboarding_material(
                source_submission_key=f"public-form:{intake.pk}",
                recruitment_number=intake.recruitment_number,
                intake=intake,
            )
            intake.materials = fields
            intake.attachment_paths = saved_files
            intake.submitted_at = timezone.now()
            intake.save(update_fields=["receipt", "materials", "attachment_paths", "submitted_at"])
            from ..services import schedule_formal_onboarding_registration

            schedule_formal_onboarding_registration(intake.receipt.onboarding_id)
            record_business_operation(
                actor=None,
                action="onboarding.material_submitted",
                object_type="onboarding_material_intake",
                object_id=intake.pk,
                after={
                    "candidate_id": intake.candidate_id,
                    "offer_source_id": intake.offer_source_id,
                },
            )
    except Exception:
        for path in saved_files.values():
            with suppress(OSError):
                default_storage.delete(path)
        raise


def _submitted_materials_for_review(actor):
    if not permits_material_review(actor):
        raise PermissionDenied
    return OnboardingMaterialIntake.objects.filter(
        submitted_at__isnull=False, receipt__isnull=False
    ).select_related(
        "receipt__candidate",
        "receipt__bound_person",
        "receipt__onboarding",
        "offer_source",
    )


@sensitive_variables()
def list_submitted_materials(actor, *, status, search, offset):
    rows = _submitted_materials_for_review(actor)
    if status != "all":
        rows = rows.filter(receipt__match_status=status)
    if search:
        rows = rows.annotate(record_number=Cast("pk", output_field=CharField())).filter(
            Q(recruitment_number__icontains=search)
            | Q(offer_source__source_key__icontains=search)
            | Q(record_number=search)
            | Q(materials__name__icontains=search)
            | Q(receipt__bound_person__employee_no__icontains=search)
            | Q(receipt__candidate__details__employee_no__icontains=search)
        )
    selected = list(rows.order_by("-submitted_at", "-pk")[offset : offset + 25])
    from django.conf import settings

    from modules.integration.services import verified_hr_account_person_ids

    linked_people = verified_hr_account_person_ids(
        {row.receipt.bound_person_id for row in selected if row.receipt.bound_person_id}
    )
    user_can_delete = permits_material_delete(actor)
    candidate_receipt_ids = [
        row.receipt_id
        for row in selected
        if row.receipt_id is not None
        and row.candidate_id is None
        and row.receipt.candidate_id is None
        and row.receipt.onboarding_id is None
        and row.receipt.bound_person_id is None
    ]
    referenced_receipt_ids = (
        _receipt_ids_referenced_by_onboarding_cases(candidate_receipt_ids)
        if user_can_delete and candidate_receipt_ids
        else set()
    )
    return {
        "count": rows.count(),
        "offer_sync_available": bool(settings.FEISHU_ONBOARDING_OFFER_SOURCE),
        "items": [
            {
                "id": intake.pk,
                "source_key": intake.offer_source.source_key if intake.offer_source else None,
                "recruitment_number": intake.recruitment_number,
                "submitted_at": intake.submitted_at,
                "match_status": intake.receipt.match_status,
                "match_issue": intake.receipt.match_issue,
                "has_registered_binding": intake.receipt.bound_person_id is not None,
                "can_delete": bool(
                    user_can_delete
                    and intake.candidate_id is None
                    and intake.receipt_id is not None
                    and intake.receipt.candidate_id is None
                    and intake.receipt.onboarding_id is None
                    and intake.receipt.bound_person_id is None
                    and intake.receipt_id not in referenced_receipt_ids
                ),
                "material_check": saved_material_check(intake),
                "name": effective_material_fields(intake).get("name"),
                "phone": effective_material_fields(intake).get("phone"),
                "employee_no": (
                    intake.receipt.bound_person.employee_no
                    if intake.receipt.bound_person_id
                    else intake.receipt.candidate.details.get("employee_no")
                    if intake.receipt.candidate_id
                    else None
                ),
                "enterprise_account_linked": True
                if intake.receipt.bound_person_id in linked_people
                else None,
            }
            for intake in selected
        ],
    }


def read_submitted_material(actor, intake_id):
    return _submitted_materials_for_review(actor).filter(pk=intake_id).first()


@sensitive_variables()
def _mask_sensitive_material_value(key, value):
    if key not in {"identity_number", "bank_account"}:
        return value
    text = str(value or "").strip()
    if not text:
        return value
    if len(text) <= 4:
        return "*" * len(text)
    return f"****{text[-4:]}"


@sensitive_variables()
def _can_reveal_material_sensitive(actor, intake) -> tuple[bool, bool]:
    """按字段独立校验入职资料证件号与银行卡号的受控明文查看权限。"""
    from ..models import Person

    receipt = intake.receipt
    if receipt is None:
        return False, False

    # 银行卡明文查看与 submitted_material_detail / can_view_intake_bank_attachment 严格同口径：
    # 细粒度权限下统一经 can_access_submitted_bank_field（未绑定或非核验原单时严格 fail-closed）。
    can_bank = can_access_submitted_bank_field(actor, intake, "hr.view_person_bank_details")

    def _can_reveal_identity() -> bool:
        # 若入职单和回执均绑定候选人但不一致，严格 fail-closed
        if intake.candidate_id and receipt.candidate_id not in (None, intake.candidate_id):
            return False
        candidate = intake.candidate or receipt.candidate
        offer = intake.offer_source
        if not candidate and (intake.candidate_id or receipt.candidate_id or not offer):
            return False

        # 解析关联员工 ID：同时兼容 receipt.bound_person_id 与 receipt.onboarding.person_id
        person_id = receipt.bound_person_id
        if receipt.onboarding_id:
            person_id = person_id or receipt.onboarding.person_id
        if person_id:
            try:
                people_scope = iam.business_read_scope(actor, "hr.view_people")
                sensitive_scope = iam.business_object_scope(
                    actor, "hr.view_person_sensitive_profile"
                )
            except PermissionDenied:
                return False
            return Person.objects.filter(
                people_scope.people_filter(), sensitive_scope.people_filter(), pk=person_id
            ).exists()

        try:
            scope = iam.business_object_scope(actor, "hr.view_person_sensitive_profile")
        except PermissionDenied:
            return False
        if scope.allow_all and not scope.deny_departments and not scope.deny_people:
            return True
        if intake.offer_source_id and (not offer or not offer.is_active or receipt.match_issue):
            return False
        if receipt.match_issue:
            return False
        if candidate is None or not candidate.training_department_id:
            return False
        if _is_formal(candidate) and (
            not hasattr(candidate, "formal_source")
            or not formal_training_scope_confirmed(candidate)
        ):
            return False
        return bool(scope.department_allowed(candidate.training_department_id))

    return _can_reveal_identity(), can_bank


def submitted_material_detail(actor, intake_id):
    intake = read_submitted_material(actor, intake_id)
    if intake is None:
        raise HttpError(404, "未找到已提交的入职资料")
    fields = effective_material_fields(intake)
    can_reveal_identity, can_reveal_bank = _can_reveal_material_sensitive(actor, intake)
    if iam.business_permissions_enabled():
        if can_access_submitted_bank_field(actor, intake, "hr.view_person_bank_summary"):
            for key in ("bank", "bank_branch"):
                if key in fields:
                    fields[key] = bank_summary_text(fields[key])
        else:
            for key in BANK_FIELDS:
                fields.pop(key, None)
    return {
        "contact_correction": correction_access(actor, intake),
        "education_correction": correction_access(actor, intake, category=EDUCATION),
        "personal_correction": correction_access(actor, intake, category=PERSONAL),
        "bank_correction": correction_access(actor, intake, category=BANK),
        "attachment_correction": attachment_correction_access(actor, intake),
        "recruitment_number": intake.recruitment_number,
        "match_status": intake.receipt.match_status,
        "match_issue": intake.receipt.match_issue,
        "has_registered_binding": intake.receipt.bound_person_id is not None,
        "material_check": saved_material_check(intake),
        "submitted_at": intake.submitted_at,
        "can_reveal_identity": can_reveal_identity,
        "can_reveal_bank": can_reveal_bank,
        "fields": [
            {
                "label": item.label,
                "value": _mask_sensitive_material_value(key, fields[key]),
            }
            for key, item in MaterialIntakeForm.base_fields.items()
            if key in fields and key not in MATERIAL_UPLOAD_FIELDS
        ],
        "attachments": readable_material_attachments(actor, intake),
    }


@sensitive_variables()
def reveal_submitted_material_sensitive(actor, intake_id: int) -> dict[str, str | None]:
    """受控明文查看已提交入职资料中的证件号和/或银行卡号（按字段独立鉴权并强制审计）。"""
    intake = read_submitted_material(actor, intake_id)
    if intake is None:
        raise HttpError(404, "未找到已提交的入职资料")
    can_identity, can_bank = _can_reveal_material_sensitive(actor, intake)
    if not can_identity and not can_bank:
        raise PermissionDenied
    fields = effective_material_fields(intake)

    def _clean(raw: object) -> str | None:
        if raw is None or isinstance(raw, bool):
            return None
        text = str(raw).strip()
        return text or None

    result: dict[str, str | None] = {
        "identity_number": _clean(fields.get("identity_number")) if can_identity else None,
        "bank_account": _clean(fields.get("bank_account")) if can_bank else None,
    }
    revealed_fields = sorted(key for key, value in result.items() if value)
    record_business_operation(
        actor=actor,
        action="hr.onboarding_material_sensitive_revealed",
        object_type="onboarding_material_intake",
        object_id=intake.pk,
        after={"intake_id": intake.pk, "fields": revealed_fields},
    )
    return result


def _match_facts(receipt):
    return (
        receipt.match_status,
        receipt.match_issue,
        receipt.candidate_id,
        receipt.onboarding_id,
        receipt.bound_person_id,
    )


@transaction.atomic
def retry_material_match_result(actor, intake_id):
    if not permits_material_review(actor):
        raise PermissionDenied
    lock_local_candidate_updates()
    intake = read_submitted_material(actor, intake_id)
    if intake is None:
        raise HttpError(404, "未找到已提交的入职资料")
    receipt = intake.receipt
    previous = _match_facts(receipt)
    if receipt.recruitment_number:
        pending_reason = reconcile_onboarding_material(
            receipt.recruitment_number, preserve_existing=True, schedule_registration=False
        )
    else:
        _save_match(receipt, issue="missing_number", schedule_registration=False)
        pending_reason = None
    receipt.refresh_from_db()
    return {
        "intake_id": intake.pk,
        "match_status": receipt.match_status,
        "match_issue": receipt.match_issue,
        "reason": receipt.match_issue
        or (
            "matched"
            if receipt.onboarding_id
            else "awaiting_onboarding"
            if receipt.candidate_id
            else pending_reason or "needs_review"
        ),
        "changed": previous != _match_facts(receipt),
    }


def _receipt_ids_referenced_by_onboarding_cases(receipt_ids: list[int]) -> set[int]:
    if not receipt_ids:
        return set()
    query = Q()
    for rid in receipt_ids:
        query |= Q(details__formal_registration__receipt_id=rid)
        query |= Q(details__formal_registration_receipt__receipt_id=rid)
    referenced: set[int] = set()
    for details in PendingOnboarding.objects.filter(query).values_list("details", flat=True):
        if not isinstance(details, dict):
            continue
        for key in ("formal_registration", "formal_registration_receipt"):
            nested = details.get(key)
            if isinstance(nested, dict):
                rid = nested.get("receipt_id")
                if isinstance(rid, int) and rid in receipt_ids:
                    referenced.add(rid)
    return referenced


def _is_manual_offer_source_key(source_key: str | None) -> bool:
    key = str(source_key or "").strip()
    return key == "manual" or key.startswith("manual:")


@sensitive_variables()
def delete_unlinked_onboarding_material(actor, intake_id: int, *, reason: str) -> dict[str, object]:
    """Delete an unlinked submitted onboarding material intake safely with full audit trail."""
    if not permits_material_delete(actor):
        raise PermissionDenied
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "请填写删除原因")
    if len(clean_reason) > 500:
        raise HttpError(422, "删除原因不能超过 500 字")

    paths_to_cleanup: list[str] = []
    with transaction.atomic():
        lock_local_candidate_updates()
        intake = (
            OnboardingMaterialIntake.objects.select_for_update(of=("self",))
            .select_related("receipt", "offer_source")
            .filter(pk=intake_id, submitted_at__isnull=False)
            .first()
        )
        if intake is None:
            raise HttpError(404, "未找到已提交的入职资料")

        receipt = (
            OnboardingMaterialReceipt.objects.select_for_update(of=("self",))
            .filter(pk=intake.receipt_id)
            .first()
            if intake.receipt_id is not None
            else None
        )
        if intake.candidate_id is not None or (
            receipt is not None
            and (
                receipt.candidate_id is not None
                or receipt.onboarding_id is not None
                or receipt.bound_person_id is not None
                or receipt.pk in _receipt_ids_referenced_by_onboarding_cases([receipt.pk])
            )
        ):
            raise HttpError(409, "该入职资料已关联候选人、入职清单或人员档案，禁止删除")

        if isinstance(intake.attachment_paths, dict):
            for raw_path in intake.attachment_paths.values():
                if isinstance(raw_path, str) and raw_path.strip():
                    paths_to_cleanup.append(raw_path.strip())
        for ver_path in OnboardingMaterialAttachmentVersion.objects.filter(
            intake_id=intake.pk
        ).values_list("storage_path", flat=True):
            if isinstance(ver_path, str) and ver_path.strip():
                paths_to_cleanup.append(ver_path.strip())

        intake_pk = intake.pk
        receipt_id = intake.receipt_id
        offer_source_id = intake.offer_source_id

        OnboardingMaterialAttachmentVersion.objects.filter(intake_id=intake_pk).delete()
        OnboardingMaterialCorrection.objects.filter(intake_id=intake_pk).delete()
        intake.delete()

        receipt_deleted = False
        if (
            receipt_id is not None
            and not OnboardingMaterialIntake.objects.filter(receipt_id=receipt_id).exists()
        ):
            OnboardingMaterialReceipt.objects.filter(pk=receipt_id).delete()
            receipt_deleted = True

        offer_source_deleted = False
        if offer_source_id is not None:
            locked_source = (
                OnboardingMaterialOfferSource.objects.select_for_update(of=("self",))
                .filter(pk=offer_source_id)
                .first()
            )
            if (
                locked_source is not None
                and _is_manual_offer_source_key(locked_source.source_key)
                and not OnboardingMaterialIntake.objects.filter(
                    offer_source_id=offer_source_id
                ).exists()
            ):
                locked_source.delete()
                offer_source_deleted = True

        record_business_operation(
            actor=actor,
            action="onboarding.material_deleted",
            object_type="onboarding_material_intake",
            object_id=intake_pk,
            after={
                "intake_id": intake_pk,
                "offer_source_id": offer_source_id,
            },
            reason=clean_reason,
        )

        if paths_to_cleanup:
            unique_paths = list(dict.fromkeys(paths_to_cleanup))

            def _cleanup_storage_paths() -> None:
                for path in unique_paths:
                    with suppress(*integration_services.STORAGE_IO_ERRORS):
                        default_storage.delete(path)

            transaction.on_commit(_cleanup_storage_paths)

    return {
        "deleted": True,
        "intake_id": intake_pk,
        "receipt_deleted": receipt_deleted,
        "offer_source_deleted": offer_source_deleted,
    }
