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
    assert "暂不支持自动同步" in _execution_error("approval_transfer_kind_unsupported")
    assert "身份映射" in _execution_error("approval_identity_conflict")
    assert "任职或状态与审批内容冲突" in _execution_error("approval_business_conflict")
    assert "更晚的生效任职记录" in _execution_error("superseded_by_later_assignment")
    assert "请检查读取权限" in _execution_error("unknown_custom_code")


def test_sync_hr_approvals_flushes_pending_display_reads(monkeypatch):
    from modules.integration.use_cases import (
        approval_display_access,
        approval_display_metadata,
        attendance_approval_reads,
    )

    queued_display = []
    queued_history = []
    monkeypatch.setattr(approval_display_access, "approval_read_scopes", lambda actor: (None, None))
    monkeypatch.setattr(
        attendance_approval_reads,
        "request_attendance_approval_history",
        lambda **kwargs: queued_history.append(kwargs) or [501],
    )
    monkeypatch.setattr(
        approval_display_metadata,
        "queue_approval_display_reads",
        lambda *, limit=50: queued_display.append(limit) or 3,
    )

    result = approval_display_sync.sync_hr_approvals(actor=object(), approval_type="BUSINESS_TRIP")
    assert result["queued"] is True
    assert result["queued_count"] == 1
    assert result["job_ids"] == [501]
    assert result["approval_type"] == "BUSINESS_TRIP"
    assert len(queued_history) == 1
    assert len(queued_history[0]["approval_codes"]) == 1
    assert queued_display == [50]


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


def test_extract_hr_display_form_supports_live_feishu_dropdown_and_fieldlist_variants():
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.feishu.hr_approval_forms import extract_hr_display_form

    personal_bank = extract_hr_display_form(
        DISPLAY_MAPPINGS["PERSONAL_INFO_CHANGE"],
        [
            {"id": "widget17935993993750001", "type": "checkboxV2", "value": ["银行卡变更"]},
            {"id": "widget17936001036650001", "type": "radioV2", "value": "招商银行"},
            {"id": "widget17935998908990001", "type": "input", "value": "招商银行重庆高新区支行"},
            {"id": "widget17935999117200001", "type": "input", "value": "6225880112345678"},
            {"id": "widget17936082691010001", "type": "attachmentV2", "value": ["tok_a", "tok_b"]},
        ],
    )
    assert personal_bank == {
        "change_types": "银行卡变更",
        "bank_name": "招商银行",
        "bank_branch": "招商银行重庆高新区支行",
        "bank_card_pdf_count": "2",
    }

    transfer = extract_hr_display_form(
        DISPLAY_MAPPINGS["POSITION_TRANSFER"],
        [
            {"id": "widget17890243254270001", "type": "checkboxV2", "value": ["AI数据交付中心"]},
            {"id": "widget17890243254310001", "type": "radioV2", "value": "AI训练与评测专员"},
            {"id": "widget17891401240660001", "type": "radioV2", "value": "总部"},
            {"id": "widget17890161568090001", "type": "radioV2", "value": "实习生工作地点变更"},
            {"id": "widget17890163421450001", "type": "radioV2", "value": "线下转线上"},
            {"id": "widget17917966018810001", "type": "radioV2", "value": "线上"},
            {"id": "widget17890241150610001", "type": "textarea", "value": "项目需要远程支持"},
            {"id": "widget17916017630480001", "type": "radioV2", "value": "P3"},
        ],
    )
    assert transfer == {
        "application_type": "实习生工作地点变更",
        "location_change_mode": "线下转线上",
        "current_department": "AI数据交付中心",
        "current_position": "AI训练与评测专员",
        "current_work_location": "总部",
        "target_work_location": "线上",
        "job_level": "P3",
        "reason": "项目需要远程支持",
    }

    probation = extract_hr_display_form(
        DISPLAY_MAPPINGS["PROBATION_CONVERSION"],
        [
            {"id": "widget17885105883910001", "type": "radioV2", "value": "2026/07/29"},
            {"id": "widget17870301491330001", "type": "number", "value": 92},
            {"id": "widget17870303331010001", "type": "radioV2", "value": "表现合格，如期转正"},
            {"id": "widget17887470103640001", "type": "radioV2", "value": "如期转正"},
        ],
    )
    assert probation == {
        "hire_date": "2026-07-29",
        "total_score": "92",
        "probation_result": "表现合格，如期转正",
        "conversion_type": "如期转正",
    }

    trip_list = extract_hr_display_form(
        DISPLAY_MAPPINGS["BUSINESS_TRIP"],
        [
            {"id": "widget17927620321", "type": "textarea", "value": "成都现场巡检"},
            {
                "id": "widget17927620322",
                "type": "fieldList",
                "value": [
                    [
                        {
                            "id": "widget17927620323",
                            "type": "dateInterval",
                            "value": {
                                "start": "2026-11-23T08:00:00+08:00",
                                "end": "2026-11-23T23:17:00+08:00",
                                "interval": 15.3,
                            },
                        },
                        {"id": "widget17927620324", "type": "checkboxV2", "value": ["火车票"]},
                        {"id": "widget17927620325", "type": "radioV2", "value": "中国/China"},
                        {
                            "id": "widget17927620327",
                            "type": "checkboxV2",
                            "value": ["重庆/Chongqing"],
                        },
                        {"id": "widget17927620328", "type": "radioV2", "value": "中国/China"},
                        {
                            "id": "widget179276203210",
                            "type": "checkboxV2",
                            "value": ["成都/Chengdu"],
                        },
                        {"id": "widget179276203211", "type": "radioV2", "value": "单程"},
                    ]
                ],
            },
        ],
    )
    assert trip_list == {
        "start_at": "2026-11-23T08:00:00+08:00",
        "end_at": "2026-11-23T23:17:00+08:00",
        "duration": "15.3",
        "duration_unit": "HOUR",
        "trip_type": "单程",
        "departure": "中国/China / 重庆/Chongqing",
        "destination": "中国/China / 成都/Chengdu",
        "booking_line": "火车票",
        "reason": "成都现场巡检",
    }


