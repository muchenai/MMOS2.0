"""MMOS 2.0 人事/合同 3 项受控删除与法大大在途合同撤销回归测试。"""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import patch

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client
from django.utils import timezone
from tests.granular_helpers import grant_operation

from modules.audit.models import BusinessOperation
from modules.hr.models import (
    Candidate,
    CertificateDispatchBatch,
    CertificateRecord,
    CertificateTemplate,
    CertificateTemplateVersion,
    ContractDispatchBatch,
    ContractDispatchBatchItem,
    ContractDispatchRule,
    ContractTemplate,
    ContractTemplateVersion,
    EmploymentContract,
    OnboardingMaterialAttachmentVersion,
    OnboardingMaterialCorrection,
    OnboardingMaterialIntake,
    OnboardingMaterialOfferSource,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from modules.iam.models import (
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    UserPersonLink,
)
from modules.integration.adapters.fadada import FadadaClient
from modules.integration.services import FadadaWordPdfError
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db
User = get_user_model()


def _make_org_and_person(suffix: str) -> tuple[Organization, Organization, Person]:
    company = Organization.objects.create(
        organization_code=f"CO-{suffix}",
        organization_name=f"测试主体公司{suffix}",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept = Organization.objects.create(
        organization_code=f"DEPT-{suffix}",
        organization_name=f"测试部门{suffix}",
        organization_type="DEPARTMENT",
        parent=company,
        company=company,
        status="ACTIVE",
    )
    person = Person.objects.create(
        employee_no=f"MCE99{suffix}",
        name=f"测试员工{suffix}",
        company=company,
        organization=dept,
        employment_status=Person.EmploymentStatus.EMPLOYED,
        status="ACTIVE",
        hire_date=date(2026, 1, 1),
    )
    return company, dept, person


def _login_user(settings, username: str, person: Person, perms: list[str]) -> tuple[Client, object]:
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "cli_cleanup_test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-cleanup-test"]
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    user = User.objects.create_user(username=username, password="Password123!")
    LoginGrant.objects.create(
        employee_no=person.employee_no,
        user=user,
        tenant_key="tenant-cleanup-test",
        display_name=person.name,
    )
    identity = FeishuIdentity.objects.create(
        user=user,
        app_id="cli_cleanup_test",
        tenant_key="tenant-cleanup-test",
        employee_no=person.employee_no,
        open_id=f"ou_{username}",
    )
    UserPersonLink.objects.create(user=user, person=person, created_by=user)
    for code in perms:
        grant_operation(person, code, scope="all")
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client, user


# ---------------------------------------------------------------------------
# 1. 入职资料表：删除未关联孤立提交记录
# ---------------------------------------------------------------------------


def test_delete_unlinked_onboarding_material_success_and_zero_pii_audit(settings):
    settings.ONBOARDING_MATERIALS_ENABLED = True
    _, _, hr_person = _make_org_and_person("MAT1")
    client, hr_user = _login_user(
        settings,
        "hr_mat_writer",
        hr_person,
        ["hr.review_onboarding_materials", "hr.correct_onboarding_material_contacts"],
    )

    manual_source = OnboardingMaterialOfferSource.objects.create(
        source_key=f"manual:{hr_user.pk}",
        recruitment_number="",
        issuer=hr_user,
        is_active=True,
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="public-form:unlinked-1",
        recruitment_number="",
        match_status=OnboardingMaterialReceipt.MatchStatus.REVIEW,
        match_issue="missing_number",
    )
    intake = OnboardingMaterialIntake.objects.create(
        offer_source=manual_source,
        receipt=receipt,
        recruitment_number="",
        token_digest="a" * 64,
        issued_by=hr_user,
        submitted_at=timezone.now(),
        materials={
            "name": "隐私姓名张三",
            "phone": "13912345678",
            "identity_number": "500101199801019999",
        },
        attachment_paths={},
    )
    OnboardingMaterialCorrection.objects.create(
        intake=intake,
        version=1,
        request_id="11111111-1111-1111-1111-111111111111",
        request_hash="9" * 64,
        actor=hr_user,
        reason="核对更正",
        before={"phone": "13912345678"},
        after={"phone": "13912345679"},
        material_check={"state": "COMPLETE", "missing_fields": []},
    )
    OnboardingMaterialAttachmentVersion.objects.create(
        intake=intake,
        field="identity_file",
        version=1,
        storage_path="",
        actor=hr_user,
        reason="补传身份证",
    )

    list_resp = client.get("/api/v1/hr/onboarding-materials/submissions?status=all")
    assert list_resp.status_code == 200
    row = next(it for it in list_resp.json()["items"] if it["id"] == intake.pk)
    assert row["can_delete"] is True

    # Blank reason rejected with 422
    bad_resp = client.post(
        f"/api/v1/hr/onboarding-materials/{intake.pk}/delete",
        data=json.dumps({"reason": "   "}),
        content_type="application/json",
    )
    assert bad_resp.status_code == 422

    # Valid delete succeeds and cascades safely through PROTECT FKs
    resp = client.post(
        f"/api/v1/hr/onboarding-materials/{intake.pk}/delete",
        data=json.dumps({"reason": "测试误提交的孤立记录"}),
        content_type="application/json",
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["deleted"] is True
    assert body["intake_id"] == intake.pk
    assert body["receipt_deleted"] is True
    assert body["offer_source_deleted"] is True

    assert not OnboardingMaterialIntake.objects.filter(pk=intake.pk).exists()
    assert not OnboardingMaterialReceipt.objects.filter(pk=receipt.pk).exists()
    assert not OnboardingMaterialOfferSource.objects.filter(pk=manual_source.pk).exists()
    assert not OnboardingMaterialCorrection.objects.filter(intake_id=intake.pk).exists()
    assert not OnboardingMaterialAttachmentVersion.objects.filter(intake_id=intake.pk).exists()

    op = BusinessOperation.objects.get(
        action="onboarding.material_deleted",
        object_type="onboarding_material_intake",
        object_id=str(intake.pk),
    )
    assert op.reason == "测试误提交的孤立记录"
    assert op.after == {"intake_id": intake.pk, "offer_source_id": manual_source.pk}
    serialized = json.dumps(
        {"before": op.before, "after": op.after, "reason": op.reason}, ensure_ascii=False
    )
    assert "隐私姓名张三" not in serialized
    assert "13912345678" not in serialized
    assert "500101199801019999" not in serialized


def test_delete_onboarding_material_blocks_linked_and_unauthorized(settings):
    settings.ONBOARDING_MATERIALS_ENABLED = True
    _, _, hr_person = _make_org_and_person("MAT2")
    _, _, readonly_person = _make_org_and_person("MAT2RO")
    _, _, target_person = _make_org_and_person("MAT2T")

    hr_client, hr_user = _login_user(
        settings,
        "hr_mat_writer2",
        hr_person,
        ["hr.review_onboarding_materials", "hr.correct_onboarding_material_contacts"],
    )
    ro_client, _ = _login_user(
        settings,
        "hr_mat_readonly",
        readonly_person,
        ["hr.review_onboarding_materials"],
    )

    offer_source = OnboardingMaterialOfferSource.objects.create(
        source_key="offer:linked-test",
        recruitment_number="RN-LINKED-1",
        issuer=hr_user,
        is_active=True,
    )
    onboarding = PendingOnboarding.objects.create(
        status="ACTIVE",
        person=target_person,
        details={"recruitment_number": "RN-LINKED-1"},
    )
    linked_receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="public-form:linked-1",
        recruitment_number="RN-LINKED-1",
        onboarding=onboarding,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    linked_intake = OnboardingMaterialIntake.objects.create(
        offer_source=offer_source,
        receipt=linked_receipt,
        recruitment_number="RN-LINKED-1",
        token_digest="c" * 64,
        issued_by=hr_user,
        submitted_at=timezone.now(),
        materials={"name": "已关联入职清单"},
    )

    bound_receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="public-form:bound-1",
        recruitment_number="RN-BOUND-1",
        bound_person=target_person,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    bound_intake = OnboardingMaterialIntake.objects.create(
        offer_source=offer_source,
        receipt=bound_receipt,
        recruitment_number="RN-BOUND-1",
        token_digest="d" * 64,
        issued_by=hr_user,
        submitted_at=timezone.now(),
        materials={"name": "已绑定人员档案"},
    )

    unlinked_receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="public-form:ro-check-1",
        recruitment_number="",
        match_status=OnboardingMaterialReceipt.MatchStatus.PENDING,
    )
    unlinked_intake = OnboardingMaterialIntake.objects.create(
        offer_source=offer_source,
        receipt=unlinked_receipt,
        recruitment_number="",
        token_digest="e" * 64,
        issued_by=hr_user,
        submitted_at=timezone.now(),
        materials={"name": "只读角色禁删"},
    )

    # Read-only role sees can_delete=False and gets 403
    ro_list = ro_client.get("/api/v1/hr/onboarding-materials/submissions?status=all")
    assert ro_list.status_code == 200
    ro_row = next(it for it in ro_list.json()["items"] if it["id"] == unlinked_intake.pk)
    assert ro_row["can_delete"] is False

    resp_403 = ro_client.post(
        f"/api/v1/hr/onboarding-materials/{unlinked_intake.pk}/delete",
        data=json.dumps({"reason": "越权尝试"}),
        content_type="application/json",
    )
    assert resp_403.status_code == 403
    assert OnboardingMaterialIntake.objects.filter(pk=unlinked_intake.pk).exists()

    # Linked to PendingOnboarding -> 409
    resp_ob = hr_client.post(
        f"/api/v1/hr/onboarding-materials/{linked_intake.pk}/delete",
        data=json.dumps({"reason": "误点删除"}),
        content_type="application/json",
    )
    assert resp_ob.status_code == 409
    assert "禁止删除" in resp_ob.json()["detail"]
    assert OnboardingMaterialIntake.objects.filter(pk=linked_intake.pk).exists()

    # Bound to Person -> 409
    resp_p = hr_client.post(
        f"/api/v1/hr/onboarding-materials/{bound_intake.pk}/delete",
        data=json.dumps({"reason": "误点删除"}),
        content_type="application/json",
    )
    assert resp_p.status_code == 409
    assert "禁止删除" in resp_p.json()["detail"]
    assert OnboardingMaterialIntake.objects.filter(pk=bound_intake.pk).exists()

    # Matched to Candidate (even without onboarding or bound person) -> can_delete=False & 409
    candidate = Candidate.objects.create(
        source_key="cleanup-test-cand-1",
        status="ACTIVE",
        details={"recruitment_number": "RN-CAND-1", "name": "已匹配候选人"},
    )
    cand_receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="public-form:cand-1",
        recruitment_number="RN-CAND-1",
        candidate=candidate,
        match_status=OnboardingMaterialReceipt.MatchStatus.PENDING,
    )
    cand_intake = OnboardingMaterialIntake.objects.create(
        offer_source=offer_source,
        receipt=cand_receipt,
        recruitment_number="RN-CAND-1",
        token_digest="f" * 64,
        issued_by=hr_user,
        submitted_at=timezone.now(),
        materials={"name": "已匹配候选人"},
    )
    hr_list = hr_client.get("/api/v1/hr/onboarding-materials/submissions?status=all")
    assert hr_list.status_code == 200
    cand_row = next(it for it in hr_list.json()["items"] if it["id"] == cand_intake.pk)
    assert cand_row["can_delete"] is False
    resp_cand = hr_client.post(
        f"/api/v1/hr/onboarding-materials/{cand_intake.pk}/delete",
        data=json.dumps({"reason": "误点删已匹配候选人"}),
        content_type="application/json",
    )
    assert resp_cand.status_code == 409
    assert "禁止删除" in resp_cand.json()["detail"]
    assert OnboardingMaterialIntake.objects.filter(pk=cand_intake.pk).exists()


