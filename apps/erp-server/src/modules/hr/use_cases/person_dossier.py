"""Read the minimum fields allowed from the employee's verified admission receipt."""

from typing import NamedTuple

from django.core.exceptions import PermissionDenied
from django.db.models import F
from django.views.decorators.debug import sensitive_variables

from modules.iam import services as iam

from ..material_intake_form import CONTACT_FIELDS, EDUCATION_FIELDS, effective_material_fields
from ..models import (
    CandidateNumberReservation,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from .onboarding_access import (
    can_view_person_bank_attachment,
    can_view_person_material_attachments,
    material_attachment_exists,
    readable_material_attachments,
)
from .onboarding_registration_receipts import RECEIPT, original_registered_person


class DossierResult(NamedTuple):
    state: str
    intake: OnboardingMaterialIntake | None = None


def _verified_intake(person_id):
    cases = list(
        PendingOnboarding.objects.filter(person_id=person_id, details__has_key=RECEIPT)
        .only("id", "person_id", "details")
        .order_by("pk")[:2]
    )
    if not cases:
        return DossierResult("NOT_CONNECTED")
    if len(cases) != 1:
        return DossierResult("NEEDS_REVIEW")
    case = cases[0]
    registration = case.details[RECEIPT]
    if (
        not isinstance(registration, dict)
        or registration.get("state") != "registered"
        or type(registration.get("receipt_id")) is not int
        or not case.details.get("recruitment_number")
        or not case.details.get("formal_candidate_source")
        or original_registered_person(case) != person_id
    ):
        return DossierResult("NEEDS_REVIEW")

    intake = (
        OnboardingMaterialIntake.objects.filter(
            receipt_id=registration["receipt_id"],
            receipt__onboarding_id=case.pk,
            receipt__bound_person_id=person_id,
            receipt__candidate__source_key=case.details["formal_candidate_source"],
            receipt__match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
            receipt__match_issue="",
            receipt__recruitment_number=case.details["recruitment_number"],
            recruitment_number=case.details["recruitment_number"],
            submitted_at__isnull=False,
        )
        .select_related("receipt")
        .only(
            "id",
            "candidate_id",
            "submitted_at",
            "materials",
            "contact_overrides",
            "education_overrides",
            "personal_overrides",
            "bank_overrides",
            "attachment_paths",
            "receipt__bound_person_id",
            "receipt__candidate_id",
            "receipt__source_submission_key",
        )
        .first()
    )
    if (
        intake is None
        or intake.candidate_id not in (None, intake.receipt.candidate_id)
        or intake.receipt.source_submission_key != f"public-form:{intake.pk}"
        or not isinstance(intake.materials, dict)
    ):
        return DossierResult("NEEDS_REVIEW")
    return DossierResult("AVAILABLE", intake)


def _verified_intakes(person_ids) -> dict[int, OnboardingMaterialIntake]:
    """批量核验员工唯一有效的入职资料采集单，口径与 _verified_intake 完全一致。"""
    ids = {pid for pid in person_ids if type(pid) is int and pid > 0}
    if not ids:
        return {}
    cases_by_person: dict[int, list[PendingOnboarding]] = {}
    for case in (
        PendingOnboarding.objects.filter(person_id__in=ids, details__has_key=RECEIPT)
        .only("id", "person_id", "details")
        .order_by("pk")
    ):
        bucket = cases_by_person.setdefault(case.person_id, [])
        if len(bucket) < 2:
            bucket.append(case)
    candidate_cases: dict[int, tuple[PendingOnboarding, int]] = {}
    for pid, bucket in cases_by_person.items():
        if len(bucket) != 1:
            continue
        case = bucket[0]
        registration = case.details.get(RECEIPT)
        if (
            not isinstance(registration, dict)
            or registration.get("state") != "registered"
            or type(registration.get("receipt_id")) is not int
            or registration.get("person_id") != pid
            or not case.details.get("recruitment_number")
            or not case.details.get("formal_candidate_source")
        ):
            continue
        candidate_cases[pid] = (case, registration["receipt_id"])
    if not candidate_cases:
        return {}
    valid_reservations = set(
        CandidateNumberReservation.objects.filter(
            person_id__in=candidate_cases.keys(),
            employee_no=F("person__employee_no"),
            ownership_review={},
        ).values_list("person_id", "employee_no", "source_key")
    )
    verified_cases: dict[int, tuple[PendingOnboarding, int]] = {}
    receipt_ids: set[int] = set()
    for pid, (case, receipt_id) in candidate_cases.items():
        key = (
            pid,
            case.details.get("employee_no"),
            case.details.get("formal_candidate_source"),
        )
        if key in valid_reservations:
            verified_cases[pid] = (case, receipt_id)
            receipt_ids.add(receipt_id)
    if not verified_cases:
        return {}
    intakes_by_receipt: dict[int, OnboardingMaterialIntake] = {}
    for intake in (
        OnboardingMaterialIntake.objects.filter(
            receipt_id__in=receipt_ids,
            receipt__match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
            receipt__match_issue="",
            submitted_at__isnull=False,
        )
        .select_related("receipt", "receipt__candidate")
        .only(
            "id",
            "receipt_id",
            "candidate_id",
            "recruitment_number",
            "submitted_at",
            "materials",
            "contact_overrides",
            "education_overrides",
            "personal_overrides",
            "bank_overrides",
            "attachment_paths",
            "receipt__onboarding_id",
            "receipt__bound_person_id",
            "receipt__candidate_id",
            "receipt__recruitment_number",
            "receipt__source_submission_key",
            "receipt__candidate__source_key",
        )
    ):
        if intake.receipt.source_submission_key == f"public-form:{intake.pk}":
            intakes_by_receipt[intake.receipt_id] = intake
    result: dict[int, OnboardingMaterialIntake] = {}
    for pid, (case, receipt_id) in verified_cases.items():
        intake = intakes_by_receipt.get(receipt_id)
        if (
            intake is None
            or intake.receipt.onboarding_id != case.pk
            or intake.receipt.bound_person_id != pid
            or intake.receipt.candidate.source_key != case.details["formal_candidate_source"]
            or intake.receipt.recruitment_number != case.details["recruitment_number"]
            or intake.recruitment_number != case.details["recruitment_number"]
            or intake.candidate_id not in (None, intake.receipt.candidate_id)
            or not isinstance(intake.materials, dict)
        ):
            continue
        result[pid] = intake
    return result


@sensitive_variables()
def _mask_sensitive_number(value: str | None) -> str | None:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        return None
    if len(text) <= 4:
        return "*" * len(text)
    return f"{'*' * (len(text) - 4)}{text[-4:]}"


def _clean_plain_value(value: object) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


@sensitive_variables()
def person_dossier(actor, person_id):
    # The caller already checked the employee's scope. Directory access alone never grants PII.
    if iam.business_permission_scope(actor, "hr.review_onboarding_materials") != "all":
        return None
    from modules.integration.services import personnel_approval_attachments

    from .person_contact_identity import resolve_encrypted_person_id_number
    from .personal_information import approved_personal_information

    state, intake = _verified_intake(person_id)
    changes, approved_at, review_required = approved_personal_information(person_id)
    try:
        sensitive_scope = iam.business_object_scope(actor, "hr.view_person_sensitive_profile")
        can_sensitive = Person.objects.filter(
            sensitive_scope.people_filter(), pk=person_id
        ).exists()
    except PermissionDenied:
        can_sensitive = False
    encrypted_id_number = resolve_encrypted_person_id_number(person_id) if can_sensitive else ""
    can_attachments = can_view_person_material_attachments(actor, person_id)
    documents = (
        [
            attachment
            for _, field, attachment in personnel_approval_attachments(actor, person_id)
            if field == "enrollment_proof"
        ]
        if can_attachments
        else []
    )
    if intake is None and not changes and not documents and not encrypted_id_number:
        return {"state": state}
    fields = {**(effective_material_fields(intake) if intake else {}), **changes}
    if encrypted_id_number:
        fields["identity_number"] = encrypted_id_number
    values = {}
    for key in (
        "gender",
        *CONTACT_FIELDS,
        *EDUCATION_FIELDS,
        "ethnicity",
        "political_status",
        "birthday",
        "native_place",
        "has_previous_name",
        "previous_name",
        "institution_tier",
        "major_type",
        "resume_supplement",
        "ability_tags",
        "identity_type",
        "identity_number",
        "entered_on",
        "leaves_on",
    ):
        sensitive = {"identity_type", "identity_number", "entered_on", "leaves_on"}
        value = fields.get(key) if key not in sensitive or can_sensitive else None
        if isinstance(value, str):
            cleaned = value.strip() or None
            values[key] = _mask_sensitive_number(cleaned) if key == "identity_number" else cleaned
        elif key == "has_previous_name" and isinstance(value, bool):
            values[key] = value
        else:
            values[key] = None
    return {
        "state": "AVAILABLE",
        "submitted_at": intake.submitted_at if intake else None,
        "approved_info_at": approved_at,
        "approved_info_review_required": review_required,
        "approval_attachments": documents,
        "values": values,
        "intake_id": intake.pk if intake and can_attachments else None,
        "attachment_fields": readable_material_attachments(actor, intake)
        if intake and can_attachments
        else [],
    }


@sensitive_variables()
def reveal_person_sensitive_dossier(actor, person_id: int) -> dict[str, str | None]:
    """Controlled plaintext reveal of sensitive identity numbers with strict scope & audit."""
    from django.http import Http404

    from modules.audit.services import record_business_operation
    from modules.integration import services as integration_services

    from .person_contact_identity import resolve_person_contact_identity

    people_scope = iam.business_read_scope(actor, "hr.view_people")
    sensitive_scope = iam.business_object_scope(actor, "hr.view_person_sensitive_profile")
    person = Person.objects.filter(
        people_scope.people_filter(), sensitive_scope.people_filter(), pk=person_id
    ).first()
    if person is None:
        if (
            sensitive_scope.allow_all
            and not sensitive_scope.deny_departments
            and not sensitive_scope.deny_people
            and not Person.objects.filter(pk=person_id).exists()
        ):
            raise Http404("人员不存在")
        raise PermissionDenied

    resolved = resolve_person_contact_identity(person=person, onboarding=None)
    authoritative_id = _clean_plain_value(resolved.get("id_number"))

    _, intake = _verified_intake(person.pk)
    intake_fields = effective_material_fields(intake) if intake is not None else {}

    source_numbers = integration_services.personnel_source_sensitive_numbers(actor, person.pk)

    revealed: dict[str, str | None] = {
        "identity_number": authoritative_id,
        "identity_card_number": authoritative_id
        or _clean_plain_value(source_numbers.get("identity_card_number")),
        "return_permit_number": _clean_plain_value(intake_fields.get("return_permit_number"))
        or _clean_plain_value(source_numbers.get("return_permit_number")),
        "taiwan_permit_number": _clean_plain_value(intake_fields.get("taiwan_permit_number"))
        or _clean_plain_value(source_numbers.get("taiwan_permit_number")),
        "passport_number": _clean_plain_value(intake_fields.get("passport_number"))
        or _clean_plain_value(source_numbers.get("passport_number")),
    }
    revealed_field_keys = sorted(key for key, value in revealed.items() if value)
    record_business_operation(
        actor=actor,
        action="hr.person_sensitive_dossier_revealed",
        object_type="person",
        object_id=person.pk,
        after={"fields": revealed_field_keys},
    )
    return revealed


@sensitive_variables()
def person_benefits(actor, person_id):
    """Return only authorized bank facts and explicit pending benefit sources."""
    from ..services import can_access_person_sensitive_field
    from .person_bank_accounts import bank_summary_text, person_bank_accounts

    accounts = person_bank_accounts(actor, person_id)
    can_salary = can_access_person_sensitive_field(actor, person_id, "hr.view_person_salary")
    if accounts is None and not can_salary:
        return None
    result = {"bank": None, "bank_accounts": accounts, "benefits": None}
    if accounts is not None:
        _, intake = _verified_intake(person_id)
        if intake is not None:
            fields = effective_material_fields(intake)
            account = fields.get("bank_account")
            has_attachment = can_view_person_bank_attachment(
                actor, person_id
            ) and material_attachment_exists(intake, "bank_file")
            result["bank"] = {
                "bank_name": bank_summary_text(fields.get("bank")),
                "account_number": (
                    f"{'*' * max(0, len(account) - 4)}{account[-4:]}"
                    if isinstance(account, str) and len(account) > 4
                    else None
                ),
                "branch_name": bank_summary_text(fields.get("bank_branch")),
                "attachment": "已提交" if has_attachment else "待接入",
                "source": "入职资料",
            }
            if has_attachment:
                result["bank"]["attachment_url"] = (
                    f"/api/v1/hr/onboarding-materials/{intake.pk}/attachments/bank_file/"
                )
        elif result["bank_accounts"]:
            result["bank"] = {
                "bank_name": "待核对",
                "account_number": None,
                "branch_name": "待核对",
                "attachment": "待接入",
                "source": "待接入",
            }
    if can_salary:
        result["benefits"] = {
            "source": "待接入或待核对",
            **{
                key: "待接入或待核对"
                for key in (
                    "salary",
                    "subsidy",
                    "standby",
                    "social_start",
                    "social_end",
                    "social_unit",
                    "housing",
                    "insurance",
                    "star_cost",
                )
            },
        }
    return result
