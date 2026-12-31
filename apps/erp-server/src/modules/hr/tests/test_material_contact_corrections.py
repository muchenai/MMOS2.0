from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier, Event
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection, transaction
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError
from pypdf import PdfWriter
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.candidate_sample_schemas import ContactCorrectionInput, EducationCorrectionInput
from modules.hr.models import (
    Candidate,
    OnboardingMaterialAttachmentVersion,
    OnboardingMaterialCorrection,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
)
from modules.hr.use_cases import onboarding_material_corrections as corrections
from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX
from modules.iam.models import FeishuIdentity

READ = "hr.review_onboarding_materials"
WRITE = "hr.correct_onboarding_material_contacts"
EDUCATION = "hr.correct_onboarding_material_education"
ATTACHMENT = "hr.correct_onboarding_material_attachments"
PERSONAL = "hr.correct_onboarding_material_personal"
BANK = "hr.correct_onboarding_material_bank"


def login(user):
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


@pytest.fixture
def staff(settings):
    settings.ONBOARDING_MATERIALS_ENABLED = True
    settings.HR_ONBOARDING_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="contact-editor")
    attach_company_fixture(person)
    grant_operation(person, READ)
    grant_operation(person, WRITE, "department")
    return actor, person


@pytest.fixture
def case_file(staff):
    actor, person = staff
    number = "QA-CONTACT-REF"
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}contacts",
        training_department_id=person.organization_id,
        details={"recruitment_number": number, "phone": "报名号-001", "recruitment_link": "ready"},
    )
    case = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": candidate.pk, "recruitment_number": number},
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="qa:masked-intake",
        recruitment_number=number,
        candidate=candidate,
        onboarding=case,
        match_status="MATCHED",
    )
    now = timezone.now()
    intake = OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        recruitment_number=number,
        issued_by=actor,
        expires_at=now,
        submitted_at=now,
        token_digest="a" * 64,
        receipt=receipt,
        materials={
            "name": "脱敏样本",
            "identity_type": "中国大陆居民",
            "gender": "女",
            "has_previous_name": False,
            "identity_number": "110101199001011237",
            "address": "测试原地址",
            "emergency_name": "测试联系人",
            "emergency_relationship": "朋友",
            "emergency_phone": "13900139002",
            "education": "本科",
            "school": "测试学校",
            "major": "测试专业",
            "graduation": "2026年6月",
            "english": "无",
            "bank": "其他银行",
            "bank_account": "6222021234567890123",
            "bank_branch": "测试开户行",
        },
    )
    intake.attachment_paths = {
        key: f"hr/onboarding-materials/{intake.pk}/{key}.pdf"
        for key in ("identity_file", "bank_file")
    }
    intake.save(update_fields=["attachment_paths"])
    return intake, candidate, case


def request_data(**updates):
    return {
        "request_id": str(uuid4()),
        "expected_version": 0,
        "changes": {"phone": "13800138002"},
        "reason": "本人核实后的测试更正",
        **updates,
    }


def url(intake):
    return f"/api/v1/hr/onboarding-materials/{intake.pk}/"