# ---------------------------------------------------------------------------
# 2. 合同模板库 & 证明模板库：删除从未发布 0 引用纯草稿
# ---------------------------------------------------------------------------


def test_delete_contract_template_draft_and_guards(settings):
    _, _, hr_person = _make_org_and_person("CT1")
    _, _, ro_person = _make_org_and_person("CT1RO")
    hr_client, hr_user = _login_user(
        settings,
        "hr_ct_mgr",
        hr_person,
        ["hr.view_contract_templates", "hr.manage_contract_templates"],
    )
    ro_client, _ = _login_user(
        settings,
        "hr_ct_ro",
        ro_person,
        ["hr.view_contract_templates"],
    )

    draft_tpl = ContractTemplate.objects.create(
        code="tpl_pure_draft_01",
        name="纯草稿合同模板",
        contract_type="劳动合同",
        status=ContractTemplate.Status.DRAFT,
        created_by=hr_user,
        updated_by=hr_user,
    )
    draft_ver = ContractTemplateVersion.objects.create(
        template=draft_tpl,
        version_no=1,
        source_file_path="",
        file_name="draft.docx",
        file_sha256="1" * 64,
        created_by=hr_user,
    )
    draft_tpl.current_version = draft_ver
    draft_tpl.save(update_fields=["current_version"])

    pub_tpl = ContractTemplate.objects.create(
        code="tpl_pub_02",
        name="已发布合同模板",
        contract_type="劳动合同",
        status=ContractTemplate.Status.PUBLISHED,
        created_by=hr_user,
        updated_by=hr_user,
    )

    ref_draft = ContractTemplate.objects.create(
        code="tpl_ref_draft_03",
        name="被规则引用的草稿模板",
        contract_type="劳动合同",
        status=ContractTemplate.Status.DRAFT,
        created_by=hr_user,
        updated_by=hr_user,
    )
    ContractDispatchRule.objects.create(
        name="测试规则",
        scene=ContractDispatchRule.Scene.ONBOARDING,
        template=ref_draft,
        condition_fingerprint="fp-cleanup-test-01",
        priority=10,
        is_enabled=False,
        created_by=hr_user,
        updated_by=hr_user,
    )

    list_resp = hr_client.get("/api/v1/hr/contract-templates")
    assert list_resp.status_code == 200
    by_id = {item["id"]: item for item in list_resp.json()["items"]}
    assert by_id[draft_tpl.pk]["can_delete"] is True
    assert by_id[pub_tpl.pk]["can_delete"] is False
    assert by_id[ref_draft.pk]["can_delete"] is False

    # Read-only viewer gets can_delete=False on list and detail
    ro_list_resp = ro_client.get("/api/v1/hr/contract-templates")
    assert ro_list_resp.status_code == 200
    ro_by_id = {item["id"]: item for item in ro_list_resp.json()["items"]}
    assert ro_by_id[draft_tpl.pk]["can_delete"] is False
    ro_detail_resp = ro_client.get(f"/api/v1/hr/contract-templates/{draft_tpl.pk}")
    assert ro_detail_resp.status_code == 200
    assert ro_detail_resp.json()["can_delete"] is False

    # Unauthorized -> 403
    resp_403 = ro_client.post(
        f"/api/v1/hr/contract-templates/{draft_tpl.pk}/delete",
        data=json.dumps({"reason": "无权删除"}),
        content_type="application/json",
    )
    assert resp_403.status_code == 403

    # Published -> 409
    resp_pub = hr_client.post(
        f"/api/v1/hr/contract-templates/{pub_tpl.pk}/delete",
        data=json.dumps({"reason": "尝试删已发布"}),
        content_type="application/json",
    )
    assert resp_pub.status_code == 409
    assert "请改用停用" in resp_pub.json()["detail"]

    # Referenced draft -> 409
    resp_ref = hr_client.post(
        f"/api/v1/hr/contract-templates/{ref_draft.pk}/delete",
        data=json.dumps({"reason": "尝试删有引用草稿"}),
        content_type="application/json",
    )
    assert resp_ref.status_code == 409
    assert "请改用停用" in resp_ref.json()["detail"]

    # Pure draft -> 200 + audit
    resp_ok = hr_client.post(
        f"/api/v1/hr/contract-templates/{draft_tpl.pk}/delete",
        data=json.dumps({"reason": "误建重复草稿"}),
        content_type="application/json",
    )
    assert resp_ok.status_code == 200, resp_ok.content
    assert resp_ok.json()["deleted"] is True
    assert not ContractTemplate.objects.filter(pk=draft_tpl.pk).exists()
    assert not ContractTemplateVersion.objects.filter(template_id=draft_tpl.pk).exists()

    op = BusinessOperation.objects.get(
        action="contract_template.deleted",
        object_type="contract_template",
        object_id=str(draft_tpl.pk),
    )
    assert op.before["name"] == "纯草稿合同模板"
    assert op.reason == "误建重复草稿"


