"""Match independently received onboarding material references by verified recruitment number."""

from django.db import transaction
from django.db.models.fields.json import KeyTextTransform

from modules.audit.services import record_business_operation

from ..models import (
    Candidate,
    OnboardingMaterialIntake,
    OnboardingMaterialOfferSource,
    OnboardingMaterialReceipt,
    PendingOnboarding,
)
from .candidate_sample_supplement import lock_local_candidate_updates


@transaction.atomic
def receive_verified_onboarding_material(*, source_submission_key, recruitment_number, intake=None):
    """Accept source facts only after a trusted caller has verified the submission."""
    if not source_submission_key.strip() or len(source_submission_key) > 255:
        raise ValueError("Invalid onboarding material source reference")
    number = (recruitment_number or "").strip()
    if len(number) > 128:
        raise ValueError("Invalid recruitment number")

    lock_local_candidate_updates()
    receipt, created = OnboardingMaterialReceipt.objects.get_or_create(
        source_submission_key=source_submission_key,
        defaults={"recruitment_number": number},
    )
    if not created and receipt.recruitment_number != number:
        raise ValueError("Onboarding material source already has a different recruitment number")
    if intake is not None and intake.receipt_id != receipt.pk:
        intake.receipt = receipt
        intake.save(update_fields=["receipt"])
    if number:
        reconcile_onboarding_material(number)
        receipt.refresh_from_db()
    elif created:
        _save_match(receipt, issue="missing_number")
    return receipt


def reconcile_onboarding_material(number):
    """Re-evaluate when a submission, candidate or checklist changes under the candidate lock."""
    if not number:
        return
    receipts = OnboardingMaterialReceipt.objects.filter(recruitment_number=number)
    first_receipts = list(receipts.order_by("pk")[:2])
    if not first_receipts:
        return
    if len(first_receipts) > 1:
        for receipt in receipts.iterator():
            _save_match(receipt, issue="multiple_submissions")
        return

    receipt = first_receipts[0]
    if (
        OnboardingMaterialIntake.objects.filter(receipt=receipt, offer_source__is_active=False)
        .filter(receipt__bound_person__isnull=True)
        .exclude(receipt__onboarding__person__isnull=False)
        .exists()
    ):
        _save_match(receipt, issue="offer_source_unavailable")
        return
    if (
        OnboardingMaterialOfferSource.objects.filter(
            recruitment_number=number, is_active=True
        ).count()
        > 1
    ):
        _save_match(receipt, issue="duplicate_offer_number")
        return
    candidates = list(
        Candidate.objects.filter(status="ACTIVE", details__recruitment_number=number)
        .order_by("pk")
        .values_list("pk", "details__recruitment_link")[:2]
    )
    if len(candidates) > 1:
        _save_match(receipt, issue="duplicate_recruitment_number")
        return
    if not candidates or candidates[0][1] != "ready":
        _save_match(receipt)
        return

    candidate_id = candidates[0][0]
    if (
        OnboardingMaterialIntake.objects.filter(receipt=receipt, candidate__isnull=False)
        .exclude(candidate_id=candidate_id)
        .exists()
    ):
        _save_match(receipt, issue="candidate_conflict")
        return
    cases = list(
        PendingOnboarding.objects.filter(status="ACTIVE", details__recruitment_number=number)
        .annotate(training_candidate=KeyTextTransform("local_training_candidate_id", "details"))
        .order_by("pk")
        .values_list("pk", "training_candidate")[:2]
    )
    if cases and (len(cases) > 1 or cases[0][1] != str(candidate_id)):
        _save_match(receipt, issue="onboarding_conflict")
        return
    _save_match(receipt, candidate_id=candidate_id, onboarding_id=cases[0][0] if cases else None)


def preserve_registered_material_binding(onboarding):
    OnboardingMaterialReceipt.objects.filter(
        onboarding=onboarding, bound_person__isnull=True
    ).update(bound_person_id=onboarding.person_id)


def _save_match(receipt, *, candidate_id=None, onboarding_id=None, issue=""):
    if receipt.bound_person_id is None and receipt.onboarding_id:
        current = (
            PendingOnboarding.objects.filter(pk=receipt.onboarding_id)
            .values_list("person_id", flat=True)
            .first()
        )
        if current is not None:
            receipt.bound_person_id = current
            receipt.save(update_fields=["bound_person", "updated_at"])
    if receipt.bound_person_id is not None:
        if not issue and (candidate_id, onboarding_id) != (
            receipt.candidate_id,
            receipt.onboarding_id,
        ):
            issue = "registered_binding_conflict"
        candidate_id, onboarding_id = receipt.candidate_id, receipt.onboarding_id

    status = OnboardingMaterialReceipt.MatchStatus
    after = {
        "candidate_id": candidate_id,
        "onboarding_id": onboarding_id,
        "match_status": status.REVIEW
        if issue
        else status.MATCHED
        if onboarding_id
        else status.PENDING,
        "match_issue": issue,
    }
    before = {field: getattr(receipt, field) for field in after}
    if before == after:
        return
    for field, value in after.items():
        setattr(receipt, field, value)
    receipt.save(update_fields=[*after, "updated_at"])
    record_business_operation(
        actor=None,
        action="onboarding.material_match_changed",
        object_type="onboarding_material_receipt",
        object_id=receipt.pk,
        before=before,
        after=after,
    )