@pytest.mark.django_db
def test_correct_one_contact_updates_both_views_and_replays_without_touching_evidence(
    staff, case_file
):
    actor, person = staff
    for operation in ("hr.view_onboarding_cases", "hr.manage_onboarding_candidate_scope"):
        grant_operation(person, operation)
    intake, candidate, _ = case_file
    original = (intake.materials, intake.submitted_at, intake.attachment_paths)
    client = login(actor)
    endpoint = url(intake) + "corrections"
    old = client.get(url(intake)).json()
    assert old["contact_correction"]["version"] == 0
    assert old["material_check"]["missing_fields"] == ["当前联系电话", "学历证明附件"]
    assert len(old["contact_correction"]["fields"]) == 5
    payload = request_data()

    def send(body):
        return client.post(endpoint, body, content_type="application/json")

    saved = send(payload)
    assert saved.status_code == 200, saved.content
    check = {"state": "INCOMPLETE", "missing_fields": ["学历证明附件"]}
    assert saved.json() == {"version": 1, "material_check": check}
    assert saved["Cache-Control"] == "private, no-store"
    assert send(payload).json() == saved.json()
    assert send({**payload, "reason": "另一个请求"}).status_code == 409
    assert send(request_data()).status_code == 409
    assert send(request_data(expected_version=1)).status_code == 422
    detail = client.get(url(intake)).json()
    assert detail["material_check"] == check
    assert {r["label"]: r["value"] for r in detail["fields"]}["当前联系电话"] == "13800138002"
    assert (
        client.get("/api/v1/hr/onboarding-materials/submissions", {"status": "all"}).json()[
            "items"
        ][0]["material_check"]
        == check
    )
    assert client.get("/api/v1/hr/onboarding-samples").json()[0]["material_check"] == check
    intake.refresh_from_db()
    candidate.refresh_from_db()
    assert (intake.materials, intake.submitted_at, intake.attachment_paths) == original
    assert candidate.details["phone"] == "报名号-001"
    history = client.get(endpoint)
    assert history["Cache-Control"] == "private, no-store"
    event = history.json()["items"][0]
    assert history.json()["count"] == 1 and event["actor_id"] == actor.pk and event["created_at"]
    assert event["changes"] == [{"label": "当前联系电话", "before": None, "after": "13800138002"}]
    assert event["reason"] == payload["reason"]
    second = request_data(
        expected_version=1, changes={"phone": "13800138003", "address": " 新地址 "}
    )
    assert send(second).json()["version"] == 2
    events = client.get(endpoint).json()["items"]
    assert events[0]["changes"] and events[1]["version"] == 1
    assert {e["label"]: (e["before"], e["after"]) for e in events[0]["changes"]} == {
        "当前联系电话": ("13800138002", "13800138003"),
        "当前联系地址": ("测试原地址", "新地址"),
    }
    assert send(payload).json() == saved.json()
    audits = BusinessOperation.objects.filter(action="onboarding.material_contacts_corrected")
    assert audits.count() == 2
    assert audits.order_by("pk").first().after == {"version": 1, "changed_fields": ["phone"]}
    assert not audits.exclude(reason="").exists()


@pytest.mark.django_db
def test_attachment_correction_keeps_versioned_pointer_and_is_idempotent(staff, case_file):
    actor, person = staff
    grant_operation(person, ATTACHMENT, "department")
    intake, _, _ = case_file
    request_id = uuid4()
    upload = SimpleUploadedFile(
        "identity.png",
        bytes.fromhex("89504e470d0a1a0a") + b"synthetic",
        content_type="image/png",
    )
    result = services.correct_material_attachment(
        actor,
        intake.pk,
        field="identity_file",
        expected_version=0,
        reason="人事核对后替换证件附件",
        request_id=request_id,
        uploaded=upload,
    )
    assert result["field"] == "identity_file" and result["version"] == 1
    assert "证件附件" not in result["material_check"]["missing_fields"]
    intake.refresh_from_db()
    assert intake.attachment_paths["identity_file"].startswith(
        f"hr/onboarding-materials/{intake.pk}/corrections/identity_file/"
    )
    assert OnboardingMaterialAttachmentVersion.objects.filter(
        intake=intake, field="identity_file", version=1
    ).exists()
    replay = services.correct_material_attachment(
        actor,
        intake.pk,
        field="identity_file",
        expected_version=0,
        reason="人事核对后替换证件附件",
        request_id=request_id,
        uploaded=SimpleUploadedFile(
            "identity.png",
            bytes.fromhex("89504e470d0a1a0a") + b"synthetic",
            content_type="image/png",
        ),
    )
    assert replay == result
    with pytest.raises(HttpError, match="请求编号"):
        services.correct_material_attachment(
            actor,
            intake.pk,
            field="identity_file",
            expected_version=0,
            request_id=request_id,
            reason="另一请求",
            uploaded=SimpleUploadedFile(
                "other.png", bytes.fromhex("89504e470d0a1a0a") + b"other", content_type="image/png"
            ),
        )
    assert OnboardingMaterialAttachmentVersion.objects.filter(intake=intake).count() == 1


