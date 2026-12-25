"""回归测试：飞书人事审批 5 项线上缺陷与职能部门候选人培训闭环。

覆盖：
1. 个人信息变更审批真实带「变更」后缀选项校验（5 项全覆盖 + 首尾去空格 + 非法项拦截）；
2. 职能部门归属候选人：核对归属、扫码签退、部门经理逐日评定、跨部门越权 403 与修复排期；
3. 招聘编号 number_scope 允许 offers=[]，仅以 1.0 候选人库查重并解锁入职资料链接；
4. 飞书审批执行引擎：轮询去重、阶梯退避、每 2 小时兜底补拉、时间线折叠与安全清理命令。
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr.models import (
    Candidate,
    CandidateNumberCounter,
    CandidateSourceRecord,
    CandidateTrainingWriteback,
    PersonnelChange,
    ProjectTrainingEnrollment,
)
from modules.hr.use_cases import (
    formal_candidate_intake,
    formal_candidate_queries,
    project_training,
    training_checkouts,
    training_reminders,
)
from modules.iam.models import IntegrationAuthorityGrant, User
from modules.integration import services as integration_services
from modules.integration.feishu.approval_client import (
    ApprovalInstanceDetail,
    ApprovalInstancePage,
    ApprovalReadError,
    FeishuApprovalClient,
)
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.feishu.approval_subject import ApprovalSubjectError
from modules.integration.feishu.candidate_reader import CANDIDATE_TYPES
from modules.integration.models import (
    ApprovalEvidence,
    ApprovalExecutionJob,
    ApprovalExecutionPolicy,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationInboxEvent,
)
from modules.integration.use_cases import (
    approval_display,
    approval_event_pruning,
    approval_execution,
    candidate_sync,
    personal_information,
)
from modules.integration.use_cases.approval_inbox import PROVIDER, scoped_digest
from modules.integration.use_cases.candidate_sync_config import current_candidate_sync_config
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset, Organization

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 一、主库个人信息变更审批：真实带「变更」后缀选项校验
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change_type", "field_values", "expected_bucket", "expected_key", "expected_val"),
    [
        ("联系电话变更", {"phone": "13800138000"}, "values", "phone", "13800138000"),
        (
            "联系地址变更",
            {"address": "重庆市渝北区星光大道1号"},
            "values",
            "address",
            "重庆市渝北区星光大道1号",
        ),
        (
            " 紧急联系人变更 ",
            {
                "emergency_contact": "张紧急",
                "emergency_relation": "配偶",
                "emergency_phone": "13900139000",
            },
            "values",
            "emergency_name",
            "张紧急",
        ),
        (
            "毕业院校变更",
            {
                "school": "重庆大学",
                "graduation_month": "2024-06",
                "major": "软件工程",
                "education": "本科",
            },
            "values",
            "school",
            "重庆大学",
        ),
        (
            "银行卡变更",
            {
                "bank_name": "招商银行",
                "bank_branch": "重庆分行",
                "bank_account": "6225880112345678",
            },
            "bank",
            "bank_name",
            "招商银行",
        ),
        ("联系方式变更", {"phone": "13700137000"}, "values", "phone", "13700137000"),
    ],
)
def test_part1_personal_info_accepts_real_feishu_change_suffix_options(
    change_type, field_values, expected_bucket, expected_key, expected_val
):
    mapping = MAPPINGS["PERSONAL_INFO_CHANGE"]
    controls = [
        {"id": mapping.fields["change_types"], "value": [change_type]},
        *[{"id": mapping.fields[k], "value": v} for k, v in field_values.items()],
    ]
    detail = SimpleNamespace(controls=controls)
    values, bank, files = personal_information.approved_payload(detail)
    target = {"values": values, "bank": bank, "files": files}[expected_bucket]
    assert target[expected_key] == expected_val


def test_part1_personal_info_still_rejects_unknown_change_types():
    mapping = MAPPINGS["PERSONAL_INFO_CHANGE"]
    detail = SimpleNamespace(
        controls=[
            {"id": mapping.fields["change_types"], "value": ["非法类型变更"]},
            {"id": mapping.fields["phone"], "value": "13800138000"},
        ]
    )
    with pytest.raises(ApprovalSubjectError, match="personal_info_change_types_invalid"):
        personal_information.approved_payload(detail)


# ---------------------------------------------------------------------------
# 二、职能部门归属：扫码签退 / 人工关联 / 部门经理评定 / 跨部门越权拦截
# ---------------------------------------------------------------------------


def _seed_calendar_for_company(company, user, start_day: date, days_count: int = 15):
    ds, _ = HolidayCalendarDataset.objects.get_or_create(
        year=start_day.year,
        defaults={
            "digest": "c" * 64,
            "source_url": "https://example.invalid/cal-dept-train",
            "papers": [],
            "days": [],
        },
    )
    for offset in range(days_count):
        day = start_day + timedelta(days=offset)
        CompanyCalendarDay.objects.update_or_create(
            company=company,
            day=day,
            defaults={
                "is_working_day": day.weekday() < 5,
                "category": "WEEKDAY" if day.weekday() < 5 else "WEEKEND",
                "source": "HOLIDAY_CN",
                "dataset": ds,
                "updated_by": user,
            },
        )


def test_part2_department_training_checkout_assessment_scope_isolation_and_repair(
    settings, monkeypatch
):
    settings.HR_ONBOARDING_ENABLED = True
    activate_granular_permissions()
    monkeypatch.setattr(
        integration_services, "active_candidate_number_scope_digest", lambda: "b" * 64
    )
    monkeypatch.setattr("modules.hr.use_cases.training_effects._enqueue", lambda pk: None)

    hr_user, hr_person = create_ready_actor(settings, suffix="dept-hr")
    company = attach_company_fixture(hr_person)
    for code in (
        "hr.view_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.assess_onboarding_candidates",
        "hr.review_training_checkout",
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_cases",
        "hr.view_training_subsidy_amount",
    ):
        grant_operation(hr_person, code, scope="all")

    dept_mgr_user, dept_mgr_person = create_ready_actor(settings, suffix="dept-mgr")
    dept_mgr_person.company = company
    dept_mgr_person.save(update_fields=["company"])
    grant_operation(dept_mgr_person, "hr.view_onboarding_candidates", scope="all")
    grant_operation(dept_mgr_person, "hr.assess_onboarding_candidates", scope="all")

    other_mgr_user, other_mgr_person = create_ready_actor(settings, suffix="other-mgr")
    other_mgr_person.company = company
    other_mgr_person.save(update_fields=["company"])
    grant_operation(other_mgr_person, "hr.view_onboarding_candidates", scope="all")
    grant_operation(other_mgr_person, "hr.assess_onboarding_candidates", scope="all")

    dept_a = Organization.objects.create(
        organization_code="DEPT_FUNC_A",
        organization_name="产研职能部",
        organization_type="DEPARTMENT",
        status="ACTIVE",
        company=company,
        parent=company,
        manager_user=dept_mgr_user,
    )
    Organization.objects.create(
        organization_code="DEPT_FUNC_B",
        organization_name="市场职能部",
        organization_type="DEPARTMENT",
        status="ACTIVE",
        company=company,
        parent=company,
        manager_user=other_mgr_user,
    )

    today = timezone.now().astimezone(training_checkouts.BUSINESS_TZ).date()
    # 先不补企业日历以验证 repair_training_schedule，再验证补齐日历后可修复
    snapshot = {
        "name": "职能新人甲",
        "phone": "13911112222",
        "role": "产品专员",
        "department": "产研职能部",
        "arrival_date": today.isoformat(),
        "first_day_status": "培训中",
        "recruitment_number": "REC-DEPT-001",
    }
    source_digest = "a" * 64
    formal_candidate_intake.apply_formal_candidate_observation(
        source=source_digest,
        record_id="recDept001",
        batch_id=1,
        mapping_version=1,
        observed_at=timezone.now(),
        source_modified_ms=1000,
        snapshot=snapshot,
        is_part_time=False,
        kind="arrival",
        business_date=today,
        conditions={"arrival_from": today.isoformat(), "arrival_through": today.isoformat()},
        scope_map={"projects": {}, "departments": {"产研职能部": dept_a.pk}},
        number_status="ready",
        number_scope_digest="b" * 64,
        actor=hr_user,
        training_flow="project_v1",
    )
    candidate = Candidate.objects.get(source_key=f"feishu-candidate:{source_digest}:recDept001")
    assert candidate.training_project_id is None
    assert candidate.training_department_id == dept_a.pk
    assert formal_candidate_intake.formal_training_scope_confirmed(candidate) is True

    # 1) 扫码签退自动关联职能部门并创建 department enrollment（project=None, locked_days=3）
    checkout_row = training_checkouts.submit_training_checkout(
        name="职能新人甲",
        phone="13911112222",
        training_location="金山大厦4108",
        intention="participate",
        language="非小语种项目选此项",
    )
    assert checkout_row["match_state"] == "matched"
    enrollment = ProjectTrainingEnrollment.objects.get(candidate=candidate)
    assert enrollment.project_id is None
    assert enrollment.department_id == dept_a.pk
    assert enrollment.locked_days == 3
    assert enrollment.deadline_on is None  # 尚缺日历

    # XOR 约束校验：同时为空或同时非空必须被数据库拒绝
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectTrainingEnrollment.objects.filter(pk=enrollment.pk).update(department=None)

    # 2) 项目在项人员统计与提醒调度均安全忽略 department enrollment（零空指针）
    assert project_training.project_training_personnel_states([99999]) == {}
    assert training_reminders.schedule_training_operations()["reminders"] == 0

    # 3) 跨部门经理（dept_b）无权查看/修复/评定/重试回写
    with pytest.raises(PermissionDenied):
        project_training.project_training_detail(other_mgr_user, candidate.pk)
    with pytest.raises(PermissionDenied):
        project_training.repair_training_schedule(other_mgr_user, candidate.pk)
    with pytest.raises(PermissionDenied):
        project_training.assess_project_training(
            other_mgr_user,
            candidate.pk,
            outcome="passed",
            expected_version=enrollment.version,
        )

    # 4) 补齐日历后，本部门经理可执行修复排期
    _seed_calendar_for_company(company, hr_user, today, days_count=15)
    repaired = project_training.repair_training_schedule(dept_mgr_user, candidate.pk)
    assert repaired["department_id"] == dept_a.pk
    assert repaired["project_id"] is None
    assert repaired["deadline_on"] is not None
    assert repaired["can_assess"] is True

    # 5) 候选人详情接口正常返回 department_id 与 configured_training_days=3
    detail = formal_candidate_queries.candidate_detail(dept_mgr_user, candidate.pk)
    assert detail["configured_training_days"] == 3
    assert detail["project_training"]["department_id"] == dept_a.pk
    assert detail["project_training"]["can_assess"] is True

    # 6) 本部门经理执行逐日淘汰评定并核定补贴天数
    enrollment.refresh_from_db()
    assessed = project_training.assess_project_training(
        dept_mgr_user,
        candidate.pk,
        outcome="eliminated",
        expected_version=enrollment.version,
        subsidy_days="1.5",
        day=2,
    )
    assert assessed["state"] == "eliminated"
    assert assessed["assessed_day"] == 2

    # 7) 本部门经理可重试回写，跨部门经理被拒 403
    wb = (
        CandidateTrainingWriteback.objects.filter(candidate=candidate).order_by("-revision").first()
    )
    assert wb is not None
    wb.state = "failed"
    wb.error_code = "training_source_unavailable"
    wb.save(update_fields=["state", "error_code"])
    with pytest.raises(PermissionDenied):
        project_training.retry_training_writeback(other_mgr_user, candidate.pk)
    retried = project_training.retry_training_writeback(dept_mgr_user, candidate.pk)
    assert retried["writeback_state"] == "pending"


# ---------------------------------------------------------------------------
# 三、number_scope 允许 offers=[]（仅以 1.0 候选人库为唯一查重源）并解锁入职资料链接
# ---------------------------------------------------------------------------


def test_part3_number_scope_empty_offers_verifies_uniqueness_and_unlocks_material_link(
    settings, monkeypatch
):
    settings.HR_ONBOARDING_ENABLED = True
    settings.ONBOARDING_MATERIALS_ENABLED = True
    settings.FEISHU_CANDIDATE_SYNC_ENABLED = True
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    settings.FEISHU_HR_APP_ID = "hr-app"
    settings.FEISHU_HR_APP_SECRET = "local-test"
    actor, person = create_ready_actor(settings, suffix="cand-scope-empty")
    activate_granular_permissions()
    CandidateNumberCounter.objects.update_or_create(
        pk=1, defaults={"high_water": 100, "initialized_at": timezone.now()}
    )
    company = attach_company_fixture(person)
    dept = Organization.objects.create(
        organization_code="DEPT_SCOPE_EMPTY",
        organization_name="测试职能部",
        organization_type="DEPARTMENT",
        status="ACTIVE",
        company=company,
        parent=company,
    )
    settings.FEISHU_CANDIDATE_SYNC_SOURCE = {
        "tenant_key": "test-tenant",
        "base_id": "base-id",
        "table_id": "candidate-table",
        "mapping_version": 1,
        "internal_roles": ["工程师"],
        "fields": {key: f"fld-{key}" for key in CANDIDATE_TYPES},
        "scope_map": {"projects": {}, "departments": {"测试职能部": dept.pk}},
        "number_scope": {"reference": "candidate-master-only", "offers": []},
    }
    monkeypatch.setattr(candidate_sync, "_enqueue", lambda pk: None)

    config = current_candidate_sync_config()
    assert config.offer_number_sources == ()
    assert len(config.number_scope_digest) == 64

    midnight = datetime(2026, 12, 20, 16, tzinfo=UTC)
    stamp = int(midnight.timestamp() * 1000)

    class Reader:
        def __init__(self, source):
            self.source = source

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor=""):
            return (
                [
                    {
                        "record_id": "recUnique01",
                        "last_modified_time": stamp,
                        "fields": {
                            "name": [{"type": "text", "text": "唯一编号新人"}],
                            "recruitment_number": "ZPL2026120001",
                            "arrival_date": stamp,
                            "first_day_status": "培训中",
                            "role": "工程师",
                            "department": {"type": 3, "value": ["测试职能部"]},
                        },
                    }
                ],
                "",
                1,
            )

        def number_hits(self, field_name, number):
            return {"recUnique01"} if number == "ZPL2026120001" else set()

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    for code in (
        "integration.sync_candidates",
        "hr.view_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.assess_onboarding_candidates",
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_cases",
        "hr.issue_onboarding_material_links",
    ):
        grant_operation(person, code, scope="all")

    receipt = candidate_sync.request_candidate_sync(
        actor,
        kind="arrival",
        request_key="empty-offers-verify-1",
        arrival_from=date(2026, 12, 19),
        arrival_through=date(2026, 12, 22),
    )
    job = candidate_sync.CandidateSyncJob.objects.get(public_id=receipt["id"])
    state = candidate_sync.run_candidate_sync(job.pk)
    assert list(job.items.values_list("issue", "outcome", "state")) == [("", "created", "COMPLETE")]
    assert state == "SUCCEEDED"

    cand = Candidate.objects.get()
    assert cand.details["recruitment_link"] == "ready"
    source_rec = CandidateSourceRecord.objects.get(candidate=cand)
    assert source_rec.number_scope_digest == config.number_scope_digest

    detail = formal_candidate_queries.candidate_detail(actor, cand.pk)
    assert detail["number_verified"] is True
    assert detail["can_issue_material_link"] is True


# ---------------------------------------------------------------------------
# 五、飞书审批执行引擎：去重、阶梯退避、2 小时补拉与冗余事件安全清理
# ---------------------------------------------------------------------------


def _make_approval_exec_fixture(settings):
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "hr-app-exec"
    settings.FEISHU_HR_APP_SECRET = "hr-secret-exec"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-exec"]

    actor, actor_person = create_ready_actor(settings, suffix="appr-exec-admin")
    company = attach_company_fixture(actor_person)
    principal = User(username="appr-exec-principal", is_integration_principal=True)
    principal.set_unusable_password()
    principal.save()
    tenant, _ = FeishuTenant.objects.get_or_create(
        tenant_key="tenant-exec", defaults={"name": "测试租户", "status": "ACTIVE"}
    )
    config = FeishuSyncConfig.objects.create(
        company=company,
        tenant=tenant,
        app_id="hr-app-exec",
        read_enabled=True,
        version=1,
    )
    authority = IntegrationAuthorityGrant.objects.create(
        principal=principal,
        app_id=config.app_id,
        tenant_key=tenant.tenant_key,
        company=company,
        operation="RESIGNATION",
        valid_until=timezone.now() + timedelta(days=30),
    )
    policy = ApprovalExecutionPolicy.objects.create(
        config=config,
        enabled=True,
        enabled_types=["RESIGNATION", "PERSONAL_INFO_CHANGE"],
        started_at=timezone.now() - timedelta(hours=4),
        personal_info_started_at=timezone.now() - timedelta(hours=4),
        valid_until=timezone.now() + timedelta(days=30),
        principal=principal,
    )
    return actor, actor_person, company, tenant, config, authority, policy


def test_part5_applied_polling_dedup_stepped_backoff_and_24h_backfill(
    settings, monkeypatch, django_capture_on_commit_callbacks
):
    actor, actor_person, company, tenant, config, authority, policy = _make_approval_exec_fixture(
        settings
    )
    mapping = MAPPINGS["RESIGNATION"]
    start_time = timezone.now() - timedelta(hours=1)
    detail = ApprovalInstanceDetail(
        instance_code="INST-APPLIED-01",
        approval_code=mapping.approval_code,
        status="APPROVED",
        reverted=False,
        start_time=start_time,
        end_time=start_time + timedelta(minutes=5),
        initiator_open_id="ou_emp_1",
        controls=({"id": mapping.fields["last_workday"], "type": "date", "value": "2026-12-20"},),
    )
    state_fp = scoped_digest(
        "confirm-state",
        config.version,
        policy.version,
        "APPROVED",
        detail.start_time.isoformat(),
        detail.end_time.isoformat(),
        detail.initiator_open_id,
        detail.controls,
    )
    correlation = scoped_digest(config.app_id, tenant.tenant_key, detail.instance_code)
    job = ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code=detail.instance_code,
        approval_code=mapping.approval_code,
        state="APPLIED",
        source_created_at=detail.start_time,
        remote_status="APPROVED",
        next_attempt_at=timezone.now() - timedelta(seconds=1),
    )
    confirmed_event = IntegrationInboxEvent.objects.create(
        config=config,
        config_version=config.version,
        app_id=config.app_id,
        tenant=tenant,
        provider=PROVIDER,
        transport="API_CONFIRMED",
        status="PROCESSED",
        event_id="feishu-api-confirmed:init-applied",
        event_key="init-applied-key",
        external_event_id="fence-0",
        instance_code=detail.instance_code,
        approval_code=mapping.approval_code,
        approval_status="APPROVED",
        event_type="approval_instance",
        correlation_key=correlation,
        event_version=100,
        payload_hash=state_fp,
        occurred_at=start_time,
        verified_at=start_time,
        execution_job=job,
        execution_policy_version=policy.version,
        approval_created_at=detail.start_time,
        details={},
    )
    job.confirmed_event = confirmed_event
    job.save(update_fields=["confirmed_event"])

    # 1) 连续两次 APPLIED 轮询均原地更新 check_count，绝不新增重复 IntegrationInboxEvent
    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", lambda *a, **kw: detail)
    approval_execution.execute_approval_execution_job(job.pk)
    job.refresh_from_db()
    confirmed_event.refresh_from_db()
    assert job.state == "APPLIED"
    assert IntegrationInboxEvent.objects.filter(instance_code=detail.instance_code).count() == 1
    assert confirmed_event.details["check_count"] == 2
    assert confirmed_event.details["last_checked_at"]

    job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    job.save(update_fields=["next_attempt_at"])
    approval_execution.execute_approval_execution_job(job.pk)
    confirmed_event.refresh_from_db()
    assert IntegrationInboxEvent.objects.filter(instance_code=detail.instance_code).count() == 1
    assert confirmed_event.details["check_count"] == 3

    # 2) approval_read_unavailable 采用阶梯退避（60s / 300s / 900s）
    retry_job = ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code="INST-BACKOFF-01",
        approval_code=mapping.approval_code,
        state="PENDING",
    )

    def raise_unavailable(*args, **kwargs):
        raise ApprovalReadError("approval_read_unavailable", retryable=True)

    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", raise_unavailable)
    base_now = timezone.now()
    expected_delays = [60, 300, 900]
    for expected_sec in expected_delays:
        monkeypatch.setattr(timezone, "now", lambda t=base_now: t)
        approval_execution.execute_approval_execution_job(retry_job.pk)
        retry_job.refresh_from_db()
        assert retry_job.state == "FAILED"
        assert retry_job.error_code == "approval_read_unavailable"
        assert retry_job.next_attempt_at == base_now + timedelta(seconds=expected_sec)
        base_now = retry_job.next_attempt_at

    # 3) 每 2 小时兜底补拉近 24 小时 4 类审批：不重复触发已有实例，仅对缺失实例建单入队
    enqueued = []
    monkeypatch.setattr(approval_execution, "_enqueue", lambda pk: enqueued.append(pk))
    monkeypatch.setattr(
        FeishuApprovalClient,
        "list_instances",
        lambda self, code, **kw: ApprovalInstancePage(
            instance_codes=(
                (detail.instance_code, "INST-MISSED-01") if code == mapping.approval_code else ()
            ),
            has_more=False,
            page_token="",
        ),
    )
    with django_capture_on_commit_callbacks(execute=True):
        created = approval_execution.backfill_recent_approval_execution_instances(
            hours=24, limit=100
        )
    assert created == 1
    assert ApprovalExecutionJob.objects.filter(instance_code="INST-MISSED-01").exists()
    assert len(enqueued) == 1
    # 再次补拉完全幂等，不重复建单或入队
    with django_capture_on_commit_callbacks(execute=True):
        assert (
            approval_execution.backfill_recent_approval_execution_instances(hours=24, limit=100)
            == 0
        )
    assert len(enqueued) == 1


def test_part5_prune_redundant_approval_events_command_and_timeline_collapse(settings):
    actor, actor_person, company, tenant, config, authority, policy = _make_approval_exec_fixture(
        settings
    )
    mapping = MAPPINGS["RESIGNATION"]
    inst = "INST-PRUNE-01"
    corr = scoped_digest(config.app_id, tenant.tenant_key, inst)
    now = timezone.now()

    prune_job = ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code=inst,
        approval_code=mapping.approval_code,
        state="APPLIED",
    )
    events = []
    statuses = ["PENDING", "PENDING", "PENDING", "APPROVED", "APPROVED", "APPROVED", "APPROVED"]
    for idx, st in enumerate(statuses, start=1):
        events.append(
            IntegrationInboxEvent.objects.create(
                config=config,
                config_version=1,
                app_id=config.app_id,
                tenant=tenant,
                provider=PROVIDER,
                transport="API_CONFIRMED",
                status="PROCESSED",
                event_id=f"feishu-api-confirmed:prune-{idx}",
                event_key=f"prune-key-{idx}",
                external_event_id=f"f-{idx}",
                instance_code=inst,
                approval_code=mapping.approval_code,
                approval_status=st,
                event_type="approval_instance",
                correlation_key=corr,
                event_version=1000 + idx,
                payload_hash="p" * 64,
                occurred_at=now + timedelta(minutes=idx),
                verified_at=now + timedelta(minutes=idx),
                execution_job=prune_job,
                execution_policy_version=policy.version,
                approval_created_at=now,
                details={},
            )
        )

    # 保护第 5 条事件（被 ApprovalEvidence 与 PersonnelChange 引用）以及最后一条（confirmed_event）
    person_map = FeishuPersonMapping.objects.create(
        tenant=tenant,
        app_id=config.app_id,
        person=actor_person,
        open_id="ou_prune_1",
        employee_no_snapshot=actor_person.employee_no,
    )
    evidence = ApprovalEvidence.objects.create(
        event=events[4],
        person_mapping=person_map,
        mapping_version=person_map.version,
        authority=authority,
        authority_version=authority.version,
        person=actor_person,
        assignment_version=actor_person.assignment_version or 1,
        change_type="RESIGNATION",
        approval_status="APPROVED",
        reverted=False,
        subject_source="SELF_APPLICANT",
        effective_at=now,
        detail_digest="e" * 64,
    )
    PersonnelChange.objects.create(
        person=actor_person,
        company=company,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=now,
        expected_version=actor_person.assignment_version or 1,
        source_key=f"prune-test-{inst}",
        source_event=events[4],
        approval_evidence=evidence,
    )
    prune_job.confirmed_event = events[-1]
    prune_job.save(update_fields=["confirmed_event"])

    # 将历史事件回拨到 10 分钟冷却期之前，并额外追加 3 条必保记录：
    # 1) 冷却期内（2 分钟前更新）2) 非 PROCESSED（FAILED）3) 含人工重试命令 ID
    old_ts = now - timedelta(minutes=20)
    IntegrationInboxEvent.objects.filter(pk__in=[e.pk for e in events]).update(updated_at=old_ts)
    extra_protected = []
    for extra_idx, (st, erp_st, det, age_min) in enumerate(
        [
            ("APPROVED", "FAILED", {}, 20),
            ("APPROVED", "PROCESSED", {"execution_retry_command_id": 77}, 20),
            ("APPROVED", "PROCESSED", {}, 2),
        ],
        start=100,
    ):
        ev = IntegrationInboxEvent.objects.create(
            config=config,
            config_version=1,
            app_id=config.app_id,
            tenant=tenant,
            provider=PROVIDER,
            transport="API_CONFIRMED",
            status=erp_st,
            event_id=f"feishu-api-confirmed:prune-keep-{extra_idx}",
            event_key=f"prune-keep-key-{extra_idx}",
            external_event_id=f"f-keep-{extra_idx}",
            instance_code=inst,
            approval_code=mapping.approval_code,
            approval_status=st,
            event_type="approval_instance",
            correlation_key=corr,
            event_version=1000 + extra_idx,
            payload_hash="p" * 64,
            occurred_at=now - timedelta(minutes=age_min),
            verified_at=now - timedelta(minutes=age_min),
            execution_job=prune_job,
            execution_policy_version=policy.version,
            approval_created_at=now,
            details=det,
        )
        IntegrationInboxEvent.objects.filter(pk=ev.pk).update(
            updated_at=now - timedelta(minutes=age_min)
        )
        extra_protected.append(ev)
    # 再补 1 条末条 APPROVED（早于冷却期），使上述 3 条都位于中间位置以验证过滤保护生效
    tail_ev = IntegrationInboxEvent.objects.create(
        config=config,
        config_version=1,
        app_id=config.app_id,
        tenant=tenant,
        provider=PROVIDER,
        transport="API_CONFIRMED",
        status="PROCESSED",
        event_id="feishu-api-confirmed:prune-tail",
        event_key="prune-tail-key",
        external_event_id="f-tail",
        instance_code=inst,
        approval_code=mapping.approval_code,
        approval_status="APPROVED",
        event_type="approval_instance",
        correlation_key=corr,
        event_version=2000,
        payload_hash="p" * 64,
        occurred_at=old_ts,
        verified_at=old_ts,
        execution_job=prune_job,
        execution_policy_version=policy.version,
        approval_created_at=now,
        details={},
    )
    IntegrationInboxEvent.objects.filter(pk=tail_ev.pk).update(updated_at=old_ts)

    # Timeline 折叠：连续 3 条 PENDING 合并为 1 条，连续 4 条 APPROVED 合并为 1 条
    collapsed = approval_display._collapse_timeline(events)
    assert len(collapsed) == 2
    assert collapsed[0]["feishu_status"] == "PENDING" and collapsed[0]["check_count"] == 3
    assert collapsed[1]["feishu_status"] == "APPROVED" and collapsed[1]["check_count"] == 4

    # 1) 默认 --dry-run 不删除任何行；冷却期内/FAILED/人工重试均绝不进入删除集合
    out = StringIO()
    call_command("prune_redundant_approval_events", stdout=out)
    assert "[dry_run]" in out.getvalue()
    assert "redundant_count=3" in out.getvalue()
    assert "deleted_count=0" in out.getvalue()
    assert IntegrationInboxEvent.objects.filter(instance_code=inst).count() == 11

    # 2) 传 --apply 按批安全删除 3 条，受保护与冷却期/FAILED/人工重试节点 100% 保留
    out_apply = StringIO()
    call_command(
        "prune_redundant_approval_events", "--apply", "--batch-size", "2", stdout=out_apply
    )
    assert "[apply]" in out_apply.getvalue()
    assert "deleted_count=3" in out_apply.getvalue()
    remaining_ids = set(
        IntegrationInboxEvent.objects.filter(instance_code=inst).values_list("pk", flat=True)
    )
    assert remaining_ids == {
        events[0].pk,
        events[3].pk,
        events[4].pk,
        events[6].pk,
        *(e.pk for e in extra_protected),
        tail_ev.pk,
    }
    assert approval_event_pruning.prune_redundant_approval_events(apply=True)["deleted_count"] == 0


def test_part5_audit_p0_compose_and_settings_schedule(settings):
    route = settings.CELERY_TASK_ROUTES[
        "modules.integration.tasks.backfill_recent_approval_execution_instances_task"
    ]
    assert route == {"queue": "hr-approval-execution"}
    beat = settings.CELERY_BEAT_SCHEDULE["backfill-recent-hr-approval-executions"]
    assert beat["task"] == (
        "modules.integration.tasks.backfill_recent_approval_execution_instances_task"
    )
    assert beat["schedule"] == 7200.0
    assert beat["options"] == {"queue": "hr-approval-execution"}

    compose_path = Path(__file__).resolve().parents[3] / "deploy/compose/compose.hr-approval.yaml"
    compose_text = compose_path.read_text(encoding="utf-8")
    assert "'backfill-recent-hr-approval-executions'" in compose_text
    assert "backfill_recent_approval_execution_instances_task" in compose_text
    assert "'queue': 'hr-approval-execution'" in compose_text


def test_part5_audit_p1_rate_limit_codes_and_applied_recheck_protection(settings, monkeypatch):
    _, _, _, _, config, _, policy = _make_approval_exec_fixture(settings)
    # 1) 飞书 JSON 频控与临时 token/繁忙错误码按可重试 approval_read_unavailable 处理
    client = FeishuApprovalClient(app_id=config.app_id)
    for retryable_code in (99991400, 99991663, 1390003):
        transport = httpx.MockTransport(
            lambda req, c=retryable_code: httpx.Response(200, json={"code": c, "msg": "busy"})
        )
        with httpx.Client(transport=transport) as http_client:
            with pytest.raises(ApprovalReadError) as exc_info:
                client._json(http_client, "GET", "https://open.feishu.cn/open-apis/test")
            assert exc_info.value.code == "approval_read_unavailable"
            assert exc_info.value.retryable is True
            assert exc_info.value.upstream_code == retryable_code

    # 非重试业务拒绝码仍归类为 approval_read_rejected，且前端映射表已包含中文文案
    transport_rej = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"code": 1390001, "msg": "denied"})
    )
    with httpx.Client(transport=transport_rej) as http_client:
        with pytest.raises(ApprovalReadError) as exc_info:
            client._json(http_client, "GET", "https://open.feishu.cn/open-apis/test")
        assert exc_info.value.code == "approval_read_rejected"
        assert exc_info.value.retryable is False
    assert "approval_read_rejected" in approval_display.EXECUTION_ERRORS

    # 2) 已生效 APPLIED 作业复核遇读取失败/拒绝/异常时，严禁降级为 REVIEW_REQUIRED 或 FAILED
    mapping = MAPPINGS["RESIGNATION"]
    applied_job = ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code="INST-APPLIED-PROTECT-01",
        approval_code=mapping.approval_code,
        state="APPLIED",
        next_attempt_at=timezone.now() - timedelta(seconds=1),
    )

    # 2a) 可重试读取异常：保持 APPLIED 并按退避排期
    monkeypatch.setattr(
        FeishuApprovalClient,
        "fetch_instance",
        lambda *a, **kw: (_ for _ in ()).throw(
            ApprovalReadError("approval_read_unavailable", retryable=True)
        ),
    )
    approval_execution.execute_approval_execution_job(applied_job.pk)
    applied_job.refresh_from_db()
    assert applied_job.state == "APPLIED"
    assert applied_job.error_code == ""
    assert applied_job.last_checked_at is not None
    assert applied_job.next_attempt_at is not None

    # 2b) 到达最后一次重试耗尽时仍保持 APPLIED 并停止继续轮询（next_attempt_at=None）
    applied_job.round_attempt_count = approval_execution.MAX_ATTEMPTS - 1
    applied_job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    applied_job.save(update_fields=["round_attempt_count", "next_attempt_at"])
    approval_execution.execute_approval_execution_job(applied_job.pk)
    applied_job.refresh_from_db()
    assert applied_job.state == "APPLIED"
    assert applied_job.next_attempt_at is None

    # 2c) 不可重试的 approval_read_rejected：同样保持 APPLIED 且停止轮询
    applied_job.round_attempt_count = 0
    applied_job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    applied_job.save(update_fields=["round_attempt_count", "next_attempt_at"])
    monkeypatch.setattr(
        FeishuApprovalClient,
        "fetch_instance",
        lambda *a, **kw: (_ for _ in ()).throw(
            ApprovalReadError("approval_read_rejected", retryable=False)
        ),
    )
    approval_execution.execute_approval_execution_job(applied_job.pk)
    applied_job.refresh_from_db()
    assert applied_job.state == "APPLIED"
    assert applied_job.error_code == ""
    assert applied_job.next_attempt_at is None


def test_part5_audit_p1_backfill_lease_loss_and_personal_info_started_at(
    settings, monkeypatch, django_capture_on_commit_callbacks
):
    _, _, _, _, config, _, policy = _make_approval_exec_fixture(settings)
    now = timezone.now()
    policy.started_at = now - timedelta(hours=12)
    policy.personal_info_started_at = None
    policy.save(update_fields=["started_at", "personal_info_started_at"])

    monkeypatch.setattr(approval_execution, "_enqueue", lambda pk: None)

    # 1) personal_info_started_at=None 时必须跳过 PERSONAL_INFO_CHANGE，只扫 RESIGNATION
    seen_calls: list[tuple[str, datetime, datetime]] = []

    def fake_list_skip_pi(self, code, *, start_time, end_time, **kw):
        seen_calls.append((code, start_time, end_time))
        return ApprovalInstancePage(instance_codes=(), has_more=False, page_token="")

    monkeypatch.setattr(FeishuApprovalClient, "list_instances", fake_list_skip_pi)
    approval_execution.backfill_recent_approval_execution_instances(hours=24, limit=100)
    assert seen_calls
    assert all(code == MAPPINGS["RESIGNATION"].approval_code for code, _, _ in seen_calls)

    # 2) personal_info_started_at 晚于 started_at 时，PERSONAL_INFO_CHANGE 仅扫描其独立起点之后窗口
    pi_origin = now - timedelta(hours=2)
    policy.personal_info_started_at = pi_origin
    policy.save(update_fields=["personal_info_started_at"])
    seen_calls.clear()
    approval_execution.backfill_recent_approval_execution_instances(hours=24, limit=100)
    pi_calls = [c for c in seen_calls if c[0] == MAPPINGS["PERSONAL_INFO_CHANGE"].approval_code]
    assert len(pi_calls) == 1
    assert pi_calls[0][1] == pi_origin

    # 3) 补拉期间失去 scan_fence 租约，必须立即中止全部外层循环（分页、时间窗、审批类型）
    lease_calls = 0

    def fake_list_lose_lease(self, code, *, start_time, end_time, **kw):
        nonlocal lease_calls
        lease_calls += 1
        # 模拟另一 worker 抢占租约
        ApprovalExecutionPolicy.objects.filter(pk=policy.pk).update(scan_fence=uuid4())
        return ApprovalInstancePage(
            instance_codes=("INST-LEASE-LOST-1",),
            has_more=True,
            page_token="next-page",
        )

    monkeypatch.setattr(FeishuApprovalClient, "list_instances", fake_list_lose_lease)
    with django_capture_on_commit_callbacks(execute=True):
        created = approval_execution.backfill_recent_approval_execution_instances(
            hours=24, limit=100
        )
    assert created == 0
    assert lease_calls == 1
    assert not ApprovalExecutionJob.objects.filter(instance_code="INST-LEASE-LOST-1").exists()


def test_part5_audit_p1_pruning_isolates_concurrent_protected_error(settings, monkeypatch):
    _, _, _, tenant, config, _, policy = _make_approval_exec_fixture(settings)
    mapping = MAPPINGS["RESIGNATION"]
    inst = "INST-PRUNE-CONCURRENT-01"
    corr = scoped_digest(config.app_id, tenant.tenant_key, inst)
    old_ts = timezone.now() - timedelta(minutes=30)
    job = ApprovalExecutionJob.objects.create(
        policy=policy,
        config=config,
        instance_code=inst,
        approval_code=mapping.approval_code,
        state="APPLIED",
    )
    rows = []
    for idx in range(4):
        ev = IntegrationInboxEvent.objects.create(
            config=config,
            config_version=1,
            app_id=config.app_id,
            tenant=tenant,
            provider=PROVIDER,
            transport="API_CONFIRMED",
            status="PROCESSED",
            event_id=f"feishu-api-confirmed:conc-{idx}",
            event_key=f"conc-key-{idx}",
            external_event_id=f"conc-{idx}",
            instance_code=inst,
            approval_code=mapping.approval_code,
            approval_status="APPROVED",
            event_type="approval_instance",
            correlation_key=corr,
            event_version=3000 + idx,
            payload_hash="p" * 64,
            occurred_at=old_ts,
            verified_at=old_ts,
            execution_job=job,
            execution_policy_version=policy.version,
            approval_created_at=old_ts,
            details={},
        )
        IntegrationInboxEvent.objects.filter(pk=ev.pk).update(updated_at=old_ts)
        rows.append(ev)

    # rows[1] 模拟并发被外键保护，rows[2] 可正常删除；验证二分隔离后整批不崩且 rows[2] 被删
    blocked_pk = rows[1].pk
    orig_delete = IntegrationInboxEvent.objects.none().__class__.delete

    def guarded_delete(qs):
        if qs.filter(pk=blocked_pk).exists():
            raise ProtectedError("concurrent FK reference", set())
        return orig_delete(qs)

    monkeypatch.setattr(IntegrationInboxEvent.objects.none().__class__, "delete", guarded_delete)
    result = approval_event_pruning.prune_redundant_approval_events(apply=True, batch_size=5000)
    assert result["redundant_count"] == 2
    assert result["deleted_count"] == 1
    assert IntegrationInboxEvent.objects.filter(pk=blocked_pk).exists()
    assert not IntegrationInboxEvent.objects.filter(pk=rows[2].pk).exists()
