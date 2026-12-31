"""Authorized HR corrections with immutable original materials and attachments."""

import json
from datetime import date
from hashlib import sha256

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.organization import services as organization

from ..material_intake_form import (
    OVERRIDE_FIELDS,
    MaterialIntakeForm,
    contact_text,
    effective_material_fields,
    normalize_and_validate_identity_number,
    saved_material_check,
)
from ..models import (
    Candidate,
    OnboardingMaterialCorrection,
    OnboardingMaterialIntake,
    PendingOnboarding,
    Person,
)
from ..onboarding_policy import ActivationTimeout
from .candidate_sample_supplement import lock_local_candidate_updates
from .candidate_training import _is_formal, _training_scope, _within_training_scope
from .formal_candidate_intake import formal_training_scope_confirmed
from .onboarding_access import can_access_submitted_bank_field, permits_material_review

CONTACT = "contact"
EDUCATION = "education"
ATTACHMENT = "attachment"
PERSONAL = "personal"
BANK = "bank"
LABELS = {
    CONTACT: "联系资料",
    EDUCATION: "学历与能力资料",
    PERSONAL: "本人及证件资料",
    BANK: "银行资料",
}
REGISTERED = "资料已建档，请通过飞书人员信息变更审批办理。"
STOPPED = "本次入职办理已终止或已判定放弃，资料已停止更正。"
UNVERIFIED = "资料来源或人员关联待核对，请先核实本次办理。"


def _source_candidate(intake):
    # A directly issued candidate link and the matched receipt must agree when both exist.
    if intake.candidate_id and intake.receipt.candidate_id not in (None, intake.candidate_id):
        return None
    return intake.candidate or intake.receipt.candidate


def _in_correction_scope(actor, intake, candidate, category):
    permission = {
        CONTACT: "hr.correct_onboarding_material_contacts",
        EDUCATION: "hr.correct_onboarding_material_education",
        ATTACHMENT: "hr.correct_onboarding_material_attachments",
        PERSONAL: "hr.correct_onboarding_material_personal",
        BANK: "hr.correct_onboarding_material_bank",
    }[category]
    if not permits_material_review(actor):
        return False
    offer = intake.offer_source
    if not candidate and (intake.candidate_id or intake.receipt.candidate_id or not offer):
        return False
    if iam.business_permissions_enabled():
        try:
            scope = iam.business_object_scope(actor, permission)
        except PermissionDenied:
            return False
        person_id = intake.receipt.bound_person_id
        if intake.receipt.onboarding_id:
            person_id = person_id or intake.receipt.onboarding.person_id
        if (
            person_id
            and not Person.objects.filter(pk=person_id).filter(scope.people_filter()).exists()
        ):
            return False
        if scope.allow_all and not scope.deny_departments:
            return True
        if intake.offer_source_id and (not offer.is_active or intake.receipt.match_issue):
            return False
        if candidate is None or not candidate.training_department_id:
            return False
        if _is_formal(candidate) and (
            not hasattr(candidate, "formal_source")
            or not formal_training_scope_confirmed(candidate)
        ):
            return False
        return scope.department_allowed(candidate.training_department_id)
    if not actor.has_perm(permission):
        return False
    scope = _training_scope(actor)
    return scope is None or (
        candidate is not None and _within_training_scope(actor, candidate, scope, write=True)
    )


def _block_reason(intake, candidate, *, category=CONTACT, lock=False):
    receipt = intake.receipt
    granular_bank = category == BANK and iam.business_permissions_enabled()
    if receipt.bound_person_id and not granular_bank:
        return REGISTERED
    cases = Q(pk=receipt.onboarding_id)
    if candidate:
        cases |= Q(training_candidate=str(candidate.pk))
    if granular_bank:
        # A registration receipt survives a detached material/person FK in historical rows.
        cases |= Q(details__formal_registration__receipt_id=receipt.pk)
        if candidate and _is_formal(candidate):
            cases |= Q(details__formal_candidate_source=candidate.source_key)
    rows = (
        PendingOnboarding.objects.annotate(
            training_candidate=KeyTextTransform("local_training_candidate_id", "details")
        )
        .filter(cases)
        .order_by("pk")
    )
    if lock:
        rows = rows.select_for_update()
    matched = list(rows[:2])
    if granular_bank:
        if len(matched) > 1:
            return UNVERIFIED
        for case in matched:
            registration = case.details.get("formal_registration", {})
            if not isinstance(registration, dict) or (
                case.training_candidate is not None
                and (not candidate or case.training_candidate != str(candidate.pk))
            ):
                return UNVERIFIED
            if (
                registration.get("state") == "registered"
                or registration.get("person_id")
                or registration.get("receipt_id")
            ):
                return REGISTERED
    if receipt.bound_person_id or any(
        case.person_id or case.details.get("local_registered_at") for case in matched
    ):
        return REGISTERED
    for case in matched:
        facts = case.details
        if (
            case.status != "ACTIVE"
            or facts.get("training_terminated_at")
            or "local_exit" in facts
            or facts.get("local_account", {}).get("abandoned_at")
            or facts.get("feishu_account", {}).get("activation_timeout")
            == ActivationTimeout.ABANDONED
        ):
            return STOPPED
    if len(matched) > 1 or (
        matched and (not candidate or matched[0].training_candidate != str(candidate.pk))
    ):
        return UNVERIFIED
    if candidate:
        training = candidate.details.get("local_training", {})
        if candidate.status != "ACTIVE" or any(
            training.get(day, {}).get("outcome") == "eliminated" for day in ("day_1", "day_2")
        ):
            return STOPPED
    if receipt.match_issue not in ("", "missing_number"):
        return UNVERIFIED
    if intake.offer_source_id and not intake.offer_source.is_active:
        return UNVERIFIED
    if not candidate and intake.offer_source_id and intake.recruitment_number:
        number = intake.recruitment_number
        if (
            Candidate.objects.filter(details__recruitment_number=number).exists()
            or PendingOnboarding.objects.filter(details__recruitment_number=number).exists()
        ):
            return UNVERIFIED
    return ""


