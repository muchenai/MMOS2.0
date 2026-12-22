import json
from datetime import timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from django.utils import timezone

from modules.hr.models import (
    Candidate,
    ContractSigningEntityConfig,
    EmploymentContract,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from modules.integration.adapters.fadada import FadadaClient
from modules.integration.adapters.fadada_provider import (
    FadadaConfigurationError,
    FadadaOnboardingProvider,
)
from modules.organization.models import Organization


def _create_signing_company(
    code: str,
    name: str,
    *,
    corp_open_id: str | None = "corp-open-id",
    is_enabled: bool = True,
    silent_sign_enabled: bool = True,
) -> Organization:
    company = Organization.objects.create(
        organization_code=code,
        organization_name=name,
        organization_type="COMPANY",
    )
    if corp_open_id is not None:
        ContractSigningEntityConfig.objects.create(
            company=company,
            fadada_corp_open_id=corp_open_id,
            default_seal_id="seal-1",
            is_enabled=is_enabled,
            silent_sign_enabled=silent_sign_enabled,
        )
    return company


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
    company = _create_signing_company("FADADA-CORP-1", "测试签约公司A", corp_open_id="corp-open-id")
    person = Person.objects.create(
        name="UAT 测试人",
        employee_no="MCE00000001",
        company=company,
        employment_type="FULL_TIME",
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
    company = _create_signing_company("FADADA-CORP-2", "测试签约公司B", corp_open_id="corp-open-id")
    person = Person.objects.create(
        name="UAT 测试人",
        company=company,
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
    company = _create_signing_company("FADADA-CORP-3", "测试签约公司C", corp_open_id="corp-open-id")
    person = Person.objects.create(
        name="覆盖测试人",
        employee_no="MCE00000009",
        company=company,
        employment_type="FULL_TIME",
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

    company = _create_signing_company("FADADA-CORP-4", "测试签约公司D", corp_open_id="corp-open-id")

    def _make_row(index, employment_type, materials=None):
        person = Person.objects.create(
            name=f"员工{index}",
            employee_no=f"MCE90000{index}",
            company=company,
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


@pytest.mark.django_db
def test_prepare_and_read_signed_pdf_bind_company_signing_entity_and_fail_closed(
    uat_provider_settings, settings
):
    settings.FADADA_OPEN_CORP_ID = "mother-corp-id"
    settings.FADADA_OWNER_OPEN_ID = "mother-corp-id"

    def _make_onboarding(index, *, company=None, employment_type="FULL_TIME"):
        person = Person.objects.create(
            name=f"主体员工{index}",
            employee_no=f"MCE88000{index}",
            company=company,
            employment_type=employment_type,
            employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
        )
        return PendingOnboarding.objects.create(
            person=person,
            details={
                "local_registered_at": "2026-12-01T10:00:00+08:00",
                "feishu_account": {"activation_status": "activated"},
            },
        )

    provider = FadadaOnboardingProvider()

    # 1. Missing company fails closed, never falls back to global mother-corp-id.
    no_company = provider.prepare(_make_onboarding(1, company=None).pk)
    assert no_company is not None
    assert no_company.configuration_verified is False
    assert no_company.block_reason == "signing_entity_company_missing"
    assert no_company.template_payload == {}

    # 2. Unconfigured company fails closed.
    unconfigured_company = _create_signing_company("SUB-UNCONF", "未配置子公司", corp_open_id=None)
    unconfigured = provider.prepare(_make_onboarding(2, company=unconfigured_company).pk)
    assert unconfigured is not None
    assert unconfigured.configuration_verified is False
    assert unconfigured.block_reason == "signing_entity_unconfigured"
    assert unconfigured.template_payload == {}

    # 3. Disabled entity fails closed.
    disabled_company = _create_signing_company(
        "SUB-DISABLED", "停用子公司", corp_open_id="sub-disabled-corp", is_enabled=False
    )
    disabled = provider.prepare(_make_onboarding(3, company=disabled_company).pk)
    assert disabled is not None
    assert disabled.configuration_verified is False
    assert disabled.block_reason == "signing_entity_disabled"

    # 4. Silent sign disabled fails closed.
    no_silent_company = _create_signing_company(
        "SUB-NOSILENT",
        "未开静默签子公司",
        corp_open_id="sub-nosilent-corp",
        is_enabled=True,
        silent_sign_enabled=False,
    )
    no_silent = provider.prepare(_make_onboarding(4, company=no_silent_company).pk)
    assert no_silent is not None
    assert no_silent.configuration_verified is False
    assert no_silent.block_reason == "signing_entity_silent_sign_disabled"

    # 5. Enabled subsidiary binds initiator.openId, corp actorOpenId, and download ownerId.
    sub_b = _create_signing_company(
        "SUB-B", "子公司B", corp_open_id="sub-b-corp-id", is_enabled=True, silent_sign_enabled=True
    )
    sub_b_row = _make_onboarding(5, company=sub_b)
    ready = provider.prepare(sub_b_row.pk)
    assert ready is not None
    assert ready.configuration_verified is True
    assert ready.block_reason == ""
    assert ready.template_payload["initiator"] == {"idType": "corp", "openId": "sub-b-corp-id"}
    assert ready.template_payload["actors"][0]["actor"]["actorOpenId"] == "sub-b-corp-id"

    EmploymentContract.objects.create(
        details={
            "source": "fadada_direct",
            "onboarding_id": sub_b_row.pk,
            "person_id": sub_b_row.person_id,
            "reference": "ref-sub-b",
            "task_id": "task-sub-b",
            "state": "launched",
        }
    )
    unconf_row = _make_onboarding(6, company=unconfigured_company)
    EmploymentContract.objects.create(
        details={
            "source": "fadada_direct",
            "onboarding_id": unconf_row.pk,
            "person_id": unconf_row.person_id,
            "reference": "ref-unconf",
            "task_id": "task-unconf",
            "state": "launched",
        }
    )

    download_owners = []

    def send(request):
        if request.url.path.endswith("/service/get-access-token"):
            return httpx.Response(
                200, json={"code": "100000", "data": {"accessToken": "uat-token"}}
            )
        if request.url.path.endswith("/sign-task/owner/get-download-url"):
            body = json.loads(parse_qs(request.content.decode())["bizContent"][0])
            download_owners.append(body["ownerId"])
            return httpx.Response(
                200,
                json={
                    "code": "100000",
                    "data": {"downloadUrl": "https://pdf-test-os1.fadada.com/sub-b.pdf"},
                },
            )
        if request.url.host == "pdf-test-os1.fadada.com":
            return httpx.Response(200, content=b"%PDF-1.7\nsub-b")
        raise AssertionError(f"unexpected request {request.url}")

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        http_provider = FadadaOnboardingProvider(
            client=FadadaClient(
                service_url="https://fasc.example.test/api/v5",
                app_id="uat-app",
                app_secret="uat-secret",
                http=http,
            )
        )
        assert http_provider.read_signed_pdf("task-sub-b") == b"%PDF-1.7\nsub-b"
        assert download_owners == [{"idType": "corp", "openId": "sub-b-corp-id"}]
        with pytest.raises(FadadaConfigurationError):
            http_provider.read_signed_pdf("task-unconf")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("employment_type", "expected_reason"),
    [
        ("", "employment_type_unconfirmed"),
        ("INTERN", "intern_type_unconfirmed"),
        ("PART_TIME", "contract_template_unconfigured"),
        ("兼职", "contract_template_unconfigured"),
    ],
)
def test_single_template_fallback_still_blocks_restricted_employment_types(
    uat_provider_settings, settings, employment_type, expected_reason
):
    settings.FADADA_ONBOARDING_TEMPLATE_PAYLOADS = {}
    company = _create_signing_company(
        f"SINGLE-{abs(hash(employment_type)) % 100000}",
        "单模板测试公司",
        corp_open_id="corp-single",
    )
    person = Person.objects.create(
        name="受限类型员工",
        employee_no=f"MCE77{abs(hash(employment_type)) % 10000}",
        company=company,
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

    preparation = FadadaOnboardingProvider().prepare(row.pk)
    assert preparation is not None
    assert preparation.configuration_verified is False
    assert preparation.block_reason == expected_reason
    assert preparation.template_payload == {}


@pytest.mark.django_db
def test_wp18_fadada_provider_recognizes_word_pdf_and_external_claimed_contracts(
    uat_provider_settings,
):
    """WP 1.8(c)：fadada_provider 正确识别 word_pdf / external_claimed 合同。"""
    comp_person = _create_signing_company("WP18-P", "人员默认公司", corp_open_id="corp-person-def")
    comp_sign = _create_signing_company("WP18-S", "实际签约公司", corp_open_id="corp-sign-actual")
    sign_cfg = ContractSigningEntityConfig.objects.get(company=comp_sign)

    person = Person.objects.create(
        name="新版合同识别员工",
        employee_no="MCE88101",
        company=comp_person,
        employment_type="FULL_TIME",
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    row = PendingOnboarding.objects.create(
        person=person,
        details={
            "local_registered_at": "2026-12-01T10:00:00+08:00",
            "feishu_account": {"activation_status": "activated"},
        },
    )

    # 1) _has_existing_task recognizes active word_pdf contract linked by onboarding_id
    wp_contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "onboarding_id": row.pk,
            "person_id": person.pk,
            "company_id": comp_sign.pk,
            "signing_entity_config_id": sign_cfg.pk,
            "task_id": "wp18-task-001",
            "launch_reference": "wp18-launch-ref-001",
        },
    )
    assert FadadaOnboardingProvider._has_existing_task(row) is True
    # _person_id_for_task resolves by task_id and by launch_reference
    assert FadadaOnboardingProvider._person_id_for_task("wp18-task-001", "other") == person.pk
    assert (
        FadadaOnboardingProvider._person_id_for_task("unknown-task", "wp18-launch-ref-001")
        == person.pk
    )

    # _owner_open_id_for_task resolves signing_entity_config_id (comp_sign, NOT person.company!)
    provider = FadadaOnboardingProvider()
    assert provider._owner_open_id_for_task("wp18-task-001") == "corp-sign-actual"

    # Also recognizes external_claimed contract resolved via company_id
    EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="external_claimed",
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "person_id": person.pk,
            "company_id": comp_sign.pk,
            "task_id": "wp18-claimed-002",
        },
    )
    assert FadadaOnboardingProvider._person_id_for_task("wp18-claimed-002", "") == person.pk
    assert provider._owner_open_id_for_task("wp18-claimed-002") == "corp-sign-actual"

    # Terminal unsigned failed word_pdf contract no longer counts as existing task
    wp_contract.details = {**wp_contract.details, "state": "failed"}
    wp_contract.save(update_fields=["details"])
    assert FadadaOnboardingProvider._has_existing_task(row) is False
