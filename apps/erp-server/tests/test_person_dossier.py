import pytest
from django.utils import timezone

from granular_helpers import grant_operation
from modules.hr import services
from modules.hr.models import (
    Candidate,
    CandidateNumberReservation,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
)
from test_organization_scope import roster as roster

pytestmark = pytest.mark.django_db


def bound_intake(person, issuer):
    source = f"feishu-candidate:{'a' * 64}:test-dossier-{person.pk}"
    number = f"TEST-DOSSIER-{person.pk}"
    candidate = Candidate.objects.create(source_key=source)
    CandidateNumberReservation.objects.create(
        employee_no=person.employee_no, sequence=700001, source_key=source, person=person
    )
    case = PendingOnboarding.objects.create(person=person)
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key=number,
        recruitment_number=number,
        candidate=candidate,
        onboarding=case,
        bound_person=person,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    intake = OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        recruitment_number=number,
        token_digest=f"{person.pk:064x}",
        issued_by=issuer,
        expires_at=timezone.now(),
        receipt=receipt,
        submitted_at=timezone.now(),
        materials={
            "gender": "女",
            "phone": "000-1001",
            "emergency_name": "测试联系人",
            "emergency_relationship": "朋友",
            "emergency_phone": "000-1002",
            "education": "本科",
            "school": "测试大学",
            "identity_number": "TEST-ID",
            "bank_account": "TEST-BANK",
        },
        contact_overrides={"phone": "000-2001"},
        education_overrides={"school": "核对后测试大学"},
        attachment_paths={"education_file": "private/test.pdf"},
    )
    receipt.source_submission_key = f"public-form:{intake.pk}"
    receipt.save(update_fields=["source_submission_key"])
    case.details = {
        "formal_candidate_source": source,
        "recruitment_number": number,
        "employee_no": person.employee_no,
        "formal_registration": {
            "state": "registered",
            "person_id": person.pk,
            "receipt_id": receipt.pk,
        },
    }
    case.save(update_fields=["details"])
    return intake


def test_scoped_person_detail_reads_only_allowed_verified_material(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department_tree")
    bound_intake(r.peer, r.actor)
    path = f"/api/v1/hr/people/{r.peer.pk}"
    response = r.client.get(path)
    assert response.status_code == 200
    assert response.json()["dossier"] is None
    grant = grant_operation(r.person, "hr.review_onboarding_materials")
    response = r.client.get(path)
    assert response.status_code == 200
    assert response["Cache-Control"] == "private, no-store"
    dossier = response.json()["dossier"]
    assert dossier["state"] == "AVAILABLE"
    assert dossier["submitted_at"]
    assert dossier["values"] == {
        "gender": "女",
        "phone": "000-2001",
        "address": None,
        "emergency_name": "测试联系人",
        "emergency_relationship": "朋友",
        "emergency_phone": "000-1002",
        "education": "本科",
        "school": "核对后测试大学",
        "major": None,
        "graduation": None,
        "english": None,
        "ethnicity": None,
        "political_status": None,
        "birthday": None,
        "native_place": None,
        "has_previous_name": None,
        "previous_name": None,
        "institution_tier": None,
        "major_type": None,
        "resume_supplement": None,
        "ability_tags": None,
        "identity_type": None,
        "identity_number": None,
        "entered_on": None,
        "leaves_on": None,
    }
    directory = r.client.get("/api/v1/hr/people").json()
    assert all("dossier" not in row for row in directory["items"])
    assert r.client.get(f"/api/v1/hr/people/{r.outsider.pk}").status_code == 404
    grant.delete()
    assert r.client.get(path).json()["dossier"] is None


def test_detail_separates_unconnected_legacy_from_conflicting_receipt(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department")
    grant_operation(r.person, "hr.review_onboarding_materials")
    path = f"/api/v1/hr/people/{r.peer.pk}"
    PendingOnboarding.objects.create(person=r.peer, details={"phone": "legacy-unknown"})
    assert r.client.get(path).json()["dossier"]["state"] == "NOT_CONNECTED"
    intake = bound_intake(r.peer, r.actor)
    receipt = intake.receipt
    receipt.bound_person = r.outsider
    receipt.save(update_fields=["bound_person"])
    result = r.client.get(path).json()["dossier"]
    assert result == {
        "state": "NEEDS_REVIEW",
        "submitted_at": None,
        "values": None,
        "intake_id": None,
        "attachment_fields": [],
        "approval_attachments": [],
        "approved_info_at": None,
        "approved_info_review_required": False,
    }


def test_person_benefits_masks_bank_account_and_keeps_source_status(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department")
    grant_operation(r.person, "annotation.view_bank_accounts", "all")
    grant_operation(r.person, "payroll.view_current_position_costs", "all")
    bound_intake(r.peer, r.actor)

    benefits = services.person_detail(r.actor, r.peer.pk)["benefits"]

    assert benefits["bank"] == {
        "bank_name": None,
        "account_number": "*****BANK",
        "branch_name": None,
        "attachment": "待接入",
        "source": "入职资料",
    }
    assert benefits["benefits"]["source"] == "待接入或待核对"
    assert benefits["benefits"]["salary"] == "待接入或待核对"


def test_person_benefits_is_omitted_without_bank_or_payroll_permission(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department")
    bound_intake(r.peer, r.actor)

    assert services.person_detail(r.actor, r.peer.pk)["benefits"] is None