def _intake(actor, intake_id, category, *, lock=False):
    if not permits_material_review(actor):
        raise PermissionDenied
    rows = OnboardingMaterialIntake.objects.filter(
        pk=intake_id, submitted_at__isnull=False, receipt__isnull=False
    ).select_related(
        "receipt__candidate__formal_source", "candidate__formal_source", "offer_source"
    )
    if lock:
        rows = rows.select_for_update(of=("self",))
    intake = rows.first()
    if intake is None:
        raise HttpError(404, "未找到已提交的入职资料")
    candidate = _source_candidate(intake)
    if not _in_correction_scope(actor, intake, candidate, category):
        raise PermissionDenied
    return intake, candidate


def _can_read_bank_history(actor, intake, reason):
    if reason == REGISTERED:
        return can_access_submitted_bank_field(actor, intake, "hr.view_person_bank_details")
    return reason != UNVERIFIED


@sensitive_variables()
def correction_access(actor, intake, *, category=CONTACT):
    candidate = _source_candidate(intake)
    if not _in_correction_scope(actor, intake, candidate, category):
        return None
    reason = _block_reason(intake, candidate, category=category)
    history_allowed = (
        category != BANK
        or not iam.business_permissions_enabled()
        or _can_read_bank_history(actor, intake, reason)
    )
    editable = []
    if not reason:
        fields = effective_material_fields(intake)
        for key in OVERRIDE_FIELDS[category]:
            field = MaterialIntakeForm.base_fields[key]
            value = fields.get(key)
            item = {
                "key": key,
                "label": field.label,
                "value": ("1" if value else "0") if type(value) is bool else contact_text(value),
                "max_length": getattr(field, "max_length", None),
            }
            if category != CONTACT:
                options = list(getattr(field, "choices", ()))
                item["options"] = [str(option) for option, _ in options if option != ""]
                item["option_labels"] = {
                    str(option): str(label) for option, label in options if option != ""
                }
                item["required"] = field.required
                item["input_type"] = "date" if key in {"entered_on", "leaves_on"} else "text"
                try:
                    if key == "identity_number":
                        normalize_and_validate_identity_number(
                            item["value"], fields.get("identity_type")
                        )
                    else:
                        field.clean(item["value"])
                    item["needs_review"] = False
                except ValidationError:
                    item["needs_review"] = True
            editable.append(item)
    return {
        "version": intake.contact_version,
        "has_history": history_allowed
        and intake.contact_corrections.filter(category=category).exists(),
        "blocked_reason": reason,
        "fields": editable,
    }


@sensitive_variables()
def correction_history(actor, intake_id, *, offset, category=CONTACT):
    intake, candidate = _intake(actor, intake_id, category)
    if category == BANK and iam.business_permissions_enabled():
        reason = _block_reason(intake, candidate, category=BANK)
        if not _can_read_bank_history(actor, intake, reason):
            raise PermissionDenied
    rows = (
        intake.contact_corrections.filter(category=category)
        .select_related("actor")
        .order_by("-version")
    )
    return {
        "count": rows.count(),
        "items": [
            {
                "version": entry.version,
                "reason": entry.reason,
                "created_at": entry.created_at,
                "actor_id": entry.actor_id,
                "actor_name": entry.actor.get_full_name() or entry.actor.get_username(),
                "changes": [
                    {
                        "label": MaterialIntakeForm.base_fields[key].label,
                        "before": _history_value(entry.before.get(key)),
                        "after": _history_value(entry.after[key]) or "",
                    }
                    for key in entry.after
                    if key in OVERRIDE_FIELDS[category]
                ],
            }
            for entry in rows[offset : offset + 20]
        ],
    }


