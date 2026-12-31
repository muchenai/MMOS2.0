from io import BytesIO

import pytest
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from ninja.errors import HttpError
from pypdf import PdfWriter

from modules.hr import services
from modules.hr.material_intake_form import saved_material_check
from modules.hr.models import (
    Candidate,
    OnboardingMaterialIntake,
    OnboardingMaterialOfferSource,
    PendingOnboarding,
    Person,
)
from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX
from modules.iam.models import FeishuIdentity, LoginGrant


@pytest.mark.django_db
def test_candidate_link_accepts_one_csrf_protected_submission_and_links_onboarding(
    settings, django_user_model
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    hr = django_user_model.objects.create_superuser(username="material-intake-hr")
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}material-intake",
        details={"recruitment_number": "MATERIAL-INTAKE", "recruitment_link": "ready"},
    )
    old = services.issue_material_link(hr, candidate.pk)
    link = services.issue_material_link(hr, candidate.pk)
    path, token = link["path"].split("#")
    assert (
        token
        not in OnboardingMaterialIntake.objects.get(expires_at=link["expires_at"]).token_digest
    )

    browser = Client(enforce_csrf_checks=True)
    query_exchange = browser.get(path, {"token": token})
    assert query_exchange.status_code == 302 and query_exchange["Location"] == path
    assert browser.get(path).status_code == 200
    assert browser.post(path, {"intent": "exchange", "token": token}).status_code == 403
    csrf = browser.cookies[settings.CSRF_COOKIE_NAME].value
    assert (
        browser.post(
            path,
            {"intent": "exchange", "token": old["path"].split("#")[1]},
            HTTP_X_CSRFTOKEN=csrf,
        ).status_code
        == 403
    )
    assert (
        browser.post(path, {"intent": "exchange", "token": token}, HTTP_X_CSRFTOKEN=csrf)[
            "Location"
        ]
        == path
    )
    form = browser.get(path).content
    assert b'id="return-to-hr"' not in form
    assert all(
        f'name="{field}"'.encode() in form
        for field in ("political_status", "ethnicity", "native_place")
    )
    intake = OnboardingMaterialIntake.objects.get(expires_at=link["expires_at"])
    assert (
        browser.post(path, {"intake_id": str(intake.pk + 1)}, HTTP_X_CSRFTOKEN=csrf).status_code
        == 409
    )

    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)
    data = {
        "intake_id": str(intake.pk),
        "name": "Synthetic applicant",
        "phone": "13800138000",
        "identity_type": "中国大陆居民",
        "gender": "女",
        "political_status": "群众",
        "ethnicity": "汉族",
        "native_place": "测试籍贯",
        "has_previous_name": "0",
        "identity_number": "110101199001011237",
        "address": "Synthetic address",
        "emergency_name": "Contact",
        "emergency_relationship": "Friend",
        "emergency_phone": "13900139000",
        "education": "本科",
        "school": "School",
        "major": "Major",
        "graduation": "2026年6月",
        "english": "无",
        "bank": "其他银行",
        "bank_account": "6222021234567890123",
        "bank_branch": "Synthetic bank",
        **{
            key: SimpleUploadedFile(f"{key}.pdf", buffer.getvalue(), content_type="application/pdf")
            for key in ("identity_file", "education_file", "bank_file")
        },
        "recruitment_number": "CLIENT-OVERRIDE",
    }
    response = browser.post(path, data, HTTP_X_CSRFTOKEN=csrf)
    assert response.status_code == 302
    assert response["Location"] == path
    intake.refresh_from_db()
    assert intake.receipt.recruitment_number == "MATERIAL-INTAKE"
    assert intake.receipt.onboarding_id is None
    assert intake.materials["bank_account"] == "6222021234567890123"
    assert intake.materials["political_status"] == "群众"
    assert intake.materials["ethnicity"] == "汉族"
    assert intake.materials["native_place"] == "测试籍贯"
    assert saved_material_check(intake) == {"state": "COMPLETE", "missing_fields": []}
    assert browser.post(path, {}, HTTP_X_CSRFTOKEN=csrf).status_code == 200
    assert not PendingOnboarding.objects.exists()
    staff_path = f"/api/v1/hr/onboarding-materials/{intake.pk}/"
    assert browser.get(staff_path).status_code == 401
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "material-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["materials-tenant"]
    LoginGrant.objects.create(
        user=hr,
        tenant_key="materials-tenant",
        employee_no="MATERIAL-HR",
        display_name="HR",
    )
    identity = FeishuIdentity.objects.create(
        user=hr,
        app_id="material-app",
        tenant_key="materials-tenant",
        open_id="ou_materials_hr",
        employee_no="MATERIAL-HR",
    )
    browser.force_login(hr)
    session = browser.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = hr.auth_version
    session.save()
    rows = browser.get("/api/v1/hr/onboarding-materials/submissions", {"status": "all"}).json()
    assert rows["items"][0]["match_status"] == "PENDING"
    assert rows["items"][0]["material_check"] == {"state": "COMPLETE", "missing_fields": []}

    services.record_local_training_pass(hr, candidate.pk, day=1)
    services.record_local_training_pass(hr, candidate.pk, day=2)
    intake.receipt.refresh_from_db()
    assert intake.receipt.match_status == "MATCHED"
    person = Person.objects.create(employee_no="MATERIAL-EMPLOYEE", name="Material employee")
    intake.receipt.bound_person = person
    intake.receipt.save(update_fields=["bound_person"])
    for search in ("Synthetic applicant", str(intake.pk), "MATERIAL-EMPLOYEE"):
        roster = browser.get(
            "/api/v1/hr/onboarding-materials/submissions", {"status": "all", "search": search}
        ).json()
        assert roster["count"] == 1
        assert roster["items"][0]["name"] == "Synthetic applicant"
        assert roster["items"][0]["phone"] == "13800138000"
        assert roster["items"][0]["employee_no"] == "MATERIAL-EMPLOYEE"
        assert roster["items"][0]["enterprise_account_linked"] is None
    staff_detail = browser.get(staff_path).json()
    assert {"label": "姓名", "value": "Synthetic applicant"} in staff_detail["fields"]
    assert staff_detail["material_check"] == {"state": "COMPLETE", "missing_fields": []}
    attachment = browser.get(
        reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
    )
    assert attachment.status_code == 200
    assert b"".join(attachment.streaming_content) == buffer.getvalue()

    other = django_user_model.objects.create_user(username="material-intake-outsider")
    outsider_grant = LoginGrant.objects.create(
        user=other,
        tenant_key="materials-tenant",
        employee_no="MATERIAL-OUTSIDER",
        display_name="Outsider",
    )
    outsider_identity = FeishuIdentity.objects.create(
        user=other,
        app_id="material-app",
        tenant_key="materials-tenant",
        open_id="ou_materials_outsider",
        employee_no=outsider_grant.employee_no,
    )
    browser.force_login(other)
    session = browser.session
    session["iam_identity_id"] = outsider_identity.pk
    session["iam_auth_version"] = other.auth_version
    session.save()
    assert (
        browser.get(
            reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
        ).status_code
        == 403
    )
    finance = django_user_model.objects.create_user(username="material-intake-finance")
    finance.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_bank_accounts")
    )
    finance_grant = LoginGrant.objects.create(
        user=finance,
        tenant_key="materials-tenant",
        employee_no="MATERIAL-FINANCE",
        display_name="Finance",
    )
    finance_identity = FeishuIdentity.objects.create(
        user=finance,
        app_id="material-app",
        tenant_key="materials-tenant",
        open_id="ou_materials_finance",
        employee_no=finance_grant.employee_no,
    )
    browser.force_login(finance)
    session = browser.session
    session["iam_identity_id"] = finance_identity.pk
    session["iam_auth_version"] = finance.auth_version
    session.save()
    assert (
        browser.get(
            reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
        ).status_code
        == 403
    )
    finance.user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="manage_people")
    )
    assert (
        browser.get(
            reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
        ).status_code
        == 200
    )
    browser.force_login(hr)
    session = browser.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = hr.auth_version
    session.save()
    assert (
        browser.get(
            reverse("onboarding-material-attachment", args=[999999, "bank_file"])
        ).status_code
        == 404
    )

    # Legacy or repaired rows can contain an incomplete set of fields or upload receipts.
    intake.materials.update(has_previous_name=True, identity_type="外籍人士")
    intake.attachment_paths["bank_file"] = "hr/onboarding-materials/999/foreign.pdf"
    intake.save(update_fields=["materials", "attachment_paths"])
    checked = browser.get(staff_path).json()["material_check"]
    assert checked["state"] == "INCOMPLETE"
    assert set(checked["missing_fields"]) == {
        "曾用名",
        "首次入境日期",
        "预计离境日期",
        "银行卡附件（正反面 PDF）",
    }
    assert (
        browser.get(
            reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
        ).status_code
        == 404
    )