def test_salary_adjustment_resolves_user_id_and_effective_date(
    approval_config, monkeypatch, settings
):
    from modules.hr.models import Person
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.models import ApprovalDisplayMetadata, FeishuPersonMapping
    from modules.integration.use_cases.approval_display_metadata import enrich_approval_display
    from modules.integration.use_cases.approval_display_sync import _record

    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = approval_config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = [approval_config.tenant.tenant_key]
    mapping = DISPLAY_MAPPINGS["SALARY_ADJUSTMENT"]
    person = Person.objects.create(
        employee_no="MCE000000000004",
        name="刘欣炆",
        company=approval_config.company,
        person_type="INTERNAL",
    )
    pm = FeishuPersonMapping.objects.create(
        app_id=approval_config.app_id,
        tenant=approval_config.tenant,
        person=person,
        employee_no_snapshot=person.employee_no,
        open_id="ou_liu_salary",
        user_id="2cg1aa1c",
    )
    detail = ApprovalInstanceDetail(
        instance_code="sal-nested-uid",
        approval_code=mapping.approval_code,
        status="APPROVED",
        reverted=False,
        initiator_open_id="ou_other",
        controls=(
            {
                "id": "widget-custom-mutable",
                "type": "mutableGroup",
                "value": [
                    {
                        "id": mapping.subject_widget_id,
                        "type": "contact",
                        "value": ["2cg1aa1c"],
                    }
                ],
            },
            {
                "id": mapping.fields["effective_date"],
                "type": "date",
                "value": "2026-12-15T00:00:00+08:00",
            },
        ),
        start_time=datetime(2026, 12, 4, 1, 0, tzinfo=UTC),
        end_time=datetime(2026, 12, 4, 2, 0, tzinfo=UTC),
    )
    event, created = _record(approval_config, detail)
    assert created is True
    assert event.occurred_at == detail.end_time
    enrich_approval_display(
        event.pk,
        _payload=ApprovalDisplayDetail(
            instance=detail, serial_number="202612040106", form_fields={}
        ),
    )
    from zoneinfo import ZoneInfo

    projection = ApprovalDisplayMetadata.objects.get(source_event=event)
    assert projection.person_mapping_id == pm.pk
    assert projection.effective_at is not None
    assert (
        projection.effective_at.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
        == "2026-12-15"
    )


