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
from .candidate_numbers import FORMAL_SOURCE_KEY
from .candidate_sample_supplement import lock_local_candidate_updates
from .candidate_training import recruitment_number_verified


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


def reconcile_onboarding_material(number, *, preserve_existing=False, schedule_registration=True):
    """Re-evaluate when a submission, candidate or checklist changes under the candidate lock."""
    if not number:
        return
    receipts = OnboardingMaterialReceipt.objects.filter(recruitment_number=number)
    first_receipts = list(receipts.order_by("pk")[:2])
    if not first_receipts:
        return
    if len(first_receipts) > 1:
        for receipt in receipts.select_related("candidate").iterator():
            keep = bool(
                receipt.candidate_id
                and FORMAL_SOURCE_KEY.fullmatch(receipt.candidate.source_key or "")
            )
            _save_match(
                receipt,
                candidate_id=receipt.candidate_id if keep else None,
                onboarding_id=receipt.onboarding_id if keep else None,
                issue="multiple_submissions",
                schedule_registration=schedule_registration,
            )
        return

    receipt = first_receipts[0]
    if (
        preserve_existing
        and receipt.candidate_id
        and FORMAL_SOURCE_KEY.fullmatch(receipt.candidate.source_key or "")
    ):
        # Partial reads and later conflicts mark the established association for review.
        # They cannot reset it to a different candidate.
        preserve_binding = True
    else:
        preserve_binding = False

    def save(**match):
        if preserve_binding and match.get("candidate_id") != receipt.candidate_id:
            match = {
                "candidate_id": receipt.candidate_id,
                "onboarding_id": receipt.onboarding_id,
                "issue": match.get("issue") or "candidate_conflict",
            }
        _save_match(receipt, schedule_registration=schedule_registration, **match)

    if (
        OnboardingMaterialIntake.objects.filter(receipt=receipt, offer_source__is_active=False)
        .filter(receipt__bound_person__isnull=True)
        .exclude(receipt__onboarding__person__isnull=False)
        .exists()
    ):
        save(issue="offer_source_unavailable")
        return
    if (
        OnboardingMaterialOfferSource.objects.filter(
            recruitment_number=number, is_active=True
        ).count()
        > 1
    ):
        save(issue="duplicate_offer_number")
        return
    candidates = list(
        Candidate.objects.filter(status="ACTIVE", details__recruitment_number=number)
        .select_related("formal_source")
        .order_by("pk")[:2]
    )
    if len(candidates) > 1:
        save(issue="duplicate_recruitment_number")
        return
    if not candidates or not recruitment_number_verified(candidates[0]):
        pending = "candidate_number_unverified" if candidates else "awaiting_candidate"
        if preserve_binding:
            issue = "prior_candidate_missing"
            if candidates:
                issue = (
                    pending if candidates[0].pk == receipt.candidate_id else "candidate_conflict"
                )
            save(
                candidate_id=receipt.candidate_id, onboarding_id=receipt.onboarding_id, issue=issue
            )
        else:
            save()
        return pending

    candidate_id = candidates[0].pk
    if (
        OnboardingMaterialIntake.objects.filter(receipt=receipt, candidate__isnull=False)
        .exclude(candidate_id=candidate_id)
        .exists()
    ):
        save(issue="candidate_conflict")
        return
    cases = list(
        PendingOnboarding.objects.filter(status="ACTIVE", details__recruitment_number=number)
        .annotate(training_candidate=KeyTextTransform("local_training_candidate_id", "details"))
        .order_by("pk")
        .values_list("pk", "training_candidate")[:2]
    )
    if cases and (len(cases) > 1 or cases[0][1] != str(candidate_id)):
        save(issue="onboarding_conflict")
        return
    save(candidate_id=candidate_id, onboarding_id=cases[0][0] if cases else None)


def preserve_registered_material_binding(onboarding):
    OnboardingMaterialReceipt.objects.filter(
        onboarding=onboarding, bound_person__isnull=True
    ).update(bound_person_id=onboarding.person_id)


def _save_match(
    receipt, *, candidate_id=None, onboarding_id=None, issue="", schedule_registration=True
):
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
    from ..services import schedule_formal_onboarding_registration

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
    if schedule_registration:
        for case_id in {before["onboarding_id"], after["onboarding_id"]} - {None}:
            schedule_formal_onboarding_registration(case_id)