def test_delete_certificate_template_draft_and_guards(settings):
    company, _, hr_person = _make_org_and_person("CERT1")
    _, _, ro_person = _make_org_and_person("CERT1RO")
    hr_client, hr_user = _login_user(
        settings,
        "hr_cert_mgr",
        hr_person,
        ["hr.view_certificate_templates", "hr.manage_certificate_templates"],
    )
    ro_client, _ = _login_user(
        settings,
        "hr_cert_ro",
        ro_person,
        ["hr.view_certificate_templates"],
    )

    draft_cert = CertificateTemplate.objects.create(
        company=company,
        code="cert_pure_draft_01",
        name="纯草稿证明模板",
        certificate_type="在职证明",
        status=CertificateTemplate.Status.DRAFT,
        created_by=hr_user,
        updated_by=hr_user,
    )
    draft_ver = CertificateTemplateVersion.objects.create(
        template=draft_cert,
        version_no=1,
        source_file_path="",
        file_name="cert.docx",
        file_sha256="2" * 64,
        created_by=hr_user,
    )
    draft_cert.current_version = draft_ver
    draft_cert.save(update_fields=["current_version"])

    pub_cert = CertificateTemplate.objects.create(
        company=company,
        code="cert_pub_02",
        name="已发布证明模板",
        certificate_type="离职证明",
        status=CertificateTemplate.Status.PUBLISHED,
        created_by=hr_user,
        updated_by=hr_user,
    )

    ref_cert = CertificateTemplate.objects.create(
        company=company,
        code="cert_ref_draft_03",
        name="有批次引用草稿证明",
        certificate_type="实习证明",
        status=CertificateTemplate.Status.DRAFT,
        created_by=hr_user,
        updated_by=hr_user,
    )
    ref_ver = CertificateTemplateVersion.objects.create(
        template=ref_cert,
        version_no=1,
        source_file_path="",
        file_name="ref.docx",
        file_sha256="3" * 64,
        created_by=hr_user,
    )
    ref_cert.current_version = ref_ver
    ref_cert.save(update_fields=["current_version"])
    batch = CertificateDispatchBatch.objects.create(
        idempotency_key="cert-batch-ref-01",
        template=ref_cert,
        template_version=ref_ver,
        created_by=hr_user,
    )
    CertificateRecord.objects.create(
        batch=batch,
        person=hr_person,
        company=company,
        certificate_type="实习证明",
        template_version=ref_ver,
    )

    list_resp = hr_client.get("/api/v1/hr/certificate-templates")
    assert list_resp.status_code == 200
    by_id = {item["id"]: item for item in list_resp.json()["items"]}
    assert by_id[draft_cert.pk]["can_delete"] is True
    assert by_id[pub_cert.pk]["can_delete"] is False
    assert by_id[ref_cert.pk]["can_delete"] is False

    # Read-only viewer gets can_delete=False on list and detail
    ro_list_resp = ro_client.get("/api/v1/hr/certificate-templates")
    assert ro_list_resp.status_code == 200
    ro_by_id = {item["id"]: item for item in ro_list_resp.json()["items"]}
    assert ro_by_id[draft_cert.pk]["can_delete"] is False
    ro_detail_resp = ro_client.get(f"/api/v1/hr/certificate-templates/{draft_cert.pk}")
    assert ro_detail_resp.status_code == 200
    assert ro_detail_resp.json()["template"]["can_delete"] is False

    # Unauthorized -> 403
    resp_403 = ro_client.post(
        f"/api/v1/hr/certificate-templates/{draft_cert.pk}/delete",
        data=json.dumps({"reason": "无权删除"}),
        content_type="application/json",
    )
    assert resp_403.status_code == 403

    # Published -> 409
    resp_pub = hr_client.post(
        f"/api/v1/hr/certificate-templates/{pub_cert.pk}/delete",
        data=json.dumps({"reason": "删已发布"}),
        content_type="application/json",
    )
    assert resp_pub.status_code == 409
    assert "请改用停用" in resp_pub.json()["detail"]

    # Referenced draft -> 409
    resp_ref = hr_client.post(
        f"/api/v1/hr/certificate-templates/{ref_cert.pk}/delete",
        data=json.dumps({"reason": "删有引用草稿"}),
        content_type="application/json",
    )
    assert resp_ref.status_code == 409
    assert "请改用停用" in resp_ref.json()["detail"]

    # Pure draft -> 200 + audit
    resp_ok = hr_client.post(
        f"/api/v1/hr/certificate-templates/{draft_cert.pk}/delete",
        data=json.dumps({"reason": "误建测试证明草稿"}),
        content_type="application/json",
    )
    assert resp_ok.status_code == 200, resp_ok.content
    assert resp_ok.json()["deleted"] is True
    assert not CertificateTemplate.objects.filter(pk=draft_cert.pk).exists()
    assert not CertificateTemplateVersion.objects.filter(template_id=draft_cert.pk).exists()

    op = BusinessOperation.objects.get(
        action="certificate_template.deleted",
        object_type="certificate_template",
        object_id=str(draft_cert.pk),
    )
    assert op.before["name"] == "纯草稿证明模板"
    assert op.reason == "误建测试证明草稿"


