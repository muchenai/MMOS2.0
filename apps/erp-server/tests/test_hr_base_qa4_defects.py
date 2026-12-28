"""手测 4 人事基础模块 17 项缺陷后端回归测试（HR-01 / HR-09 / HR-10 / HR-11 / HR-16 / HR-17）。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from django.http import Http404
from ninja.errors import HttpError

from modules.hr.candidate_fields import NON_DISPLAY_SOURCE_KEYS, SOURCE_FIELDS, SOURCE_KEYS
from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
from modules.integration.feishu.hr_approval_forms import extract_hr_display_form
from modules.integration.use_cases.approval_display import _collapse_timeline
from modules.integration.use_cases.hr_approval_definitions import DEFINITIONS


def test_hr09_personal_info_menu_label_simplified():
    by_category = {item.category: item.name for item in DEFINITIONS}
    assert by_category["PERSONAL_INFO_CHANGE"] == "个人信息变更申请"


def test_hr16_source_reminder_hidden_from_display_but_kept_in_sync_keys():
    display_keys = {key for key, _, _ in SOURCE_FIELDS}
    for hidden_key in ("source_reminder", "source_offer_action"):
        assert hidden_key not in display_keys
        assert hidden_key in NON_DISPLAY_SOURCE_KEYS
        assert hidden_key in SOURCE_KEYS


def test_hr11_salary_adjustment_extracts_safe_attachment_names_without_urls():
    mapping = DISPLAY_MAPPINGS["SALARY_ADJUSTMENT"]
    evidence_id = mapping.fields["evidence"]
    controls = [
        {"id": mapping.fields["change_kind"], "value": "调薪"},
        {
            "id": evidence_id,
            "type": "attachmentV2",
            "ext": '["绩效评定表.pdf", "../../恶意/../薪资审批单.png"]',
            "value": [
                "https://internal-api-drive-stream.feishu.cn/space/api/box/stream/download/all/signed?token=secret1",
                "https://cdn.feishucdn.com/files/signed2?token=secret2",
            ],
        },
    ]
    parsed = extract_hr_display_form(mapping, controls)
    assert parsed is not None
    assert parsed["attachment_count"] == "2"
    assert parsed["evidence_attachments"] == [
        {"index": 0, "name": "绩效评定表.pdf"},
        {"index": 1, "name": "薪资审批单.png"},
    ]
    serialized = str(parsed)
    assert "secret1" not in serialized
    assert "feishu.cn" not in serialized


def test_hr17_collapse_timeline_deduplicates_duplicate_sync_events():
    base = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)
    rows = [
        SimpleNamespace(
            pk=1,
            event_version=1766224800100,
            approval_status="APPROVED",
            status="OBSERVED",
            transport="API_POLL",
            occurred_at=base,
            created_at=base + timedelta(seconds=1),
            details={},
        ),
        SimpleNamespace(
            pk=2,
            event_version=1766224800950,
            approval_status="APPROVED",
            status="OBSERVED",
            transport="SDK_WEBSOCKET",
            occurred_at=base + timedelta(seconds=1),
            created_at=base + timedelta(seconds=2),
            details={},
        ),
        SimpleNamespace(
            pk=3,
            event_version=1766225100000,
            approval_status="REVERTED",
            status="OBSERVED",
            transport="SDK_WEBSOCKET",
            occurred_at=base + timedelta(minutes=5),
            created_at=base + timedelta(minutes=5, seconds=1),
            details={},
        ),
    ]
    collapsed = _collapse_timeline(rows)
    assert len(collapsed) == 2
    assert collapsed[0]["feishu_status"] == "APPROVED"
    assert collapsed[0]["transport"] == "SDK_WEBSOCKET"
    assert collapsed[0]["check_count"] == 2
    assert collapsed[1]["feishu_status"] == "REVERTED"


def test_hr11_feishu_approval_client_parses_csv_ext_and_urls(settings):
    import json

    from modules.integration.feishu.approval_client import FeishuApprovalClient

    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_qa4"
    settings.FEISHU_HR_APP_SECRET = "secret_qa4"

    sal_mapping = DISPLAY_MAPPINGS["SALARY_ADJUSTMENT"]
    evidence_id = sal_mapping.fields["evidence"]
    form_json = json.dumps(
        [
            {
                "id": evidence_id,
                "type": "attachmentV2",
                "ext": "'调薪依据, 第一份.pdf', '绩效说明.png'",
                "value": [
                    "https://cdn.feishucdn.com/files/a?token=1",
                    "https://internal-api-drive-stream.feishu.cn/files/b?token=2",
                ],
            }
        ],
        ensure_ascii=False,
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok_test"})
        if "/approval/v4/instances/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "approval_code": sal_mapping.approval_code,
                        "instance_code": "sal-csv-001",
                        "status": "APPROVED",
                        "form": form_json,
                    },
                },
            )
        return httpx.Response(404)

    client = FeishuApprovalClient(app_id="cli_hr_qa4", transport=httpx.MockTransport(_handler))
    items = client.fetch_evidence_attachment_urls(
        "sal-csv-001", sal_mapping.approval_code, evidence_id
    )
    assert items == [
        ("https://cdn.feishucdn.com/files/a?token=1", "调薪依据, 第一份.pdf"),
        ("https://internal-api-drive-stream.feishu.cn/files/b?token=2", "绩效说明.png"),
    ]


@pytest.mark.django_db
def test_hr01_submitted_material_detail_returns_canonical_match_status(django_user_model, settings):
    from django.contrib.auth.models import Permission
    from django.utils import timezone

    from modules.hr.models import (
        OnboardingMaterialIntake,
        OnboardingMaterialOfferSource,
        OnboardingMaterialReceipt,
    )
    from modules.hr.services import submitted_material_detail

    settings.ONBOARDING_MATERIALS_ENABLED = True
    hr = django_user_model.objects.create_superuser(
        username="hr_qa4_mat", email="hr_qa4_mat@test.local", password="x"
    )
    hr.user_permissions.add(
        *Permission.objects.filter(
            codename__in=[
                "view_onboardingmaterialintake",
                "manage_people",
                "review_onboarding_materials",
            ]
        )
    )
    offer_source = OnboardingMaterialOfferSource.objects.create(
        source_key="offer:qa4-1",
        recruitment_number="RC-QA4-001",
        issuer=hr,
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="manual:qa4-1",
        recruitment_number="RC-QA4-001",
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    intake = OnboardingMaterialIntake.objects.create(
        offer_source=offer_source,
        receipt=receipt,
        recruitment_number="RC-QA4-001",
        token_digest="a" * 64,
        issued_by=hr,
        submitted_at=timezone.now(),
        materials={"name": "张三", "phone": "13800138000"},
    )
    detail = submitted_material_detail(hr, intake.pk)
    assert detail["match_status"] == "MATCHED"


@pytest.mark.django_db
def test_hr10_and_hr11_read_failure_items_and_evidence_attachment_proxy(
    django_user_model, settings
):
    from django.utils import timezone

    from modules.hr.models import Person
    from modules.integration.models import (
        ApprovalDisplayMetadata,
        AttendanceApprovalRead,
        FeishuSyncConfig,
        FeishuTenant,
        IntegrationInboxEvent,
    )
    from modules.integration.use_cases.approval_display import (
        approval_display_attachment,
        approval_display_detail,
        approval_display_page,
    )
    from modules.organization.models import Organization

    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_qa4"
    settings.FEISHU_HR_APP_SECRET = "secret_qa4"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ("t-qa4",)

    company = Organization.objects.create(
        organization_code="QA4-COMP",
        organization_name="测试公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    tenant = FeishuTenant.objects.create(tenant_key="t-qa4", name="测试租户", status="ACTIVE")
    cfg = FeishuSyncConfig.objects.create(
        company=company,
        tenant=tenant,
        app_id="cli_hr_qa4",
        read_enabled=True,
        approval_enabled=True,
        version=1,
    )
    superuser = django_user_model.objects.create_superuser(
        username="admin_qa4", email="a@test.local", password="x"
    )
    unprivileged = django_user_model.objects.create_user(username="guest_qa4", password="x")
    Person.objects.create(employee_no="MCE9001", name="测员", company=company)

    # HR-10: failed read item appears in approval_display_page without PII
    leave_code = DISPLAY_MAPPINGS["LEAVE"].approval_code
    AttendanceApprovalRead.objects.create(
        config=cfg,
        config_version=cfg.version,
        approval_code=leave_code,
        instance_code="leave-fail-001",
        request_key="req-1",
        state="failed",
        error_code="approval_read_rejected",
    )
    page = approval_display_page(superuser, approval_type="LEAVE")
    assert page["read_failures"] == 1
    assert len(page["read_failure_items"]) == 1
    assert page["read_failure_items"][0]["instance_code"] == "leave-fail-001"
    assert page["read_failure_items"][0]["error_code"] == "approval_read_rejected"
    assert "权限" in page["read_failure_items"][0]["reason"]

    # HR-11: SALARY_ADJUSTMENT evidence attachment detail + SSRF-safe proxy + auth check
    sal_code = DISPLAY_MAPPINGS["SALARY_ADJUSTMENT"].approval_code
    ev = IntegrationInboxEvent.objects.create(
        provider="FEISHU_APPROVAL_V1",
        event_id="evt-sal-qa4-1",
        external_event_id="ext-sal-qa4-1",
        payload_hash="sha256:qa4-1",
        config=cfg,
        config_version=cfg.version,
        tenant=tenant,
        app_id="cli_hr_qa4",
        approval_code=sal_code,
        instance_code="sal-inst-001",
        approval_status="APPROVED",
        status="OBSERVED",
        transport="SDK_WEBSOCKET",
        event_version=1,
        occurred_at=timezone.now(),
        verified_at=timezone.now(),
    )
    ApprovalDisplayMetadata.objects.create(
        config=cfg,
        config_version=cfg.version,
        source_event=ev,
        approval_code=sal_code,
        instance_code="sal-inst-001",
        serial_number="SAL20261225001",
        status="READ",
        outing_fields={
            "change_kind": "调薪",
            "attachment_count": "1",
            "evidence_attachments": [{"index": 0, "name": "调薪依据.pdf"}],
        },
    )

    detail = approval_display_detail(superuser, "sal-inst-001")
    assert detail["evidence_attachments"] == [{"index": 0, "name": "调薪依据.pdf"}]

    class _FakeApprovalClient:
        def __init__(self, urls):
            self._urls = urls

        def fetch_evidence_attachment_urls(self, instance_code, approval_code, widget_id):
            assert instance_code == "sal-inst-001"
            assert approval_code == sal_code
            return self._urls

    # Unauthorized user blocked before any external fetch
    from django.core.exceptions import PermissionDenied

    with pytest.raises((PermissionDenied, Http404)):
        approval_display_attachment(
            unprivileged,
            "sal-inst-001",
            0,
            client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "调薪依据.pdf")]),
        )

    # Non-Feishu URL rejected by SSRF allowlist
    with pytest.raises(HttpError) as ssrf_exc:
        approval_display_attachment(
            superuser,
            "sal-inst-001",
            0,
            client=_FakeApprovalClient([("https://169.254.169.254/latest", "evil.pdf")]),
        )
    assert ssrf_exc.value.status_code == 409

    # Valid minimal PDF bytes pass inspect_preview -> inline application/pdf
    import io

    from pypdf import PdfWriter

    pdf_buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(pdf_buf)
    valid_pdf_bytes = pdf_buf.getvalue()

    valid_transport = httpx.MockTransport(lambda req: httpx.Response(200, content=valid_pdf_bytes))
    preview_resp = approval_display_attachment(
        superuser,
        "sal-inst-001",
        0,
        preview=True,
        client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "调薪依据.pdf")]),
        transport=valid_transport,
    )
    assert preview_resp["Content-Type"] == "application/pdf"
    assert preview_resp["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in preview_resp["Content-Security-Policy"]
    assert "inline" in preview_resp["Content-Disposition"]

    # Corrupt/unparseable PDF safely downgrades to attachment + application/octet-stream
    bad_transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"%PDF-1.4\nhello"))
    downgraded_resp = approval_display_attachment(
        superuser,
        "sal-inst-001",
        0,
        preview=True,
        client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "调薪依据.pdf")]),
        transport=bad_transport,
    )
    assert downgraded_resp["Content-Type"] == "application/octet-stream"
    assert "attachment" in downgraded_resp["Content-Disposition"]

    dl_resp = approval_display_attachment(
        superuser,
        "sal-inst-001",
        0,
        preview=False,
        client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "调薪依据.pdf")]),
        transport=valid_transport,
    )
    assert dl_resp["Content-Type"] == "application/octet-stream"
    assert "attachment" in dl_resp["Content-Disposition"]

    # Legacy record with only attachment_count (no saved evidence_attachments) uses real remote PDF
    # filename & application/pdf instead of .bin
    ApprovalDisplayMetadata.objects.filter(instance_code="sal-inst-001").update(
        outing_fields={"change_kind": "调薪", "attachment_count": "1"}
    )
    legacy_resp = approval_display_attachment(
        superuser,
        "sal-inst-001",
        0,
        preview=True,
        client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "legacy-salary.pdf")]),
        transport=valid_transport,
    )
    assert legacy_resp["Content-Type"] == "application/pdf"
    assert "legacy-salary.pdf" in legacy_resp["Content-Disposition"]

    # FeishuError converts to 503 (never 500)
    from modules.integration.feishu.oauth_client import FeishuError

    class _FeishuErrClient:
        def fetch_evidence_attachment_urls(self, *_a, **_kw):
            raise FeishuError("feishu_unavailable")

    with pytest.raises(HttpError) as fe_exc:
        approval_display_attachment(superuser, "sal-inst-001", 0, client=_FeishuErrClient())
    assert fe_exc.value.status_code == 503

    # Re-authorization after slow download bypasses outer read_scope cache
    from modules.iam.services import read_scope

    def _revoke_during_download(_req: httpx.Request) -> httpx.Response:
        django_user_model.objects.filter(pk=superuser.pk).update(is_active=False)
        return httpx.Response(200, content=valid_pdf_bytes)

    with read_scope(), pytest.raises(Http404):
        approval_display_attachment(
            superuser,
            "sal-inst-001",
            0,
            preview=True,
            client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "a.pdf")]),
            transport=httpx.MockTransport(_revoke_during_download),
        )
    django_user_model.objects.filter(pk=superuser.pk).update(is_active=True)

    # Non-READ projection returns 404
    ApprovalDisplayMetadata.objects.filter(instance_code="sal-inst-001").update(status="FAILED")
    with pytest.raises(Http404):
        approval_display_attachment(
            superuser,
            "sal-inst-001",
            0,
            client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "a.pdf")]),
            transport=valid_transport,
        )


@pytest.mark.django_db
def test_hr10_hr11_non_superuser_cross_department_scope_isolation(django_user_model, settings):
    """Non-superuser department HR cannot see another department's HR-10 failures or HR-11 files."""
    from datetime import date

    from django.utils import timezone

    from granular_helpers import grant_operation
    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
    from modules.integration.models import (
        ApprovalDisplayMetadata,
        AttendanceApprovalRead,
        FeishuPersonMapping,
        FeishuSyncConfig,
        FeishuTenant,
        IntegrationInboxEvent,
    )
    from modules.integration.use_cases.approval_display import (
        approval_display_attachment,
        approval_display_page,
    )
    from modules.organization.models import Organization

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "cli_hr_iso"
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_iso"
    settings.FEISHU_HR_APP_SECRET = "secret_iso"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ("t-iso",)

    company = Organization.objects.create(
        organization_code="ISO-COMP",
        organization_name="隔离公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept_a = Organization.objects.create(
        organization_code="ISO-DA",
        organization_name="研发部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    dept_b = Organization.objects.create(
        organization_code="ISO-DB",
        organization_name="市场部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    tenant = FeishuTenant.objects.create(tenant_key="t-iso", name="隔离租户", status="ACTIVE")
    cfg = FeishuSyncConfig.objects.create(
        company=company,
        tenant=tenant,
        app_id="cli_hr_iso",
        read_enabled=True,
        approval_enabled=True,
        version=1,
    )
    admin = django_user_model.objects.create_superuser(
        username="iso_admin", email="iso@test.local", password="x"
    )
    hr_user = django_user_model.objects.create_user(username="iso_hr_a", password="x")
    hr_person = Person.objects.create(
        employee_no="ISO001",
        name="部门HR",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=company,
        organization=dept_a,
    )
    LoginGrant.objects.create(
        user=hr_user,
        tenant_key="t-iso",
        employee_no="ISO001",
        display_name="部门HR",
    )
    FeishuIdentity.objects.create(
        user=hr_user,
        app_id="cli_hr_iso",
        tenant_key="t-iso",
        open_id="ou_iso_hr_a",
        employee_no="ISO001",
    )
    UserPersonLink.objects.create(user=hr_user, person=hr_person, created_by=admin)
    EmploymentAssignment.objects.create(
        person=hr_person,
        company=company,
        organization=dept_a,
        effective_from=date(2025, 1, 1),
        status="ACTIVE",
    )
    grant_operation(hr_person, "hr.view_people", scope="department")
    grant_operation(hr_person, "integration.view_approval_events", scope="department")

    emp_b = Person.objects.create(
        employee_no="ISO002", name="市场员工B", company=company, organization=dept_b
    )
    EmploymentAssignment.objects.create(
        person=emp_b,
        company=company,
        organization=dept_b,
        effective_from=date(2025, 1, 1),
        status="ACTIVE",
    )
    mapping_b = FeishuPersonMapping.objects.create(
        app_id="cli_hr_iso",
        tenant=tenant,
        person=emp_b,
        open_id="ou_iso_b",
        user_id="u_iso_b",
        employee_no_snapshot=emp_b.employee_no,
    )

    # HR-10: dept_b failure must NOT appear in dept_a HR's approval_display_page
    leave_code = DISPLAY_MAPPINGS["LEAVE"].approval_code
    ev_leave_b = IntegrationInboxEvent.objects.create(
        provider="FEISHU_APPROVAL_V1",
        event_id="evt-iso-leave-b",
        external_event_id="ext-iso-leave-b",
        payload_hash="sha256:iso-leave-b",
        config=cfg,
        config_version=cfg.version,
        tenant=tenant,
        app_id="cli_hr_iso",
        approval_code=leave_code,
        instance_code="leave-iso-b",
        approval_status="APPROVED",
        status="OBSERVED",
        transport="SDK_WEBSOCKET",
        event_version=1,
        occurred_at=timezone.now(),
        verified_at=timezone.now(),
    )
    ApprovalDisplayMetadata.objects.create(
        config=cfg,
        config_version=cfg.version,
        source_event=ev_leave_b,
        approval_code=leave_code,
        instance_code="leave-iso-b",
        person_mapping=mapping_b,
        status="READ",
    )
    AttendanceApprovalRead.objects.create(
        config=cfg,
        config_version=cfg.version,
        approval_code=leave_code,
        instance_code="leave-iso-b",
        request_key="req-iso-b",
        state="failed",
        error_code="approval_read_rejected",
    )
    page = approval_display_page(hr_user, approval_type="LEAVE")
    assert page["read_failures"] == 0
    assert page["read_failure_items"] == []

    # HR-11: dept_b salary adjustment attachment must return 404 to dept_a HR
    sal_code = DISPLAY_MAPPINGS["SALARY_ADJUSTMENT"].approval_code
    ev_sal_b = IntegrationInboxEvent.objects.create(
        provider="FEISHU_APPROVAL_V1",
        event_id="evt-iso-sal-b",
        external_event_id="ext-iso-sal-b",
        payload_hash="sha256:iso-sal-b",
        config=cfg,
        config_version=cfg.version,
        tenant=tenant,
        app_id="cli_hr_iso",
        approval_code=sal_code,
        instance_code="sal-iso-b",
        approval_status="APPROVED",
        status="OBSERVED",
        transport="SDK_WEBSOCKET",
        event_version=1,
        occurred_at=timezone.now(),
        verified_at=timezone.now(),
    )
    ApprovalDisplayMetadata.objects.create(
        config=cfg,
        config_version=cfg.version,
        source_event=ev_sal_b,
        approval_code=sal_code,
        instance_code="sal-iso-b",
        person_mapping=mapping_b,
        status="READ",
        outing_fields={"change_kind": "调薪", "attachment_count": "1"},
    )
    with pytest.raises(Http404):
        approval_display_attachment(hr_user, "sal-iso-b", 0)