@pytest.mark.django_db
def test_hr_direct_entry_link_creates_unbound_real_intake(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.ONBOARDING_MATERIALS_ENABLED = True
    hr = django_user_model.objects.create_superuser(username="manual-intake-hr")

    old_link = services.issue_manual_material_link(hr)
    link = services.issue_manual_material_link(hr)
    old_intake_id = services.exchange_material_link(old_link["path"].split("#")[1])
    assert old_intake_id is not None
    path, token = link["path"].split("#")
    browser = Client()
    response = browser.get(path, {"token": token})
    assert response.status_code == 302 and response["Location"] == path
    intake_id = services.exchange_material_link(token)

    assert intake_id is not None
    assert intake_id != old_intake_id
    intake = OnboardingMaterialIntake.objects.select_related("offer_source").get(pk=intake_id)
    assert intake.recruitment_number == ""
    assert intake.candidate_id is None
    assert intake.offer_source is not None
    assert intake.offer_source.source_key.startswith("manual:")
    assert intake.offer_source.issuer_id == hr.pk


@pytest.mark.django_db
def test_manual_direct_entry_link_is_long_lived_and_reusable_after_submission(
    settings, django_user_model
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.ONBOARDING_MATERIALS_ENABLED = True
    hr = django_user_model.objects.create_superuser(username="manual-intake-reuse")

    first = services.issue_manual_material_link(hr)
    intake_id = services.exchange_material_link(first["path"].split("#")[1])
    intake = OnboardingMaterialIntake.objects.get(pk=intake_id)
    # 填写页链接长期有效：不写入过期时间
    assert intake.expires_at is None

    OnboardingMaterialIntake.objects.filter(pk=intake_id).update(submitted_at=timezone.now())

    again = services.issue_manual_material_link(hr)
    assert services.exchange_material_link(again["path"].split("#")[1]) is not None


@pytest.mark.django_db
def test_offer_bound_link_still_blocks_resubmission(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.ONBOARDING_MATERIALS_ENABLED = True
    hr = django_user_model.objects.create_superuser(username="offer-intake-single")
    source = OnboardingMaterialOfferSource.objects.create(
        source_key="offer:single-use", recruitment_number="SINGLE-USE", issuer=hr
    )

    first = services.issue_offer_material_link(hr, source.pk)
    intake_id = services.exchange_material_link(first["path"].split("#")[1])
    OnboardingMaterialIntake.objects.filter(pk=intake_id).update(submitted_at=timezone.now())

    with pytest.raises(HttpError):
        services.issue_offer_material_link(hr, source.pk)


@pytest.mark.django_db
def test_public_submission_is_retained_when_original_number_moves(settings, django_user_model):
    from modules.hr.use_cases.onboarding_material_intake import submit_material_intake

    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    hr = django_user_model.objects.create_superuser(username="material-conflict")
    ready = {"recruitment_number": "TRANSFERRED", "recruitment_link": "ready"}
    original = Candidate.objects.create(source_key=f"{COPY_SOURCE_PREFIX}original", details=ready)
    services.issue_material_link(hr, original.pk)
    original.details = {**ready, "recruitment_number": "CORRECTED"}
    original.save(update_fields=["details"])
    other = Candidate.objects.create(source_key=f"{COPY_SOURCE_PREFIX}other", details=ready)
    services.record_local_training_pass(hr, other.pk, day=1)
    services.record_local_training_pass(hr, other.pk, day=2)

    intake = OnboardingMaterialIntake.objects.get(candidate=original)
    submit_material_intake(intake.pk, {"name": "Retained submission"}, {})
    intake.refresh_from_db()
    assert intake.submitted_at is not None
    assert intake.materials == {"name": "Retained submission"}
    assert intake.receipt.match_status == "REVIEW"
    assert intake.receipt.match_issue == "candidate_conflict"
    assert intake.receipt.onboarding_id is None


@pytest.mark.django_db
def test_verified_offer_accepts_material_before_candidate_and_retries_match(settings, client):
    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    activate_granular_permissions()
    issuer, issuer_person = create_ready_actor(settings, suffix="offer-issuer")
    other, other_person = create_ready_actor(settings, suffix="offer-other")
    source_id = services.record_verified_material_offer_source(
        source_key="provider:offer-123",
        recruitment_number=None,
        issuer=issuer,
    )
    with pytest.raises(PermissionDenied):
        services.issue_offer_material_link(issuer, source_id)
    grant_operation(issuer_person, "hr.issue_onboarding_material_links")
    grant_operation(other_person, "hr.issue_onboarding_material_links")
    assert services.material_offer_sources(other, search="") == []
    with pytest.raises(HttpError) as denied:
        services.issue_offer_material_link(other, source_id)
    assert denied.value.status_code == 404
    link = services.issue_offer_material_link(issuer, source_id)
    intake_id = services.exchange_material_link(link["path"].split("#")[1])
    assert not Candidate.objects.exists()
    assert not PendingOnboarding.objects.exists()
    services.submit_material_intake(intake_id, {"name": "Applicant from verified Offer"}, {})
    intake = OnboardingMaterialIntake.objects.get(pk=intake_id)
    assert intake.candidate_id is None
    assert intake.receipt.match_issue == "missing_number"
    assert services.material_offer_sources(issuer, search="offer-123")[0]["submitted_at"]

    client.force_login(other)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=other).pk
    session["iam_auth_version"] = other.auth_version
    session.save()
    submissions = "/api/v1/hr/onboarding-materials/submissions"
    details = f"/api/v1/hr/onboarding-materials/{intake.pk}/"
    retry = f"/api/v1/hr/onboarding-materials/{intake.pk}/retry-match"
    assert client.get(submissions).status_code == 403
    assert client.get(details).status_code == 403
    result_url = retry + "-result"
    assert client.post(retry).status_code == 403
    assert client.post(result_url).status_code == 403
    grant_operation(other_person, "hr.review_onboarding_materials")
    rows = client.get(submissions, {"status": "REVIEW", "search": "offer-123"}).json()
    assert rows["count"] == 1
    assert rows["items"][0]["match_issue"] == "missing_number"
    assert rows["items"][0]["material_check"]["state"] == "INCOMPLETE"
    assert client.get(details).json()["match_issue"] == "missing_number"
    assert client.post(retry).json() is True
    missing = client.post(result_url)
    assert missing.status_code == 200
    assert missing.headers["Cache-Control"] == "private, no-store"
    assert missing.json() == {
        "intake_id": intake.pk,
        "match_status": "REVIEW",
        "match_issue": "missing_number",
        "reason": "missing_number",
        "changed": False,
    }
    assert client.post(result_url.replace(f"/{intake.pk}/", "/999999/")).status_code == 404

    number = "OFFER-NUM-123"
    assert (
        services.record_verified_material_offer_source(
            source_key="provider:offer-123",
            recruitment_number=number,
            issuer=issuer,
        )
        == source_id
    )
    intake.refresh_from_db()
    assert intake.receipt.match_status == "PENDING"
    assert intake.receipt.recruitment_number == number
    assert client.get(submissions, {"status": "REVIEW"}).json()["count"] == 0
    assert client.get(submissions, {"status": "PENDING"}).json()["count"] == 1
    assert client.post(result_url).json() == {
        "intake_id": intake.pk,
        "match_status": "PENDING",
        "match_issue": "",
        "reason": "awaiting_candidate",
        "changed": False,
    }
    assert not Candidate.objects.exists() and not PendingOnboarding.objects.exists()
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}offer-applicant",
        details={"recruitment_number": number, "recruitment_link": "ready"},
    )
    candidate.details["recruitment_link"] = "review"
    candidate.save(update_fields=["details"])
    assert client.post(result_url).json()["reason"] == "candidate_number_unverified"
    candidate.details["recruitment_link"] = "ready"
    candidate.save(update_fields=["details"])
    assert client.post(result_url).json() == {
        "intake_id": intake.pk,
        "match_status": "PENDING",
        "match_issue": "",
        "reason": "awaiting_onboarding",
        "changed": True,
    }
    assert client.post(result_url).json()["changed"] is False
    assert not PendingOnboarding.objects.exists()
    for permission in (
        "hr.assess_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.manage_onboarding_cases",
    ):
        grant_operation(issuer_person, permission)
    services.record_local_training_pass(issuer, candidate.pk, day=1)
    result = services.record_local_training_pass(issuer, candidate.pk, day=2)
    intake.receipt.refresh_from_db()
    assert intake.receipt.match_status == "MATCHED"
    assert intake.receipt.onboarding_id == result["onboarding_id"]
    # Recover an interrupted match after the verified candidate and case have both arrived.
    intake.receipt.onboarding_id = None
    intake.receipt.match_status = "PENDING"
    intake.receipt.save(update_fields=["onboarding", "match_status"])
    people = Person.objects.count()
    assert client.post(result_url).json() == {
        "intake_id": intake.pk,
        "match_status": "MATCHED",
        "match_issue": "",
        "reason": "matched",
        "changed": True,
    }
    assert client.post(result_url).json()["changed"] is False
    assert client.get(submissions, {"status": "PENDING"}).json()["count"] == 0
    assert PendingOnboarding.objects.count() == 1 and Person.objects.count() == people