@pytest.mark.django_db
def test_profile_corrections_are_scoped_and_keep_submission_evidence(staff, case_file):
    actor, person = staff
    intake, _, onboarding = case_file
    client = login(actor)
    endpoint = url(intake) + "profile-corrections/"
    personal = request_data(
        changes={
            "identity_type": "外籍人士",
            "has_previous_name": "1",
            "previous_name": "测试旧名",
            "entered_on": "2026-11-01",
            "leaves_on": "2026-12-01",
            "ethnicity": "",
        }
    )
    assert (
        client.post(endpoint + "personal", personal, content_type="application/json").status_code
        == 403
    )
    grant_operation(person, PERSONAL, "department")
    assert (
        client.post(
            endpoint + "personal",
            request_data(changes={"bank_account": "9988"}),
            content_type="application/json",
        ).status_code
        == 422
    )
    saved = client.post(endpoint + "personal", personal, content_type="application/json")
    assert saved.status_code == 200, saved.content
    assert saved.json()["material_check"]["missing_fields"] == ["当前联系电话", "学历证明附件"]
    assert (
        client.post(endpoint + "personal", personal, content_type="application/json").json()
        == saved.json()
    )
    bank = request_data(changes={"bank_branch": "新测试开户行"}, expected_version=1)
    employee_grants = [
        grant_operation(person, permission)
        for permission in (
            "hr.view_people",
            "hr.view_person_bank_summary",
            "hr.view_person_bank_details",
        )
    ]
    reviewed = client.get(url(intake)).json()
    assert reviewed["bank_correction"] is None
    assert "6222021234567890123" not in repr(reviewed) and "测试开户行" not in repr(reviewed)
    assert client.get(endpoint + "bank").status_code == 403
    assert client.post(endpoint + "bank", bank, content_type="application/json").status_code == 403
    for grant in employee_grants:
        grant.delete()
    grant_operation(person, BANK, "department")
    correction = client.get(url(intake)).json()["bank_correction"]
    assert not correction["blocked_reason"]
    assert {item["key"]: item["value"] for item in correction["fields"]} == {
        "bank": "其他银行",
        "bank_account": "6222021234567890123",
        "bank_branch": "测试开户行",
    }
    saved_bank = client.post(endpoint + "bank", bank, content_type="application/json").json()
    assert saved_bank == {"version": 2, "material_check": saved.json()["material_check"]}
    assert client.get(endpoint + "bank").json()["items"][0]["changes"] == [
        {
            "label": "开户行（其他银行请包含银行名称）",
            "before": "测试开户行",
            "after": "新测试开户行",
        }
    ]
    intake.refresh_from_db()
    assert intake.materials["identity_type"] == "中国大陆居民"
    assert intake.personal_overrides["entered_on"] == "2026-11-01"
    assert intake.personal_overrides["has_previous_name"] is True
    assert intake.bank_overrides == {"bank_branch": "新测试开户行"}
    history = client.get(endpoint + "personal").json()["items"][0]["changes"]
    assert {change["label"]: change["after"] for change in history}["人员类别"] == "外籍人士"
    deny = grant_operation(person, BANK, "departments", effect="deny")
    deny.departments.add(person.organization_id)
    assert client.get(url(intake)).json()["bank_correction"] is None
    assert client.get(endpoint + "bank").status_code == 403
    deny.delete()
    onboarding.person = person
    onboarding.save(update_fields=["person"])
    grant_operation(person, "hr.view_people")
    grant_operation(person, "hr.view_person_bank_details")
    closed = client.get(url(intake)).json()["bank_correction"]
    assert closed["blocked_reason"] and closed["fields"] == [] and not closed["has_history"]
    assert client.get(endpoint + "bank").status_code == 403
    assert (
        client.post(
            endpoint + "bank",
            request_data(expected_version=2, changes={"bank_branch": "禁止覆盖"}),
            content_type="application/json",
        ).status_code
        == 409
    )


