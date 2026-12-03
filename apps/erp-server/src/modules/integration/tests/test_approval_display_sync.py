from datetime import UTC, datetime, timedelta

import pytest

from modules.integration.feishu.approval_client import (
    ApprovalDisplayDetail,
    ApprovalInstanceDetail,
    ApprovalInstancePage,
)
from modules.integration.feishu.outing import OUTING_CODE
from modules.integration.models import FeishuSyncConfig, FeishuTenant, IntegrationInboxEvent
from modules.integration.use_cases import approval_display_sync
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


class FakeClient:
    def __init__(self, *args, **kwargs):
        self.codes = ["instance-1"]
        self.detail = ApprovalDisplayDetail(
            instance=ApprovalInstanceDetail(
                instance_code="instance-1",
                approval_code=OUTING_CODE,
                status="PENDING",
                reverted=False,
                initiator_open_id="ou_test",
                controls=(),
                start_time=datetime(2026, 11, 20, 1, 0, tzinfo=UTC),
            ),
            serial_number="SERIAL-1",
            form_fields={"start_at": "2026-11-20T09:00:00+08:00"},
        )

    def list_instances(self, *args, **kwargs):
        return ApprovalInstancePage(tuple(self.codes), False, None)

    def fetch_display_metadata(self, instance_code, approval_code):
        assert (instance_code, approval_code) == ("instance-1", OUTING_CODE)
        return self.detail


@pytest.fixture
def approval_config():
    company = Organization.objects.create(
        organization_code="sync-company",
        organization_name="同步公司",
        organization_type="COMPANY",
    )
    tenant = FeishuTenant.objects.create(tenant_key="sync-tenant")
    return FeishuSyncConfig.objects.create(
        app_id="cli-hr",
        tenant=tenant,
        company=company,
        read_enabled=True,
        approval_enabled=False,
    )


def test_poll_creates_one_read_only_observation_and_is_idempotent(approval_config, monkeypatch):
    monkeypatch.setattr(
        approval_display_sync,
        "outing_configs",
        lambda: FeishuSyncConfig.objects.filter(pk=approval_config.pk),
    )
    monkeypatch.setattr(approval_display_sync, "FeishuApprovalClient", FakeClient)
    monkeypatch.setattr(approval_display_sync, "enrich_approval_display", lambda *args, **kwargs: 1)
    window_end = datetime(2026, 11, 20, 2, 0, tzinfo=UTC)

    first = approval_display_sync.sync_outing_approval_instances(
        start_time=window_end - timedelta(hours=1), end_time=window_end
    )
    second = approval_display_sync.sync_outing_approval_instances(
        start_time=window_end - timedelta(hours=1), end_time=window_end
    )

    assert first == {
        "discovered": 1,
        "created": 1,
        "enriched": 1,
        "failed": 0,
        "read_only": True,
    }
    assert second == {
        "discovered": 1,
        "created": 0,
        "enriched": 0,
        "failed": 0,
        "read_only": True,
    }
    event = IntegrationInboxEvent.objects.get()
    assert event.transport == "API_POLL"
    assert event.status == "OBSERVED"
    assert event.approval_status == "PENDING"
    assert event.execution_job_id is None
    assert event.details == {}


def test_poll_refuses_an_unbounded_window(monkeypatch):
    with pytest.raises(ValueError):
        approval_display_sync.sync_outing_approval_instances(
            start_time=datetime.now(UTC) - timedelta(days=8),
            end_time=datetime.now(UTC),
        )


def test_poll_recreates_current_observation_after_config_version_change(
    approval_config, monkeypatch
):
    monkeypatch.setattr(
        approval_display_sync,
        "outing_configs",
        lambda: FeishuSyncConfig.objects.filter(pk=approval_config.pk),
    )
    monkeypatch.setattr(approval_display_sync, "FeishuApprovalClient", FakeClient)
    monkeypatch.setattr(approval_display_sync, "enrich_approval_display", lambda *args, **kwargs: 1)
    end = datetime(2026, 11, 20, 2, 0, tzinfo=UTC)
    approval_display_sync.sync_outing_approval_instances(
        start_time=end - timedelta(hours=1), end_time=end
    )
    approval_config.version += 1
    approval_config.save(update_fields=["version"])
    result = approval_display_sync.sync_outing_approval_instances(
        start_time=end - timedelta(hours=1), end_time=end
    )
    assert result["created"] == 1
    assert IntegrationInboxEvent.objects.filter(instance_code="instance-1").count() == 2


def test_execution_error_messages_surface_specific_reasons():
    from modules.integration.use_cases.approval_display import _execution_error

    assert _execution_error("") is None
    assert "目标部门或职位尚未配置映射" in _execution_error("approval_target_mapping_required")
    assert "不支持自动写回" in _execution_error("approval_transfer_kind_unsupported")
    assert "身份映射" in _execution_error("approval_identity_conflict")
    assert "任职或状态与审批内容冲突" in _execution_error("approval_business_conflict")
    assert "更晚的生效任职记录" in _execution_error("superseded_by_later_assignment")
    assert "请检查读取权限" in _execution_error("unknown_custom_code")


