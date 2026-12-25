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
    assert "source_reminder" not in display_keys
    assert "source_reminder" in NON_DISPLAY_SOURCE_KEYS
    assert "source_reminder" in SOURCE_KEYS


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
            event_version=1,
            approval_status="APPROVED",
            status="OBSERVED",
            transport="API_POLL",
            occurred_at=base,
            created_at=base + timedelta(seconds=1),
            details={},
        ),
        SimpleNamespace(
            pk=2,
            event_version=1,
            approval_status="APPROVED",
            status="OBSERVED",
            transport="SDK_WEBSOCKET",
            occurred_at=base + timedelta(seconds=1),
            created_at=base + timedelta(seconds=2),
            details={},
        ),
        SimpleNamespace(
            pk=3,
            event_version=2,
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

    # Valid Feishu URL streamed inline on preview=True and as attachment on preview=False
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"%PDF-1.4\nhello"))
    preview_resp = approval_display_attachment(
        superuser,
        "sal-inst-001",
        0,
        preview=True,
        client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "调薪依据.pdf")]),
        transport=transport,
    )
    assert preview_resp["Content-Type"] == "application/pdf"
    assert preview_resp["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in preview_resp["Content-Security-Policy"]
    assert "inline" in preview_resp["Content-Disposition"]

    dl_resp = approval_display_attachment(
        superuser,
        "sal-inst-001",
        0,
        preview=False,
        client=_FakeApprovalClient([("https://cdn.feishucdn.com/a.pdf", "调薪依据.pdf")]),
        transport=transport,
    )
    assert dl_resp["Content-Type"] == "application/octet-stream"
    assert "attachment" in dl_resp["Content-Disposition"]