@pytest.mark.django_db
def test_missing_or_unverified_formal_candidate_retains_its_association_and_precise_reason(
    settings, django_user_model, monkeypatch
):
    from modules.hr.tests.test_formal_candidates import initialize, submit
    from modules.integration import services as integration

    settings.HR_ONBOARDING_ENABLED = True
    settings.ONBOARDING_MATERIALS_ENABLED = True
    monkeypatch.setattr(integration, "active_candidate_number_scope_digest", lambda: "b" * 64)
    initialize()
    submit("qaRematch", number="QA-REMATCH", number_status="ready")
    candidate = Candidate.objects.get()
    hr = django_user_model.objects.create_superuser(username="qa-retained-match")
    offer = services.record_verified_material_offer_source(
        source_key="qa:precise-match", recruitment_number="QA-REMATCH", issuer=hr
    )
    link = services.issue_offer_material_link(hr, offer)
    intake_id = services.exchange_material_link(link["path"].split("#")[1])
    services.submit_material_intake(intake_id, {"name": "合成资料"}, {})
    intake = OnboardingMaterialIntake.objects.get(pk=intake_id)
    assert intake.receipt.candidate_id == candidate.pk

    candidate.details["recruitment_link"] = "review"
    candidate.save(update_fields=["details"])
    result = services.retry_material_match_result(hr, intake_id)
    assert result["reason"] == "candidate_number_unverified" and result["match_status"] == "REVIEW"
    candidate.details["recruitment_number"] = "ANOTHER"
    candidate.save(update_fields=["details"])
    assert (
        services.retry_material_match_result(hr, intake_id)["reason"] == "prior_candidate_missing"
    )
    services.receive_verified_onboarding_material(
        source_submission_key="qa:duplicate", recruitment_number="QA-REMATCH"
    )
    assert services.retry_material_match_result(hr, intake_id)["reason"] == "multiple_submissions"
    intake.receipt.refresh_from_db()
    assert intake.receipt.candidate_id == candidate.pk and intake.receipt.onboarding_id is None