def test_repeated_poll_after_webhook_does_not_duplicate_api_poll_events(approval_config):
    start = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
    end = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
    detail = ApprovalInstanceDetail(
        instance_code="inst-dedup-1",
        approval_code=OUTING_CODE,
        status="APPROVED",
        reverted=False,
        initiator_open_id="ou_test",
        controls=(),
        start_time=start,
        end_time=end,
    )
    first, c1 = approval_display_sync._record(approval_config, detail)
    IntegrationInboxEvent.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        app_id=approval_config.app_id,
        tenant=approval_config.tenant,
        external_event_id="ws-after-1",
        instance_code="inst-dedup-1",
        approval_code=OUTING_CODE,
        approval_status="APPROVED",
        event_id="ws:after-1",
        event_key="ws:after-1",
        provider=approval_display_sync.PROVIDER,
        transport="SDK_WEBSOCKET",
        status="OBSERVED",
        event_type="approval_instance",
        correlation_key=first.correlation_key,
        event_version=first.event_version + 1000,
        payload_hash="ws-hash",
        verified_at=end,
        occurred_at=end,
    )
    second, c2 = approval_display_sync._record(approval_config, detail)
    third, c3 = approval_display_sync._record(approval_config, detail)
    assert (c1, c2, c3) == (True, True, False)
    assert second.pk == third.pk
    assert (
        IntegrationInboxEvent.objects.filter(
            instance_code="inst-dedup-1", transport="API_POLL"
        ).count()
        == 2
    )


def test_extract_hr_display_form_includes_probation_narratives_and_resignation_reason():
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.feishu.hr_approval_forms import extract_hr_display_form

    long_summary = "阶段总结：" + ("完成标注交付。" * 200)
    probation = extract_hr_display_form(
        DISPLAY_MAPPINGS["PROBATION_CONVERSION"],
        [
            {"id": "widget15995581416830001", "type": "date", "value": "2026-10-29T00:00:00+08:00"},
            {"id": "widget15995581782610001", "type": "textarea", "value": long_summary},
            {"id": "widget17889192610250001", "type": "textarea", "value": "坦诚清晰，结果导向"},
            {"id": "widget17889195746900001", "type": "textarea", "value": "深耕项目交付管理"},
        ],
    )
    assert probation["summary"] == long_summary
    assert probation["values_statement"] == "坦诚清晰，结果导向"
    assert probation["career_plan"] == "深耕项目交付管理"

    resignation = extract_hr_display_form(
        DISPLAY_MAPPINGS["RESIGNATION"],
        [
            {"id": "widget16510500562920001", "type": "date", "value": "2026-12-31T00:00:00+08:00"},
            {"id": "widget16510500485890001", "type": "textarea", "value": "个人职业发展规划"},
            {"id": "widget17889510181050001", "type": "contact", "value": ["交接同事"]},
        ],
    )
    assert resignation == {
        "last_workday": "2026-12-31T00:00:00+08:00",
        "reason": "个人职业发展规划",
        "handover_count": "1",
    }


