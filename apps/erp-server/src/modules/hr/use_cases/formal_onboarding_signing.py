"""Apply a verified company task to its original admission. Never launch a contract here."""

from datetime import datetime

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import (
    Candidate,
    CandidateNumberReservation,
    EmploymentContract,
    OnboardingSigningReceipt,
    PendingOnboarding,
    Person,
)
from ..onboarding_policy import (
    ContractSigningEvidence,
    ContractSigningStatus,
    resolve_contract_signing_status,
)
from .candidate_numbers import mce_sequence
from .candidate_sample_supplement import lock_local_candidate_updates
from .candidate_training import recruitment_number_verified
from .formal_candidate_intake import formal_training_scope_confirmed
from .formal_onboarding_registration import _candidate, _stopped
from .onboarding_registration_receipts import original_registered_person


def _identity(row, source=None):
    return not _stopped(row) and _original_identity(row, source)


def _original_identity(row, source=None):
    candidate = _candidate(row)
    facts = getattr(candidate, "formal_source", None)
    if (
        not facts
        or source is not None
        and facts.source != source
        or candidate.source_key != f"feishu-candidate:{facts.source}:{facts.record_id}"
        or candidate.status != "ACTIVE"
        or facts.issues
        or facts.read_issue
        or not facts.last_success_at
        or not formal_training_scope_confirmed(candidate)
        or str(row.details.get("local_training_candidate_id")) != str(candidate.pk)
    ):
        return False
    number = row.details.get("recruitment_number")
    mce = row.details.get("employee_no")
    training = candidate.details.get("local_training", {}).get("day_2", {})
    if (
        not number
        or number != candidate.details.get("recruitment_number")
        or number != facts.snapshot.get("recruitment_number")
        or not recruitment_number_verified(candidate)
        or Candidate.objects.exclude(pk=candidate.pk)
        .filter(status="ACTIVE", details__recruitment_number=number)
        .exists()
        or not mce_sequence(mce)
        or mce != candidate.details.get("employee_no")
        or not training.get("passed_date")
        or training.get("passed_date") != row.details.get("training_passed_date")
        or training.get("outcome") != "passed"
        or training.get("onboarding_id") != row.pk
        or training.get("onboarding_link_issue")
        or PendingOnboarding.objects.exclude(pk=row.pk)
        .filter(details__recruitment_number=number)
        .exists()
        or row.person_id
        and (
            not original_registered_person(row)
            or PendingOnboarding.objects.exclude(pk=row.pk)
            .filter(person_id=row.person_id, status="ACTIVE", pk__gt=row.pk)
            .exists()
        )
    ):
        return False
    return CandidateNumberReservation.objects.filter(
        source_key=candidate.source_key,
        employee_no=mce,
        sequence=mce_sequence(mce),
        person_id=row.person_id,
        ownership_review={},
    ).exists()


def _direct_task_agrees(row, task_id):
    contract_id = row.details.get("direct_contract_id")
    tasks = EmploymentContract.objects.filter(
        details__source="fadada_direct", details__task_id=task_id
    )
    if tasks.exclude(pk=contract_id).exists():
        return False
    if contract_id is None:
        return True
    contract = EmploymentContract.objects.filter(
        pk=contract_id,
        status="ACTIVE",
        details__source="fadada_direct",
        details__onboarding_id=row.pk,
        details__person_id=row.person_id,
    ).first()
    return bool(
        contract
        and contract.details.get("task_id") == task_id
        and contract.details.get("provider_terminal") is not True
    )


def eligible_direct_result(row, task_id, *, archive_only=False):
    if not row.details.get("formal_candidate_source"):
        return True
    if archive_only:
        # 已签任务补档仍须核实原建档人与任务，不再要求人员可以转在职。
        if _stopped(row) != "exited" or not _original_identity(row):
            return False
    elif not _identity(row):
        return False
    receipt = row.signing_receipt
    return bool(
        _direct_task_agrees(row, task_id)
        and (receipt is None or receipt.task_id == task_id)
        and not OnboardingSigningReceipt.objects.exclude(onboarding=row, superseded_at__isnull=True)
        .filter(task_id=task_id)
        .exists()
    )


def apply_verified_person_signature(row, *, action, proof):
    """Caller has locked the case and checked the source-specific evidence in this transaction."""
    person = Person.objects.select_for_update().filter(pk=row.person_id, status="ACTIVE").first()
    if person is None or person.employment_status not in (
        Person.EmploymentStatus.PENDING_ONBOARDING,
        Person.EmploymentStatus.EMPLOYED,
    ):
        return False
    if person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING:
        person.employment_status = Person.EmploymentStatus.EMPLOYED
        person.save(update_fields=["employment_status", "updated_at"])
        record_business_operation(
            actor=None,
            action=action,
            object_type="pending_onboarding",
            object_id=row.pk,
            before={"employment_status": Person.EmploymentStatus.PENDING_ONBOARDING},
            after={"employment_status": Person.EmploymentStatus.EMPLOYED, **proof},
        )
    return True


