import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.urls import reverse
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
    grant_operation(r.person, "hr.view_person_bank_summary", "department")
    grant_operation(r.person, "hr.view_person_salary", "department")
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


def test_person_benefits_requires_independent_scoped_hr_read_permissions(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department")
    bound_intake(r.peer, r.actor)
    path = f"/api/v1/hr/people/{r.peer.pk}"
    assert services.person_detail(r.actor, r.peer.pk)["benefits"] is None

    for permission in (
        "annotation.view_bank_accounts",
        "payroll.view_current_position_costs",
        "hr.record_renewal_salary",
    ):
        grant_operation(r.person, permission)
    assert r.client.get(path).json()["benefits"] is None
    assert r.client.get(path + "/bank-accounts").status_code == 403

    salary = grant_operation(r.person, "hr.view_person_salary", "departments")
    salary.departments.add(r.other)
    assert r.client.get(path).json()["benefits"] is None
    salary.departments.add(r.department)
    benefits = r.client.get(path).json()["benefits"]
    assert benefits["benefits"]["salary"] == "待接入或待核对"
    assert benefits["bank"] is None and benefits["bank_accounts"] is None
    deny = grant_operation(r.person, "hr.view_person_salary", "people", effect="deny")
    deny.people.add(r.peer)
    assert r.client.get(path).json()["benefits"] is None


@pytest.fixture
def registered_bank_file(roster, settings):
    settings.ONBOARDING_MATERIALS_ENABLED = True
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    intake = bound_intake(roster.peer, roster.actor)
    intake.materials.update(
        bank="其他银行", bank_account="0011223300004321", bank_branch="原测试支行"
    )
    intake.bank_overrides = {"bank_branch": "核对后测试支行 0011-2233-0000-4321"}
    payload = b"%PDF-1.4\nSynthetic card 0011223300004321"
    intake.attachment_paths["bank_file"] = default_storage.save(
        f"hr/onboarding-materials/{intake.pk}/{'b' * 32}.pdf", ContentFile(payload)
    )
    intake.save(update_fields=["materials", "bank_overrides", "attachment_paths"])
    return intake, payload


def test_bank_summary_and_original_require_separate_grants_for_the_same_person(
    roster, registered_bank_file
):
    r = roster
    intake, payload = registered_bank_file
    person_path = f"/api/v1/hr/people/{r.peer.pk}"
    account_path = person_path + "/bank-accounts"
    review_path = f"/api/v1/hr/onboarding-materials/{intake.pk}/"
    file_path = reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
    grant_operation(r.person, "hr.view_people", "department")
    grant_operation(r.person, "hr.review_onboarding_materials")
    grant_operation(r.person, "annotation.view_bank_accounts")
    attachments = grant_operation(r.person, "hr.view_person_material_attachments", "department")

    def assert_original_hidden():
        assert r.client.get(file_path).status_code == 403
        assert "bank_file" not in r.client.get(review_path).json()["attachments"]
        dossier = r.client.get(person_path).json()["dossier"]
        assert "bank_file" not in dossier["attachment_fields"]

    assert r.client.get(account_path).status_code == 403
    assert_original_hidden()
    summary = grant_operation(r.person, "hr.view_person_bank_summary", "departments")
    summary.departments.add(r.other)
    assert r.client.get(account_path).status_code == 403
    summary.departments.add(r.department)
    details = grant_operation(r.person, "hr.view_person_bank_details", "departments")
    details.departments.add(r.other)
    assert_original_hidden()
    (row,) = r.client.get(account_path).json()
    assert row["account_number"] == "************4321" and row["attachment_url"] is None
    branch = "核对后测试支行 ************4321"
    assert row["bank_name"] == "其他银行" and row["branch_name"] == branch
    fields = {item["label"]: item["value"] for item in r.client.get(review_path).json()["fields"]}
    assert fields["银行卡号"] == "****4321"
    assert fields["开户行（其他银行请包含银行名称）"] == branch
    assert "0011223300004321" not in repr(fields)

    details.departments.add(r.department)
    attachments.delete()
    assert_original_hidden()
    grant_operation(r.person, "hr.view_person_material_attachments")
    deny = grant_operation(
        r.person, "hr.view_person_material_attachments", "departments", effect="deny"
    )
    deny.departments.add(r.department)
    assert_original_hidden()
    deny.delete()
    person = r.client.get(person_path).json()
    assert person["dossier"]["attachment_fields"] == ["bank_file"]
    assert person["benefits"]["bank"]["attachment_url"] == file_path
    assert person["benefits"]["bank_accounts"][0]["attachment_url"] == file_path
    assert r.client.get(account_path).json()[0]["account_number"] == "************4321"
    assert person["benefits"]["bank"]["branch_name"] == branch
    assert "0011223300004321" not in repr(person) and "0011-2233-0000-4321" not in repr(person)
    assert b"".join(r.client.get(file_path).streaming_content) == payload

    deny = grant_operation(r.person, "hr.view_person_bank_details", "people", effect="deny")
    deny.people.add(r.peer)
    assert_original_hidden()
    assert r.client.get(account_path).json()[0]["attachment_url"] is None
    deny.delete()
    deny = grant_operation(r.person, "hr.view_person_bank_summary", "people", effect="deny")
    deny.people.add(r.peer)
    assert r.client.get(account_path).status_code == 403
    detail = r.client.get(review_path).json()
    assert all(item["label"] != "银行卡号" for item in detail["fields"])
    assert detail["attachments"] == ["bank_file"]
    assert b"".join(r.client.get(file_path).streaming_content) == payload
    deny.delete()
    grant_operation(r.person, "hr.view_people", "people", effect="deny").people.add(r.peer)
    assert r.client.get(person_path).status_code == 404
    assert r.client.get(account_path).status_code == 403
    assert r.client.get(file_path).status_code == 403
    detail = r.client.get(review_path).json()
    assert detail["attachments"] == [] and "****4321" not in repr(detail)


def test_ambiguous_upload_cannot_be_listed_or_downloaded_as_an_education_file(
    roster, registered_bank_file
):
    r = roster
    intake, _ = registered_bank_file
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.review_onboarding_materials")
    grant_operation(r.person, "hr.view_person_material_attachments")
    intake.attachment_paths["education_file"] = intake.attachment_paths["bank_file"]
    intake.save(update_fields=["attachment_paths"])
    review_path = f"/api/v1/hr/onboarding-materials/{intake.pk}/"
    assert r.client.get(review_path).json()["attachments"] == []
    education = reverse("onboarding-material-attachment", args=[intake.pk, "education_file"])
    bank = reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
    assert r.client.get(education).status_code == 404
    grant_operation(r.person, "hr.view_person_bank_details")
    assert r.client.get(review_path).json()["attachments"] == []
    assert r.client.get(bank).status_code == 404


@pytest.mark.parametrize("conflict", ["review", "wrong_submission", "missing_registration"])
def test_person_permissions_require_the_original_verified_intake(
    roster, registered_bank_file, conflict
):
    r = roster
    intake, _ = registered_bank_file
    for permission in (
        "hr.view_people",
        "hr.view_person_bank_summary",
        "hr.view_person_bank_details",
        "hr.view_person_material_attachments",
        "hr.review_onboarding_materials",
        "annotation.view_bank_accounts",
    ):
        grant_operation(r.person, permission)
    file_path = reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
    assert r.client.get(file_path).status_code == 200
    receipt = intake.receipt
    if conflict == "review":
        receipt.match_status = OnboardingMaterialReceipt.MatchStatus.REVIEW
        receipt.match_issue = "multiple_submissions"
        receipt.save(update_fields=["match_status", "match_issue"])
    elif conflict == "wrong_submission":
        receipt.source_submission_key = "public-form:0"
        receipt.save(update_fields=["source_submission_key"])
    else:
        case = receipt.onboarding
        case.details.pop("formal_registration")
        case.save(update_fields=["details"])
    detail = r.client.get(f"/api/v1/hr/onboarding-materials/{intake.pk}/").json()
    assert detail["has_registered_binding"] and detail["attachments"] == []
    assert "核对后测试支行" not in repr(detail) and "****4321" not in repr(detail)
    assert r.client.get(file_path).status_code == 403
    person = r.client.get(f"/api/v1/hr/people/{r.peer.pk}").json()
    assert "核对后测试支行" not in repr(person) and file_path not in repr(person)