def test_position_transfer_intern_location_change_matches_only_verified_mapping(
    approval_config, settings
):
    from modules.hr.models import Person
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.feishu.hr_approval_forms import extract_hr_display_form
    from modules.integration.models import ApprovalDisplayMetadata, FeishuPersonMapping
    from modules.integration.use_cases.approval_display_metadata import enrich_approval_display
    from modules.integration.use_cases.approval_display_sync import _record

    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = approval_config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = [approval_config.tenant.tenant_key]
    mapping = DISPLAY_MAPPINGS["POSITION_TRANSFER"]

    person = Person.objects.create(
        employee_no="MCE00009999",
        name="实习生张三",
        company=approval_config.company,
        person_type="INTERNAL",
    )
    controls = (
        {
            "id": mapping.subject_widget_id,
            "type": "contact",
            "open_ids": ["ou_intern_transfer"],
            "value": ["uid_intern_transfer"],
        },
        {"id": "widget17890161568090001", "type": "radioV2", "value": "实习生工作地点变更"},
        {"id": "widget17890163421450001", "type": "radioV2", "value": "线上转线下"},
        {"id": "widget17890243254270001", "type": "checkboxV2", "value": ["AI数据交付中心"]},
        {"id": "widget17917966018810001", "type": "radioV2", "value": "渝-金山中心"},
    )
    detail = ApprovalInstanceDetail(
        instance_code="pt-intern-202612100049",
        approval_code=mapping.approval_code,
        status="PENDING",
        reverted=False,
        initiator_open_id="ou_intern_transfer",
        controls=controls,
        start_time=datetime(2026, 12, 10, 1, 0, tzinfo=UTC),
        end_time=None,
    )
    form_fields = extract_hr_display_form(mapping, controls)
    event, created = _record(approval_config, detail)
    assert created is True

    class NoopContact:
        def fetch_contact_reference(self, user_id, user_id_type=None):
            return {"open_id": user_id, "name": "实习生张三", "employee_no": ""}

    # Without a verified HR-app FeishuPersonMapping, never fuzzy-match by name.
    enrich_approval_display(
        event.pk,
        _payload=ApprovalDisplayDetail(
            instance=detail, serial_number="202612100049", form_fields=form_fields
        ),
        contact_client=NoopContact(),
    )
    projection = ApprovalDisplayMetadata.objects.get(source_event=event)
    assert projection.person_mapping_id is None
    assert projection.unmatched_reason_code == "feishu_mapping_missing"
    assert projection.subject_ref_name == "实习生张三"
    assert projection.outing_fields["application_type"] == "实习生工作地点变更"
    assert projection.outing_fields["location_change_mode"] == "线上转线下"
    assert projection.outing_fields["current_department"] == "AI数据交付中心"
    assert projection.outing_fields["target_work_location"] == "渝-金山中心"

    # Mismatched employee_no_snapshot also stays unbound.
    pm = FeishuPersonMapping.objects.create(
        app_id=approval_config.app_id,
        tenant=approval_config.tenant,
        person=person,
        employee_no_snapshot="MCE_STALE",
        open_id="ou_intern_transfer",
        user_id="uid_intern_transfer",
    )
    enrich_approval_display(
        event.pk,
        _payload=ApprovalDisplayDetail(
            instance=detail, serial_number="202612100049", form_fields=form_fields
        ),
    )
    projection.refresh_from_db()
    assert projection.person_mapping_id is None

    # Once HR-app mapping is consistent with Person.employee_no & company, binding succeeds.
    pm.employee_no_snapshot = person.employee_no
    pm.save(update_fields=["employee_no_snapshot"])
    enrich_approval_display(
        event.pk,
        _payload=ApprovalDisplayDetail(
            instance=detail, serial_number="202612100049", form_fields=form_fields
        ),
    )
    projection.refresh_from_db()
    assert projection.person_mapping_id == pm.pk


def test_pending_approval_recheck_skips_duplicate_timeline_events(approval_config, settings):
    from uuid import uuid4

    from django.utils import timezone

    from modules.iam.models import User
    from modules.integration.feishu.approval_field_mapping import MAPPINGS
    from modules.integration.models import ApprovalExecutionJob, ApprovalExecutionPolicy
    from modules.integration.use_cases import approval_execution

    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = approval_config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = [approval_config.tenant.tenant_key]

    principal = User.objects.create(username="exec-dedup-admin", is_active=True)
    now = timezone.now()
    policy = ApprovalExecutionPolicy.objects.create(
        config=approval_config,
        enabled=True,
        enabled_types=["RESIGNATION"],
        started_at=now - timedelta(days=2),
        principal=principal,
        valid_until=now + timedelta(days=30),
    )
    resignation_code = MAPPINGS["RESIGNATION"].approval_code
    job = ApprovalExecutionJob.objects.create(
        policy=policy,
        config=approval_config,
        instance_code="inst-pending-dedup-1",
        approval_code=resignation_code,
        state="RUNNING",
        fence=uuid4(),
        lease_until=now + timedelta(minutes=5),
    )
    detail = ApprovalInstanceDetail(
        instance_code="inst-pending-dedup-1",
        approval_code=resignation_code,
        status="PENDING",
        reverted=False,
        initiator_open_id="ou_resign_1",
        controls=({"id": "widget16510500485890001", "type": "textarea", "value": "个人原因"},),
        start_time=now - timedelta(hours=1),
        end_time=None,
    )

    first = approval_execution._confirm(job, detail)
    assert isinstance(first, IntegrationInboxEvent)
    first.status = "PROCESSED"
    first.save(update_fields=["status"])

    # Second poll with identical PENDING state reuses the existing event and increments check_count.
    job.fence = uuid4()
    job.lease_until = now + timedelta(minutes=10)
    job.save(update_fields=["fence", "lease_until"])
    second = approval_execution._confirm(job, detail)
    assert isinstance(second, tuple) and second[0] == "UNCHANGED_PENDING"
    assert (
        IntegrationInboxEvent.objects.filter(
            instance_code="inst-pending-dedup-1", transport="API_CONFIRMED"
        ).count()
        == 1
    )
    first.refresh_from_db()
    assert first.details["check_count"] == 2
    assert first.details.get("last_checked_at") is not None


