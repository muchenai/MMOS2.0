import json
from urllib.parse import parse_qs

import httpx
import pytest

from modules.hr.models import EmploymentContract, PendingOnboarding, Person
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
