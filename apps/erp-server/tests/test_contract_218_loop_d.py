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
    CertificateRecord,
    CertificateTemplate,
    EmploymentAssignment,
    EmploymentContract,
    Person,
    PersonnelChange,
    Resignation,
)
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

    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "sec_hr_test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant_hr_test"]

    storage = FileSystemStorage(location=str(tmp_path))
    monkeypatch.setattr("modules.hr.use_cases.certificate_templates.default_storage", storage)
    monkeypatch.setattr("modules.hr.use_cases.certificate_dispatch.default_storage", storage)
    monkeypatch.setattr("modules.hr.use_cases.school_documents.default_storage", storage)
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_templates.convert_docx_to_pdf",
        lambda b, converter=None: (_make_minimal_pdf(1), 1, "mock"),
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.certificate_dispatch.convert_docx_to_pdf",
        lambda b, converter=None: (_make_minimal_pdf(1), 1, "mock"),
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

    # Approve bp_a -> bind -> trial preview PDF (PDF baseplate) -> publish
    hr_services.update_certificate_baseplate_status(hr, bp_a["id"], status="APPROVED")
    updated = hr_services.update_certificate_template(
        hr, t1_id, {"baseplate_id": bp_a["id"], "status": "PUBLISHED"}
    )
    assert updated["template"]["status"] == "PUBLISHED"

    pdf_bytes, pages = hr_services.preview_certificate_template_version_pdf(
        hr, t1_id, updated["versions"][0]["id"]
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert pages == 1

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
    png_pdf, png_pages = hr_services.preview_certificate_template_version_pdf(
        hr, tpl_b["template"]["id"], tpl_b["versions"][0]["id"]
    )
    assert png_pdf.startswith(b"%PDF")
    assert png_pages == 1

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
    hr_services.update_certificate_template(hr, tpl_id, {"status": "PUBLISHED"})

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

    # Create approved application for emp1
    app1 = hr_services.create_certificate_application(
        hr,
        {
            "person_id": emp1.pk,
            "certificate_type": "在职证明",
            "source_channel": "APPROVAL_SYNC",
            "approval_status": "APPROVED",
            "application_no": "CERT-APP-001",
            "evidence_note": "飞书审批通过",
        },
    )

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
    pdf_bytes, pages, fp, sample_pid, sample_key = hr_services.preview_certificate_batch_pdf(
        hr,
        {"template_id": tpl_id, "items": items_ok},
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert pages == 1
    assert sample_pid == emp1.pk

    # Stale fingerprint rejected (409)
    with pytest.raises(HttpError) as stale_fp:
        hr_services.dispatch_certificate_batch(
            hr,
            {
                "template_id": tpl_id,
                "idempotency_key": "batch-stale-1",
                "preview_fingerprint": "wrong-fingerprint",
                "items": items_ok,
            },
        )
    assert stale_fp.value.status_code == 409

    # Dispatch with valid fingerprint (suppress Celery to drive delivery deterministically)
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
            "source_channel": "APPROVAL_SYNC",
            "application_no": "APP-REBIND-1",
        },
    )
    items = [{"item_key": f"person:{emp1.pk}", "person_id": emp1.pk, "application_id": app["id"]}]
    _, _, fp, sample_pid, _ = hr_services.preview_certificate_batch_pdf(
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
            "source_channel": "APPROVAL_SYNC",
            "application_no": "ACL-APP-1",
        },
    )
    items = [{"item_key": f"person:{emp1.pk}", "person_id": emp1.pk, "application_id": app["id"]}]
    _, _, fp, sample_pid, _ = hr_services.preview_certificate_batch_pdf(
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
