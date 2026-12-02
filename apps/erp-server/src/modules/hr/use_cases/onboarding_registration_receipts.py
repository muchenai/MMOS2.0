"""Verified local admission links shared by the registration and directory reads."""

from ..models import CandidateNumberReservation, OnboardingMaterialReceipt

RECEIPT = "formal_registration"


def original_registered_person(row):
    original = row.details.get(RECEIPT, {})
    if (
        row.person_id
        and row.person_id == original.get("person_id")
        and CandidateNumberReservation.objects.filter(
            person_id=row.person_id,
            employee_no=row.details.get("employee_no"),
            source_key=row.details.get("formal_candidate_source"),
            person__employee_no=row.details.get("employee_no"),
            ownership_review={},
        ).exists()
        and OnboardingMaterialReceipt.objects.filter(
            pk=original.get("receipt_id"),
            candidate__source_key=row.details.get("formal_candidate_source"),
            recruitment_number=row.details.get("recruitment_number"),
            bound_person_id=row.person_id,
            onboarding=row,
        ).exists()
    ):
        return row.person_id
    return None