def test_unmatched_approval_diagnostics_cover_all_six_reasons_and_rematch(
    approval_config, settings, monkeypatch
):
    from django.http import Http404
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.audit.models import BusinessOperation
    from modules.hr.models import Person
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.models import (
        ApprovalDisplayMetadata,
        FeishuPersonMapping,
        FeishuTenant,
        IntegrationInboxEvent,
    )
    from modules.integration.use_cases.approval_display import (
        approval_display_detail,
        approval_display_page,
        rematch_approval_display,
    )
    from modules.integration.use_cases.approval_display_metadata import (
        UNMATCHED_REASONS,
        enrich_approval_display,
    )
    from modules.integration.use_cases.approval_display_sync import _record
    from modules.organization.models import Organization

    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = approval_config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = [approval_config.tenant.tenant_key]
    mapping = DISPLAY_MAPPINGS["POSITION_TRANSFER"]

    class FakeContactClient:
        def __init__(self, directory):
            self.directory = directory

        def fetch_contact_reference(self, user_id, user_id_type=None):
            return self.directory.get(
                user_id, {"open_id": user_id, "user_id": "", "employee_no": "", "name": ""}
            )

    def make_transfer(instance_code, controls, initiator="ou_initiator"):
        detail = ApprovalInstanceDetail(
            instance_code=instance_code,
            approval_code=mapping.approval_code,
            status="PENDING",
            reverted=False,
            initiator_open_id=initiator,
            controls=controls,
            start_time=datetime(2026, 12, 10, 2, 0, tzinfo=UTC),
            end_time=None,
        )
        event, _ = _record(approval_config, detail)
        return event, ApprovalDisplayDetail(
            instance=detail, serial_number=f"SN-{instance_code}", form_fields={}
        )

    # 1. subject_missing: empty contact widget -> keeps initiator display ref, never binds by name.
    Person.objects.create(
        employee_no="MCE90001",
        name="发起人甲",
        company=approval_config.company,
        person_type="INTERNAL",
    )
    contacts = FakeContactClient(
        {
            "ou_initiator": {
                "open_id": "ou_initiator",
                "name": "发起人甲",
                "employee_no": "MCE90001",
            },
            "ou_unmapped": {"open_id": "ou_unmapped", "name": "张三", "employee_no": "MCE88888"},
        }
    )
    ev_missing, pl_missing = make_transfer(
        "inst-missing",
        ({"id": mapping.subject_widget_id, "type": "contact", "open_ids": [], "value": []},),
    )
    enrich_approval_display(ev_missing.pk, _payload=pl_missing, contact_client=contacts)
    meta_missing = ApprovalDisplayMetadata.objects.get(source_event=ev_missing)
    assert meta_missing.person_mapping_id is None
    assert meta_missing.unmatched_reason_code == "subject_missing"
    assert meta_missing.subject_ref_name == "发起人甲"
    assert meta_missing.subject_ref_employee_no == "MCE90001"

    # 2. subject_ambiguous: multiple open_ids in contact widget.
    ev_ambig, pl_ambig = make_transfer(
        "inst-ambig",
        (
            {
                "id": mapping.subject_widget_id,
                "type": "contact",
                "open_ids": ["ou_a", "ou_b"],
                "value": ["u_a", "u_b"],
            },
        ),
    )
    enrich_approval_display(ev_ambig.pk, _payload=pl_ambig, contact_client=contacts)
    meta_ambig = ApprovalDisplayMetadata.objects.get(source_event=ev_ambig)
    assert meta_ambig.person_mapping_id is None
    assert meta_ambig.unmatched_reason_code == "subject_ambiguous"

    # 3. feishu_mapping_missing: never binds even when Person with same name & employee_no exists.
    Person.objects.create(
        employee_no="MCE88888",
        name="张三",
        company=approval_config.company,
        person_type="INTERNAL",
    )
    ev_nomap, pl_nomap = make_transfer(
        "inst-nomap",
        (
            {
                "id": mapping.subject_widget_id,
                "type": "contact",
                "open_ids": ["ou_unmapped"],
                "value": ["uid_unmapped"],
            },
        ),
    )
    enrich_approval_display(ev_nomap.pk, _payload=pl_nomap, contact_client=contacts)
    meta_nomap = ApprovalDisplayMetadata.objects.get(source_event=ev_nomap)
    assert meta_nomap.person_mapping_id is None
    assert meta_nomap.unmatched_reason_code == "feishu_mapping_missing"
    assert meta_nomap.subject_ref_name == "张三"
    assert meta_nomap.subject_ref_employee_no == "MCE88888"

    # 4. person_not_internal: mapping points to EXTERNAL person.
    ext_person = Person.objects.create(
        employee_no="EXT0001",
        name="外部人员乙",
        company=approval_config.company,
        person_type="EXTERNAL",
    )
    FeishuPersonMapping.objects.create(
        app_id=approval_config.app_id,
        tenant=approval_config.tenant,
        person=ext_person,
        employee_no_snapshot="EXT0001",
        open_id="ou_ext",
        user_id="uid_ext",
    )
    ev_ext, pl_ext = make_transfer(
        "inst-ext",
        (
            {
                "id": mapping.subject_widget_id,
                "type": "contact",
                "open_ids": ["ou_ext"],
                "value": ["uid_ext"],
            },
        ),
    )
    enrich_approval_display(ev_ext.pk, _payload=pl_ext, contact_client=contacts)
    meta_ext = ApprovalDisplayMetadata.objects.get(source_event=ev_ext)
    assert meta_ext.person_mapping_id is None
    assert meta_ext.unmatched_reason_code == "person_not_internal"
    assert meta_ext.subject_ref_name == "外部人员乙"
    assert meta_ext.subject_ref_employee_no == "EXT0001"

    # 5. company_mismatch: internal person has null company or different company.
    other_company = Organization.objects.create(
        organization_code="OTHER-CO",
        organization_name="其他主体",
        organization_type="COMPANY",
    )
    comp_person = Person.objects.create(
        employee_no="MCE70001",
        name="跨公司丙",
        company=other_company,
        person_type="INTERNAL",
    )
    comp_pm = FeishuPersonMapping.objects.create(
        app_id=approval_config.app_id,
        tenant=approval_config.tenant,
        person=comp_person,
        employee_no_snapshot="MCE70001",
        open_id="ou_comp",
        user_id="uid_comp",
    )
    ev_comp, pl_comp = make_transfer(
        "inst-comp",
        (
            {
                "id": mapping.subject_widget_id,
                "type": "contact",
                "open_ids": ["ou_comp"],
                "value": ["uid_comp"],
            },
        ),
    )
    enrich_approval_display(ev_comp.pk, _payload=pl_comp, contact_client=contacts)
    meta_comp = ApprovalDisplayMetadata.objects.get(source_event=ev_comp)
    assert meta_comp.person_mapping_id is None
    assert meta_comp.unmatched_reason_code == "company_mismatch"
    assert meta_comp.subject_ref_name == "跨公司丙"
    assert meta_comp.subject_ref_employee_no == "MCE70001"

    # 6. employee_no_mismatch: mapping snapshot != Person.employee_no.
    comp_person.company = approval_config.company
    comp_person.save(update_fields=["company"])
    comp_pm.employee_no_snapshot = "MCE_OLD"
    comp_pm.save(update_fields=["employee_no_snapshot"])
    enrich_approval_display(ev_comp.pk, _payload=pl_comp, contact_client=contacts)
    meta_comp.refresh_from_db()
    assert meta_comp.person_mapping_id is None
    assert meta_comp.unmatched_reason_code == "employee_no_mismatch"

    # API list/detail exposure + search by Feishu ref + rematch endpoint permission & success.
    activate_granular_permissions()
    hr_user, hr_person = create_ready_actor(settings, suffix="rematch-hr")
    grant_operation(hr_person, "integration.view_approval_events", scope="all")
    grant_operation(hr_person, "hr.view_people", scope="all")
    scoped_user, scoped_person = create_ready_actor(settings, suffix="rematch-self")
    grant_operation(scoped_person, "integration.view_approval_events", scope="self")
    grant_operation(scoped_person, "hr.view_people", scope="self")

    actor_tenant, _ = FeishuTenant.objects.get_or_create(
        tenant_key=settings.FEISHU_ALLOWED_TENANT_KEYS[0]
    )
    approval_config.tenant = actor_tenant
    approval_config.save(update_fields=["tenant"])
    comp_pm.tenant = actor_tenant
    comp_pm.save(update_fields=["tenant"])
    IntegrationInboxEvent.objects.filter(config=approval_config).update(tenant=actor_tenant)

    page = approval_display_page(hr_user, q="跨公司丙")
    assert page["count"] == 1
    assert page["items"][0]["instance_code"] == "inst-comp"
    assert page["items"][0]["subject_ref_name"] == "跨公司丙"
    assert page["items"][0]["unmatched_reason_code"] == "employee_no_mismatch"
    assert page["items"][0]["unmatched_reason"] == UNMATCHED_REASONS["employee_no_mismatch"]

    # Non-full-scope user cannot view or rematch an unmatched approval.
    from django.core.exceptions import PermissionDenied

    with pytest.raises((Http404, PermissionDenied)):
        rematch_approval_display(scoped_user, "inst-comp")

    # After HR repairs employee_no_snapshot, clicking rematch re-reads & binds cleanly.
    comp_pm.employee_no_snapshot = "MCE70001"
    comp_pm.save(update_fields=["employee_no_snapshot"])

    class FakeApprovalClient:
        def fetch_display_metadata(self, instance_code, approval_code):
            assert instance_code == "inst-comp"
            return pl_comp

    rematched = rematch_approval_display(
        hr_user, "inst-comp", client=FakeApprovalClient(), contact_client=contacts
    )
    assert rematched["person_id"] == comp_person.pk
    assert rematched["employee_no"] == "MCE70001"
    assert rematched["person_name"] == "跨公司丙"
    assert rematched["subject_ref_name"] is None
    assert rematched["subject_ref_employee_no"] is None
    assert rematched["unmatched_reason_code"] is None
    assert rematched["unmatched_reason"] is None
    assert BusinessOperation.objects.filter(action="hr_approval.rematched").exists()
    detail_after = approval_display_detail(hr_user, "inst-comp")
    assert detail_after["person_id"] == comp_person.pk