@pytest.mark.django_db
def test_registered_material_cannot_be_rebound_after_duplicate_receipt(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    hr = django_user_model.objects.create_superuser(username="registered-material")
    number = "REGISTERED-FORM"
    source_id = services.record_verified_material_offer_source(
        source_key="approved:registered-case",
        recruitment_number=number,
        issuer=hr,
    )
    token = services.issue_offer_material_link(hr, source_id)["path"].split("#")[1]
    intake_id = services.exchange_material_link(token)
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}registered-original",
        details={"recruitment_number": number, "recruitment_link": "ready"},
    )
    services.record_local_training_pass(hr, candidate.pk, day=1)
    case_id = services.record_local_training_pass(hr, candidate.pk, day=2)["onboarding_id"]
    services.submit_material_intake(intake_id, {"name": "Registered employee"}, {})
    person = Person.objects.create(name="Registered employee")
    PendingOnboarding.objects.filter(pk=case_id).update(person=person)

    services.receive_verified_onboarding_material(
        source_submission_key="external:another-submission", recruitment_number=number
    )
    intake = OnboardingMaterialIntake.objects.get(pk=intake_id)
    assert intake.receipt.match_issue == "multiple_submissions"
    assert services.retry_material_match_result(hr, intake_id) == {
        "intake_id": intake_id,
        "match_status": "REVIEW",
        "match_issue": "multiple_submissions",
        "reason": "multiple_submissions",
        "changed": False,
    }
    assert intake.receipt.bound_person_id == person.pk
    assert intake.receipt.candidate_id == candidate.pk
    assert intake.receipt.onboarding_id == case_id

    with pytest.raises(ValueError, match="registered person"):
        services.record_verified_material_offer_source(
            source_key="approved:registered-case",
            recruitment_number="DIFFERENT",
            issuer=hr,
        )
    intake.refresh_from_db()
    assert intake.recruitment_number == number
    assert intake.receipt.bound_person_id == person.pk
    assert intake.receipt.onboarding_id == case_id