def test_sync_hr_approvals_flushes_pending_display_reads(monkeypatch):
    from modules.integration.use_cases import approval_display_access, approval_display_metadata

    queued = []
    monkeypatch.setattr(approval_display_access, "approval_read_scopes", lambda actor: (None, None))
    monkeypatch.setattr(
        approval_display_sync,
        "sync_hr_approval_instances",
        lambda: {"discovered": 1, "created": 0, "enriched": 0, "failed": 0, "read_only": True},
    )
    monkeypatch.setattr(
        approval_display_metadata,
        "queue_approval_display_reads",
        lambda *, limit=50: queued.append(limit) or 3,
    )

    result = approval_display_sync.sync_hr_approvals(actor=object())
    assert result["discovered"] == 1
    assert queued == [50]


def test_confirmed_poll_preserves_read_display_projection_when_status_unchanged(
    approval_config, monkeypatch
):
    from django.db import transaction

    from modules.integration.models import ApprovalDisplayMetadata, ApprovalExecutionJob
    from modules.integration.use_cases import approval_execution, approval_observation

    dispatched = []
    monkeypatch.setattr(
        approval_observation, "_dispatch_display_enrichment", lambda pk: dispatched.append(pk)
    )
    now = datetime(2026, 12, 2, 14, 0, tzinfo=UTC)
    first_event = IntegrationInboxEvent.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        app_id=approval_config.app_id,
        tenant=approval_config.tenant,
        external_event_id="evt-1",
        instance_code="inst-pending-1",
        approval_code=OUTING_CODE,
        approval_status="PENDING",
        event_id="feishu-api-poll:evt-1",
        event_key="evt-1",
        provider="FEISHU_APPROVAL_V1",
        transport="API_POLL",
        status="OBSERVED",
        event_type="approval_instance",
        correlation_key="corr-1",
        event_version=100,
        payload_hash="hash-1",
        verified_at=now,
        occurred_at=now,
    )
    second_event = IntegrationInboxEvent.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        app_id=approval_config.app_id,
        tenant=approval_config.tenant,
        external_event_id="evt-2",
        instance_code="inst-pending-1",
        approval_code=OUTING_CODE,
        approval_status="PENDING",
        event_id="feishu-api-poll:evt-2",
        event_key="evt-2",
        provider="FEISHU_APPROVAL_V1",
        transport="API_POLL",
        status="OBSERVED",
        event_type="approval_instance",
        correlation_key="corr-1",
        event_version=200,
        payload_hash="hash-2",
        verified_at=now,
        occurred_at=now,
    )
    projection = ApprovalDisplayMetadata.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        instance_code="inst-pending-1",
        approval_code=OUTING_CODE,
        source_event=first_event,
        source_event_version=100,
        status="READ",
        serial_number="202612020128",
        read_at=now,
    )
    fake_job = ApprovalExecutionJob(
        config=approval_config,
        instance_code="inst-pending-1",
        approval_code=OUTING_CODE,
    )
    with transaction.atomic():
        approval_execution._sync_display_projection_for_confirmed_event(fake_job, second_event)

    projection.refresh_from_db()
    assert projection.source_event_id == second_event.pk
    assert projection.source_event_version == 200
    assert projection.status == "READ"
    assert projection.serial_number == "202612020128"
    assert dispatched == []


def test_extract_hr_display_form_returns_type_specific_non_sensitive_fields():
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.feishu.hr_approval_forms import extract_hr_display_form

    trip = extract_hr_display_form(
        DISPLAY_MAPPINGS["BUSINESS_TRIP"],
        [
            {"id": "widget179276203211", "type": "radioV2", "value": "项目出差"},
            {"id": "widget17927620326", "type": "input", "value": "重庆市"},
            {"id": "widget17927620329", "type": "input", "value": "北京市"},
            {"id": "widget17927620321", "type": "textarea", "value": "客户现场支持"},
        ],
    )
    assert trip == {
        "trip_type": "项目出差",
        "departure": "重庆市",
        "destination": "北京市",
        "reason": "客户现场支持",
    }

    personal = extract_hr_display_form(
        DISPLAY_MAPPINGS["PERSONAL_INFO_CHANGE"],
        [
            {
                "id": "widget17935993993750001",
                "type": "checkboxV2",
                "value": ["毕业院校", "银行卡"],
            },
            {"id": "widget17935995526650001", "type": "input", "value": "重庆大学"},
            {"id": "widget17935999117200001", "type": "input", "value": "6222021234567890"},
            {"id": "widget17935998199080001", "type": "input", "value": "13800138000"},
        ],
    )
    assert personal == {"change_types": "毕业院校、银行卡", "school": "重庆大学"}

    salary = extract_hr_display_form(
        DISPLAY_MAPPINGS["SALARY_ADJUSTMENT"],
        [
            {"id": "widget17900750428980001", "type": "radioV2", "value": "转正调薪"},
            {"id": "widget17900748195320001", "type": "input", "value": "项目经理"},
            {"id": "widget17901287302480001", "type": "number", "value": "99999"},
        ],
    )
    assert salary == {"change_kind": "转正调薪", "position": "项目经理"}