@sensitive_variables()
def _clean_changes(changes, category, existing_fields=None):
    if not changes or not changes.keys() <= set(OVERRIDE_FIELDS[category]):
        raise HttpError(422, f"请至少选择一项可更正的{LABELS[category]}")
    result = {}
    merged = dict(existing_fields or {})
    merged.update(changes)
    for key, raw in changes.items():
        field = MaterialIntakeForm.base_fields[key]
        if key == "identity_number":
            try:
                value = normalize_and_validate_identity_number(raw, merged.get("identity_type"))
            except ValidationError as exc:
                message = next(iter(exc.messages), "") if exc.messages else ""
                raise HttpError(422, f"请核对{field.label}（{message or '格式不正确'}）") from exc
            result[key] = value
            continue
        try:
            value = field.clean(raw)
            result[key] = value.isoformat() if isinstance(value, date) else value
        except ValidationError as exc:
            limit = getattr(field, "max_length", None)
            default_msg = f"必填，最多 {limit} 字" if limit else "请选择表单中的有效选项"
            custom = next(
                (
                    msg
                    for msg in exc.messages
                    if msg
                    and not msg.startswith("This field")
                    and not msg.startswith("Ensure this")
                    and not msg.startswith("Select a valid")
                ),
                None,
            )
            raise HttpError(422, f"请核对{field.label}（{custom or default_msg}）") from exc
    return result


def _history_value(value):
    if type(value) is bool:
        return "有" if value else "没有"
    return contact_text(value)


def _receipt(entry):
    return {"version": entry.version, "material_check": entry.material_check}


@transaction.atomic
@sensitive_variables()
def correct_material(actor, intake_id, payload, *, category=CONTACT):
    if not permits_material_review(actor):
        raise PermissionDenied
    lock_local_candidate_updates()
    organization.lock_structure_mutation()
    intake, candidate = _intake(actor, intake_id, category, lock=True)
    blocked = _block_reason(intake, candidate, category=category, lock=True)
    if blocked:
        raise HttpError(409, blocked)
    fields = effective_material_fields(intake)
    changes = _clean_changes(payload.changes, category, existing_fields=fields)
    reason = payload.reason.strip()
    if not reason:
        raise HttpError(422, "请填写更正原因")
    fingerprint = sha256(
        json.dumps(
            [payload.expected_version, changes, reason], sort_keys=True, ensure_ascii=False
        ).encode()
    ).hexdigest()
    previous = intake.contact_corrections.filter(request_id=payload.request_id).first()
    if previous:
        if (
            previous.category != category
            or previous.actor_id != actor.pk
            or previous.request_hash != fingerprint
        ):
            raise HttpError(409, "该请求编号已用于其他更正，请重新读取资料")
        return _receipt(previous)
    if intake.contact_version != payload.expected_version:
        raise HttpError(409, "入职资料已被更正，请重新读取最新资料")
    after = {key: value for key, value in changes.items() if fields.get(key) != value}
    if not after:
        raise HttpError(422, f"本次填写与当前{LABELS[category]}相同")
    originals = intake.materials if isinstance(intake.materials, dict) else {}
    override_field = f"{category}_overrides"
    overrides = getattr(intake, override_field)
    before = {key: overrides.get(key, originals.get(key)) for key in after}
    setattr(intake, override_field, {**overrides, **after})
    intake.contact_version += 1
    intake.save(update_fields=[override_field, "contact_version"])
    entry = OnboardingMaterialCorrection.objects.create(
        intake=intake,
        category=category,
        version=intake.contact_version,
        request_id=payload.request_id,
        request_hash=fingerprint,
        actor=actor,
        reason=reason,
        before=before,
        after=after,
        material_check=saved_material_check(intake),
    )
    if "identity_number" in after:
        bound_person_id = intake.receipt.bound_person_id or (
            intake.receipt.onboarding.person_id if intake.receipt.onboarding_id else None
        )
        if bound_person_id:
            from .person_contact_identity import sync_person_identity_from_hr

            sync_person_identity_from_hr(
                person_id=bound_person_id,
                id_number=str(after["identity_number"] or ""),
                actor=actor,
                overwrite=True,
            )
    record_business_operation(
        actor=actor,
        action={
            CONTACT: "onboarding.material_contacts_corrected",
            EDUCATION: "onboarding.material_education_corrected",
            PERSONAL: "onboarding.material_personal_corrected",
            BANK: "onboarding.material_bank_corrected",
        }[category],
        object_type="onboarding_material_intake",
        object_id=intake.pk,
        before={"version": payload.expected_version},
        after={"version": entry.version, "changed_fields": sorted(after)},
    )
    from ..services import schedule_formal_onboarding_registration

    schedule_formal_onboarding_registration(intake.receipt.onboarding_id)
    return _receipt(entry)