@pytest.mark.django_db
def test_unbound_material_keeps_identity_mask_and_nonbank_files_and_avoids_native_date_input(
    settings,
):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    activate_granular_permissions()

    issuer, issuer_person = create_ready_actor(settings, suffix="unbound-material-issuer")
    grant_operation(issuer_person, "hr.assess_onboarding_candidates", "all")
    grant_operation(issuer_person, "hr.manage_onboarding_candidate_scope", "all")

    hr, hr_person = create_ready_actor(settings, suffix="unbound-material-hr")
    grant_operation(hr_person, "hr.review_onboarding_materials", "all")
    grant_operation(hr_person, "hr.view_person_material_attachments", "all")
    for permission in (
        "hr.view_people",
        "hr.view_person_bank_summary",
        "hr.view_person_bank_details",
        "annotation.view_bank_accounts",
    ):
        grant_operation(hr_person, permission)

    restricted_hr, restricted_person = create_ready_actor(
        settings, suffix="unbound-material-restricted"
    )
    grant_operation(restricted_person, "hr.review_onboarding_materials", "all")

    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}unbound-detail",
        details={"recruitment_number": "UNBOUND-DETAIL", "recruitment_link": "ready"},
    )
    link = services.issue_material_link(issuer, candidate.pk)
    path, token = link["path"].split("#")
    browser = Client(enforce_csrf_checks=True)
    browser.get(path, {"token": token})
    browser.get(path)
    csrf = browser.cookies[settings.CSRF_COOKIE_NAME].value
    browser.post(path, {"intent": "exchange", "token": token}, HTTP_X_CSRFTOKEN=csrf)
    html = browser.get(path).content.decode("utf-8")
    assert 'type="date"' not in html
    assert 'name="entered_on"' in html and 'type="text"' in html
    entered_block = html.split('name="entered_on"')[0].rsplit("<div", 1)[1]
    leaves_block = html.split('name="leaves_on"')[0].rsplit("<div", 1)[1]
    assert "hidden" in entered_block and "hidden" in leaves_block

    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    pdf_bytes = BytesIO()
    writer.write(pdf_bytes)
    payload = pdf_bytes.getvalue()
    intake_id = OnboardingMaterialIntake.objects.get(expires_at=link["expires_at"]).pk
    services.submit_material_intake(
        intake_id,
        {
            "name": "郑初四",
            "phone": "13800138000",
            "identity_type": "中国大陆居民",
            "gender": "男",
            "has_previous_name": "0",
            "identity_number": "500101199901011234",
            "bank": "其他银行",
            "bank_account": "6225880112345678",
            "bank_branch": "未建档测试支行",
            "bank_file": "synthetic-embedded-bank-file-reference",
        },
        {
            "identity_file": SimpleUploadedFile("id.pdf", payload, content_type="application/pdf"),
            "education_file": SimpleUploadedFile(
                "edu.pdf", payload, content_type="application/pdf"
            ),
            "bank_file": SimpleUploadedFile("bank.pdf", payload, content_type="application/pdf"),
        },
    )

    detail = services.submitted_material_detail(hr, intake_id)
    field_values = {item["label"]: item["value"] for item in detail["fields"]}
    assert field_values["证件号码"] == "****1234"
    assert {"银行", "银行卡号", "开户行（其他银行请包含银行名称）"}.isdisjoint(field_values)
    assert "6225880112345678" not in repr(detail) and "****5678" not in repr(detail)
    assert "synthetic-embedded-bank-file-reference" not in repr(detail)
    assert detail["bank_correction"] is None
    assert detail["attachments"] == ["identity_file", "education_file"]

    restricted_detail = services.submitted_material_detail(restricted_hr, intake_id)
    assert restricted_detail["attachments"] == []

    def login_client(user):
        http_client = Client()
        http_client.force_login(user)
        session = http_client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
        session["iam_auth_version"] = user.auth_version
        session.save()
        return http_client

    client = login_client(hr)
    for field in ("identity_file", "education_file"):
        resp = client.get(reverse("onboarding-material-attachment", args=[intake_id, field]))
        assert resp.status_code == 200
        assert b"".join(resp.streaming_content) == payload
    bank_url = reverse("onboarding-material-attachment", args=[intake_id, "bank_file"])
    assert client.get(bank_url).status_code == 403

    restricted_client = login_client(restricted_hr)
    assert (
        restricted_client.get(
            reverse("onboarding-material-attachment", args=[intake_id, "bank_file"])
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_material_intake_public_page_labels_required_marks_and_custom_file_controls(settings):
    """REG-L04: public intake HTML uses v=5 assets, strips colons from labels, renders red
    required-mark spans (hidden for conditional fields, absent for optional), and wraps all
    3 file inputs in accessible custom upload controls without display:none.
    """
    import re

    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    settings.ONBOARDING_MATERIALS_ENABLED = True
    activate_granular_permissions()
    hr, hr_person = create_ready_actor(settings, suffix="intake-reg-l04-hr")
    grant_operation(hr_person, "hr.issue_onboarding_material_links", "all")
    link = services.issue_manual_material_link(hr)
    path, _, token = link["path"].partition("#")

    browser = Client()
    browser.get(path)
    csrf = browser.cookies[settings.CSRF_COOKIE_NAME].value
    browser.post(path, {"intent": "exchange", "token": token}, HTTP_X_CSRFTOKEN=csrf)
    html = browser.get(path).content.decode("utf-8")

    assert "material_intake.css?v=7" in html
    assert "material_intake.js?v=7" in html

    labels = re.findall(r"<label[^>]*>(.*?)</label>", html, flags=re.S)
    assert len(labels) >= 20
    for raw_label in labels:
        plain = re.sub(r"<[^>]+>", "", raw_label).strip()
        assert not plain.endswith(":"), f"Unexpected English colon in label: {plain}"
        assert not plain.endswith("："), f"Unexpected Chinese colon in label: {plain}"

    # Required field shows required-mark; optional field does not; conditional field starts hidden
    name_label = next(lbl for lbl in labels if "姓名" in lbl and "曾用名" not in lbl)
    assert '<span class="required-mark" aria-hidden="true">*</span>' in name_label
    political_label = next(lbl for lbl in labels if "政治面貌" in lbl)
    assert "required-mark" not in political_label
    prev_name_label = next(lbl for lbl in labels if "曾用名" in lbl and "是否有" not in lbl)
    assert '<span class="required-mark" aria-hidden="true" hidden>*</span>' in prev_name_label

    # All 3 file inputs wrapped in custom file-upload-control + visually-hidden .file-input-sr
    for field_name in ("identity_file", "education_file", "bank_file"):
        assert f'data-file-field="{field_name}"' in html
        assert f'data-file-trigger="{field_name}"' in html
        assert f'data-file-name="{field_name}"' in html
        assert f'data-file-clear="{field_name}"' in html
        assert f'name="{field_name}"' in html
    assert 'class="file-input-sr"' in html
    assert 'style="display:none"' not in html.replace(" ", "").lower()


@pytest.mark.django_db
def test_l01_and_onb02_authenticated_admin_keeps_session_and_sees_return_button(
    settings, django_user_model
):
    """L-01 & ONB-02: authenticated admin visiting public intake link keeps session key intact
    and sees return button, whereas external anonymous candidate gets cycled session without it.
    """
    settings.ONBOARDING_MATERIALS_ENABLED = True
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "material-session-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["materials-session-tenant"]

    hr = django_user_model.objects.create_superuser(username="material-session-hr")
    LoginGrant.objects.create(
        user=hr,
        tenant_key="materials-session-tenant",
        employee_no="MATERIAL-S-HR",
        display_name="Session HR",
    )
    identity = FeishuIdentity.objects.create(
        user=hr,
        app_id="material-session-app",
        tenant_key="materials-session-tenant",
        open_id="ou_materials_session_hr",
        employee_no="MATERIAL-S-HR",
    )
    link = services.issue_manual_material_link(hr)
    path, _, token = link["path"].partition("#")

    admin_client = Client(enforce_csrf_checks=True)
    admin_client.force_login(hr)
    session = admin_client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = hr.auth_version
    session.save()
    original_key = admin_client.session.session_key
    assert original_key
    assert admin_client.get("/api/v1/hr/onboarding-materials/submissions").status_code == 200

    # GET ?token=... MUST NOT cycle/invalidate the authenticated admin's session
    res_get = admin_client.get(path, {"token": token})
    assert res_get.status_code == 302 and res_get["Location"] == path
    assert admin_client.session.session_key == original_key
    assert admin_client.get("/api/v1/hr/onboarding-materials/submissions").status_code == 200
    admin_html = admin_client.get(path).content.decode("utf-8")
    assert 'id="return-to-hr"' in admin_html

    # POST intent=exchange MUST also preserve the authenticated admin's session
    csrf = admin_client.cookies[settings.CSRF_COOKIE_NAME].value
    res_post = admin_client.post(
        path, {"intent": "exchange", "token": token}, HTTP_X_CSRFTOKEN=csrf
    )
    assert res_post.status_code == 302 and res_post["Location"] == path
    assert admin_client.session.session_key == original_key
    assert admin_client.get("/api/v1/hr/onboarding-materials/submissions").status_code == 200

    # Anonymous candidate session DOES cycle key and MUST NOT see internal return button
    guest = Client(enforce_csrf_checks=True)
    guest.get(path)
    guest_initial_key = guest.session.session_key
    res_guest = guest.get(path, {"token": token})
    assert res_guest.status_code == 302
    assert guest.session.session_key != guest_initial_key
    guest_html = guest.get(path).content.decode("utf-8")
    assert 'id="return-to-hr"' not in guest_html


@pytest.mark.django_db
def test_onb01_onb03_onb04_onb06_validation_accept_placeholders_and_graduation_default(
    settings, django_user_model
):
    """ONB-01/03/04/06: strict format validation in form and saved_material_check, file accept
    attrs, all 13 text placeholders, and empty default option on graduation dropdown.
    """
    import re

    settings.ONBOARDING_MATERIALS_ENABLED = True
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    hr = django_user_model.objects.create_superuser(username="material-onb-hr")
    link = services.issue_manual_material_link(hr)
    path, _, token = link["path"].partition("#")

    browser = Client(enforce_csrf_checks=True)
    assert browser.get(path, {"token": token}).status_code == 302
    html = browser.get(path).content.decode("utf-8")
    csrf = browser.cookies[settings.CSRF_COOKIE_NAME].value

    # ONB-03: file inputs specify explicit accept attributes
    for file_field in ("identity_file", "education_file"):
        tag_match = re.search(rf'<input[^>]*name="{file_field}"[^>]*>', html)
        assert tag_match is not None
        assert ".pdf,.png,.jpg,.jpeg" in tag_match.group(0)
    bank_tag = re.search(r'<input[^>]*name="bank_file"[^>]*>', html)
    assert bank_tag is not None
    assert 'accept=".pdf,application/pdf"' in bank_tag.group(0)

    # ONB-04: all 13 text inputs include non-empty placeholders
    for text_field in (
        "name",
        "phone",
        "native_place",
        "previous_name",
        "identity_number",
        "address",
        "emergency_name",
        "emergency_relationship",
        "emergency_phone",
        "school",
        "major",
        "bank_account",
        "bank_branch",
    ):
        tag_match = re.search(rf'<input[^>]*name="{text_field}"[^>]*>', html)
        assert tag_match is not None, f"Missing input for {text_field}"
        assert 'placeholder="' in tag_match.group(0), f"Missing placeholder on {text_field}"

    # ONB-06: graduation dropdown defaults to blank "请选择"
    grad_select = re.search(r'<select[^>]*name="graduation"[^>]*>(.*?)</select>', html, flags=re.S)
    assert grad_select is not None
    first_option = re.search(r"<option[^>]*>.*?</option>", grad_select.group(1), flags=re.S)
    assert first_option is not None
    assert 'value=""' in first_option.group(0) and "请选择" in first_option.group(0)

    intake = OnboardingMaterialIntake.objects.get(pk=services.exchange_material_link(token))
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    pdf_buf = BytesIO()
    writer.write(pdf_buf)
    pdf_bytes = pdf_buf.getvalue()

    def build_payload(**overrides):
        base = {
            "intake_id": str(intake.pk),
            "name": "格式校验测试人",
            "phone": "138 0013-8000",
            "identity_type": "中国大陆居民",
            "gender": "男",
            "has_previous_name": "0",
            "identity_number": "11010119900101127x",
            "address": "重庆市渝北区测试路 1 号",
            "emergency_name": "张紧急",
            "emergency_relationship": "父母",
            "emergency_phone": "13900139000",
            "education": "本科",
            "school": "重庆测试大学",
            "major": "计算机科学与技术",
            "graduation": "2026年6月",
            "english": "CET6",
            "bank": "招商银行",
            "bank_account": "6222 0212 3456 7890 123",
            "bank_branch": "招商银行重庆两江支行",
            "identity_file": SimpleUploadedFile(
                "id.pdf", pdf_bytes, content_type="application/pdf"
            ),
            "education_file": SimpleUploadedFile(
                "edu.pdf", pdf_bytes, content_type="application/pdf"
            ),
            "bank_file": SimpleUploadedFile("bank.pdf", pdf_bytes, content_type="application/pdf"),
        }
        base.update(overrides)
        return base

    # ONB-01 & ONB-06 invalid formats must be rejected with 422
    bad_resp = browser.post(
        path,
        build_payload(
            phone="12345",
            emergency_phone="not-a-phone",
            identity_number="110101199001011238",
            bank_account="中文银行卡号123456789012",
            graduation="",
        ),
        HTTP_X_CSRFTOKEN=csrf,
        HTTP_ACCEPT="application/json",
    )
    assert bad_resp.status_code == 422
    bad_fields = bad_resp.json()["fields"]
    assert {"phone", "emergency_phone", "identity_number", "bank_account", "graduation"} <= set(
        bad_fields
    )

    # Impossible calendar date in 18-digit mainland ID is also rejected
    bad_date_resp = browser.post(
        path,
        build_payload(identity_number="11010119900230123X"),
        HTTP_X_CSRFTOKEN=csrf,
        HTTP_ACCEPT="application/json",
    )
    assert bad_date_resp.status_code == 422
    assert "identity_number" in bad_date_resp.json()["fields"]

    # A malformed mainland number behind the +86 country code must not pass as international
    plus86_bad_resp = browser.post(
        path,
        build_payload(phone="+86 12345", emergency_phone="+8612345"),
        HTTP_X_CSRFTOKEN=csrf,
        HTTP_ACCEPT="application/json",
    )
    assert plus86_bad_resp.status_code == 422
    assert {"phone", "emergency_phone"} <= set(plus86_bad_resp.json()["fields"])

    # Valid mainland payload with spaces/lowercase x succeeds and normalizes values
    ok_resp = browser.post(
        path,
        build_payload(),
        HTTP_X_CSRFTOKEN=csrf,
        HTTP_ACCEPT="application/json",
    )
    assert ok_resp.status_code == 302
    intake.refresh_from_db()
    assert intake.materials["phone"] == "13800138000"
    assert intake.materials["identity_number"] == "11010119900101127X"
    assert intake.materials["bank_account"] == "6222021234567890123"
    assert saved_material_check(intake) == {"state": "COMPLETE", "missing_fields": []}

    # saved_material_check enforces the same format rules for legacy/corrupted rows
    intake.materials.update(
        phone="not-a-phone",
        identity_number="110101199001011238",
        bank_account="中文卡号",
    )
    intake.save(update_fields=["materials"])
    rechecked = saved_material_check(intake)
    assert rechecked["state"] == "INCOMPLETE"
    assert {"当前联系电话", "证件号码", "银行卡号"} <= set(rechecked["missing_fields"])

    # International phone + Hong Kong ID accepted for 港澳居民
    link_hk = services.issue_manual_material_link(hr)
    hk_path, _, hk_token = link_hk["path"].partition("#")
    hk_browser = Client(enforce_csrf_checks=True)
    assert hk_browser.get(hk_path, {"token": hk_token}).status_code == 302
    hk_browser.get(hk_path)
    hk_csrf = hk_browser.cookies[settings.CSRF_COOKIE_NAME].value
    hk_intake = OnboardingMaterialIntake.objects.get(pk=services.exchange_material_link(hk_token))
    hk_resp = hk_browser.post(
        hk_path,
        build_payload(
            intake_id=str(hk_intake.pk),
            identity_type="港澳居民",
            phone="+852 9123 4567",
            emergency_phone="+852-6123-4567",
            identity_number="A123456(7)",
            entered_on="2026-01-10",
            leaves_on="2026-12-31",
        ),
        HTTP_X_CSRFTOKEN=hk_csrf,
        HTTP_ACCEPT="application/json",
    )
    assert hk_resp.status_code == 302
    hk_intake.refresh_from_db()
    assert hk_intake.materials["phone"] == "+85291234567"
    assert hk_intake.materials["identity_number"] == "A123456(7)"
    assert saved_material_check(hk_intake) == {"state": "COMPLETE", "missing_fields": []}