def consume_stored_signature(row):
    receipt = (
        OnboardingSigningReceipt.objects.select_for_update()
        .filter(onboarding=row, state="signed", applied_at__isnull=True, superseded_at__isnull=True)
        .first()
    )
    if not receipt or not row.person_id:
        return
    if (
        receipt.candidate_source_key != row.details.get("formal_candidate_source")
        or receipt.employee_no != row.details.get("employee_no")
        or receipt.recruitment_number != row.details.get("recruitment_number")
        or not _identity(row)
        or not _direct_task_agrees(row, receipt.task_id)
    ):
        return
    if apply_verified_person_signature(
        row, action="onboarding.signing_table_applied", proof={"signing_receipt_id": receipt.pk}
    ):
        receipt.applied_at = timezone.now()
        receipt.save(update_fields=["applied_at"])


def _locate_case(existing, evidence):
    if existing:
        return existing.onboarding_id
    if evidence.recruitment_number:
        ids = list(
            PendingOnboarding.objects.filter(
                details__recruitment_number=evidence.recruitment_number
            ).values_list("pk", flat=True)[:2]
        )
    elif evidence.verified_mce:
        # A first missing lookup needs an independently established link to this very task.
        ids = list(
            EmploymentContract.objects.filter(
                status="ACTIVE", details__source="fadada_direct", details__task_id=evidence.task_id
            ).values_list("details__onboarding_id", flat=True)[:2]
        )
    else:
        ids = []
    return ids[0] if len(ids) == 1 and type(ids[0]) is int else None


@transaction.atomic
def apply_signing_result(
    *,
    source_record_key,
    candidate_source,
    task_id,
    flow_status,
    recruitment_number,
    employee_no,
    observed_at,
):
    if not settings.HR_ONBOARDING_ENABLED:
        return "disabled"
    if (
        not source_record_key
        or not candidate_source
        or not isinstance(task_id, str)
        or not (0 < len(task_id) <= 128)
        or not any(ch.isalnum() for ch in task_id)
        or not isinstance(observed_at, datetime)
        or timezone.is_naive(observed_at)
        or observed_at > timezone.now()
    ):
        return "review"
    lock_local_candidate_updates()
    evidence = ContractSigningEvidence(
        task_id, flow_status, recruitment_number or None, employee_no or None
    )
    matches = list(
        OnboardingSigningReceipt.objects.filter(
            Q(source_record_key=source_record_key) | Q(task_id=task_id)
        )[:2]
    )
    existing = matches[0] if matches else None
    if (
        len(matches) > 1
        or existing
        and (
            existing.superseded_at is not None
            or existing.source_record_key != source_record_key
            or existing.task_id != task_id
        )
    ):
        return "review"
    case_id = _locate_case(existing, evidence)
    if not case_id:
        return "review"
    row = (
        PendingOnboarding.objects.select_for_update()
        .filter(pk=case_id, details__has_key="formal_candidate_source")
        .first()
    )
    if row and row.person_id:
        row.person = Person.objects.select_for_update().get(pk=row.person_id)
    if not row or not _identity(row, candidate_source) or not _direct_task_agrees(row, task_id):
        return "review"
    if (
        not existing
        and OnboardingSigningReceipt.objects.filter(
            onboarding=row, superseded_at__isnull=True
        ).exists()
    ):
        return "review"
    mce = row.details["employee_no"]
    number = row.details["recruitment_number"]
    if (
        employee_no
        and employee_no != mce
        or recruitment_number
        and recruitment_number != number
        or not recruitment_number
        and employee_no != mce
        or existing
        and (
            existing.employee_no != mce
            or existing.recruitment_number != number
            or existing.candidate_source_key != row.details["formal_candidate_source"]
        )
    ):
        return "review"
    if existing and observed_at < existing.observed_at:
        return "stale"
    # Resolve from UNKNOWN so an unrecognized status cannot update even the observation watermark.
    status = resolve_contract_signing_status(
        evidence,
        expected_task_id=existing.task_id if existing else task_id,
        recruitment_number=number,
        expected_mce=mce,
    )
    if status == ContractSigningStatus.UNKNOWN:
        return "unknown"
    if existing and existing.state == "signed" and status != ContractSigningStatus.SIGNED:
        return "unchanged"
    if existing and existing.observed_at == observed_at and existing.state != status:
        return "review"
    if existing is None:
        existing = OnboardingSigningReceipt.objects.create(
            onboarding=row,
            source_record_key=source_record_key,
            task_id=task_id,
            candidate_source_key=row.details["formal_candidate_source"],
            employee_no=mce,
            recruitment_number=number,
            state=status.value,
            lookup_missing=not recruitment_number,
            observed_at=observed_at,
        )
        changed = True
    else:
        changed = existing.state != status.value or existing.lookup_missing != (
            not recruitment_number
        )
        existing.state = status.value
        existing.lookup_missing = not recruitment_number
        existing.observed_at = observed_at
        existing.save(update_fields=["state", "lookup_missing", "observed_at"])
    if changed:
        record_business_operation(
            actor=None,
            action="onboarding.signing_table_observed",
            object_type="pending_onboarding",
            object_id=row.pk,
            after={
                "state": status.value,
                "signing_receipt_id": existing.pk,
                "signing_lookup_missing": not recruitment_number,
            },
        )
    if row.person_id and status == ContractSigningStatus.SIGNED:
        consume_stored_signature(row)
    return status.value if changed else "unchanged"