def test_approved_resignation_approval_dates_filters_status_binding_and_picks_latest(
    settings, approval_config
):
    """只读历史离职审批兜底服务严格校验最新 APPROVED、绑定有效性及多单确定性取最新。"""
    from datetime import UTC, date, datetime
    from zoneinfo import ZoneInfo

    from django.utils import timezone

    from modules.hr.models import Person
    from modules.integration import services as integration_services
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.models import (
        ApprovalDisplayMetadata,
        FeishuPersonMapping,
        IntegrationInboxEvent,
    )

    bj = ZoneInfo("Asia/Shanghai")
    settings.FEISHU_ALLOWED_TENANT_KEYS = [approval_config.tenant.tenant_key]
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = approval_config.app_id
    settings.FEISHU_HR_APP_SECRET = "secret-resign-test"
    resignation_code = DISPLAY_MAPPINGS["RESIGNATION"].approval_code
    now = timezone.now()

    def make_person(code, name):
        return Person.objects.create(
            company=approval_config.company,
            employee_no=code,
            name=name,
            person_type="INTERNAL",
            status="ACTIVE",
            employment_status="LEFT",
        )

    def make_mapping(person, open_id, *, version=1, emp_snapshot=None):
        return FeishuPersonMapping.objects.create(
            app_id=approval_config.app_id,
            tenant=approval_config.tenant,
            person=person,
            open_id=open_id,
            employee_no_snapshot=emp_snapshot or person.employee_no,
            version=version,
        )

    def make_event(instance_code, status, version, *, approval_code=resignation_code):
        return IntegrationInboxEvent.objects.create(
            config=approval_config,
            config_version=approval_config.version,
            app_id=approval_config.app_id,
            tenant=approval_config.tenant,
            provider="FEISHU_APPROVAL_V1",
            transport="API_POLL",
            status="OBSERVED",
            approval_code=approval_code,
            instance_code=instance_code,
            approval_status=status,
            event_version=version,
            external_event_id=f"ext-{instance_code}-{version}",
            event_id=f"ev-{instance_code}-{version}",
            event_key=f"key-{instance_code}-{version}",
            payload_hash="h" * 64,
            verified_at=now,
            occurred_at=now,
        )

    # 1. 多条已通过离职审批：按最新有效最后工作日确定性取最新一条（effective_at 北京时间减 1 天）
    p_multi = make_person("MCE-RES-1", "多单离职")
    m_multi = make_mapping(p_multi, "ou_res_1")
    ev_old = make_event("inst-res-old", "APPROVED", 100)
    ApprovalDisplayMetadata.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        instance_code="inst-res-old",
        approval_code=resignation_code,
        source_event=ev_old,
        source_event_version=100,
        person_mapping=m_multi,
        mapping_version=m_multi.version,
        effective_at=datetime(2026, 6, 11, 0, 0, tzinfo=bj),  # last_workday = 2026-06-10
        outing_fields={"last_workday": "2026-06-10", "feishu_status": "APPROVED"},
        status="READ",
        read_at=now,
    )
    ev_new = make_event("inst-res-new", "APPROVED", 200)
    ApprovalDisplayMetadata.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        instance_code="inst-res-new",
        approval_code=resignation_code,
        source_event=ev_new,
        source_event_version=200,
        person_mapping=m_multi,
        mapping_version=m_multi.version,
        # UTC 2026-07-15T16:00:00Z == 北京 2026-07-16 00:00 -> 减 1 天 = 2026-07-15
        effective_at=datetime(2026, 7, 15, 16, 0, tzinfo=UTC),
        outing_fields={"feishu_status": "APPROVED"},
        status="READ",
        read_at=now,
    )

    # 2. effective_at 为空时降级解析 outing_fields["last_workday"]
    p_field = make_person("MCE-RES-2", "字段兜底离职")
    m_field = make_mapping(p_field, "ou_res_2")
    ev_field = make_event("inst-res-field", "APPROVED", 100)
    ApprovalDisplayMetadata.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        instance_code="inst-res-field",
        approval_code=resignation_code,
        source_event=ev_field,
        source_event_version=100,
        person_mapping=m_field,
        mapping_version=m_field.version,
        effective_at=None,
        outing_fields={"last_workday": "2026-07-20T00:00:00+08:00", "feishu_status": "APPROVED"},
        status="READ",
        read_at=now,
    )

    # 3. 先 APPROVED 后 REVERTED（即便元数据仍停留在旧事件也必须被最新事件拦截）
    p_reverted = make_person("MCE-RES-3", "已撤销离职")
    m_reverted = make_mapping(p_reverted, "ou_res_3")
    ev_rev_old = make_event("inst-res-rev", "APPROVED", 100)
    make_event("inst-res-rev", "REVERTED", 200)
    ApprovalDisplayMetadata.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        instance_code="inst-res-rev",
        approval_code=resignation_code,
        source_event=ev_rev_old,
        source_event_version=100,
        person_mapping=m_reverted,
        mapping_version=m_reverted.version,
        effective_at=datetime(2026, 7, 22, 0, 0, tzinfo=bj),
        outing_fields={"last_workday": "2026-07-21", "feishu_status": "APPROVED"},
        status="READ",
        read_at=now,
    )

    # 4. CANCELED / PENDING / REJECTED 均不得计入
    p_canceled = make_person("MCE-RES-4", "已取消离职")
    m_canceled = make_mapping(p_canceled, "ou_res_4")
    ev_can = make_event("inst-res-can", "CANCELED", 100)
    ApprovalDisplayMetadata.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        instance_code="inst-res-can",
        approval_code=resignation_code,
        source_event=ev_can,
        source_event_version=100,
        person_mapping=m_canceled,
        mapping_version=m_canceled.version,
        effective_at=datetime(2026, 7, 23, 0, 0, tzinfo=bj),
        status="READ",
        read_at=now,
    )

    # 5. 映射版本失效不得计入
    p_stale_bind = make_person("MCE-RES-5", "绑定失效离职")
    m_stale_bind = make_mapping(p_stale_bind, "ou_res_5", version=2)
    ev_stale = make_event("inst-res-stale", "APPROVED", 100)
    ApprovalDisplayMetadata.objects.create(
        config=approval_config,
        config_version=approval_config.version,
        instance_code="inst-res-stale",
        approval_code=resignation_code,
        source_event=ev_stale,
        source_event_version=100,
        person_mapping=m_stale_bind,
        mapping_version=1,
        effective_at=datetime(2026, 7, 24, 0, 0, tzinfo=bj),
        status="READ",
        read_at=now,
    )

    result = integration_services.approved_resignation_approval_dates(
        [p_multi.pk, p_field.pk, p_reverted.pk, p_canceled.pk, p_stale_bind.pk]
    )

    assert result == {
        p_multi.pk: date(2026, 7, 15),
        p_field.pk: date(2026, 7, 20),
    }