@pytest.mark.django_db
def test_profile_correction_rejects_invalid_mainland_identity_number(staff, case_file):
    """ONB-01: the HR profile-correction entry must reuse the same mainland ID checksum
    rule as the public form, so an invalid 18-digit ID cannot be written through it."""
    actor, person = staff
    intake, _, _ = case_file
    grant_operation(person, PERSONAL, "department")
    client = login(actor)
    endpoint = url(intake) + "profile-corrections/personal"

    # A 18-digit-looking ID with a bad checksum must be rejected (not silently persisted).
    bad = client.post(
        endpoint,
        request_data(changes={"identity_number": "110101199001011238"}),
        content_type="application/json",
    )
    assert bad.status_code == 422, bad.content

    # A valid mainland ID (different from the stored one) still corrects successfully.
    ok = client.post(
        endpoint,
        request_data(changes={"identity_number": "110101199003071233"}),
        content_type="application/json",
    )
    assert ok.status_code == 200, ok.content

    # saved_material_check re-validates the stored ID against the effective identity_type,
    # so an invalid mainland ID surfaced by a type change can never read as "齐全".
    intake.refresh_from_db()
    intake.personal_overrides["identity_number"] = "110101199001011238"
    intake.personal_overrides["identity_type"] = "中国大陆居民"
    intake.save(update_fields=["personal_overrides"])
    from modules.hr.material_intake_form import saved_material_check

    rechecked = saved_material_check(intake)
    assert rechecked["state"] == "INCOMPLETE"
    assert "证件号码" in rechecked["missing_fields"]


@pytest.mark.django_db
def test_registered_bank_history_requires_both_grants_for_the_verified_intake(settings, staff):
    from tests.test_person_dossier import bound_intake

    actor, operator = staff
    _, employee = create_ready_actor(settings, suffix="registered-bank-subject")
    attach_company_fixture(employee)
    intake = bound_intake(employee, actor)
    OnboardingMaterialCorrection.objects.create(
        intake=intake,
        category=corrections.BANK,
        version=1,
        request_id=uuid4(),
        request_hash="7" * 64,
        actor=actor,
        reason="建档前核对",
        before={"bank_account": "old-private-bank"},
        after={"bank_account": "new-private-bank"},
        material_check={"state": "INCOMPLETE", "missing_fields": ["学历证明附件"]},
    )
    intake.contact_version = 1
    intake.materials["bank_account"] = "old-private-bank"
    intake.bank_overrides = {"bank_account": "new-private-bank"}
    intake.save(update_fields=["contact_version", "materials", "bank_overrides"])
    client = login(actor)
    form_url = url(intake)
    history_url = form_url + "profile-corrections/bank"
    grant_operation(operator, "hr.view_people")
    grant_operation(operator, "hr.view_person_bank_summary")
    grant_operation(operator, "annotation.view_bank_accounts")
    correction = grant_operation(operator, BANK)

    def check_denied():
        detail = client.get(form_url).json()
        access = detail["bank_correction"]
        assert access is None or (
            access["blocked_reason"] and not access["has_history"] and access["fields"] == []
        )
        assert all(value not in repr(detail) for value in ("old-private-bank", "new-private-bank"))
        assert client.get(history_url).status_code == 403

    check_denied()
    details = grant_operation(operator, "hr.view_person_bank_details", "people")
    details.people.add(operator)
    check_denied()
    details.people.add(employee)
    access = client.get(form_url).json()["bank_correction"]
    assert access["blocked_reason"] and access["fields"] == [] and access["has_history"]
    history = client.get(history_url)
    assert history.status_code == 200
    assert history.json()["items"][0]["changes"] == [
        {"label": "银行卡号", "before": "old-private-bank", "after": "new-private-bank"}
    ]
    edit = request_data(changes={"bank_branch": "新分行"})
    assert client.post(history_url, edit, content_type="application/json").status_code == 409
    correction.delete()
    check_denied()
    grant_operation(operator, BANK)
    receipt = intake.receipt
    receipt.match_issue = "registered_binding_conflict"
    receipt.save(update_fields=["match_issue"])
    check_denied()
    receipt.match_issue = ""
    receipt.bound_person = operator
    receipt.save(update_fields=["match_issue", "bound_person"])
    check_denied()
    # Even detached links cannot turn a recorded registration back into a pre-registration form.
    receipt.onboarding.person = None
    receipt.onboarding.save(update_fields=["person"])
    receipt.bound_person = None
    receipt.onboarding = None
    receipt.save(update_fields=["bound_person", "onboarding"])
    check_denied()
    grant_operation(operator, READ, effect="deny")
    assert client.get(form_url).status_code == client.get(history_url).status_code == 403


