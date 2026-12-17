"""Ledger for verified Feishu changes to an already registered person's details."""

import json
from datetime import datetime
from typing import NamedTuple

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..material_intake_form import CONTACT_FIELDS, EDUCATION_FIELDS, effective_material_fields
from ..models import Person, PersonInformationChange
from .approval_validation import verified_evidence

KIND = "PERSONAL_INFO_CHANGE"
PROFILE_FIELDS = set(CONTACT_FIELDS + EDUCATION_FIELDS) - {"english"}
LEGACY_FIELDS = {
    "phone": "联系电话",
    "address": "联系地址",
    "emergency_name": "紧急联系人",
    "emergency_relationship": "紧急联系人关系",
    "emergency_phone": "紧急联系人电话号码",
    "education": "学历",
    "school": "学校",
    "major": "专业",
    "graduation": "毕业年月",
}


class Result(NamedTuple):
    status: str
    effective_at: datetime
    error_code: str = ""


@sensitive_variables()
def personal_information_digest(values, bank, attachment_keys):
    data = json.dumps(
        [values, bank, attachment_keys], sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return salted_hmac("hr-personal-information-approval", data, algorithm="sha256").hexdigest()


def _history(person_id):
    return PersonInformationChange.objects.filter(
        person_id=person_id, employee_no=F("person__employee_no")
    ).order_by("approved_at", "pk")


def _fold(rows):
    values = {}
    for change in rows:
        values.update(change.values)
    return values


def approved_personal_information(person_id):
    rows = list(_history(person_id))
    profile = [row for row in rows if row.values]
    return (
        _fold(profile),
        profile[-1].approved_at if profile else None,
        any(row.review_required for row in profile),
    )


def approved_personal_information_by_person(person_ids) -> dict[int, dict]:
    ids = {pid for pid in person_ids if type(pid) is int and pid > 0}
    if not ids:
        return {}
    folded: dict[int, dict] = {}
    for row in (
        PersonInformationChange.objects.filter(
            person_id__in=ids, employee_no=F("person__employee_no")
        )
        .only("person_id", "values", "approved_at")
        .order_by("person_id", "approved_at", "pk")
    ):
        if row.values:
            folded.setdefault(row.person_id, {}).update(row.values)
    return folded


@sensitive_variables()
def _previous_values(person_id, approved_at, fields):
    from modules.integration.services import personnel_contract_source

    from .person_bank_accounts import _bank_source_text
    from .person_dossier import _verified_intake

    _, intake = _verified_intake(person_id)
    local = (
        effective_material_fields(intake) if intake and intake.submitted_at <= approved_at else {}
    )
    legacy = personnel_contract_source(person_id) or {}
    read_at = legacy.get("read_at")
    source = legacy["fields"] if read_at and datetime.fromisoformat(read_at) <= approved_at else {}
    prior = _fold(_history(person_id).filter(approved_at__lt=approved_at))
    return {
        key: prior.get(key)
        or local.get(key)
        or _bank_source_text(source.get(LEGACY_FIELDS[key]))
        or None
        for key in fields
    }


def _authorized_evidence(evidence_id):
    lock_structure_mutation()
    evidence, actor = verified_evidence(evidence_id)
    if (
        evidence.change_type != KIND
        or evidence.event.transport != "API_CONFIRMED"
        or evidence.subject_source != "SELF_APPLICANT"
    ):
        raise PermissionDenied
    return evidence, actor


@transaction.atomic
@sensitive_variables()
def apply_personal_information_change(evidence_id, values, bank, attachment_keys):
    from .person_bank_accounts import register_approved_bank_account

    evidence, actor = _authorized_evidence(evidence_id)
    if (
        evidence.approval_status != "APPROVED"
        or evidence.reverted
        or evidence.event.approval_status != "APPROVED"
        or not values.keys() <= PROFILE_FIELDS
        or personal_information_digest(values, bank, attachment_keys) != evidence.detail_digest
    ):
        raise PermissionDenied
    person = Person.objects.select_for_update().get(pk=evidence.person_id)
    event = evidence.event
    previous = PersonInformationChange.objects.filter(source_key=event.correlation_key).first()
    if previous:
        if (
            previous.person_id != person.pk
            or previous.employee_no != person.employee_no
            or previous.evidence.detail_digest != evidence.detail_digest
            or previous.approved_at != evidence.effective_at
        ):
            raise HttpError(409, "同一审批的入账内容已变化，需人工核对")
        if previous.review_required:
            return Result("REVIEW_REQUIRED", previous.approved_at, "personal_info_review_required")
        return Result("APPLIED", previous.approved_at)
    # An ambiguous same-time update cannot silently overwrite the other approval.
    for change in _history(person.pk).filter(approved_at=evidence.effective_at):
        if values.keys() & change.values.keys():
            raise HttpError(409, "同一时间有重复字段的个人信息审批，需人工核对")
    before = _previous_values(person.pk, evidence.effective_at, values)
    try:
        bank_source = register_approved_bank_account(person, evidence, bank) if bank else None
    except ValueError:
        raise HttpError(409, "银行卡信息或本地加密配置需核对") from None
    change = PersonInformationChange.objects.create(
        person=person,
        employee_no=person.employee_no,
        evidence=evidence,
        source_key=event.correlation_key,
        approved_at=evidence.effective_at,
        values=values,
        before=before,
        bank_source=bank_source,
    )
    record_business_operation(
        actor=actor,
        action="person_information.applied",
        object_type="person_information_change",
        object_id=change.pk,
        after={
            "person_id": person.pk,
            "evidence_id": evidence.pk,
            "fields": sorted(values),
            "bank_source_id": change.bank_source_id,
            "approved_at": change.approved_at,
        },
    )
    return Result("APPLIED", change.approved_at)


@transaction.atomic
def reconcile_personal_information_change(evidence_id):
    evidence, actor = _authorized_evidence(evidence_id)
    if evidence.approval_status == "APPROVED" and not evidence.reverted:
        raise PermissionDenied
    change = (
        PersonInformationChange.objects.select_for_update()
        .filter(source_key=evidence.event.correlation_key, person_id=evidence.person_id)
        .first()
    )
    if change is None:
        return None
    if not change.review_required:
        change.review_required = True
        change.save(update_fields=["review_required"])
        if change.bank_source_id:
            source = change.bank_source
            source.conflict_reason = "银行卡变更审批状态已变化，需核对"
            source.save(update_fields=["conflict_reason"])
            account = source.account
            account.state = account.State.NEEDS_REVIEW
            account.conflict_reason = source.conflict_reason
            account.save(update_fields=["state", "conflict_reason", "updated_at"])
        record_business_operation(
            actor=actor,
            action="person_information.review_required",
            object_type="person_information_change",
            object_id=change.pk,
            after={"person_id": evidence.person_id, "evidence_id": evidence.pk},
        )
    return Result("REVIEW_REQUIRED", change.approved_at, "personal_info_approval_status_changed")
