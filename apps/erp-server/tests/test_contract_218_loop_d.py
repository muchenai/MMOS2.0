"""MMOS 2.18.0 闭环 D 综合回归测试（TC-19/20/21/26/30/32/33/34/35 + 飞书单聊 + 权限隔离 + CLI）。"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from ninja.errors import HttpError
from PIL import Image
from pypdf import PdfWriter
from tests.granular_helpers import grant_operation

from modules.hr import services as hr_services
from modules.hr.models import (
    CertificateApplication,
    CertificateDeliveryAttempt,
    CertificateRecord,
    CertificateTemplate,
    EmploymentAssignment,
    EmploymentContract,
    Person,
    PersonnelChange,
    Resignation,
)
from modules.hr.use_cases.onboarding_access import onboarding_page_capabilities
from modules.iam.models import (
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    UserPersonLink,
)
from modules.integration.feishu.bot_client import FeishuBotClient, MessageDeliveryUnconfirmed
from modules.integration.models import FeishuPersonMapping, FeishuTenant
from modules.integration.services import FeishuError
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db
User = get_user_model()


# ---------------------------------------------------------------------------
# Helpers: minimal valid DOCX / PDF / PNG fixtures + fake LibreOffice
# ---------------------------------------------------------------------------


def _make_docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type='
            '"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buf.getvalue()


def _make_minimal_pdf(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_minimal_png() -> bytes:
    img = Image.new("RGB", (595, 842), color=(255, 250, 250))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _fake_converter(_docx_bytes: bytes) -> tuple[bytes, int]:
    return _make_minimal_pdf(1), 1


def _upload(name: str, data: bytes, content_type: str = "application/octet-stream"):
    return SimpleUploadedFile(name, data, content_type=content_type)


def _setup_world(monkeypatch, tmp_path, settings):
    """Build two companies, departments, HR superuser, employees, and HR Feishu mappings."""
    from django.core.files.storage import FileSystemStorage

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "sec_hr_test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant_hr_test"]

    storage = FileSystemStorage(location=str(tmp_path))
    monkeypatch.setattr("modules.hr.use_cases.certificate_templates.default_storage", storage)
    monkeypatch.setattr("modules.hr.use_cases.certificate_dispatch.default_storage", storage)
    monkeypatch.setattr("modules.hr.use_cases.school_documents.default_storage", storage)
    monkeypatch.setattr(
        "modules.hr.use_cases.contract_docx_render.convert_docx_to_pdf",
        lambda b, converter=None, **_kwargs: (_make_minimal_pdf(1), 1, (595.0, 842.0)),
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_templates.convert_docx_to_pdf",
        lambda b, converter=None, **_kwargs: (_make_minimal_pdf(1), 1, (595.0, 842.0)),
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch.convert_docx_to_pdf",
        lambda b, converter=None, **_kwargs: (_make_minimal_pdf(1), 1, (595.0, 842.0)),
    )

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})

    comp_a = Organization.objects.create(
        organization_code="MC_A",
        organization_name="重庆沐晨人工智能科技有限公司",
        organization_type="COMPANY",
    )
    comp_b = Organization.objects.create(
        organization_code="CC_B",
        organization_name="重庆橙晨科技有限公司",
        organization_type="COMPANY",
    )
    dept_a = Organization.objects.create(
        organization_code="DEPT_A",
        organization_name="数据中心",
        organization_type="DEPARTMENT",
        parent=comp_a,
        company=comp_a,
    )
    dept_b = Organization.objects.create(
        organization_code="DEPT_B",
        organization_name="研发中心",
        organization_type="DEPARTMENT",
        parent=comp_a,
        company=comp_a,
    )
    pos_eng = Position.objects.create(
        position_code="POS_ENG",
        position_name="数据标注工程师",
        organization=dept_a,
        company=comp_a,
    )

    hr_admin = User.objects.create_user(
        username="hr_cert_admin", password="x", is_superuser=True, is_active=True
    )
    hr_admin_person = Person.objects.create(
        employee_no="HR001",
        name="人事专员",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=comp_a,
        organization=dept_a,
        position=pos_eng,
    )
    UserPersonLink.objects.create(user=hr_admin, person=hr_admin_person, created_by=hr_admin)
    LoginGrant.objects.create(
        user=hr_admin,
        tenant_key="tenant_hr_test",
        employee_no="HR001",
        display_name="人事专员",
    )
    hr_admin_identity = FeishuIdentity.objects.create(
        user=hr_admin,
        app_id="cli_hr_test",
        tenant_key="tenant_hr_test",
        open_id="ou_hr_admin",
        employee_no="HR001",
    )

    emp1 = Person.objects.create(
        employee_no="MCE1001",
        name="张三",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=comp_a,
        organization=dept_a,
        position=pos_eng,
        hire_date=date(2025, 3, 1),
    )
    EmploymentAssignment.objects.create(
        person=emp1,
        company=comp_a,
        organization=dept_a,
        position=pos_eng,
        effective_from=date(2025, 3, 1),
        is_primary=True,
        status="ACTIVE",
    )
    contract1 = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "person_id": emp1.pk,
            "company_id": comp_a.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "contract_number": "MC-2025-001",
            "signed_at": "2025-03-01T09:00:00+08:00",
            "state": "archived",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2025-03-01",
                "ends_on": "2028-02-29",
            },
        },
    )
    tenant = FeishuTenant.objects.create(tenant_key="tenant_hr_test", name="测试租户")
    emp1_user = User.objects.create_user(username="emp1_user", password="x", is_active=True)
    LoginGrant.objects.create(
        user=emp1_user,
        tenant_key="tenant_hr_test",
        employee_no="MCE1001",
        display_name="张三",
    )
    UserPersonLink.objects.create(user=emp1_user, person=emp1, created_by=hr_admin)
    FeishuIdentity.objects.create(
        user=emp1_user,
        app_id="cli_hr_test",
        tenant_key="tenant_hr_test",
        open_id="ou_emp1_hr",
        employee_no="MCE1001",
    )
    FeishuPersonMapping.objects.create(
        person=emp1,
        app_id="cli_hr_test",
        tenant=tenant,
        open_id="ou_emp1_hr",
        user_id="u_emp1_hr",
        employee_no_snapshot="MCE1001",
    )

    emp2 = Person.objects.create(
        employee_no="MCE1002",
        name="李四",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=comp_a,
        organization=dept_b,
        position=pos_eng,
        hire_date=date(2025, 6, 1),
    )
    EmploymentAssignment.objects.create(
        person=emp2,
        company=comp_a,
        organization=dept_b,
        position=pos_eng,
        effective_from=date(2025, 6, 1),
        is_primary=True,
        status="ACTIVE",
    )
    contract2 = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "hr_historical_material",
            "person_id": emp2.pk,
            "company_id": comp_a.pk,
            "contract_category": "MAIN",
            "contract_type": "实习生协议",
            "contract_number": "MC-INT-002",
            "signed_at": "2025-06-01T09:00:00+08:00",
            "state": "archived",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2025-06-01",
                "ends_on": "2025-12-31",
            },
        },
    )
    emp2_user = User.objects.create_user(username="emp2_user", password="x", is_active=True)
    LoginGrant.objects.create(
        user=emp2_user,
        tenant_key="tenant_hr_test",
        employee_no="MCE1002",
        display_name="李四",
    )
    UserPersonLink.objects.create(user=emp2_user, person=emp2, created_by=hr_admin)
    FeishuIdentity.objects.create(
        user=emp2_user,
        app_id="cli_hr_test",
        tenant_key="tenant_hr_test",
        open_id="ou_emp2_hr",
        employee_no="MCE1002",
    )
    FeishuPersonMapping.objects.create(
        person=emp2,
        app_id="cli_hr_test",
        tenant=tenant,
        open_id="ou_emp2_hr",
        user_id="u_emp2_hr",
        employee_no_snapshot="MCE1002",
    )

    return {
        "comp_a": comp_a,
        "comp_b": comp_b,
        "dept_a": dept_a,
        "dept_b": dept_b,
        "pos_eng": pos_eng,
        "hr_admin": hr_admin,
        "hr_admin_identity": hr_admin_identity,
        "emp1": emp1,
        "emp1_user": emp1_user,
        "contract1": contract1,
        "emp2": emp2,
        "emp2_user": emp2_user,
        "contract2": contract2,
    }


def _make_feishu_transport(*, send_mode: str = "ok"):
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append({"method": request.method, "url": url, "body": request.content})
        if "tenant_access_token" in url:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok_test"})
        if "/im/v1/files" in url:
            if send_mode == "upload_fail":
                return httpx.Response(200, json={"code": 234001, "msg": "bad pdf"})
            return httpx.Response(200, json={"code": 0, "data": {"file_key": "file_v3_cert_001"}})
        if "/im/v1/messages" in url:
            payload = json.loads(request.content.decode("utf-8"))
            if send_mode == "reject":
                return httpx.Response(200, json={"code": 230001, "msg": "user not in visibility"})
            if send_mode == "text_fail_after_file" and payload.get("msg_type") == "text":
                return httpx.Response(200, json={"code": 230002, "msg": "text rate limited"})
            if send_mode == "timeout":
                raise httpx.ReadTimeout("timed out after send")
            if send_mode == "500":
                return httpx.Response(502, text="bad gateway")
            msg_id = "om_text_001" if payload.get("msg_type") == "text" else "om_file_001"
            return httpx.Response(200, json={"code": 0, "data": {"message_id": msg_id}})
        return httpx.Response(404, json={"code": 404, "msg": "unexpected"})

    return httpx.MockTransport(handler), calls


# ---------------------------------------------------------------------------
# 1. Baseplates + 3-Step Certificate Template Library (TC-26, TC-30, §1.3)
# ---------------------------------------------------------------------------


def test_baseplate_and_certificate_template_lifecycle_and_png_pdf_compositing(
    monkeypatch, tmp_path, settings
):
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]

    # Upload PDF baseplate for comp_a (draft first) and PNG baseplate for comp_b (approved)
    bp_a = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_mc_pdf",
        name="沐晨PDF预盖章底板",
        uploaded_file=_upload("mc_bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=False,
    )
    assert bp_a["status"] == "DRAFT"

    bp_b = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_b"].pk,
        code="bp_cc_png",
        name="橙晨PNG预盖章底板",
        uploaded_file=_upload("cc_bp.png", _make_minimal_png(), "image/png"),
        approve_immediately=True,
    )
    assert bp_b["status"] == "APPROVED"

    # Security block: SSTI / hardcoded wrong company / hardcoded ID rejected
    with pytest.raises(HttpError) as bad_ssti:
        hr_services.create_certificate_template(
            hr,
            company_id=w["comp_a"].pk,
            code="bad_ssti",
            name="非法模板",
            certificate_type="在职证明",
            uploaded_file=_upload("bad.docx", _make_docx("{% if 1 %}x{% endif %}")),
        )
    assert bad_ssti.value.status_code == 422

    # Valid template with custom variable {{证明用途}}
    docx_bytes = _make_docx(
        "兹证明 {{员工姓名}}（工号：{{员工编号}}）系 {{公司名称}} 员工，"
        "用途：{{证明用途}}，开具日期：{{开具日期}}。"
    )
    tpl1 = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="mc_in_service_1",
        name="沐晨在职证明-v1",
        certificate_type="在职证明",
        uploaded_file=_upload("in_service.docx", docx_bytes),
    )
    t1_id = tpl1["template"]["id"]
    assert tpl1["template"]["status"] == "DRAFT"
    assert "证明用途" in tpl1["versions"][0]["declared_variables"]

    # Cross-company baseplate binding MUST be rejected (§1.3)
    with pytest.raises(HttpError) as cross_err:
        hr_services.update_certificate_template(hr, t1_id, {"baseplate_id": bp_b["id"]})
    assert cross_err.value.status_code == 422

    # Publishing with unapproved baseplate MUST be rejected
    with pytest.raises(HttpError) as unapproved_err:
        hr_services.update_certificate_template(
            hr, t1_id, {"baseplate_id": bp_a["id"], "status": "PUBLISHED"}
        )
    assert unapproved_err.value.status_code == 422

    # An unapproved baseplate cannot be used for a preview either.
    prepared_unapproved = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="mc_in_service_unapproved",
        name="沐晨在职证明-未核准底板",
        certificate_type="在职证明-未核准底板测试",
        uploaded_file=_upload("in_service_unapproved.docx", docx_bytes),
        baseplate_id=bp_a["id"],
    )
    with pytest.raises(HttpError) as preview_unapproved:
        hr_services.preview_certificate_template_version_pdf(
            hr,
            prepared_unapproved["template"]["id"],
            prepared_unapproved["versions"][0]["id"],
        )
    assert preview_unapproved.value.status_code == 422

    # Approve bp_a -> bind -> trial preview PDF (PDF baseplate) -> publish
    hr_services.update_certificate_baseplate_status(hr, bp_a["id"], status="APPROVED")
    updated = hr_services.update_certificate_template(
        hr, t1_id, {"baseplate_id": bp_a["id"], "status": "PUBLISHED"}
    )
    assert updated["template"]["status"] == "PUBLISHED"

    pdf_bytes, pages, baseplate_applied = hr_services.preview_certificate_template_version_pdf(
        hr, t1_id, updated["versions"][0]["id"]
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert pages == 1
    assert baseplate_applied == "VERSION"
    from modules.hr.models import CertificateTemplateVersion

    template_version = CertificateTemplateVersion.objects.get(pk=updated["versions"][0]["id"])
    template_version.baseplate = None
    template_version.save(update_fields=["baseplate"])
    fallback_pdf, fallback_pages, fallback_source = (
        hr_services.preview_certificate_template_version_pdf(hr, t1_id, template_version.pk)
    )
    assert fallback_pdf.startswith(b"%PDF")
    assert fallback_pages == 1
    assert fallback_source == "TEMPLATE"

    # PNG baseplate compositing for comp_b
    tpl_b = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_b"].pk,
        code="cc_in_service",
        name="橙晨在职证明",
        certificate_type="在职证明",
        uploaded_file=_upload("cc.docx", docx_bytes),
        baseplate_id=bp_b["id"],
    )
    png_pdf, png_pages, png_baseplate_applied = (
        hr_services.preview_certificate_template_version_pdf(
            hr, tpl_b["template"]["id"], tpl_b["versions"][0]["id"]
        )
    )
    assert png_pdf.startswith(b"%PDF")
    assert png_pages == 1
    assert png_baseplate_applied == "VERSION"

    # Unique active published template per (company, certificate_type)
    tpl2 = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="mc_in_service_2",
        name="沐晨在职证明-新版",
        certificate_type="在职证明",
        uploaded_file=_upload("in_service2.docx", docx_bytes),
        baseplate_id=bp_a["id"],
    )
    hr_services.update_certificate_template(hr, tpl2["template"]["id"], {"status": "PUBLISHED"})
    assert CertificateTemplate.objects.get(pk=t1_id).status == CertificateTemplate.Status.DISABLED
    assert (
        CertificateTemplate.objects.get(pk=tpl2["template"]["id"]).status
        == CertificateTemplate.Status.PUBLISHED
    )


# ---------------------------------------------------------------------------
# 2. FeishuBotClient Single-Chat Guardrails (TC-34, TC-35)
# ---------------------------------------------------------------------------


def test_feishu_bot_client_upload_and_single_chat_only(settings):
    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "sec_hr_test"
    transport, _calls = _make_feishu_transport(send_mode="ok")
    client = FeishuBotClient("hr", transport=transport)
    file_key = client.upload_file(
        file_bytes=_make_minimal_pdf(1),
        file_name="在职证明-张三.pdf",
        file_type="pdf",
    )
    assert file_key == "file_v3_cert_001"

    # Rejects chat_id / group delivery hard
    with pytest.raises(FeishuError) as grp_err:
        client.send_file("oc_group_123", file_key, message_key="k-grp", receive_id_type="chat_id")
    assert str(grp_err.value) == "bot_recipient_invalid"

    msg_id = client.send_file("ou_emp1_hr", file_key, message_key="k-ok", receive_id_type="open_id")
    assert msg_id == "om_file_001"

    # Timeout raises MessageDeliveryUnconfirmed (NEVER treated as definite failure!)
    timeout_transport, _ = _make_feishu_transport(send_mode="timeout")
    timeout_client = FeishuBotClient("hr", transport=timeout_transport)
    with pytest.raises(MessageDeliveryUnconfirmed):
        timeout_client.send_file(
            "ou_emp1_hr", "file_v3_cert_001", message_key="k-to", receive_id_type="open_id"
        )


# ---------------------------------------------------------------------------
# 3. 5-Step Batch Certificate Dispatch, Application Link, Preview Fingerprint,
#    Post-Preview Account Rebind, RESULT_PENDING & Controlled Single Retry
#    (TC-32, TC-33, TC-34, TC-35)
# ---------------------------------------------------------------------------


def test_five_step_batch_dispatch_delivery_retry_and_result_pending(
    monkeypatch, tmp_path, settings
):
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]

    bp_a = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_batch",
        name="沐晨批量底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_batch_in_service",
        name="在职证明批量版",
        certificate_type="在职证明",
        uploaded_file=_upload(
            "cert.docx",
            _make_docx(
                "证明 {{员工姓名}} 在 {{公司名称}} 工作，前往 {{签证国家}}，日期 {{开具日期}}"
            ),
        ),
        baseplate_id=bp_a["id"],
    )
    tpl_id = tpl["template"]["id"]
    # Unconfirmed custom variable {{签证国家}} cannot be published until explicitly confirmed
    with pytest.raises(HttpError) as unconfirmed_err:
        hr_services.update_certificate_template(hr, tpl_id, {"status": "PUBLISHED"})
    assert unconfirmed_err.value.status_code == 422

    hr_services.update_certificate_template(
        hr,
        tpl_id,
        {
            "status": "PUBLISHED",
            "field_mappings": [
                {"var": "员工姓名", "source": "system", "required": True},
                {"var": "公司名称", "source": "system", "required": True},
                {"var": "开具日期", "source": "computed", "required": True},
                {"var": "签证国家", "source": "manual", "required": True},
            ],
        },
    )

    # TC-32: Resignation cert MUST block HR_MANUAL_EVIDENCE
    with pytest.raises(HttpError) as manual_resign_err:
        hr_services.create_certificate_application(
            hr,
            {
                "person_id": emp1.pk,
                "certificate_type": "全职离职证明",
                "source_channel": "HR_MANUAL_EVIDENCE",
                "application_no": "BAD-001",
                "evidence_note": "试图绕过",
            },
        )
    assert manual_resign_err.value.status_code == 422

    # External API MUST reject forging APPROVAL_SYNC
    with pytest.raises(HttpError) as forge_sync_err:
        hr_services.create_certificate_application(
            hr,
            {
                "person_id": emp1.pk,
                "certificate_type": "在职证明",
                "source_channel": "APPROVAL_SYNC",
                "application_no": "FORGE-001",
            },
        )
    assert forge_sync_err.value.status_code == 422

    # Create synced approved application (internal channel) for emp1
    app1_obj = CertificateApplication.objects.create(
        person=emp1,
        certificate_type="在职证明",
        source_channel=CertificateApplication.SourceChannel.APPROVAL_SYNC,
        approval_status=CertificateApplication.ApprovalStatus.APPROVED,
        application_no="CERT-APP-001",
        evidence_note="飞书审批通过",
        is_approval_readonly=True,
        created_by=hr,
    )
    app1 = {"id": app1_obj.pk}

    # Preflight without required custom manual field {{签证国家}} -> blocked
    pre_missing = hr_services.preflight_certificate_batch(
        hr,
        {
            "template_id": tpl_id,
            "items": [{"person_id": emp1.pk}],
        },
    )
    assert pre_missing["blocked_count"] == 1
    assert "签证国家" in pre_missing["items"][0]["missing_fields"]
    assert pre_missing["items"][0]["application_id"] == app1["id"]
    assert pre_missing["items"][0]["recipient_ok"] is True

    # Provide manual field -> sendable
    items_ok = [
        {
            "item_key": f"person:{emp1.pk}",
            "person_id": emp1.pk,
            "application_id": app1["id"],
            "field_overrides": {"签证国家": "新加坡"},
        }
    ]
    pdf_bytes, pages, fp, sample_pid, sample_key, preview_token = (
        hr_services.preview_certificate_batch_pdf(
            hr,
            {"template_id": tpl_id, "items": items_ok},
        )
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert pages == 1
    assert sample_pid == emp1.pk
    assert preview_token

    # Skipping Step 4 preview (missing preview_token) rejected (409 PREVIEW_REQUIRED)
    with pytest.raises(HttpError) as no_tok_err:
        hr_services.dispatch_certificate_batch(
            hr,
            {
                "template_id": tpl_id,
                "idempotency_key": "batch-no-tok",
                "preview_fingerprint": fp,
                "sample_person_id": sample_pid,
                "items": items_ok,
            },
        )
    assert no_tok_err.value.status_code == 409
    assert "PREVIEW_REQUIRED" in no_tok_err.value.message

    # Stale fingerprint rejected (409)
    with pytest.raises(HttpError) as stale_fp:
        hr_services.dispatch_certificate_batch(
            hr,
            {
                "template_id": tpl_id,
                "idempotency_key": "batch-stale-1",
                "preview_fingerprint": "wrong-fingerprint",
                "preview_token": preview_token,
                "items": items_ok,
            },
        )
    assert stale_fp.value.status_code == 409

    # Dispatch with valid fingerprint + preview_token (suppress Celery for deterministic test)
    enqueued: list[list[int]] = []
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda rids: enqueued.append(list(rids)),
    )
    batch = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": tpl_id,
            "idempotency_key": "batch-ok-1",
            "preview_fingerprint": fp,
            "preview_token": preview_token,
            "sample_person_id": sample_pid,
            "items": items_ok,
        },
    )
    assert batch["queued_count"] == 1
    rec_id = batch["records"][0]["id"]

    # Idempotency replay returns same batch without creating duplicate record
    replay = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": tpl_id,
            "idempotency_key": "batch-ok-1",
            "preview_fingerprint": fp,
            "preview_token": preview_token,
            "items": items_ok,
        },
    )
    assert replay["id"] == batch["id"]
    assert CertificateRecord.objects.filter(batch_id=batch["id"]).count() == 1

    # TC-35 Case A: Timeout -> RESULT_PENDING -> blind retry blocked -> query SENT locks permanently
    timeout_transport, _ = _make_feishu_transport(send_mode="timeout")
    hr_services.process_certificate_record_delivery(rec_id, actor=hr, transport=timeout_transport)
    rec_pending = hr_services.get_certificate_record_detail(hr, rec_id)
    assert rec_pending["status"] == "RESULT_PENDING"
    assert rec_pending["can_query_delivery"] is True
    assert rec_pending["can_retry"] is False

    with pytest.raises(HttpError) as retry_pending_err:
        hr_services.retry_certificate_delivery(hr, rec_id)
    assert retry_pending_err.value.status_code == 409

    # Query -> mark FAILED -> controlled retry succeeds with same account & original PDF snapshot
    rec_failed = hr_services.query_certificate_delivery_status(
        hr, rec_id, resolved_status="FAILED", note="飞书后台确认未送达"
    )
    assert rec_failed["status"] == "FAILED"
    assert rec_failed["can_retry"] is True
    orig_sha = rec_failed["pdf_sha256"]

    # If account changed before retry -> 409 RETRY_ACCOUNT_CHANGED
    mapping = FeishuPersonMapping.objects.get(person=emp1)
    mapping.user_id = "u_emp1_changed"
    mapping.save(update_fields=["user_id"])
    with pytest.raises(HttpError) as changed_err:
        hr_services.retry_certificate_delivery(hr, rec_id)
    assert changed_err.value.status_code == 409
    assert "RETRY_ACCOUNT_CHANGED" in changed_err.value.message

    # Restore original account -> single retry succeeds -> attempt_no=2, same PDF snapshot
    mapping.user_id = "u_emp1_hr"
    mapping.save(update_fields=["user_id"])
    ok_transport, ok_calls = _make_feishu_transport(send_mode="ok")
    retried = hr_services.retry_certificate_delivery(
        hr, rec_id, transport=ok_transport, sync_execute=True
    )
    assert retried["status"] == "SENT"
    assert retried["latest_message_id"] == "om_file_001"
    assert retried["pdf_sha256"] == orig_sha
    assert retried["attempt_count"] == 2
    assert retried["attempts"][0]["retry_of_attempt_id"] == retried["attempts"][1]["id"]
    # Verify text message body contains strict fixed phrasing and zero PII
    msg_bodies = [
        json.loads(c["body"].decode("utf-8")) for c in ok_calls if "/im/v1/messages" in c["url"]
    ]
    text_msg = next(m for m in msg_bodies if m["msg_type"] == "text")
    assert "张三，你的在职证明已开具，请查收本人证明并妥善保管。" in text_msg["content"]

    # Once SENT, retrying again is blocked (409)
    with pytest.raises(HttpError) as retry_sent_err:
        hr_services.retry_certificate_delivery(hr, rec_id)
    assert retry_sent_err.value.status_code == 409


def test_post_preview_feishu_account_rebind_blocks_delivery(monkeypatch, tmp_path, settings):
    """Account rebind between Step 4 preview and async delivery stops with NEEDS_REVIEW."""
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]

    bp = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_rebind",
        name="沐晨底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_rebind",
        name="在职证明",
        certificate_type="在职证明",
        uploaded_file=_upload("c.docx", _make_docx("{{员工姓名}} {{公司名称}} {{开具日期}}")),
        baseplate_id=bp["id"],
    )
    hr_services.update_certificate_template(hr, tpl["template"]["id"], {"status": "PUBLISHED"})
    app = hr_services.create_certificate_application(
        hr,
        {
            "person_id": emp1.pk,
            "certificate_type": "在职证明",
            "source_channel": "HR_MANUAL_EVIDENCE",
            "application_no": "APP-REBIND-1",
            "evidence_note": "审批凭据",
        },
    )
    items = [{"item_key": f"person:{emp1.pk}", "person_id": emp1.pk, "application_id": app["id"]}]
    _, _, fp, sample_pid, _, tok = hr_services.preview_certificate_batch_pdf(
        hr, {"template_id": tpl["template"]["id"], "items": items}
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda rids: None,
    )
    batch = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": tpl["template"]["id"],
            "idempotency_key": "batch-rebind-1",
            "preview_fingerprint": fp,
            "preview_token": tok,
            "sample_person_id": sample_pid,
            "items": items,
        },
    )
    rec_id = batch["records"][0]["id"]

    # Rebind Feishu account BEFORE delivery runs
    mapping = FeishuPersonMapping.objects.get(person=emp1)
    mapping.user_id = "u_hijacked_other"
    mapping.save(update_fields=["user_id"])

    transport, calls = _make_feishu_transport(send_mode="ok")
    hr_services.process_certificate_record_delivery(rec_id, actor=hr, transport=transport)
    rec = CertificateRecord.objects.get(pk=rec_id)
    assert rec.status == CertificateRecord.Status.NEEDS_REVIEW
    assert "发生变化" in rec.skip_or_block_reason
    assert len(calls) == 0  # Zero Feishu HTTP calls issued!


@pytest.mark.parametrize("hr_user_id", ["u_emp1_hr", None])
def test_split_login_and_hr_apps_push_to_the_hr_mapping_account(
    monkeypatch, tmp_path, settings, hr_user_id
):
    """Production setup: login identities exist only for the login app, HR is another app.

    The HR bot must push to the HR-app mapping account instead of blocking every person for
    lack of an HR-app login identity. It must never use the login app's open_id, nor take the
    receive user_id from the login identity when the HR mapping has none.
    """
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]
    settings.FEISHU_CLIENT_ID = "cli_login_test"
    FeishuIdentity.objects.filter(user=hr).update(app_id="cli_login_test", open_id="ou_admin_login")
    FeishuIdentity.objects.filter(user=w["emp1_user"]).update(
        app_id="cli_login_test",
        open_id="ou_emp1_login",
        feishu_user_id=hr_user_id or "u_emp1_login",
    )
    FeishuPersonMapping.objects.filter(person=emp1).update(user_id=hr_user_id)

    bp = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_split_apps",
        name="沐晨底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_split_apps",
        name="在职证明",
        certificate_type="在职证明",
        uploaded_file=_upload("c.docx", _make_docx("{{员工姓名}} {{公司名称}} {{开具日期}}")),
        baseplate_id=bp["id"],
    )
    hr_services.update_certificate_template(hr, tpl["template"]["id"], {"status": "PUBLISHED"})
    app = hr_services.create_certificate_application(
        hr,
        {
            "person_id": emp1.pk,
            "certificate_type": "在职证明",
            "source_channel": "HR_MANUAL_EVIDENCE",
            "application_no": "APP-SPLIT-1",
            "evidence_note": "审批凭据",
        },
    )
    items = [{"item_key": f"person:{emp1.pk}", "person_id": emp1.pk, "application_id": app["id"]}]
    _, _, fp, sample_pid, _, tok = hr_services.preview_certificate_batch_pdf(
        hr, {"template_id": tpl["template"]["id"], "items": items}
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda rids: None,
    )
    batch = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": tpl["template"]["id"],
            "idempotency_key": "batch-split-apps-1",
            "preview_fingerprint": fp,
            "preview_token": tok,
            "sample_person_id": sample_pid,
            "items": items,
        },
    )
    rec_id = batch["records"][0]["id"]

    transport, calls = _make_feishu_transport(send_mode="ok")
    hr_services.process_certificate_record_delivery(rec_id, actor=hr, transport=transport)

    rec = CertificateRecord.objects.get(pk=rec_id)
    assert rec.status == CertificateRecord.Status.SENT, rec.skip_or_block_reason
    sends = [c for c in calls if "/im/v1/messages" in c["url"]]
    receive_type, receive_id = (
        ("user_id", b"u_emp1_hr") if hr_user_id else ("open_id", b"ou_emp1_hr")
    )
    # The PDF file message goes first, then the reminder text; both must reach the person.
    assert [json.loads(c["body"])["msg_type"] for c in sends] == ["file", "text"]
    assert all(f"receive_id_type={receive_type}" in c["url"] for c in sends)
    assert all(receive_id in c["body"] for c in sends)
    assert not any(b"ou_emp1_login" in c["body"] or b"u_emp1_login" in c["body"] for c in calls)


# ---------------------------------------------------------------------------
# 4. TC-19: Resignation Dual-Condition Auto Trigger (Both Arrival Orders + Dedup)
# ---------------------------------------------------------------------------


def test_tc19_resignation_dual_condition_both_orders_dedup_and_disabled_account(
    monkeypatch, tmp_path, settings
):
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]

    bp = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_resign",
        name="沐晨离职底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_resign",
        name="沐晨全职离职证明",
        certificate_type="全职离职证明",
        uploaded_file=_upload(
            "resign.docx",
            _make_docx("{{员工姓名}} 于 {{最后工作日}} 离职，公司 {{公司名称}}，开具 {{开具日期}}"),
        ),
        baseplate_id=bp["id"],
    )
    hr_services.update_certificate_template(hr, tpl["template"]["id"], {"status": "PUBLISHED"})

    # Condition 1 ONLY (Resignation applied, no signed confirmation contract) -> NOT triggered
    chg = PersonnelChange.objects.create(
        person=emp1,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=timezone.now(),
    )
    resign = Resignation.objects.create(
        person=emp1,
        change=chg,
        status="APPLIED",
        last_working_date=date(2026, 12, 20),
    )
    r1 = hr_services.evaluate_resignation_certificate_readiness(emp1.pk, resignation_id=resign.pk)
    assert r1["triggered"] is False
    assert CertificateRecord.objects.filter(person=emp1).count() == 0

    # Now Condition 2 arrives (Resignation confirmation contract signed) -> triggers & delivers
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "fadada_word_pdf",
            "person_id": emp1.pk,
            "company_id": w["comp_a"].pk,
            "contract_category": "RESIGNATION_CONFIRMATION",
            "contract_type": "离职确认单",
            "contract_number": "RESIGN-CONF-001",
            "state": "signed",
            "signed_at": "2026-12-20T12:00:00+08:00",
        },
    )
    ok_transport, _ = _make_feishu_transport(send_mode="ok")
    r2 = hr_services.evaluate_resignation_certificate_readiness(
        emp1.pk,
        resignation_id=resign.pk,
        actor=hr,
        sync_deliver=True,
        transport=ok_transport,
    )
    assert r2["triggered"] is True
    assert r2["status"] == "SENT"

    # Duplicate callback / re-evaluation -> deduplicated, NEVER sends twice!
    r3 = hr_services.evaluate_resignation_certificate_readiness(
        emp1.pk,
        resignation_id=resign.pk,
        actor=hr,
        sync_deliver=True,
        transport=ok_transport,
    )
    assert r3["triggered"] is False
    assert r3["deduplicated"] is True
    assert CertificateRecord.objects.filter(person=emp1).count() == 1

    # Order B on emp2 with disabled Feishu account -> confirmation signed first (not triggered),
    # then resignation applied -> creates NEEDS_REVIEW record without blind sending!
    emp2 = w["emp2"]
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "fadada_word_pdf",
            "person_id": emp2.pk,
            "company_id": w["comp_a"].pk,
            "contract_category": "RESIGNATION_CONFIRMATION",
            "contract_type": "离职确认单",
            "contract_number": "RESIGN-CONF-002",
            "state": "signed",
            "signed_at": "2025-12-31T12:00:00+08:00",
        },
    )
    r_b1 = hr_services.evaluate_resignation_certificate_readiness(emp2.pk)
    assert r_b1["triggered"] is False

    FeishuIdentity.objects.filter(user=w["emp2_user"]).update(is_active=False)
    chg2 = PersonnelChange.objects.create(
        person=emp2,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=timezone.now(),
    )
    resign2 = Resignation.objects.create(
        person=emp2,
        change=chg2,
        status="APPLIED",
        last_working_date=date(2025, 12, 31),
    )
    r_b2 = hr_services.evaluate_resignation_certificate_readiness(
        emp2.pk, resignation_id=resign2.pk, actor=hr, sync_deliver=True
    )
    assert r_b2["triggered"] is True
    assert r_b2["status"] == "NEEDS_REVIEW"


# ---------------------------------------------------------------------------
# 5. TC-20 & TC-21: School 3-Type Originals + Seal Governance
# ---------------------------------------------------------------------------


def test_tc20_tc21_school_documents_upload_trace_seal_and_no_side_effects(
    monkeypatch, tmp_path, settings
):
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp2 = w["emp2"]
    before_contracts = EmploymentContract.objects.filter(details__person_id=emp2.pk).count()

    doc = hr_services.upload_school_document(
        hr,
        person_id=emp2.pk,
        doc_type="INTERNSHIP_TRIPARTITE",
        upload=_upload("school_tripartite.pdf", _make_minimal_pdf(1), "application/pdf"),
        internship_period_start=date(2025, 6, 1),
        internship_period_end=date(2025, 12, 31),
        remark="学校寄来三方原件",
    )
    # Automatically traced internship company from emp2's internship contract
    assert doc["company_id"] == w["comp_a"].pk
    assert doc["source_contract_id"] == w["contract2"].pk
    assert doc["seal_status"] == "NOT_REQUESTED"
    # Zero side effects on main contracts or certificate records!
    assert EmploymentContract.objects.filter(details__person_id=emp2.pk).count() == before_contracts
    assert CertificateRecord.objects.filter(person=emp2).count() == 0

    # Tripartite SEALED without seal_approval_ref MUST be rejected (422)
    with pytest.raises(HttpError) as no_ref_err:
        hr_services.update_school_document_seal(
            hr, doc["id"], seal_requested=True, seal_status="SEALED"
        )
    assert no_ref_err.value.status_code == 422

    # With approval ref + final sealed scan -> succeeds and both files downloadable
    sealed = hr_services.update_school_document_seal(
        hr,
        doc["id"],
        seal_requested=True,
        seal_status="SEALED",
        seal_approval_ref="SEAL-2026-009",
        final_upload=_upload("sealed_scan.pdf", _make_minimal_pdf(1), "application/pdf"),
    )
    assert sealed["seal_status"] == "SEALED"
    assert sealed["has_final_file"] is True

    orig_resp = hr_services.download_school_document_file(hr, doc["id"], kind="original")
    final_resp = hr_services.download_school_document_file(hr, doc["id"], kind="final")
    assert orig_resp["Content-Type"] == "application/pdf"
    assert final_resp["Content-Type"] == "application/pdf"


# ---------------------------------------------------------------------------
# 6. ACL & Scope Isolation (Employee Self-Service & Dept-Scoped HR)
# ---------------------------------------------------------------------------


def test_acl_employee_self_service_and_dept_scoped_hr_isolation(monkeypatch, tmp_path, settings):
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]
    emp2 = w["emp2"]

    bp = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_acl",
        name="ACL底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_acl",
        name="在职证明ACL",
        certificate_type="在职证明",
        uploaded_file=_upload("c.docx", _make_docx("{{员工姓名}} {{公司名称}} {{开具日期}}")),
        baseplate_id=bp["id"],
    )
    hr_services.update_certificate_template(hr, tpl["template"]["id"], {"status": "PUBLISHED"})
    app = hr_services.create_certificate_application(
        hr,
        {
            "person_id": emp1.pk,
            "certificate_type": "在职证明",
            "source_channel": "HR_MANUAL_EVIDENCE",
            "application_no": "ACL-APP-1",
            "evidence_note": "审批凭据",
        },
    )
    items = [{"item_key": f"person:{emp1.pk}", "person_id": emp1.pk, "application_id": app["id"]}]
    _, _, fp, sample_pid, _, tok = hr_services.preview_certificate_batch_pdf(
        hr, {"template_id": tpl["template"]["id"], "items": items}
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda rids: None,
    )
    batch = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": tpl["template"]["id"],
            "idempotency_key": "batch-acl-1",
            "preview_fingerprint": fp,
            "preview_token": tok,
            "sample_person_id": sample_pid,
            "items": items,
        },
    )
    rec_id = batch["records"][0]["id"]

    # While QUEUED, even emp1 self cannot download
    with pytest.raises(PermissionDenied):
        hr_services.download_certificate_record_pdf(w["emp1_user"], rec_id)

    # Deliver -> SENT
    ok_transport, _ = _make_feishu_transport(send_mode="ok")
    hr_services.process_certificate_record_delivery(rec_id, actor=hr, transport=ok_transport)

    # emp1 can list & download own SENT certificate
    own_list = hr_services.list_certificate_records(w["emp1_user"])
    assert own_list["total"] == 1
    assert own_list["items"][0]["id"] == rec_id
    resp = hr_services.download_certificate_record_pdf(w["emp1_user"], rec_id)
    assert resp["Content-Type"] == "application/pdf"

    # emp2 CANNOT view or download emp1's certificate (403)
    emp2_list = hr_services.list_certificate_records(w["emp2_user"])
    assert emp2_list["total"] == 0
    with pytest.raises(PermissionDenied):
        hr_services.get_certificate_record_detail(w["emp2_user"], rec_id)
    with pytest.raises(PermissionDenied):
        hr_services.download_certificate_record_pdf(w["emp2_user"], rec_id)

    # emp1 CANNOT access baseplates, templates, or school documents
    with pytest.raises(PermissionDenied):
        hr_services.list_certificate_baseplates(w["emp1_user"])
    with pytest.raises(PermissionDenied):
        hr_services.list_certificate_templates(w["emp1_user"])
    with pytest.raises(PermissionDenied):
        hr_services.list_school_documents(w["emp1_user"])

    # Department-scoped HR (only dept_a) cannot preflight or upload school doc for emp2 (in dept_b)
    dept_hr = User.objects.create_user(username="dept_a_hr", password="x", is_active=True)
    LoginGrant.objects.create(
        user=dept_hr,
        tenant_key="tenant_hr_test",
        employee_no="HR_DA",
        display_name="部门HR",
    )
    FeishuIdentity.objects.create(
        user=dept_hr,
        app_id="cli_hr_test",
        tenant_key="tenant_hr_test",
        open_id="ou_dept_hr",
        employee_no="HR_DA",
    )
    dept_hr_person = Person.objects.create(
        employee_no="HR_DA",
        name="部门HR",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=w["comp_a"],
        organization=w["dept_a"],
        position=w["pos_eng"],
    )
    UserPersonLink.objects.create(user=dept_hr, person=dept_hr_person, created_by=hr)
    EmploymentAssignment.objects.create(
        person=dept_hr_person,
        company=w["comp_a"],
        organization=w["dept_a"],
        position=w["pos_eng"],
        effective_from=date(2025, 1, 1),
        status="ACTIVE",
    )
    for perm_code in ("hr.view_people", "hr.issue_certificates", "hr.manage_school_documents"):
        grant_operation(dept_hr_person, perm_code, scope="department")

    with pytest.raises(PermissionDenied):
        hr_services.preflight_certificate_batch(
            dept_hr,
            {"template_id": tpl["template"]["id"], "items": [{"person_id": emp2.pk}]},
        )
    with pytest.raises(PermissionDenied):
        hr_services.upload_school_document(
            dept_hr,
            person_id=emp2.pk,
            doc_type="INTERNSHIP_APPRAISAL",
            upload=_upload("s.pdf", _make_minimal_pdf(1), "application/pdf"),
        )


# ---------------------------------------------------------------------------
# 7. CLI Upload & Write Replay Smoke Test (Zero PII in Reference)
# ---------------------------------------------------------------------------


def test_cli_certificates_read_and_upload_replay(monkeypatch, tmp_path, settings):
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]

    vars_out = hr_services.cli_read(hr, "hr.certificate-templates.variables", {})
    assert "在职证明" in vars_out["default_certificate_types"]

    ref, created = hr_services.cli_upload_command_with_reference(
        hr,
        "hr.certificate-baseplates.create",
        {
            "company_id": w["comp_a"].pk,
            "code": "cli_bp_1",
            "name": "CLI底板",
            "auto_approve": True,
        },
        idempotency_key="cli-bp-1",
        operation_revision="1",
        upload=_upload("cli_bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        grant_id=None,
        request_id="req-1",
    )
    assert ref == {"baseplate_id": created["id"]}
    replayed = hr_services.cli_upload_result_from_reference(
        hr, "hr.certificate-baseplates.create", ref
    )
    assert replayed["id"] == created["id"]
    assert replayed["status"] == "APPROVED"


# ---------------------------------------------------------------------------
# 8. Real Django Ninja HTTP End-to-End API Integration Test (P0-1)
# ---------------------------------------------------------------------------


def test_real_http_endpoints_end_to_end_loop_d(client, monkeypatch, tmp_path, settings):
    """Exercise every real Django Ninja HTTP endpoint (no service-bypass blind spots)."""
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]
    emp2 = w["emp2"]
    client.force_login(hr)
    session = client.session
    session["iam_identity_id"] = w["hr_admin_identity"].pk
    session["iam_auth_version"] = hr.auth_version
    session.save()

    # 1. Create baseplate (draft) -> PATCH status with reason
    r_bp = client.post(
        "/api/v1/hr/certificate-baseplates",
        data={
            "company_id": w["comp_a"].pk,
            "code": "http_bp_1",
            "name": "HTTP底板",
            "auto_approve": "false",
            "file": _upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        },
    )
    assert r_bp.status_code == 200, r_bp.content
    bp_id = r_bp.json()["id"]

    r_bp_patch = client.patch(
        f"/api/v1/hr/certificate-baseplates/{bp_id}",
        data=json.dumps({"status": "APPROVED", "reason": "法务核准"}),
        content_type="application/json",
    )
    assert r_bp_patch.status_code == 200, r_bp_patch.content
    assert r_bp_patch.json()["status"] == "APPROVED"

    # 2. Create certificate template (with allow_manual_select) -> PATCH publish
    r_tpl = client.post(
        "/api/v1/hr/certificate-templates",
        data={
            "company_id": w["comp_a"].pk,
            "code": "http_tpl_1",
            "name": "HTTP在职证明",
            "certificate_type": "在职证明",
            "baseplate_id": bp_id,
            "allow_manual_select": "true",
            "file": _upload("t.docx", _make_docx("{{员工姓名}} {{公司名称}} {{开具日期}}")),
        },
    )
    assert r_tpl.status_code == 200, r_tpl.content
    tpl_id = r_tpl.json()["template"]["id"]
    assert r_tpl.json()["template"]["allow_manual_select"] is True

    r_tpl_pub = client.patch(
        f"/api/v1/hr/certificate-templates/{tpl_id}",
        data=json.dumps({"status": "PUBLISHED"}),
        content_type="application/json",
    )
    assert r_tpl_pub.status_code == 200, r_tpl_pub.content
    assert r_tpl_pub.json()["template"]["status"] == "PUBLISHED"

    # 3. Create manual evidence application via HTTP
    r_app = client.post(
        "/api/v1/hr/certificate-applications",
        data=json.dumps(
            {
                "person_id": emp1.pk,
                "certificate_type": "在职证明",
                "source_channel": "HR_MANUAL_EVIDENCE",
                "application_no": "HTTP-APP-001",
                "evidence_note": "审批通过截图",
            }
        ),
        content_type="application/json",
    )
    assert r_app.status_code == 200, r_app.content
    app_id = r_app.json()["id"]

    # 4. Preflight -> Preview PDF -> Dispatch -> Batch Detail
    items_payload = [
        {"item_key": f"person:{emp1.pk}", "person_id": emp1.pk, "application_id": app_id}
    ]
    r_pre = client.post(
        "/api/v1/hr/certificate-batches/preflight",
        data=json.dumps({"template_id": tpl_id, "items": items_payload}),
        content_type="application/json",
    )
    assert r_pre.status_code == 200, r_pre.content
    pre_json = r_pre.json()
    assert pre_json["sendable_count"] == 1
    assert pre_json["items"][0]["issue_date"]
    assert pre_json["items"][0]["candidate_applications"][0]["approval_status"] == "APPROVED"

    r_prev = client.post(
        "/api/v1/hr/certificate-batches/preview-pdf",
        data=json.dumps({"template_id": tpl_id, "items": items_payload}),
        content_type="application/json",
    )
    assert r_prev.status_code == 200, r_prev.content
    assert r_prev.content.startswith(b"%PDF")
    assert r_prev["Content-Security-Policy"] == "sandbox; default-src 'none'"
    fp = r_prev["X-MMOS-Preview-Fingerprint"]
    tok = r_prev["X-MMOS-Preview-Token"]
    assert fp and tok

    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda rids: None,
    )
    r_disp = client.post(
        "/api/v1/hr/certificate-batches/dispatch",
        data=json.dumps(
            {
                "template_id": tpl_id,
                "idempotency_key": "http-batch-1",
                "preview_fingerprint": fp,
                "preview_token": tok,
                "sample_person_id": emp1.pk,
                "items": items_payload,
            }
        ),
        content_type="application/json",
    )
    assert r_disp.status_code == 200, r_disp.content
    batch_id = r_disp.json()["id"]
    rec_id = r_disp.json()["records"][0]["id"]

    # 5. Records list / detail / query-delivery / retry-delivery
    r_list = client.get("/api/v1/hr/certificate-records")
    assert r_list.status_code == 200, r_list.content
    assert r_list.json()["total"] == 1

    r_det = client.get(f"/api/v1/hr/certificate-records/{rec_id}")
    assert r_det.status_code == 200, r_det.content

    timeout_transport, _ = _make_feishu_transport(send_mode="timeout")
    hr_services.process_certificate_record_delivery(rec_id, actor=hr, transport=timeout_transport)

    r_query = client.post(
        f"/api/v1/hr/certificate-records/{rec_id}/query-delivery",
        data=json.dumps({"resolved_status": "FAILED", "note": "确认未达"}),
        content_type="application/json",
    )
    assert r_query.status_code == 200, r_query.content
    assert r_query.json()["status"] == "FAILED"

    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_retry",
        lambda rid, aid: None,
    )
    r_retry = client.post(f"/api/v1/hr/certificate-records/{rec_id}/retry-delivery")
    assert r_retry.status_code == 200, r_retry.content
    assert r_retry.json()["status"] == "QUEUED"

    # 6. Resignation trigger early-return (must serialize deduplicated=False with 200!)
    r_resign = client.post(
        "/api/v1/hr/certificate-records/resignation-trigger",
        data=json.dumps({"person_id": emp1.pk}),
        content_type="application/json",
    )
    assert r_resign.status_code == 200, r_resign.content
    assert r_resign.json()["triggered"] is False
    assert r_resign.json()["deduplicated"] is False

    # 7. School document create -> seal -> download (with CSP header)
    r_sd = client.post(
        "/api/v1/hr/school-documents",
        data={
            "person_id": emp2.pk,
            "doc_type": "INTERNSHIP_APPRAISAL",
            "file": _upload("sd.pdf", _make_minimal_pdf(1), "application/pdf"),
        },
    )
    assert r_sd.status_code == 200, r_sd.content
    sd_id = r_sd.json()["id"]

    r_seal = client.post(
        f"/api/v1/hr/school-documents/{sd_id}/seal",
        data={"seal_status": "PENDING_APPROVAL", "seal_requested": "false"},
    )
    assert r_seal.status_code == 200, r_seal.content
    assert r_seal.json()["seal_requested"] is True

    r_dl = client.get(f"/api/v1/hr/school-documents/{sd_id}/file?kind=original")
    assert r_dl.status_code == 200
    assert r_dl["Content-Security-Policy"] == "sandbox; default-src 'none'"

    # Also verify NEEDS_REVIEW record with company_id=None serializes cleanly on HTTP list!
    CertificateRecord.objects.create(
        person=emp2,
        certificate_type="全职离职证明",
        company_id=None,
        issue_date=None,
        status=CertificateRecord.Status.NEEDS_REVIEW,
        skip_or_block_reason="缺少主体",
        created_by=hr,
    )
    r_list2 = client.get("/api/v1/hr/certificate-records")
    assert r_list2.status_code == 200, r_list2.content
    assert any(
        it["company_id"] is None and it["issue_date"] is None for it in r_list2.json()["items"]
    )
    assert client.get(f"/api/v1/hr/certificate-batches/{batch_id}").status_code == 200


# ---------------------------------------------------------------------------
# 9. P0-2 LEGACY Capabilities + P0-3 Salary Cert Gate + P0-4 Dept Batch Isolation
# ---------------------------------------------------------------------------


def test_legacy_capabilities_salary_gate_and_dept_batch_trimming(monkeypatch, tmp_path, settings):
    w = _setup_world(monkeypatch, tmp_path, settings)
    # 恢复生产组织树单公司不变量，使 scope="department" 相对部门范围原生求值
    w["comp_b"].delete()
    hr = w["hr_admin"]
    emp1 = w["emp1"]  # dept_a
    emp2 = w["emp2"]  # dept_b

    # P0-2: LEGACY mode capabilities include all 4 Loop D perms
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    caps_admin = onboarding_page_capabilities(hr)
    for code in (
        "hr.view_certificate_templates",
        "hr.manage_certificate_templates",
        "hr.issue_certificates",
        "hr.manage_school_documents",
    ):
        assert caps_admin[code] is True
    caps_emp = onboarding_page_capabilities(w["emp1_user"])
    assert caps_emp["hr.issue_certificates"] is False
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})

    # Setup salary template + normal template
    bp = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_sal",
        name="薪资底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    sal_tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_sal",
        name="薪资证明模板",
        certificate_type="薪资证明",
        uploaded_file=_upload(
            "s.docx", _make_docx("{{员工姓名}} {{公司名称}} {{实发月薪}} {{开具日期}}")
        ),
        baseplate_id=bp["id"],
    )
    hr_services.update_certificate_template(hr, sal_tpl["template"]["id"], {"status": "PUBLISHED"})

    norm_tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_norm",
        name="在职证明模板",
        certificate_type="在职证明",
        uploaded_file=_upload("n.docx", _make_docx("{{员工姓名}} {{公司名称}} {{开具日期}}")),
        baseplate_id=bp["id"],
    )
    hr_services.update_certificate_template(hr, norm_tpl["template"]["id"], {"status": "PUBLISHED"})

    # Create global HR WITHOUT hr.view_person_salary
    no_sal_hr = User.objects.create_user(username="no_sal_hr", password="x", is_active=True)
    LoginGrant.objects.create(
        user=no_sal_hr,
        tenant_key="tenant_hr_test",
        employee_no="HR_NS",
        display_name="无薪资权HR",
    )
    FeishuIdentity.objects.create(
        user=no_sal_hr,
        app_id="cli_hr_test",
        tenant_key="tenant_hr_test",
        open_id="ou_no_sal_hr",
        employee_no="HR_NS",
    )
    no_sal_p = Person.objects.create(
        employee_no="HR_NS",
        name="无薪资权HR",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=w["comp_a"],
        organization=w["dept_a"],
        position=w["pos_eng"],
    )
    UserPersonLink.objects.create(user=no_sal_hr, person=no_sal_p, created_by=hr)
    EmploymentAssignment.objects.create(
        person=no_sal_p,
        company=w["comp_a"],
        organization=w["dept_a"],
        position=w["pos_eng"],
        effective_from=date(2025, 1, 1),
        status="ACTIVE",
    )
    for code in ("hr.view_people", "hr.issue_certificates"):
        grant_operation(no_sal_p, code, scope="all")

    # HR without hr.view_person_salary is blocked from creating salary cert app or preflighting
    with pytest.raises(PermissionDenied):
        hr_services.create_certificate_application(
            no_sal_hr,
            {
                "person_id": emp1.pk,
                "certificate_type": "薪资证明",
                "source_channel": "HR_MANUAL_EVIDENCE",
                "application_no": "SAL-DENY-1",
            },
        )
    with pytest.raises(PermissionDenied):
        hr_services.preflight_certificate_batch(
            no_sal_hr,
            {"template_id": sal_tpl["template"]["id"], "items": [{"person_id": emp1.pk}]},
        )

    # Admin issues salary cert for emp1 -> SENT
    sal_app = hr_services.create_certificate_application(
        hr,
        {
            "person_id": emp1.pk,
            "certificate_type": "薪资证明",
            "source_channel": "HR_MANUAL_EVIDENCE",
            "application_no": "SAL-OK-1",
        },
    )
    sal_items = [
        {
            "item_key": f"person:{emp1.pk}",
            "person_id": emp1.pk,
            "application_id": sal_app["id"],
            "field_overrides": {"实发月薪": "15000"},
        }
    ]
    _, _, fp_s, sp_s, _, tok_s = hr_services.preview_certificate_batch_pdf(
        hr, {"template_id": sal_tpl["template"]["id"], "items": sal_items}
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda rids: None,
    )
    sal_batch = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": sal_tpl["template"]["id"],
            "idempotency_key": "batch-sal-1",
            "preview_fingerprint": fp_s,
            "preview_token": tok_s,
            "sample_person_id": sp_s,
            "items": sal_items,
        },
    )
    sal_rec_id = sal_batch["records"][0]["id"]
    ok_transport, _ = _make_feishu_transport(send_mode="ok")
    hr_services.process_certificate_record_delivery(sal_rec_id, actor=hr, transport=ok_transport)

    # no_sal_hr CANNOT view salary batch, record detail, PDF, or list it
    with pytest.raises(PermissionDenied):
        hr_services.get_certificate_batch_detail(no_sal_hr, sal_batch["id"])
    with pytest.raises(PermissionDenied):
        hr_services.get_certificate_record_detail(no_sal_hr, sal_rec_id)
    with pytest.raises(PermissionDenied):
        hr_services.download_certificate_record_pdf(no_sal_hr, sal_rec_id)
    assert hr_services.list_certificate_records(no_sal_hr)["total"] == 0
    assert hr_services.list_certificate_applications(no_sal_hr)["total"] == 0

    # Meanwhile emp1 self CAN view & download own SENT salary certificate!
    assert hr_services.list_certificate_records(w["emp1_user"])["total"] == 1
    assert (
        hr_services.download_certificate_record_pdf(w["emp1_user"], sal_rec_id)["Content-Type"]
        == "application/pdf"
    )

    # P0-4: Dept HR (dept_a only) batch detail 403 & summary trimming
    dept_hr = User.objects.create_user(username="dept_a_batch_hr", password="x", is_active=True)
    LoginGrant.objects.create(
        user=dept_hr,
        tenant_key="tenant_hr_test",
        employee_no="HR_DBATCH",
        display_name="部门A人事",
    )
    FeishuIdentity.objects.create(
        user=dept_hr,
        app_id="cli_hr_test",
        tenant_key="tenant_hr_test",
        open_id="ou_dept_batch_hr",
        employee_no="HR_DBATCH",
    )
    dept_hr_p = Person.objects.create(
        employee_no="HR_DBATCH",
        name="部门A人事",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=w["comp_a"],
        organization=w["dept_a"],
        position=w["pos_eng"],
    )
    UserPersonLink.objects.create(user=dept_hr, person=dept_hr_p, created_by=hr)
    EmploymentAssignment.objects.create(
        person=dept_hr_p,
        company=w["comp_a"],
        organization=w["dept_a"],
        position=w["pos_eng"],
        effective_from=date(2025, 1, 1),
        is_primary=True,
        status="ACTIVE",
    )
    grant_operation(dept_hr_p, "hr.view_people", scope="department")
    grant_operation(dept_hr_p, "hr.issue_certificates", scope="all")

    # Batch containing ONLY emp2 (dept_b) -> dept_a HR gets 403!
    app_e2 = hr_services.create_certificate_application(
        hr,
        {
            "person_id": emp2.pk,
            "certificate_type": "在职证明",
            "source_channel": "HR_MANUAL_EVIDENCE",
            "application_no": "DEPTB-APP-1",
        },
    )
    b2_items = [
        {
            "item_key": f"person:{emp2.pk}",
            "person_id": emp2.pk,
            "application_id": app_e2["id"],
            "issue_date": "2025-10-01",
        }
    ]
    _, _, fp_b2, sp_b2, _, tok_b2 = hr_services.preview_certificate_batch_pdf(
        hr, {"template_id": norm_tpl["template"]["id"], "items": b2_items}
    )
    batch_b_only = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": norm_tpl["template"]["id"],
            "idempotency_key": "batch-deptb-only",
            "preview_fingerprint": fp_b2,
            "preview_token": tok_b2,
            "sample_person_id": sp_b2,
            "items": b2_items,
        },
    )
    with pytest.raises(PermissionDenied):
        hr_services.get_certificate_batch_detail(dept_hr, batch_b_only["id"])

    # Mixed batch (emp1 in dept_a + emp2 in dept_b) -> dept_a HR sees ONLY emp1 & trimmed summary
    app_e1 = hr_services.create_certificate_application(
        hr,
        {
            "person_id": emp1.pk,
            "certificate_type": "在职证明",
            "source_channel": "HR_MANUAL_EVIDENCE",
            "application_no": "DEPTA-APP-1",
        },
    )
    app_e2_b = hr_services.create_certificate_application(
        hr,
        {
            "person_id": emp2.pk,
            "certificate_type": "在职证明",
            "source_channel": "HR_MANUAL_EVIDENCE",
            "application_no": "DEPTB-APP-2",
        },
    )
    mixed_items = [
        {"item_key": f"person:{emp1.pk}", "person_id": emp1.pk, "application_id": app_e1["id"]},
        {
            "item_key": f"person:{emp2.pk}",
            "person_id": emp2.pk,
            "application_id": app_e2_b["id"],
            "issue_date": "2025-10-01",
            "skip": True,
            "skip_reason": "部门B跳过机密原因",
        },
    ]
    _, _, fp_m, sp_m, _, tok_m = hr_services.preview_certificate_batch_pdf(
        hr, {"template_id": norm_tpl["template"]["id"], "items": mixed_items}
    )
    mixed_batch = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": norm_tpl["template"]["id"],
            "idempotency_key": "batch-mixed-1",
            "preview_fingerprint": fp_m,
            "preview_token": tok_m,
            "sample_person_id": sp_m,
            "items": mixed_items,
        },
    )
    scoped_detail = hr_services.get_certificate_batch_detail(dept_hr, mixed_batch["id"])
    assert scoped_detail["total_count"] == 1
    assert scoped_detail["skipped_count"] == 0
    assert len(scoped_detail["records"]) == 1
    assert scoped_detail["records"][0]["person_id"] == emp1.pk
    assert scoped_detail["confirmed_scope_summary"]["skipped_items"] == []
    assert str(emp2.pk) not in scoped_detail["confirmed_scope_summary"]["recipient_hashes"]


# ---------------------------------------------------------------------------
# 10. P0-5 Crash Redelivery Guard, Partial Text Failure, Rehire Guard, P1 Hardening
# ---------------------------------------------------------------------------


def test_worker_crash_redelivery_partial_text_rehire_and_p1_hardening(
    monkeypatch, tmp_path, settings
):
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]

    # Transparent RGBA PNG baseplate compositing (white background, no black box)
    rgba_img = Image.new("RGBA", (300, 400), color=(255, 0, 0, 0))
    rgba_buf = io.BytesIO()
    rgba_img.save(rgba_buf, format="PNG")
    bp_rgba = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_rgba",
        name="透明PNG底板",
        uploaded_file=_upload("rgba.png", rgba_buf.getvalue(), "image/png"),
        approve_immediately=True,
    )

    # Unconfirmed typo placeholder {{月新}} blocked on publish; valid update creates immutable v2
    tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_typo_test",
        name="测试模板",
        certificate_type="在职证明",
        uploaded_file=_upload(
            "t.docx", _make_docx("{{员工姓名}} {{公司名称}} {{月新}} {{开具日期}}")
        ),
        baseplate_id=bp_rgba["id"],
    )
    tpl_id = tpl["template"]["id"]
    with pytest.raises(HttpError) as typo_err:
        hr_services.update_certificate_template(hr, tpl_id, {"status": "PUBLISHED"})
    assert typo_err.value.status_code == 422

    # Confirm mapping -> publish v1 -> edit field_mappings on published template -> immutable v2!
    v1_pub = hr_services.update_certificate_template(
        hr,
        tpl_id,
        {
            "status": "PUBLISHED",
            "field_mappings": [
                {"var": "员工姓名", "source": "system", "required": True},
                {"var": "公司名称", "source": "system", "required": True},
                {"var": "开具日期", "source": "computed", "required": True},
                {"var": "月新", "source": "manual", "required": False, "default_value": "面议"},
            ],
        },
    )
    assert v1_pub["template"]["current_version_no"] == 1
    v2_upd = hr_services.update_certificate_template(
        hr,
        tpl_id,
        {
            "field_mappings": [
                {"var": "员工姓名", "source": "system", "required": True},
                {"var": "公司名称", "source": "system", "required": True},
                {"var": "开具日期", "source": "computed", "required": True},
                {"var": "月新", "source": "manual", "required": False, "default_value": "保密"},
            ],
        },
    )
    assert v2_upd["template"]["current_version_no"] == 2
    assert len(v2_upd["versions"]) == 2

    # Approval readonly lock + application anti-reuse + partial text failure stays SENT
    sync_app = CertificateApplication.objects.create(
        person=emp1,
        certificate_type="在职证明",
        source_channel=CertificateApplication.SourceChannel.APPROVAL_SYNC,
        approval_status=CertificateApplication.ApprovalStatus.APPROVED,
        application_no="SYNC-RO-001",
        is_approval_readonly=True,
        application_fields={"月新": "审批锁死值"},
        created_by=hr,
    )
    pre_ro = hr_services.preflight_certificate_batch(
        hr,
        {
            "template_id": tpl_id,
            "items": [
                {
                    "person_id": emp1.pk,
                    "application_id": sync_app.pk,
                    "field_overrides": {"月新": "篡改值"},
                }
            ],
        },
    )
    assert pre_ro["blocked_count"] == 1
    assert any("审批同步只读字段" in b for b in pre_ro["items"][0]["blockers"])

    items_clean = [
        {"item_key": f"person:{emp1.pk}", "person_id": emp1.pk, "application_id": sync_app.pk}
    ]
    _, _, fp, sp, _, tok = hr_services.preview_certificate_batch_pdf(
        hr, {"template_id": tpl_id, "items": items_clean}
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch._enqueue_certificate_deliveries",
        lambda rids: None,
    )
    b1 = hr_services.dispatch_certificate_batch(
        hr,
        {
            "template_id": tpl_id,
            "idempotency_key": "batch-partial-text-1",
            "preview_fingerprint": fp,
            "preview_token": tok,
            "sample_person_id": sp,
            "items": items_clean,
        },
    )
    rec_id = b1["records"][0]["id"]

    # Reusing occupied application in preflight is blocked!
    pre_reuse = hr_services.preflight_certificate_batch(
        hr,
        {"template_id": tpl_id, "items": [{"person_id": emp1.pk, "application_id": sync_app.pk}]},
    )
    assert pre_reuse["blocked_count"] == 1
    assert any("禁止重复使用" in b for b in pre_reuse["items"][0]["blockers"])

    # PDF succeeds (om_file_001), reminder text fails -> MUST stay SENT (no duplicate PDF!)
    partial_transport, _ = _make_feishu_transport(send_mode="text_fail_after_file")
    hr_services.process_certificate_record_delivery(rec_id, actor=hr, transport=partial_transport)
    rec_after = hr_services.get_certificate_record_detail(hr, rec_id)
    assert rec_after["status"] == "SENT"
    assert rec_after["latest_message_id"] == "om_file_001"
    assert rec_after["can_retry"] is False

    # Worker render errors preserve their structured ContractRenderError code.
    render_error_rec = CertificateRecord.objects.create(
        person=emp1,
        certificate_type="在职证明",
        company=w["comp_a"],
        template_version_id=v2_upd["versions"][0]["id"],
        baseplate_id=bp_rgba["id"],
        issue_date=date(2026, 12, 22),
        rendered_fields_snapshot={},
        status=CertificateRecord.Status.QUEUED,
        created_by=hr,
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch.render_docx_bytes",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            __import__(
                "modules.hr.use_cases.contract_docx_render",
                fromlist=["ContractRenderError"],
            ).ContractRenderError("DOCX_RENDER_FAILED", "模板渲染失败")
        ),
    )
    # Worker crash redelivery with SENDING attempt -> RESULT_PENDING with 0 HTTP calls!
    rec_crash = CertificateRecord.objects.create(
        person=emp1,
        certificate_type="在职证明",
        company=w["comp_a"],
        template_version_id=v2_upd["versions"][0]["id"],
        baseplate_id=bp_rgba["id"],
        issue_date=date(2026, 12, 21),
        status=CertificateRecord.Status.SENDING,
        created_by=hr,
    )
    CertificateDeliveryAttempt.objects.create(
        record=rec_crash,
        attempt_no=1,
        recipient_person_id=emp1.pk,
        verified_feishu_app_id="cli_hr_test",
        verified_receive_id_type="user_id",
        verified_receive_id="u_emp1_hr",
        verified_receive_id_masked="u_em***hr",
        pdf_sha256="deadbeef",
        delivery_key="crash-key-1",
        status=CertificateDeliveryAttempt.Status.SENDING,
        created_by=hr,
    )
    ok_transport, calls = _make_feishu_transport(send_mode="ok")
    render_res = hr_services.process_certificate_record_delivery(
        render_error_rec.pk,
        actor=hr,
        transport=ok_transport,
    )
    assert render_res["status"] == "needs_review"
    assert render_res["error_code"] == "DOCX_RENDER_FAILED"
    render_error_rec.refresh_from_db()
    assert "模板渲染失败" in render_error_rec.skip_or_block_reason

    res_crash = hr_services.process_certificate_record_delivery(
        rec_crash.pk, actor=hr, transport=ok_transport
    )
    assert res_crash["status"] == "result_pending"
    assert res_crash["error_code"] == "WORKER_REDELIVERED_UNCONFIRMED"
    assert len(calls) == 0
    rec_crash.refresh_from_db()
    assert rec_crash.status == CertificateRecord.Status.RESULT_PENDING

    # Rehire guard: old signed resignation confirmation from previous cycle MUST NOT trigger!
    emp1.hire_date = date(2026, 6, 1)
    emp1.save(update_fields=["hire_date"])
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "fadada_word_pdf",
            "person_id": emp1.pk,
            "company_id": w["comp_a"].pk,
            "contract_category": "RESIGNATION_CONFIRMATION",
            "contract_type": "离职确认单",
            "contract_number": "OLD-RESIGN-2025",
            "state": "signed",
            "signed_at": "2025-01-10T10:00:00+08:00",
        },
    )
    chg_re = PersonnelChange.objects.create(
        person=emp1, change_type="RESIGNATION", status="APPLIED", effective_at=timezone.now()
    )
    res_re = Resignation.objects.create(
        person=emp1, change=chg_re, status="APPLIED", last_working_date=date(2026, 12, 20)
    )
    rehire_eval = hr_services.evaluate_resignation_certificate_readiness(
        emp1.pk, resignation_id=res_re.pk
    )
    assert rehire_eval["triggered"] is False
    assert rehire_eval["deduplicated"] is False

    # R2 P2: Duplicate retry_of_attempt_id is skipped cleanly even if record is QUEUED
    rec_dup_retry = CertificateRecord.objects.create(
        person=emp1,
        certificate_type="在职证明",
        company=w["comp_a"],
        template_version_id=v2_upd["versions"][0]["id"],
        baseplate_id=bp_rgba["id"],
        issue_date=date(2026, 12, 21),
        pdf_file_path=rec_after["pdf_sha256"]
        and CertificateRecord.objects.get(pk=rec_id).pdf_file_path,
        pdf_sha256=rec_after["pdf_sha256"],
        status=CertificateRecord.Status.QUEUED,
        created_by=hr,
    )
    orig_failed_att = CertificateDeliveryAttempt.objects.create(
        record=rec_dup_retry,
        attempt_no=1,
        recipient_person_id=emp1.pk,
        verified_feishu_app_id="cli_hr_test",
        verified_receive_id_type="user_id",
        verified_receive_id="u_emp1_hr",
        verified_receive_id_masked="u_em***hr",
        pdf_sha256=rec_after["pdf_sha256"],
        delivery_key="dup-retry-k1",
        status=CertificateDeliveryAttempt.Status.FAILED,
        created_by=hr,
    )
    CertificateDeliveryAttempt.objects.create(
        record=rec_dup_retry,
        attempt_no=2,
        retry_of_attempt=orig_failed_att,
        recipient_person_id=emp1.pk,
        verified_feishu_app_id="cli_hr_test",
        verified_receive_id_type="user_id",
        verified_receive_id="u_emp1_hr",
        verified_receive_id_masked="u_em***hr",
        pdf_sha256=rec_after["pdf_sha256"],
        delivery_key="dup-retry-k2",
        status=CertificateDeliveryAttempt.Status.FAILED,
        created_by=hr,
    )
    ok_transport2, calls2 = _make_feishu_transport(send_mode="ok")
    dup_res = hr_services.process_certificate_record_delivery(
        rec_dup_retry.pk,
        actor=hr,
        retry_of_attempt_id=orig_failed_att.pk,
        transport=ok_transport2,
    )
    assert dup_res["status"] == "skipped"
    assert dup_res["error_code"] == "RETRY_ALREADY_EXECUTED"
    assert len(calls2) == 0

    # R2 P2: CLI preview download carries CSP + X-Content-Type-Options: nosniff
    cli_prev = hr_services.cli_download_command(
        hr,
        "hr.certificate-templates.versions.preview-pdf",
        {"template_id": tpl_id, "version_id": v2_upd["versions"][0]["id"]},
    )
    assert cli_prev["Content-Security-Policy"] == "sandbox; default-src 'none'"
    assert cli_prev["X-Content-Type-Options"] == "nosniff"
    assert cli_prev["X-MMOS-Baseplate-Applied"] in {"true", "false"}


def test_certificate_baseplate_and_template_auto_generate_code_when_blank(
    client, monkeypatch, tmp_path, settings
):
    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    client.force_login(hr)
    session = client.session
    session["iam_identity_id"] = w["hr_admin_identity"].pk
    session["iam_auth_version"] = hr.auth_version
    session.save()

    r_bp = client.post(
        "/api/v1/hr/certificate-baseplates",
        data={
            "company_id": w["comp_a"].pk,
            "name": "自动编号底板",
            "auto_approve": "true",
            "file": _upload("bp_auto.pdf", _make_minimal_pdf(1), "application/pdf"),
        },
    )
    assert r_bp.status_code == 200, r_bp.content
    assert r_bp.json()["code"].startswith("bp_")

    r_tpl = client.post(
        "/api/v1/hr/certificate-templates",
        data={
            "company_id": w["comp_a"].pk,
            "name": "自动编号在职证明",
            "certificate_type": "在职证明",
            "baseplate_id": r_bp.json()["id"],
            "file": _upload("tpl_auto.docx", _make_docx("{{员工姓名}} {{公司名称}} {{开具日期}}")),
        },
    )
    assert r_tpl.status_code == 200, r_tpl.content
    assert r_tpl.json()["template"]["code"].startswith("cert_")

    # Invalid non-empty code still rejected with 422
    r_bad = client.post(
        "/api/v1/hr/certificate-baseplates",
        data={
            "company_id": w["comp_a"].pk,
            "code": "!",
            "name": "非法底板编码",
            "file": _upload("bp_bad.pdf", _make_minimal_pdf(1), "application/pdf"),
        },
    )
    assert r_bad.status_code == 422


def test_p0_compose_media_volume_and_libreoffice_writable_env(monkeypatch, tmp_path):
    import subprocess
    from pathlib import Path

    from modules.hr.use_cases import contract_docx_render

    compose_path = Path(__file__).resolve().parents[3] / "deploy" / "compose" / "compose.yaml"
    compose_text = compose_path.read_text(encoding="utf-8")
    assert compose_text.count("django-media:/app/media") >= 3
    assert "django-media:" in compose_text
    assert "chown -R 65534:65534 /app/media" in compose_text

    captured_env: dict[str, str] = {}

    class FakeProc:
        returncode = 0
        pid = 12345

        def __init__(self, cmd, **kwargs):
            captured_env.update(kwargs.get("env") or {})
            outdir = Path(cmd[cmd.index("--outdir") + 1])
            (outdir / "contract.pdf").write_bytes(_make_minimal_pdf(1))

        def communicate(self, timeout=None):
            return b"", b""

    monkeypatch.setattr(contract_docx_render.shutil, "which", lambda name: "/usr/bin/soffice")
    monkeypatch.setattr(subprocess, "Popen", FakeProc)
    pdf_bytes = contract_docx_render._run_libreoffice_convert(b"PK\x03\x04fake")
    assert pdf_bytes.startswith(b"%PDF")
    assert captured_env["HOME"]
    assert captured_env["XDG_CONFIG_HOME"].startswith(captured_env["HOME"])
    assert captured_env["XDG_CACHE_HOME"].startswith(captured_env["HOME"])


def test_p1_be1_tos_storage_errors_and_baseplate_path_validation(monkeypatch, tmp_path, settings):
    from ninja.errors import HttpError
    from tos.exceptions import TosClientError, TosServerError

    from modules.hr.models import CertificateBaseplate, CertificateRecord
    from modules.hr.use_cases import (
        certificate_dispatch,
        certificate_templates,
        contract_docx_render,
    )

    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp = w["emp1"]

    # 1) P2 #10: invalid custom source copy removes "(manual)"
    docx_bytes = _make_docx("在职证明：{{员工姓名}}，{{自定义未声明}}")
    insp = contract_docx_render.inspect_certificate_docx(
        docx_bytes,
        "cert.docx",
        field_mappings=[{"var": "自定义未声明", "source": "system"}],
    )
    assert insp.errors
    assert "（manual）" not in insp.errors[0]
    assert "仅允许设为发送前人工填写：" in insp.errors[0]

    # Setup template + approved baseplate
    bp_data = certificate_templates.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        name="TOS异常测试底板",
        uploaded_file=_upload("bp_tos.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl_detail = certificate_templates.create_certificate_template(
        hr,
        name="TOS异常测试模板",
        company_id=w["comp_a"].pk,
        certificate_type="在职证明",
        uploaded_file=_upload("tpl_tos.docx", _make_docx("兹证明 {{员工姓名}} 在职。")),
        baseplate_id=bp_data["id"],
    )
    tpl_id = tpl_detail["template"]["id"]
    ver_id = tpl_detail["versions"][0]["id"]

    # 2) TosClientError on preview returns 404/422 instead of 500
    orig_tpl_storage = certificate_templates.default_storage

    class _FailOpenStorage:
        def __init__(self, exc):
            self._exc = exc

        def open(self, *args, **kwargs):
            raise self._exc

    monkeypatch.setattr(
        certificate_templates, "default_storage", _FailOpenStorage(TosClientError("tos timeout"))
    )
    with pytest.raises(HttpError) as exc_preview:
        certificate_templates.preview_certificate_template_version_pdf(
            hr, tpl_id, ver_id, converter=_fake_converter
        )
    assert exc_preview.value.status_code == 404

    # 3) TosServerError during process_certificate_record marks NEEDS_REVIEW (never stuck in QUEUED)
    rec = CertificateRecord.objects.create(
        person=emp,
        company=w["comp_a"],
        template_version_id=ver_id,
        baseplate_id=bp_data["id"],
        certificate_type="在职证明",
        status=CertificateRecord.Status.QUEUED,
        rendered_fields_snapshot={"员工姓名": emp.name},
        created_by=hr,
    )
    monkeypatch.setattr(
        "modules.integration.services.verify_unique_active_hr_feishu_recipient",
        lambda *a, **kw: {
            "ok": True,
            "app_id": "cli_hr",
            "receive_id_type": "open_id",
            "receive_id": "ou_emp1",
        },
    )
    from types import SimpleNamespace

    monkeypatch.setattr(
        certificate_dispatch,
        "default_storage",
        _FailOpenStorage(
            TosServerError(
                SimpleNamespace(request_id="req-tos-500", status=500, headers={}),
                "tos down",
                "InternalError",
                "host-1",
                "/cert/tpl.docx",
            )
        ),
    )
    result = certificate_dispatch.process_certificate_record_delivery(
        rec.pk, converter=_fake_converter
    )
    assert result["status"] == "needs_review"
    assert result["error_code"] == "TEMPLATE_READ_FAILED"
    rec.refresh_from_db()
    assert rec.status == CertificateRecord.Status.NEEDS_REVIEW
    assert "证明模板 Word 底稿读取失败" in rec.skip_or_block_reason

    # 4) P2 #11: Invalid baseplate file_path blocked by _CERT_BASEPLATE_PATH_RE
    monkeypatch.setattr(certificate_templates, "default_storage", orig_tpl_storage)
    CertificateBaseplate.objects.filter(pk=bp_data["id"]).update(file_path="../etc/passwd")
    with pytest.raises(HttpError) as exc_bp_path:
        certificate_templates.preview_certificate_template_version_pdf(
            hr, tpl_id, ver_id, converter=_fake_converter
        )
    assert exc_bp_path.value.status_code == 422
    assert "路径无效" in exc_bp_path.value.message


@pytest.mark.django_db
def test_tos_storage_errors_degraded_in_school_docs_and_onboarding_access(
    monkeypatch, tmp_path, settings
):
    from types import SimpleNamespace

    from ninja.errors import HttpError
    from tos.exceptions import TosClientError, TosServerError

    from modules.hr.models import SchoolDocumentRecord
    from modules.hr.use_cases import onboarding_access, school_documents

    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp = w["emp1"]

    # 1) onboarding_access.material_attachment_exists degrades TosClientError -> False
    class _FailExistsStorage:
        def exists(self, *_a, **_kw):
            raise TosClientError("tos network error")

    monkeypatch.setattr(onboarding_access, "default_storage", _FailExistsStorage())
    fake_intake = SimpleNamespace(
        pk=7,
        attachment_paths={"identity_file": f"hr/onboarding-materials/7/{'a' * 32}.pdf"},
    )
    assert onboarding_access.material_attachment_exists(fake_intake, "identity_file") is False

    # 2) school_documents.download_school_document_file degrades TosServerError -> HttpError(404)
    doc = SchoolDocumentRecord.objects.create(
        person=emp,
        company=w["comp_a"],
        doc_type=SchoolDocumentRecord.DocType.INTERNSHIP_APPRAISAL,
        original_file_path=f"hr/school-documents/{emp.pk}/orig_abc123_def456.pdf",
        original_file_name="appraisal.pdf",
        uploaded_by=hr,
    )

    class _FailOpenStorage:
        def open(self, *_a, **_kw):
            raise TosServerError(
                SimpleNamespace(request_id="req-school-500", status=500, headers={}),
                "tos down",
                "InternalError",
                "host-1",
                doc.original_file_path,
            )

    monkeypatch.setattr(school_documents, "default_storage", _FailOpenStorage())
    with pytest.raises(HttpError) as exc_dl:
        school_documents.download_school_document_file(hr, doc.pk, kind="original")
    assert exc_dl.value.status_code == 404
    assert "暂不可用" in exc_dl.value.message


@pytest.mark.django_db
def test_c31_09_certificate_delivery_actor_none_real_audit_and_unexpected_exception_guard(
    monkeypatch, tmp_path, settings
):
    """C31-09: process_certificate_record_delivery(actor=None) passes real audit on all paths
    and never leaves a record stuck in SENDING on unexpected Step 4 or Step 5 audit failures.
    """
    from modules.audit.models import BusinessOperation
    from modules.hr.use_cases import certificate_dispatch
    from modules.integration import services as integration_services

    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]

    bp = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_c31_09",
        name="C31-09底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_c31_09",
        name="C31-09在职证明",
        certificate_type="在职证明",
        uploaded_file=_upload("cert.docx", _make_docx("证明 {{员工姓名}} 在 {{公司名称}} 工作")),
        baseplate_id=bp["id"],
    )
    tpl_id = tpl["template"]["id"]
    ver_id = tpl["versions"][0]["id"]
    hr_services.update_certificate_template(hr, tpl_id, {"status": "PUBLISHED"})

    def _make_queued_record(tag: str) -> CertificateRecord:
        return CertificateRecord.objects.create(
            person=emp1,
            company=w["comp_a"],
            certificate_type="在职证明",
            template_version_id=ver_id,
            baseplate_id=bp["id"],
            status=CertificateRecord.Status.QUEUED,
            rendered_fields_snapshot={
                "员工姓名": emp1.name,
                "公司名称": w["comp_a"].organization_name,
            },
            created_by=hr,
        )

    def _fake_converter(_docx_bytes, **_kw):
        return _make_minimal_pdf(1), 1, (595.0, 842.0)

    # 1) SENT path with actor=None and real audit_services.record_business_operation
    rec_sent = _make_queued_record("sent")
    monkeypatch.setattr(
        integration_services,
        "deliver_certificate_pdf_via_feishu_bot",
        lambda **_kw: {
            "file_key": "fk_sent_1",
            "text_message_id": "tm_sent_1",
            "message_id": "om_sent_1",
        },
    )
    res_sent = certificate_dispatch.process_certificate_record_delivery(
        rec_sent.pk, actor=None, converter=_fake_converter
    )
    assert res_sent["status"] == CertificateRecord.Status.SENT
    rec_sent.refresh_from_db()
    assert rec_sent.status == CertificateRecord.Status.SENT
    assert rec_sent.latest_message_id == "om_sent_1"
    assert BusinessOperation.objects.filter(
        actor__isnull=True,
        action="certificate_record.delivered",
        object_type="certificate_record",
        object_id=str(rec_sent.pk),
    ).exists()

    # 2) FAILED path (explicit FeishuError) with actor=None and real audit
    rec_fail = _make_queued_record("fail")

    def _raise_feishu_error(**_kw):
        raise integration_services.FeishuError("bot_send_rejected")

    monkeypatch.setattr(
        integration_services, "deliver_certificate_pdf_via_feishu_bot", _raise_feishu_error
    )
    res_fail = certificate_dispatch.process_certificate_record_delivery(
        rec_fail.pk, actor=None, converter=_fake_converter
    )
    assert res_fail["status"] == CertificateRecord.Status.FAILED
    rec_fail.refresh_from_db()
    assert rec_fail.status == CertificateRecord.Status.FAILED
    assert BusinessOperation.objects.filter(
        actor__isnull=True,
        action="certificate_record.delivery_failed",
        object_type="certificate_record",
        object_id=str(rec_fail.pk),
    ).exists()

    # 3) RESULT_PENDING path (MessageDeliveryUnconfirmed) with actor=None and real audit
    rec_pending = _make_queued_record("pending")

    def _raise_unconfirmed(**_kw):
        raise integration_services.MessageDeliveryUnconfirmed("bot_timeout")

    monkeypatch.setattr(
        integration_services, "deliver_certificate_pdf_via_feishu_bot", _raise_unconfirmed
    )
    res_pending = certificate_dispatch.process_certificate_record_delivery(
        rec_pending.pk, actor=None, converter=_fake_converter
    )
    assert res_pending["status"] == CertificateRecord.Status.RESULT_PENDING
    rec_pending.refresh_from_db()
    assert rec_pending.status == CertificateRecord.Status.RESULT_PENDING
    assert BusinessOperation.objects.filter(
        actor__isnull=True,
        action="certificate_record.delivery_result_pending",
        object_type="certificate_record",
        object_id=str(rec_pending.pk),
    ).exists()

    # 4) Step 4 unexpected RuntimeError -> MUST land in RESULT_PENDING, NEVER stuck in SENDING
    rec_unexp = _make_queued_record("unexpected")

    def _raise_unexpected(**_kw):
        raise RuntimeError("unexpected socket reset with secret-token")

    monkeypatch.setattr(
        integration_services, "deliver_certificate_pdf_via_feishu_bot", _raise_unexpected
    )
    res_unexp = certificate_dispatch.process_certificate_record_delivery(
        rec_unexp.pk, actor=None, converter=_fake_converter
    )
    assert res_unexp["status"] == CertificateRecord.Status.RESULT_PENDING
    assert res_unexp["error_code"] == "bot_delivery_unexpected_error"
    rec_unexp.refresh_from_db()
    assert rec_unexp.status == CertificateRecord.Status.RESULT_PENDING
    assert rec_unexp.status != CertificateRecord.Status.SENDING
    assert "secret-token" not in rec_unexp.skip_or_block_reason
    att_unexp = (
        CertificateDeliveryAttempt.objects.filter(record=rec_unexp).order_by("-attempt_no").first()
    )
    assert att_unexp is not None
    assert att_unexp.status == CertificateDeliveryAttempt.Status.RESULT_PENDING
    assert att_unexp.error_code == "bot_delivery_unexpected_error"
    assert BusinessOperation.objects.filter(
        actor__isnull=True,
        action="certificate_record.delivery_result_pending",
        object_type="certificate_record",
        object_id=str(rec_unexp.pk),
    ).exists()

    # 5) Step 5 secondary audit exception must NOT roll back committed SENT state to SENDING
    rec_audit_fail = _make_queued_record("audit_fail")
    monkeypatch.setattr(
        integration_services,
        "deliver_certificate_pdf_via_feishu_bot",
        lambda **_kw: {
            "file_key": "fk_sent_2",
            "text_message_id": "tm_sent_2",
            "message_id": "om_sent_2",
        },
    )
    monkeypatch.setattr(
        certificate_dispatch.audit_services,
        "record_business_operation",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("secondary audit error")),
    )
    res_af = certificate_dispatch.process_certificate_record_delivery(
        rec_audit_fail.pk, actor=None, converter=_fake_converter
    )
    assert res_af["status"] == CertificateRecord.Status.SENT
    rec_audit_fail.refresh_from_db()
    assert rec_audit_fail.status == CertificateRecord.Status.SENT
    assert rec_audit_fail.latest_message_id == "om_sent_2"


@pytest.mark.django_db
def test_c31_09_certificate_bot_error_messages_localized_no_raw_code(
    monkeypatch, tmp_path, settings
):
    """C31-09: Feishu bot failure user-facing reason must be localized Chinese without leaking
    raw internal English error codes, while keeping error_code on CertificateDeliveryAttempt.
    """
    from modules.hr.use_cases import certificate_dispatch
    from modules.integration import services as integration_services

    w = _setup_world(monkeypatch, tmp_path, settings)
    hr = w["hr_admin"]
    emp1 = w["emp1"]

    bp = hr_services.create_certificate_baseplate(
        hr,
        company_id=w["comp_a"].pk,
        code="bp_c31_09_i18n",
        name="C31-09中文化底板",
        uploaded_file=_upload("bp.pdf", _make_minimal_pdf(1), "application/pdf"),
        approve_immediately=True,
    )
    tpl = hr_services.create_certificate_template(
        hr,
        company_id=w["comp_a"].pk,
        code="tpl_c31_09_i18n",
        name="C31-09中文化在职证明",
        certificate_type="在职证明",
        uploaded_file=_upload("cert.docx", _make_docx("证明 {{员工姓名}} 在 {{公司名称}} 工作")),
        baseplate_id=bp["id"],
    )
    ver_id = tpl["versions"][0]["id"]
    hr_services.update_certificate_template(hr, tpl["template"]["id"], {"status": "PUBLISHED"})

    def _fake_converter(_docx_bytes, **_kw):
        return _make_minimal_pdf(1), 1, (595.0, 842.0)

    cases = [
        (
            "bot_file_upload_rejected",
            "飞书应用上传文件权限不足（请核对开放平台 im:resource:upload 权限）或文件上传被拒",
        ),
        ("bot_send_rejected", "飞书机器人发送单聊消息被拒"),
        ("bot_token_unavailable", "飞书机器人应用配置或凭据不可用"),
        ("bot_file_too_large", "证明文件校验或大小不合规"),
        ("bot_recipient_invalid", "收件人飞书账号无效或未通过本人核验"),
        ("bot_response_invalid", "飞书消息请求参数或响应格式异常"),
        ("some_unknown_internal_code", "飞书接口拒绝推送"),
    ]

    for raw_code, expected_reason in cases:
        rec = CertificateRecord.objects.create(
            person=emp1,
            company=w["comp_a"],
            certificate_type="在职证明",
            template_version_id=ver_id,
            baseplate_id=bp["id"],
            status=CertificateRecord.Status.QUEUED,
            rendered_fields_snapshot={
                "员工姓名": emp1.name,
                "公司名称": w["comp_a"].organization_name,
            },
            created_by=hr,
        )

        def _raise_code(code=raw_code, **_kw):
            raise integration_services.FeishuError(code)

        monkeypatch.setattr(
            integration_services, "deliver_certificate_pdf_via_feishu_bot", _raise_code
        )
        res = certificate_dispatch.process_certificate_record_delivery(
            rec.pk, actor=None, converter=_fake_converter
        )
        assert res["status"] == CertificateRecord.Status.FAILED
        rec.refresh_from_db()
        expected_msg = (
            f"飞书机器人推送失败：{expected_reason}，核对配置与本人账号一致后可按原文件单条重试"
        )
        assert rec.status == CertificateRecord.Status.FAILED
        assert rec.skip_or_block_reason == expected_msg
        assert raw_code not in rec.skip_or_block_reason
        att = CertificateDeliveryAttempt.objects.filter(record=rec).order_by("-attempt_no").first()
        assert att is not None
        assert att.status == CertificateDeliveryAttempt.Status.FAILED
        assert att.error_code == raw_code
        assert att.error_message == expected_msg
        assert raw_code not in att.error_message