@pytest.mark.django_db
def test_attachment_correction_api_accepts_pdf_for_scoped_hr(staff, case_file):
    actor, person = staff
    grant_operation(person, ATTACHMENT, "department")
    intake, _, _ = case_file
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)
    response = login(actor).post(
        f"/api/v1/hr/onboarding-materials/{intake.pk}/attachment-corrections",
        data={
            "field": "identity_file",
            "expected_version": "0",
            "reason": "人事核对后替换证件 PDF",
            "request_id": str(uuid4()),
            "file": SimpleUploadedFile(
                "corrected.pdf", buffer.getvalue(), content_type="application/pdf"
            ),
        },
    )

    assert response.status_code == 200, response.content
    assert response.json()["field"] == "identity_file"


@pytest.mark.django_db
def test_bank_attachment_correction_rejects_png_with_pdf_validation_message(staff, case_file):
    actor, person = staff
    grant_operation(person, ATTACHMENT, "department")
    intake, _, _ = case_file
    original_paths = dict(intake.attachment_paths)
    response = login(actor).post(
        f"/api/v1/hr/onboarding-materials/{intake.pk}/attachment-corrections",
        data={
            "field": "bank_file",
            "expected_version": "0",
            "reason": "银行卡凭证格式校验",
            "request_id": str(uuid4()),
            "file": SimpleUploadedFile(
                "qa.png", b"\x89PNG\r\n\x1a\ninvalid-image", content_type="image/png"
            ),
        },
    )

    assert response.status_code == 422, response.content
    assert response.json()["detail"] == "请上传有效 PDF。"
    intake.refresh_from_db()
    assert intake.attachment_paths == original_paths
    assert not intake.attachment_versions.exists()


@pytest.mark.django_db
def test_read_permission_and_out_of_scope_never_grant_correction_or_history(
    settings, staff, case_file
):
    actor, person = staff
    intake, candidate, _ = case_file
    editor = login(actor)
    endpoint = url(intake) + "corrections"
    assert editor.post(endpoint, request_data(), content_type="application/json").status_code == 200
    viewer, viewer_person = create_ready_actor(settings, suffix="read-only-contacts")
    attach_company_fixture(viewer_person)
    grant_operation(viewer_person, READ)
    client = login(viewer)

    def denied():
        detail = client.get(url(intake))
        assert detail.status_code == 200 and detail.json()["contact_correction"] is None
        assert client.get(endpoint).status_code == 403
        assert (
            client.post(endpoint, request_data(), content_type="application/json").status_code
            == 403
        )

    denied()
    grant_operation(viewer_person, WRITE, "department")
    denied()
    grant_operation(person, WRITE, "all")
    grant_operation(person, WRITE, "departments", effect="deny").departments.add(
        person.organization_id
    )
    assert editor.get(endpoint).status_code == 403
    assert (
        editor.post(
            endpoint, request_data(expected_version=1), content_type="application/json"
        ).status_code
        == 403
    )
    assert OnboardingMaterialCorrection.objects.count() == 1
    assert candidate.training_department_id == person.organization_id


@pytest.mark.django_db
def test_legacy_numeric_contact_is_readable_and_original_value_survives_correction(
    staff, case_file
):
    actor, _ = staff
    intake, _, _ = case_file
    intake.materials["phone"] = 10010
    intake.save(update_fields=["materials"])
    client = login(actor)
    endpoint = url(intake) + "corrections"
    original = client.get(url(intake)).json()
    assert {row["label"]: row["value"] for row in original["fields"]}["当前联系电话"] == "10010"
    assert client.post(endpoint, request_data(), content_type="application/json").status_code == 200
    intake.refresh_from_db()
    assert intake.materials["phone"] == 10010
    assert intake.contact_corrections.get().before == {"phone": 10010}
    assert client.get(endpoint).json()["items"][0]["changes"][0]["before"] == "10010"