# ---------------------------------------------------------------------------
# 3. 法大大在途合同一键撤销
# ---------------------------------------------------------------------------


def test_fadada_client_cancel_task_posts_fasc_v51_endpoint():
    captured: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.url.path, request.content.decode("utf-8")))
        if request.url.path.endswith("/sign-task/cancel"):
            return httpx.Response(
                200, json={"code": "100000", "data": {"signTaskStatus": "revoked"}}
            )
        return httpx.Response(200, json={"code": "100000", "data": {}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        client = FadadaClient(
            service_url="https://api.fadada.com/api/v5",
            app_id="app-test",
            app_secret="secret-test",
            http=http,
        )
        res = client.cancel_task(
            "tok-1",
            {"signTaskId": "task-abc-1", "terminationNote": "模板选错撤销重发"},
        )
    assert res == {"signTaskStatus": "revoked"}
    assert len(captured) == 1
    assert captured[0][0].endswith("/sign-task/cancel")
    assert "task-abc-1" in captured[0][1]
    assert "terminationNote" in captured[0][1]


def test_fadada_client_cancel_task_handles_null_data_envelope_and_updates_local_state(settings):
    """FASC v5.1 /sign-task/cancel returns data: null on success; must not raise 502."""
    company, _, hr_person = _make_org_and_person("CANNU")
    _, _, emp_person = _make_org_and_person("CANNUE")
    emp_person.company = company
    emp_person.save(update_fields=["company"])
    _, hr_user = _login_user(
        settings,
        "hr_dispatcher_null_data",
        hr_person,
        ["hr.dispatch_contracts", "hr.view_people"],
    )
    contract, _, item = _make_active_fadada_contract_and_batch(
        company, emp_person, hr_user, task_id="fdd-null-data-01"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/service/get-access-token"):
            return httpx.Response(
                200, json={"code": "100000", "data": {"accessToken": "tok-null", "expiresIn": 3600}}
            )
        if request.url.path.endswith("/sign-task/get-detail"):
            return httpx.Response(
                200,
                json={
                    "code": "100000",
                    "data": {"signTaskId": "fdd-null-data-01", "signTaskStatus": "sign_progress"},
                },
            )
        if request.url.path.endswith("/sign-task/cancel"):
            return httpx.Response(200, json={"code": "100000", "msg": "success", "data": None})
        return httpx.Response(404)

    from modules.hr.use_cases.contract_batch_dispatch import cancel_fadada_contract

    FadadaClient.clear_token_cache()
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        fadada = FadadaClient(
            service_url="https://api.fadada.com/api/v5",
            app_id="app-null-test",
            app_secret="secret-null-test",
            http=http,
        )
        assert (
            fadada.cancel_task(
                "tok-null", {"signTaskId": "fdd-null-data-01", "terminationNote": "测试"}
            )
            == {}
        )
        out = cancel_fadada_contract(
            hr_user, contract.pk, reason="测试 data=null 成功撤销", fadada_client=fadada
        )

    assert out["state"] == "revoked"
    assert out["provider_status"] == "revoked"
    contract.refresh_from_db()
    item.refresh_from_db()
    assert contract.details["state"] == "revoked"
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.FAILED


def _make_active_fadada_contract_and_batch(
    company: Organization,
    person: Person,
    actor,
    *,
    task_id: str,
    state: str = "launched",
    item_status: str = ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA,
    signed_at: str | None = None,
) -> tuple[EmploymentContract, ContractDispatchBatch, ContractDispatchBatchItem]:
    details: dict[str, object] = {
        "source": "fadada_word_pdf",
        "person_id": person.pk,
        "company_id": company.pk,
        "task_id": task_id,
        "state": state,
    }
    if signed_at:
        details["signed_at"] = signed_at
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details=details,
        next_followup_at=timezone.now(),
    )
    batch = ContractDispatchBatch.objects.create(
        idempotency_key=f"batch-cancel-{task_id}",
        entry_source=ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT,
        total_count=1,
        dispatched_count=1,
        created_by=actor,
    )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person=person,
        company=company,
        contract=contract,
        item_status=item_status,
    )
    return contract, batch, item


def test_cancel_fadada_contract_success_outside_db_lock_and_audit(settings):
    company, _, hr_person = _make_org_and_person("CAN1")
    _, _, emp_person = _make_org_and_person("CAN1E")
    emp_person.company = company
    emp_person.save(update_fields=["company"])
    hr_client, hr_user = _login_user(
        settings,
        "hr_dispatcher_1",
        hr_person,
        ["hr.dispatch_contracts", "hr.view_people"],
    )

    contract, batch, item = _make_active_fadada_contract_and_batch(
        company, emp_person, hr_user, task_id="fdd-live-001"
    )

    # pytest-django wraps each test in an outer atomic block; any extra depth means a
    # transaction/row lock opened by the service around the external Fadada call.
    baseline_depth = len(connection.atomic_blocks)
    in_tx_flags: list[bool] = []
    cancel_calls: list[dict[str, str]] = []

    def fake_get_detail(sign_task_id: str, *, client=None):
        in_tx_flags.append(len(connection.atomic_blocks) > baseline_depth)
        assert sign_task_id == "fdd-live-001"
        return {"signTaskId": sign_task_id, "signTaskStatus": "sign_progress"}

    def fake_cancel(*, sign_task_id: str, reason: str, client=None):
        in_tx_flags.append(len(connection.atomic_blocks) > baseline_depth)
        cancel_calls.append({"sign_task_id": sign_task_id, "reason": reason})
        return {"sign_task_id": sign_task_id, "raw_status": "revoked"}

    with (
        patch("modules.integration.services.fadada_get_task_detail", side_effect=fake_get_detail),
        patch("modules.integration.services.fadada_cancel_sign_task", side_effect=fake_cancel),
    ):
        resp = hr_client.post(
            f"/api/v1/hr/contracts/{contract.pk}/cancel",
            data=json.dumps({"reason": "模板选错，撤销后重新发送"}),
            content_type="application/json",
        )

    assert resp.status_code == 200, resp.content
    assert in_tx_flags == [False, False]  # Zero external HTTP inside DB transaction/lock!
    assert cancel_calls == [{"sign_task_id": "fdd-live-001", "reason": "模板选错，撤销后重新发送"}]

    body = resp.json()
    assert body["state"] == "revoked"
    assert body["provider_status"] == "revoked"
    assert body["already_revoked_remotely"] is False

    contract.refresh_from_db()
    assert contract.details["state"] == "revoked"
    assert contract.details["provider_terminal"] is True
    assert contract.next_followup_at is None

    item.refresh_from_db()
    assert item.item_status == ContractDispatchBatchItem.ItemStatus.FAILED
    assert item.error_code == "FADADA_REVOKED"
    batch.refresh_from_db()
    assert batch.dispatched_count == 0
    assert batch.failed_count == 1

    op = BusinessOperation.objects.get(
        action="employment_contract.signing_task_cancelled",
        object_type="employment_contract",
        object_id=str(contract.pk),
    )
    assert op.reason == "模板选错，撤销后重新发送"
    assert op.after["provider_task_id"] == "fdd-live-001"
    assert emp_person.name not in json.dumps(op.after, ensure_ascii=False)

    # Repeating cancel on already-revoked local contract returns 409 without calling Fadada
    with patch("modules.integration.services.fadada_get_task_detail") as m_detail:
        resp_again = hr_client.post(
            f"/api/v1/hr/contracts/{contract.pk}/cancel",
            data=json.dumps({"reason": "重复撤销"}),
            content_type="application/json",
        )
    assert resp_again.status_code == 409
    m_detail.assert_not_called()


def test_cancel_fadada_contract_remote_signed_409_and_remote_failure_preserves_state(settings):
    company, _, hr_person = _make_org_and_person("CAN2")
    _, _, emp_person = _make_org_and_person("CAN2E")
    _, _, ro_person = _make_org_and_person("CAN2RO")
    hr_client, hr_user = _login_user(
        settings,
        "hr_dispatcher_2",
        hr_person,
        ["hr.dispatch_contracts", "hr.view_people"],
    )
    ro_client, _ = _login_user(
        settings,
        "hr_no_dispatch",
        ro_person,
        ["hr.view_people"],
    )

    c_remote_signed, _, it_remote_signed = _make_active_fadada_contract_and_batch(
        company, emp_person, hr_user, task_id="fdd-remote-signed-01"
    )
    c_remote_fail, _, it_remote_fail = _make_active_fadada_contract_and_batch(
        company, emp_person, hr_user, task_id="fdd-remote-fail-02"
    )
    c_remote_already, _, it_remote_already = _make_active_fadada_contract_and_batch(
        company, emp_person, hr_user, task_id="fdd-remote-revoked-03"
    )
    c_local_signed, _, _ = _make_active_fadada_contract_and_batch(
        company,
        emp_person,
        hr_user,
        task_id="fdd-local-signed-04",
        state="archived",
        item_status=ContractDispatchBatchItem.ItemStatus.SIGNED,
        signed_at="2026-12-30T10:00:00+08:00",
    )

    # 1. Unauthorized -> 403
    resp_403 = ro_client.post(
        f"/api/v1/hr/contracts/{c_remote_signed.pk}/cancel",
        data=json.dumps({"reason": "越权撤销"}),
        content_type="application/json",
    )
    assert resp_403.status_code == 403

    # 2. Local already signed -> 409 without remote HTTP
    with patch("modules.integration.services.fadada_get_task_detail") as m_detail:
        resp_local_signed = hr_client.post(
            f"/api/v1/hr/contracts/{c_local_signed.pk}/cancel",
            data=json.dumps({"reason": "已签合同尝试撤销"}),
            content_type="application/json",
        )
    assert resp_local_signed.status_code == 409
    m_detail.assert_not_called()

    # 3. Remote already signed -> 409 + no cancel call + DB untouched
    with (
        patch(
            "modules.integration.services.fadada_get_task_detail",
            return_value={"signTaskId": "fdd-remote-signed-01", "signTaskStatus": "task_finished"},
        ),
        patch("modules.integration.services.fadada_cancel_sign_task") as m_cancel,
    ):
        resp_rs = hr_client.post(
            f"/api/v1/hr/contracts/{c_remote_signed.pk}/cancel",
            data=json.dumps({"reason": "远端已签尝试撤销"}),
            content_type="application/json",
        )
    assert resp_rs.status_code == 409
    assert "法大大侧已完成签署" in resp_rs.json()["detail"]
    m_cancel.assert_not_called()
    c_remote_signed.refresh_from_db()
    it_remote_signed.refresh_from_db()
    assert c_remote_signed.details["state"] == "launched"
    assert it_remote_signed.item_status == ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA

    # 4. Remote cancel fails -> 502 + local DB completely untouched
    with (
        patch(
            "modules.integration.services.fadada_get_task_detail",
            return_value={"signTaskId": "fdd-remote-fail-02", "signTaskStatus": "sign_progress"},
        ),
        patch(
            "modules.integration.services.fadada_cancel_sign_task",
            side_effect=FadadaWordPdfError("FADADA_CANCEL_FAILED", "法大大撤销签署任务失败"),
        ),
    ):
        resp_fail = hr_client.post(
            f"/api/v1/hr/contracts/{c_remote_fail.pk}/cancel",
            data=json.dumps({"reason": "远端故障测试"}),
            content_type="application/json",
        )
    assert resp_fail.status_code == 502
    assert "法大大撤销签署任务失败" in resp_fail.json()["detail"]
    c_remote_fail.refresh_from_db()
    it_remote_fail.refresh_from_db()
    assert c_remote_fail.details["state"] == "launched"
    assert it_remote_fail.item_status == ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA

    # 5. Remote already revoked -> idempotent local sync without calling /sign-task/cancel
    with (
        patch(
            "modules.integration.services.fadada_get_task_detail",
            return_value={"signTaskId": "fdd-remote-revoked-03", "signTaskStatus": "revoked"},
        ),
        patch("modules.integration.services.fadada_cancel_sign_task") as m_cancel2,
    ):
        resp_idem = hr_client.post(
            f"/api/v1/hr/contracts/{c_remote_already.pk}/cancel",
            data=json.dumps({"reason": "同步远端已撤销状态"}),
            content_type="application/json",
        )
    assert resp_idem.status_code == 200, resp_idem.content
    assert resp_idem.json()["already_revoked_remotely"] is True
    m_cancel2.assert_not_called()
    c_remote_already.refresh_from_db()
    it_remote_already.refresh_from_db()
    assert c_remote_already.details["state"] == "revoked"
    assert it_remote_already.item_status == ContractDispatchBatchItem.ItemStatus.FAILED
    assert "已撤销" in it_remote_already.error_message
    assert "revoked" not in it_remote_already.error_message

    # 6. Concurrent revoke race inside select_for_update -> 409, no overwrite or duplicate audit
    c_race, _, _ = _make_active_fadada_contract_and_batch(
        company, emp_person, hr_user, task_id="fdd-race-05"
    )
    audit_before = BusinessOperation.objects.filter(
        action="employment_contract.signing_task_cancelled",
        object_id=str(c_race.pk),
    ).count()

    def simulate_concurrent_revoke(*, sign_task_id: str, reason: str, client=None):
        EmploymentContract.objects.filter(pk=c_race.pk).update(
            details={
                **c_race.details,
                "state": "revoked",
                "provider_status": "revoked",
                "provider_terminal": True,
                "revoked_reason": "首次并发撤销原因",
                "revoked_at": "2026-12-31T00:00:00+00:00",
            }
        )
        return {"sign_task_id": sign_task_id, "raw_status": "revoked"}

    with (
        patch(
            "modules.integration.services.fadada_get_task_detail",
            return_value={"signTaskId": "fdd-race-05", "signTaskStatus": "sign_progress"},
        ),
        patch(
            "modules.integration.services.fadada_cancel_sign_task",
            side_effect=simulate_concurrent_revoke,
        ),
    ):
        resp_race = hr_client.post(
            f"/api/v1/hr/contracts/{c_race.pk}/cancel",
            data=json.dumps({"reason": "第二次并发撤销尝试"}),
            content_type="application/json",
        )
    assert resp_race.status_code == 409
    c_race.refresh_from_db()
    assert c_race.details["revoked_reason"] == "首次并发撤销原因"
    assert (
        BusinessOperation.objects.filter(
            action="employment_contract.signing_task_cancelled",
            object_id=str(c_race.pk),
        ).count()
        == audit_before
    )
