import json
from datetime import timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from django.utils import timezone

from modules.hr.models import (
    Candidate,
    EmploymentContract,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from modules.integration.adapters.fadada import FadadaClient
from modules.integration.adapters.fadada_provider import FadadaOnboardingProvider


@pytest.fixture
def uat_provider_settings(settings):
    settings.FADADA_SERVICE_URL = "https://fasc.example.test/api/v5"
    settings.FADADA_APP_ID = "uat-app"
    settings.FADADA_APP_SECRET = "uat-secret"
    settings.FADADA_OPEN_CORP_ID = "corp-open-id"
    settings.FADADA_OWNER_OPEN_ID = ""
    settings.FADADA_SIGN_TEMPLATE_ID = "template-from-setting"
    settings.FADADA_ONBOARDING_TEMPLATE_PAYLOAD = {
        "initiator": {"idType": "corp", "openId": "${config.openCorpId}"},
        "signTaskSubject": "入职-${person.name}",
        "actors": [
            {
                "actor": {
                    "actorId": "用人单位",
                    "actorType": "corp",
                    "actorName": "测试企业",
                    "actorOpenId": "${config.openCorpId}",
                    "permissions": ["sign"],
                },
                "signFields": [{"fieldDocId": "doc-1", "fieldId": "seal-1"}],
            },
            {
                "actor": {
                    "actorId": "劳动者",
                    "actorType": "person",
                    "actorName": "${person.name}",
                    "accountName": "uat-signer@example.test",
                    "permissions": ["sign"],
                },
                "fillFields": [
                    {"fieldDocId": "doc-1", "fieldId": "name", "fieldValue": "${person.name}"}
                ],
                "signFields": [{"fieldDocId": "doc-1", "fieldId": "sign-1"}],
            },
        ],
    }
    FadadaClient.clear_token_cache()


@pytest.mark.django_db
def test_prepare_uses_real_template_shape_and_verified_onboarding_facts(
    uat_provider_settings,
):
    person = Person.objects.create(
        name="UAT 测试人",
        employee_no="MCE00000001",
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    row = PendingOnboarding.objects.create(
        person=person,
        details={
            "local_registered_at": "2026-11-25T10:00:00+08:00",
            "feishu_account": {"activation_status": "activated"},
        },
    )
    provider = FadadaOnboardingProvider()

    preparation = provider.prepare(row.pk)

    assert preparation is not None
    assert preparation.person_id == person.pk
    assert preparation.account_activated is True
    assert preparation.materials_ready is True
    assert preparation.configuration_verified is True
    assert preparation.template_payload["signTemplateId"] == "template-from-setting"
    assert preparation.template_payload["initiator"] == {
        "idType": "corp",
        "openId": "corp-open-id",
    }
    assert preparation.template_payload["actors"][1]["actor"]["actorName"] == "UAT 测试人"


@pytest.mark.django_db
@pytest.mark.parametrize(("status", "completion"), [("abolishing", None), ("revoked", False)])
def test_abolition_only_becomes_terminal_when_confirmed(uat_provider_settings, status, completion):
    def send(request):
        data = (
            {"accessToken": "uat-token"}
            if request.url.path.endswith("/service/get-access-token")
            else {"signTaskId": "task-1", "signTaskStatus": status, "transReferenceId": "ref-1"}
        )
        return httpx.Response(200, json={"code": "100000", "data": data})

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        provider = FadadaOnboardingProvider(
            client=FadadaClient(
                service_url="https://fasc.example.test/api/v5",
                app_id="uat-app",
                app_secret="uat-secret",
                http=http,
            )
        )
        result = provider.read_result("task-1")
    assert result.raw_status == status
    assert result.task_completed is completion
    assert result.completed_at is None


@pytest.mark.django_db
def test_read_result_and_signed_pdf_follow_current_v51_paths(uat_provider_settings):
    person = Person.objects.create(
        name="UAT 测试人",
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    row = PendingOnboarding.objects.create(
        person=person,
        details={"feishu_account": {"activation_status": "activated"}},
    )
    contract = EmploymentContract.objects.create(
        details={
            "source": "fadada_direct",
            "onboarding_id": row.pk,
            "person_id": person.pk,
            "reference": "mmos-reference-1",
            "task_id": "task-1",
            "state": "launched",
        }
    )
    row.details = {**row.details, "direct_contract_id": contract.pk}
    row.save(update_fields=["details"])
    requests = []

    def send(request):
        requests.append(request)
        if request.url.path.endswith("/service/get-access-token"):
            return httpx.Response(
                200, json={"code": "100000", "data": {"accessToken": "uat-token"}}
            )
        if request.url.path.endswith("/sign-task/get-detail"):
            body = json.loads(parse_qs(request.content.decode())["bizContent"][0])
            assert body == {"signTaskId": "task-1"}
            return httpx.Response(
                200,
                json={
                    "code": "100000",
                    "data": {
                        "signTaskId": "task-1",
                        "signTaskStatus": "task_finished",
                        "transReferenceId": "mmos-reference-1",
                        "finishTime": "1730000000000",
                    },
                },
            )
        if request.url.path.endswith("/sign-task/owner/get-download-url"):
            return httpx.Response(
                200,
                json={
                    "code": "100000",
                    "data": {"downloadUrl": "https://pdf-test-os1.fadada.com/task-1.pdf"},
                },
            )
        if request.url.host == "pdf-test-os1.fadada.com":
            return httpx.Response(200, content=b"%PDF-1.7\nsynthetic")
        raise AssertionError(f"unexpected Fadada request {request.url}")

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        provider = FadadaOnboardingProvider(
            client=FadadaClient(
                service_url="https://fasc.example.test/api/v5",
                app_id="uat-app",
                app_secret="uat-secret",
                http=http,
            )
        )
        result = provider.read_result("task-1")
        pdf = provider.read_signed_pdf("task-1")

    assert result.task_id == "task-1"
    assert result.person_id == person.pk
    assert result.reference == "mmos-reference-1"
    assert result.raw_status == "task_finished"
    assert result.completed_at is not None
    assert result.task_completed is True
    assert pdf == b"%PDF-1.7\nsynthetic"
    assert any(request.url.path.endswith("/sign-task/get-detail") for request in requests)
    assert any(
        request.url.path.endswith("/sign-task/owner/get-download-url") for request in requests
    )


@pytest.mark.django_db
def test_prepare_merges_personal_and_bank_overrides_into_context(
    uat_provider_settings, settings, django_user_model
):
    settings.FADADA_ONBOARDING_TEMPLATE_PAYLOAD = {
        **settings.FADADA_ONBOARDING_TEMPLATE_PAYLOAD,
        "actors": [
            settings.FADADA_ONBOARDING_TEMPLATE_PAYLOAD["actors"][0],
            {
                **settings.FADADA_ONBOARDING_TEMPLATE_PAYLOAD["actors"][1],
                "fillFields": [
                    {
                        "fieldDocId": "doc-1",
                        "fieldId": "id_no",
                        "fieldValue": "${person.identity_number}",
                    },
                    {
                        "fieldDocId": "doc-1",
                        "fieldId": "bank_branch",
                        "fieldValue": "${materials.bank_branch}",
                    },
                ],
            },
        ],
    }
    issuer = django_user_model.objects.create_user(username="fadada-override-issuer")
    person = Person.objects.create(
        name="覆盖测试人",
        employee_no="MCE00000009",
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    row = PendingOnboarding.objects.create(
        person=person,
        details={
            "local_registered_at": "2026-11-25T10:00:00+08:00",
            "feishu_account": {"activation_status": "activated"},
        },
    )
    candidate = Candidate.objects.create(source_key="override-test-candidate")
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="override-test-receipt",
        recruitment_number="REC-OVERRIDE",
        candidate=candidate,
        onboarding=row,
        match_status="MATCHED",
    )
    now = timezone.now()
    OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        receipt=receipt,
        recruitment_number="REC-OVERRIDE",
        token_digest="f" * 64,
        issued_by=issuer,
        submitted_at=now,
        expires_at=now + timedelta(days=1),
        materials={
            "identity_number": "110101199001010000",
            "bank_branch": "旧开户行",
        },
        personal_overrides={"identity_number": "110101199001019999"},
        bank_overrides={"bank_branch": "新更正开户行"},
    )

    preparation = FadadaOnboardingProvider().prepare(row.pk)

    assert preparation is not None
    fill_fields = preparation.template_payload["actors"][1]["fillFields"]
    assert fill_fields[0]["fieldValue"] == "110101199001019999"
    assert fill_fields[1]["fieldValue"] == "新更正开户行"


@pytest.mark.django_db
def test_prepare_selects_template_by_employment_type_and_blocks_ambiguous_or_missing(
    uat_provider_settings, settings, django_user_model
):
    base_actors = uat_provider_settings
    del base_actors
    issuer = django_user_model.objects.create_user(username="fadada-multi-issuer")

    def _template(template_id, extra_fields=None):
        return {
            "signTemplateId": template_id,
            "initiator": {"idType": "corp", "openId": "${config.openCorpId}"},
            "signTaskSubject": f"{template_id}-${{person.name}}",
            "actors": [
                settings.FADADA_ONBOARDING_TEMPLATE_PAYLOAD["actors"][0],
                {
                    **settings.FADADA_ONBOARDING_TEMPLATE_PAYLOAD["actors"][1],
                    "fillFields": extra_fields or [],
                },
            ],
        }

    settings.FADADA_ONBOARDING_TEMPLATE_PAYLOADS = {
        "劳动合同": _template("tpl-fulltime"),
        "实习生协议": _template(
            "tpl-student-intern",
            [{"fieldDocId": "doc-1", "fieldId": "school", "fieldValue": "${materials.school}"}],
        ),
        "兼职劳务合同": _template("tpl-former-intern"),
    }

    def _make_row(index, employment_type, materials=None):
        person = Person.objects.create(
            name=f"员工{index}",
            employee_no=f"MCE90000{index}",
            employment_type=employment_type,
            employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
        )
        row = PendingOnboarding.objects.create(
            person=person,
            details={
                "local_registered_at": "2026-12-01T10:00:00+08:00",
                "feishu_account": {"activation_status": "activated"},
            },
        )
        candidate = Candidate.objects.create(source_key=f"multi-cand-{index}")
        receipt = OnboardingMaterialReceipt.objects.create(
            source_submission_key=f"multi-rcpt-{index}",
            recruitment_number=f"REC-M-{index}",
            candidate=candidate,
            onboarding=row,
            match_status="MATCHED",
        )
        now = timezone.now()
        OnboardingMaterialIntake.objects.create(
            candidate=candidate,
            receipt=receipt,
            recruitment_number=f"REC-M-{index}",
            token_digest=f"{index}" * 64,
            issued_by=issuer,
            submitted_at=now,
            expires_at=now + timedelta(days=1),
            materials={"phone": "13800138000", **(materials or {})},
        )
        return row

    provider = FadadaOnboardingProvider()

    fulltime = provider.prepare(_make_row(1, "FULL_TIME").pk)
    assert fulltime is not None
    assert fulltime.configuration_verified is True
    assert fulltime.contract_type == "劳动合同"
    assert fulltime.template_payload["signTemplateId"] == "tpl-fulltime"

    student_missing_school = provider.prepare(_make_row(2, "STUDENT_INTERN").pk)
    assert student_missing_school is not None
    assert student_missing_school.materials_ready is False
    assert student_missing_school.configuration_verified is False
    assert student_missing_school.missing_fields == (
        {"field": "school", "source": "materials.school"},
    )

    student_ready = provider.prepare(_make_row(3, "在校实习生", {"school": "重庆大学"}).pk)
    assert student_ready is not None
    assert student_ready.configuration_verified is True
    assert student_ready.contract_type == "实习生协议"
    assert student_ready.template_payload["signTemplateId"] == "tpl-student-intern"

    former = provider.prepare(_make_row(4, "FORMER_INTERN").pk)
    assert former is not None
    assert former.configuration_verified is True
    assert former.contract_type == "兼职劳务合同"
    assert former.template_payload["signTemplateId"] == "tpl-former-intern"

    blank = provider.prepare(_make_row(5, "").pk)
    assert blank is not None
    assert blank.configuration_verified is False
    assert blank.block_reason == "employment_type_unconfirmed"
    assert blank.template_payload == {}

    ambiguous = provider.prepare(_make_row(6, "INTERN").pk)
    assert ambiguous is not None
    assert ambiguous.configuration_verified is False
    assert ambiguous.block_reason == "intern_type_unconfirmed"
    assert ambiguous.template_payload == {}

    unconfigured = provider.prepare(_make_row(7, "REEMPLOYED").pk)
    assert unconfigured is not None
    assert unconfigured.configuration_verified is False
    assert unconfigured.block_reason == "contract_template_unconfigured"
    assert unconfigured.contract_type == "劳务协议"
    assert unconfigured.template_payload == {}