@pytest.mark.django_db
def test_only_contact_fields_and_nonblank_reason_accepted(staff, case_file):
    actor, _ = staff
    intake, _, _ = case_file
    client = login(actor)
    for body in (
        request_data(changes={}),
        request_data(changes={"phone": " "}),
        request_data(reason=" "),
        request_data(changes={"phone": "1" * 41}),
        request_data(changes={"identity_number": "x"}),
        request_data(changes={"education_file": "new"}),
        request_data(changes={"bank_account": "new"}),
        request_data(fields={"recruitment_number": "new"}),
    ):
        response = client.post(url(intake) + "corrections", body, content_type="application/json")
        assert response.status_code == 422, response.content
    assert not OnboardingMaterialCorrection.objects.exists()
    intake.refresh_from_db()
    assert intake.contact_version == 0 and intake.contact_overrides == {}
    assert (
        client.post(
            url(intake) + "corrections",
            request_data(
                changes={
                    "emergency_name": "样本乙",
                    "emergency_relationship": "朋友甲",
                    "emergency_phone": "13900139003",
                }
            ),
            content_type="application/json",
        ).json()["version"]
        == 1
    )


@pytest.mark.django_db
def test_verified_offer_before_candidate_requires_unrestricted_grant_and_active_source(staff):
    from modules.hr.models import OnboardingMaterialOfferSource

    actor, person = staff
    source = services.record_verified_material_offer_source(
        source_key="qa:offer", recruitment_number=None, issuer=actor
    )
    grant_operation(person, "hr.issue_onboarding_material_links")
    link = services.issue_offer_material_link(actor, source)
    pk = services.exchange_material_link(link["path"].split("#")[1])
    services.submit_material_intake(pk, {"name": "旧资料"}, {})
    intake = OnboardingMaterialIntake.objects.get(pk=pk)
    endpoint = url(intake) + "corrections"
    client = login(actor)
    assert client.post(endpoint, request_data(), content_type="application/json").status_code == 403
    grant_operation(person, WRITE)
    assert client.post(endpoint, request_data(), content_type="application/json").status_code == 200
    OnboardingMaterialOfferSource.objects.filter(pk=source).update(is_active=False)
    assert (
        client.post(
            endpoint, request_data(expected_version=1), content_type="application/json"
        ).status_code
        == 409
    )


@pytest.mark.django_db
def test_failed_audit_rolls_back_version_effective_value_and_history(staff, case_file, monkeypatch):
    actor, _ = staff
    intake, _, _ = case_file

    def fail(**kwargs):
        raise RuntimeError("test rollback")

    monkeypatch.setattr(corrections, "record_business_operation", fail)
    with pytest.raises(RuntimeError, match="test rollback"):
        services.correct_material_contacts(
            actor, intake.pk, ContactCorrectionInput(**request_data())
        )
    intake.refresh_from_db()
    assert intake.contact_version == 0 and not intake.contact_overrides
    assert not intake.contact_corrections.exists()


@pytest.mark.parametrize("education", [False, True])
@pytest.mark.parametrize("same_request", [False, True])
@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_edits_and_replays(settings, staff, case_file, same_request, education):
    assert connection.vendor == "postgresql"
    actor, person = staff
    intake, _, _ = case_file
    other, other_person = create_ready_actor(settings, suffix="second-contact-editor")
    grant_operation(other_person, READ)
    grant_operation(other_person, WRITE)
    gate = Barrier(2)
    if education:
        grant_operation(person, EDUCATION)
        grant_operation(other_person, EDUCATION)
    correct = (
        services.correct_material_education if education else services.correct_material_contacts
    )
    schema = EducationCorrectionInput if education else ContactCorrectionInput
    first = request_data(changes={"major": "测试新专业"}) if education else request_data()
    second = request_data(
        changes={"school": "测试新学校"} if education else {"phone": "13800138009"}
    )

    def edit(pair):
        close_old_connections()
        try:
            who, payload = pair
            gate.wait(timeout=10)
            correct(who, intake.pk, schema(**payload))
            return 200
        except HttpError as exc:
            return exc.status_code
        finally:
            close_old_connections()

    attempts = [
        (actor, first),
        (actor, first) if same_request else (other, second),
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(edit, attempts))
    assert results == ([200, 200] if same_request else [200, 409])
    intake.refresh_from_db()
    assert intake.contact_version == 1 and intake.contact_corrections.count() == 1


@pytest.mark.parametrize("education", [False, True])
@pytest.mark.parametrize("finish", ["register", "terminate", "abandon"])
@pytest.mark.django_db(transaction=True)
def test_case_finishing_during_edit_rechecks_after_the_row_lock(
    staff, case_file, monkeypatch, finish, education
):
    actor, person = staff
    intake, _, case = case_file
    if education:
        grant_operation(person, EDUCATION)
    correct = (
        services.correct_material_education if education else services.correct_material_contacts
    )
    schema = EducationCorrectionInput if education else ContactCorrectionInput
    body = request_data(changes={"school": "测试新学校"}) if education else request_data()
    reached = Event()
    original = corrections._block_reason

    def observed(*args, **kwargs):
        if kwargs.get("lock"):
            reached.set()
        return original(*args, **kwargs)

    monkeypatch.setattr(corrections, "_block_reason", observed)

    def edit():
        close_old_connections()
        try:
            with pytest.raises(HttpError) as denied:
                correct(actor, intake.pk, schema(**body))
            return denied.value.status_code, str(denied.value)
        finally:
            close_old_connections()

    client = login(actor)
    field = "education_correction" if education else "contact_correction"
    endpoint = url(intake) + ("education-corrections" if education else "corrections")
    assert not client.get(url(intake)).json()[field]["blocked_reason"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            locked = PendingOnboarding.objects.select_for_update().get(pk=case.pk)
            outcome = pool.submit(edit)
            assert reached.wait(12)
            if finish == "register":
                locked.person = person
            elif finish == "terminate":
                locked.status = "TERMINATED"
            else:
                locked.details["local_account"] = {"abandoned_at": timezone.now().isoformat()}
            locked.save(update_fields=["person", "status", "details"])
        code, reason = outcome.result(timeout=15)
    assert code == 409 and ("飞书人员信息变更" if finish == "register" else "终止") in reason
    # Even if later matching detaches the receipt, the stable candidate/case still closes writing.
    OnboardingMaterialReceipt.objects.filter(pk=intake.receipt_id).update(onboarding=None)
    assert client.post(endpoint, body, content_type="application/json").status_code == 409
    intake.refresh_from_db()
    assert intake.contact_version == 0 and not intake.contact_corrections.exists()


@pytest.mark.django_db
def test_education_correction_keeps_evidence_and_updates_detail_and_checklist(
    settings, staff, case_file
):
    actor, person = staff
    intake, _, _ = case_file
    intake.materials.pop("school")
    intake.save(update_fields=["materials"])
    originals = (intake.materials, intake.attachment_paths, intake.submitted_at)
    client = login(actor)
    endpoint = url(intake) + "education-corrections"
    body = request_data(changes={"school": " 合成毕业学校 ", "education": "硕士研究生"})

    def send(payload):
        return client.post(endpoint, payload, content_type="application/json")

    assert client.get(url(intake)).json()["education_correction"] is None
    assert client.get(endpoint).status_code == send(body).status_code == 403
    grant_operation(person, EDUCATION, "department")
    grant_operation(person, "hr.view_onboarding_cases")
    grant_operation(person, "hr.manage_onboarding_candidate_scope")
    old = client.get(url(intake)).json()
    assert "学校" in old["material_check"]["missing_fields"]
    assert (
        "学校"
        in client.get("/api/v1/hr/onboarding-samples").json()[0]["material_check"]["missing_fields"]
    )
    editable = {field["key"]: field for field in old["education_correction"]["fields"]}
    assert editable["school"]["needs_review"] and not editable["major"]["needs_review"]
    assert "硕士研究生" in editable["education"]["options"]
    assert "研究生" not in editable["education"]["options"]
    assert "英语四、六级 TOPIK5级 朝鲜语专四、专八" not in editable["english"]["options"]
    for changes in ({"english": "猜测选项"}, {"school": " "}, {"education_file": "p.pdf"}):
        assert send(request_data(changes=changes)).status_code == 422
    saved = send(body)
    assert saved.status_code == 200
    assert send(body).json() == saved.json()
    assert "学校" not in saved.json()["material_check"]["missing_fields"]
    assert "学历证明附件" in saved.json()["material_check"]["missing_fields"]
    fresh = client.get(url(intake)).json()
    assert fresh["material_check"] == saved.json()["material_check"]
    assert fresh["education_correction"]["has_history"]
    assert not fresh["contact_correction"]["has_history"]
    assert {row["label"]: row["value"] for row in fresh["fields"]}["学校"] == "合成毕业学校"
    assert (
        client.get("/api/v1/hr/onboarding-samples").json()[0]["material_check"]
        == fresh["material_check"]
    )
    assert client.get(url(intake) + "corrections").json()["items"] == []
    history = client.get(endpoint)
    assert history["Cache-Control"] == "private, no-store"
    (entry,) = history.json()["items"]
    assert entry["reason"] == body["reason"]
    assert {c["label"]: (c["before"], c["after"]) for c in entry["changes"]} == {
        "学校": (None, "合成毕业学校"),
        "学历": ("本科", "硕士研究生"),
    }
    intake.refresh_from_db()
    assert (intake.materials, intake.attachment_paths, intake.submitted_at) == originals
    assert intake.contact_overrides == {}
    audit = BusinessOperation.objects.get(action="onboarding.material_education_corrected")
    assert (
        audit.after == {"version": 1, "changed_fields": ["education", "school"]}
        and audit.reason == ""
    )

    viewer, viewer_person = create_ready_actor(settings, suffix="another-department-education")
    attach_company_fixture(viewer_person)
    grant_operation(viewer_person, READ)
    grant_operation(viewer_person, EDUCATION, "department")
    outsider = login(viewer)
    assert outsider.get(url(intake)).json()["education_correction"] is None
    assert outsider.get(endpoint).status_code == 403
    assert outsider.post(endpoint, body, content_type="application/json").status_code == 403


@pytest.mark.django_db
def test_failed_education_correction_can_be_retried_without_duplicate_history(
    staff, case_file, monkeypatch
):
    actor, person = staff
    intake, _, _ = case_file
    grant_operation(person, EDUCATION, "department")
    body = EducationCorrectionInput(**request_data(changes={"school": "隔离测试学校"}))

    def fail(**kwargs):
        raise RuntimeError("test rollback")

    with monkeypatch.context() as patch:
        patch.setattr(corrections, "record_business_operation", fail)
        with pytest.raises(RuntimeError, match="test rollback"):
            services.correct_material_education(actor, intake.pk, body)
    intake.refresh_from_db()
    assert not intake.education_overrides and not intake.contact_corrections.exists()
    result = services.correct_material_education(actor, intake.pk, body)
    assert services.correct_material_education(actor, intake.pk, body) == result
    assert intake.contact_corrections.count() == 1


@pytest.mark.django_db
def test_personal_correction_enforces_field_clean_when_identity_type_missing(staff, case_file):
    actor, person = staff
    intake, _, _ = case_file
    grant_operation(person, PERSONAL, "department")
    client = login(actor)
    endpoint = url(intake) + "profile-corrections/personal"

    # Missing identity_type + empty identity_number -> needs_review=True and save rejected (422)
    intake.materials.pop("identity_type", None)
    intake.materials["identity_number"] = ""
    intake.save(update_fields=["materials"])

    access_empty = client.get(url(intake)).json()["personal_correction"]
    id_field_empty = next(f for f in access_empty["fields"] if f["key"] == "identity_number")
    assert id_field_empty["needs_review"] is True

    # Missing identity_type + overlong (>64 chars) identity_number -> needs_review=True
    intake.materials["identity_number"] = "A" * 65
    intake.save(update_fields=["materials"])

    access_long = client.get(url(intake)).json()["personal_correction"]
    id_field_long = next(f for f in access_long["fields"] if f["key"] == "identity_number")
    assert id_field_long["needs_review"] is True

    for invalid_id in ("", "   ", "A" * 65):
        resp = client.post(
            endpoint,
            request_data(changes={"identity_number": invalid_id}),
            content_type="application/json",
        )
        assert resp.status_code == 422, (invalid_id, resp.content)
