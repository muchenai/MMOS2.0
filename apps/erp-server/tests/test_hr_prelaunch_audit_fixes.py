"""Regression tests for all backend items in the HR pre-launch P0/P1/P2 audit."""

import json
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import httpx
import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation.models import Customer, Project, ProjectRequirement
from modules.hr import services as hr_services
from modules.hr.models import (
    Candidate,
    CandidateSourceRecord,
    Person,
    PersonnelChange,
    Resignation,
)
from modules.hr.use_cases import (
    candidate_training,
    formal_candidate_queries,
    people_queries,
    project_training,
)
from modules.integration import services as integration_services
from modules.integration.feishu.approval_client import (
    ApprovalReadError,
    FeishuApprovalClient,
)
from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
from modules.integration.feishu.oauth_client import FeishuError
from modules.integration.feishu.outing import OUTING_CODE
from modules.integration.models import (
    ApprovalDisplayMetadata,
    AttendanceApprovalHistory,
    AttendanceApprovalRead,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    HrBackgroundSyncJob,
    IntegrationInboxEvent,
)
from modules.integration.use_cases import (
    approval_display,
    approval_display_metadata,
    attendance_approval_reads,
    hr_background_sync,
    outing_approval,
    personal_attendance,
    personal_attendance_schedule,
)
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


def _make_project(suffix, *, pm, deputy_pm=None, mentor_pm=None):
    customer = Customer.objects.create(
        customer_code=f"AUD-CUST-{suffix}",
        customer_name=f"审计客户 {suffix}",
        status="ACTIVE",
    )
    requirement = ProjectRequirement.objects.create(
        requirement_code=f"AUD-REQ-{suffix}",
        name=f"审计需求 {suffix}",
        customer=customer,
    )
    return Project.objects.create(
        project_code=f"AUD-PRJ-{suffix}",
        project_name=f"审计项目 {suffix}",
        customer=customer,
        requirement=requirement,
        pm=pm,
        deputy_pm=deputy_pm,
        mentor_pm=mentor_pm,
        status="OPERATING",
        is_legacy=False,
    )


def _make_feishu_setup(settings, suffix, *, company=None):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = f"cli_hr_{suffix}"
    settings.FEISHU_HR_APP_SECRET = "synthetic-hr-secret"
    company = company or Organization.objects.create(
        organization_code=f"AUD-COMP-{suffix}",
        organization_name=f"审计公司 {suffix}",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    allowed = list(getattr(settings, "FEISHU_ALLOWED_TENANT_KEYS", []) or [])
    tenant_key = allowed[0] if allowed else f"tenant-{suffix}"
    settings.FEISHU_ALLOWED_TENANT_KEYS = [tenant_key]
    tenant, _ = FeishuTenant.objects.update_or_create(
        tenant_key=tenant_key,
        defaults={"name": f"Tenant {suffix}", "status": "ACTIVE"},
    )
    config = FeishuSyncConfig.objects.create(
        tenant=tenant,
        company=company,
        app_id=settings.FEISHU_HR_APP_ID,
        read_enabled=True,
    )
    return company, tenant, config


def _make_inbox_event(
    config,
    tenant,
    *,
    instance_code,
    approval_code,
    event_id,
    approval_status="APPROVED",
    erp_status="OBSERVED",
):
    now = timezone.now()
    return IntegrationInboxEvent.objects.create(
        config=config,
        config_version=config.version,
        tenant=tenant,
        app_id=config.app_id,
        external_event_id=event_id,
        event_id=event_id,
        instance_code=instance_code,
        approval_code=approval_code,
        approval_status=approval_status,
        event_version=1,
        provider="FEISHU_APPROVAL_V1",
        transport="SDK_WEBSOCKET",
        status=erp_status,
        verified_at=now,
        occurred_at=now,
        payload_hash="a" * 64,
        correlation_key=instance_code,
    )


# ---------------------------------------------------------------------------
# #1 (P0) & #9 (P1): project_candidates cross-project leak + deputy_pm / mentor_pm scope
# ---------------------------------------------------------------------------
def test_p0_1_and_p1_9_project_candidates_and_formal_candidate_scope(settings):
    settings.HR_ONBOARDING_ENABLED = True
    activate_granular_permissions()

    pm_actor, pm_person = create_ready_actor(settings, suffix="aud-pm")
    deputy_actor, deputy_person = create_ready_actor(settings, suffix="aud-deputy")
    mentor_actor, mentor_person = create_ready_actor(settings, suffix="aud-mentor")
    outsider_actor, outsider_person = create_ready_actor(settings, suffix="aud-outsider")
    global_actor, global_person = create_ready_actor(settings, suffix="aud-global")

    project = _make_project(
        "scope-1",
        pm=pm_person,
        deputy_pm=deputy_person,
        mentor_pm=mentor_person,
    )
    candidate = Candidate.objects.create(
        training_project=project,
        details={"name": "审计候选人", "recruitment_number": "AUD-CAND-001"},
    )
    CandidateSourceRecord.objects.create(
        source="feishu_candidates",
        record_id="rec-aud-cand-1",
        candidate=candidate,
        disposition=CandidateSourceRecord.Disposition.INTERNAL,
        snapshot={"name": "审计候选人"},
    )

    # Outsider has global project read + view/assess onboarding candidates
    # — must NOT bypass project_candidates isolation.
    grant_operation(outsider_person, "annotation.view_project", "all")
    grant_operation(outsider_person, "hr.view_onboarding_candidates", "all")
    grant_operation(outsider_person, "hr.assess_onboarding_candidates", "all")
    with pytest.raises(PermissionDenied):
        project_training.project_candidates(outsider_actor, project.pk)

    # Global training scope manager is permitted.
    grant_operation(global_person, "annotation.view_project", "all")
    grant_operation(global_person, "hr.manage_onboarding_candidate_scope", "all")
    res_global = project_training.project_candidates(global_actor, project.pk)
    assert res_global["total"] == 1

    # PM, deputy_pm, and mentor_pm can access project_candidates and formal library (#9).
    for actor, person in [
        (pm_actor, pm_person),
        (deputy_actor, deputy_person),
        (mentor_actor, mentor_person),
    ]:
        grant_operation(person, "annotation.view_project", "all")
        grant_operation(person, "hr.view_onboarding_candidates", "all")
        proj_res = project_training.project_candidates(actor, project.pk)
        assert proj_res["total"] == 1
        assert proj_res["items"][0]["id"] == candidate.pk

        rows, scope = formal_candidate_queries._candidate_query(actor)
        assert list(rows.values_list("pk", flat=True)) == [candidate.pk]
        assert candidate_training._within_training_scope(actor, candidate, scope) is True


# ---------------------------------------------------------------------------
# #2 (P0): OVERTIME workGroup widgetWorkGroupOvertimeWorkers extraction
# ---------------------------------------------------------------------------
def _make_overtime_client(settings, worker_names, worker_open_ids, *, initiator="ou_initiator"):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_overtime"
    settings.FEISHU_HR_APP_SECRET = "synthetic-hr-secret"
    overtime_code = DISPLAY_MAPPINGS["OVERTIME"].approval_code
    form = json.dumps(
        [
            {
                "id": "widgetWorkGroup",
                "type": "workGroup",
                "value": [
                    {
                        "id": "widgetWorkGroupOvertimeWorkers",
                        "type": "contact",
                        "value": worker_names,
                        "open_ids": worker_open_ids,
                    },
                    {
                        "id": "widgetWorkGroupOvertimeReason",
                        "type": "textarea",
                        "value": "紧急交付",
                    },
                ],
            }
        ],
        ensure_ascii=False,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200}
            )
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "instance_code": "ov-inst-1",
                    "approval_code": overtime_code,
                    "serial_number": "OV-001",
                    "status": "APPROVED",
                    "reverted": False,
                    "open_id": initiator,
                    "form": form,
                },
            },
        )

    return FeishuApprovalClient(
        transport=httpx.MockTransport(handler),
        app_id=settings.FEISHU_HR_APP_ID,
    )


def test_p0_2_overtime_workgroup_extracts_single_multi_and_fallback_workers(settings):
    mapping = DISPLAY_MAPPINGS["OVERTIME"]
    code = mapping.approval_code

    # 1) Single worker submitted on behalf of another user -> binds worker, NOT initiator
    single_client = _make_overtime_client(settings, ["加班人甲"], ["ou_worker_1"])
    single_detail = single_client.fetch_display_metadata("ov-inst-1", code).instance
    open_id, _user_id, reason, _ctrl = approval_display_metadata._subject_with_reason(
        single_detail, mapping
    )
    assert open_id == "ou_worker_1"
    assert reason == ""

    # 2) Multiple workers -> subject_ambiguous, never misattributed to initiator
    multi_client = _make_overtime_client(
        settings, ["加班人甲", "加班人乙"], ["ou_worker_1", "ou_worker_2"]
    )
    multi_detail = multi_client.fetch_display_metadata("ov-inst-1", code).instance
    open_id, _user_id, reason, _ctrl = approval_display_metadata._subject_with_reason(
        multi_detail, mapping
    )
    assert open_id is None
    assert reason == "subject_ambiguous"

    # 3) Empty workers widget -> falls back to initiator
    empty_client = _make_overtime_client(settings, [], [])
    empty_detail = empty_client.fetch_display_metadata("ov-inst-1", code).instance
    open_id, _user_id, reason, _ctrl = approval_display_metadata._subject_with_reason(
        empty_detail, mapping
    )
    assert open_id == "ou_initiator"
    assert reason == ""


# ---------------------------------------------------------------------------
# #4 (P1): Preserve matched person on FAILED re-read + propagate rematch errors
# ---------------------------------------------------------------------------
def test_p1_4_preserves_matched_person_on_failed_reread_and_raises_on_rematch_error(settings):
    activate_granular_permissions()
    actor, actor_person = create_ready_actor(settings, suffix="aud-rematch")
    grant_operation(actor_person, "hr.view_people", "all")
    grant_operation(actor_person, "integration.view_approval_events", "all")

    company, tenant, config = _make_feishu_setup(settings, "p1-4")
    emp = Person.objects.create(
        employee_no="AUD-EMP-4",
        name="已匹配员工",
        status="ACTIVE",
        employment_status="EMPLOYED",
        company=company,
    )
    mapping = FeishuPersonMapping.objects.create(
        tenant=tenant,
        app_id=config.app_id,
        person=emp,
        open_id="ou_emp_4",
        employee_no_snapshot="AUD-EMP-4",
    )
    now = timezone.now()
    pt_code = DISPLAY_MAPPINGS["POSITION_TRANSFER"].approval_code
    event = _make_inbox_event(
        config,
        tenant,
        instance_code="inst-p1-4",
        approval_code=pt_code,
        event_id="evt-p1-4",
        approval_status="PENDING",
    )
    ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        source_event=event,
        instance_code="inst-p1-4",
        approval_code=pt_code,
        status="FAILED",
        read_at=now,
        error_code="approval_read_rejected",
        person_mapping=mapping,
        mapping_version=mapping.version,
        serial_number="PT-20261210-001",
    )

    detail = approval_display.approval_display_detail(actor, "inst-p1-4")
    assert detail["person_id"] == emp.pk
    assert detail["person_name"] == "已匹配员工"
    assert detail["metadata_status"] == "FAILED"

    with patch.object(
        approval_display,
        "enrich_approval_display",
        side_effect=ApprovalReadError("approval_read_not_configured"),
    ):
        with pytest.raises(HttpError) as exc_info:
            approval_display.rematch_approval_display(actor, "inst-p1-4")
        assert exc_info.value.status_code == 409


# ---------------------------------------------------------------------------
# #5 (P1): Outing unmatched ref/rematch + non-full-scope sync polling state
# ---------------------------------------------------------------------------
def test_p1_5_outing_unmatched_ref_rematch_and_scoped_sync_state(settings):
    activate_granular_permissions()
    hr_actor, hr_person = create_ready_actor(settings, suffix="aud-out-hr")
    scoped_actor, scoped_person = create_ready_actor(settings, suffix="aud-out-self")
    grant_operation(hr_person, "hr.view_people", "all")
    grant_operation(hr_person, "integration.view_approval_events", "all")
    grant_operation(scoped_person, "hr.view_people", "self")
    grant_operation(scoped_person, "integration.view_approval_events", "all")

    _, tenant, config = _make_feishu_setup(settings, "p1-5")
    now = timezone.now()
    event = _make_inbox_event(
        config,
        tenant,
        instance_code="out-inst-5",
        approval_code=OUTING_CODE,
        event_id="evt-out-5",
    )
    record = ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        source_event=event,
        instance_code="out-inst-5",
        approval_code=OUTING_CODE,
        serial_number="OUT-20261210-5",
        status="READ",
        read_at=now,
        subject_ref_name="外勤张三",
        subject_ref_employee_no="MCE500",
        unmatched_reason_code="feishu_mapping_missing",
        outing_fields={
            "start_at": "2026-12-10T09:00:00+08:00",
            "end_at": "2026-12-10T11:00:00+08:00",
        },
    )
    AttendanceApprovalHistory.objects.create(
        config=config,
        config_version=config.version,
        approval_code=OUTING_CODE,
        request_key="sync:out-5",
        start_at=datetime(2026, 12, 9, 0, 0, tzinfo=UTC),
        through_at=datetime(2026, 12, 10, 0, 0, tzinfo=UTC),
        cursor_at=datetime(2026, 12, 9, 0, 0, tzinfo=UTC),
        state="running",
        discovered_count=10,
    )

    hr_page = outing_approval.outing_page(hr_actor, offset=0, limit=20)
    assert hr_page["count"] == 1
    row = hr_page["items"][0]
    assert row["serial_number"] == "OUT-20261210-5"
    assert row["subject_ref_name"] == "外勤张三"
    assert row["subject_ref_employee_no"] == "MCE500"
    assert row["unmatched_reason_code"] == "feishu_mapping_missing"
    assert row["can_rematch"] is True

    # Non-full-scope user receives READING state for auto-polling without global counts
    scoped_page = outing_approval.outing_page(scoped_actor, offset=0, limit=20)
    assert scoped_page["history_read_state"] == "READING"
    assert scoped_page["history_progress"] is None

    # Rematch endpoint invokes enrich_approval_display and returns updated DTO
    with patch.object(approval_display_metadata, "enrich_approval_display", return_value=record):
        rematched = integration_services.rematch_outing_approval(hr_actor, record.pk)
    assert rematched["id"] == record.pk


# ---------------------------------------------------------------------------
# #6 (P1): Backfill failed_count -> FAILED, 24h sync does not mask backfill, scoped progress hidden
# ---------------------------------------------------------------------------
def test_p1_6_backfill_progress_failures_priority_and_scope_masking(settings):
    activate_granular_permissions()
    scoped_actor, scoped_person = create_ready_actor(settings, suffix="aud-bf-self")
    grant_operation(scoped_person, "hr.view_people", "self")
    grant_operation(scoped_person, "integration.view_approval_events", "all")

    _, _, config = _make_feishu_setup(settings, "p1-6")
    pt_code = DISPLAY_MAPPINGS["POSITION_TRANSFER"].approval_code
    # 1) Long-range backfill in reading + newer 24h sync completed -> active backfill wins!
    bf = AttendanceApprovalHistory.objects.create(
        config=config,
        config_version=config.version,
        approval_code=pt_code,
        request_key="ui:POSITION_TRANSFER:2026-11-01:2026-11-30:abcd",
        start_at=datetime(2026, 11, 1, 0, 0, tzinfo=UTC),
        through_at=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
        cursor_at=datetime(2026, 11, 15, 0, 0, tzinfo=UTC),
        state="running",
        discovered_count=20,
    )
    sync_row = AttendanceApprovalHistory.objects.create(
        config=config,
        config_version=config.version,
        approval_code=pt_code,
        request_key="sync:POSITION_TRANSFER:2026-12-10",
        start_at=datetime(2026, 12, 9, 0, 0, tzinfo=UTC),
        through_at=datetime(2026, 12, 10, 0, 0, tzinfo=UTC),
        cursor_at=datetime(2026, 12, 10, 0, 0, tzinfo=UTC),
        state="completed",
        discovered_count=1,
    )
    progress = attendance_approval_reads.approval_history_progress(pt_code)
    assert progress is not None
    assert progress["state"] == "READING"
    assert progress["discovered_count"] == 20

    # Non-full-scope user on approval_display_page gets history_progress=None
    page = approval_display.approval_display_page(scoped_actor, approval_type="POSITION_TRANSFER")
    assert page["history_progress"] is None
    assert page["history_read_state"] == "READING"

    # 2) Completed history with failed detail read -> FAILED (not COMPLETED)
    sync_row.delete()
    bf.state = "completed"
    bf.save(update_fields=["state"])
    AttendanceApprovalRead.objects.create(
        config=config,
        config_version=config.version,
        approval_code=pt_code,
        instance_code="inst-bf-fail",
        request_key=f"history:{bf.pk}:inst-bf-fail",
        state="failed",
    )
    progress_after = attendance_approval_reads.approval_history_progress(pt_code)
    assert progress_after is not None
    assert progress_after["failed_count"] >= 1
    assert progress_after["state"] == "FAILED"


# ---------------------------------------------------------------------------
# #7 (P1): Personal attendance empty month vs stats error, monthly filter & future can_refresh
# ---------------------------------------------------------------------------
def test_p1_7_personal_attendance_empty_vs_error_and_monthly_eligibility(settings):
    activate_granular_permissions()
    actor, hr_person = create_ready_actor(settings, suffix="aud-att-hr")
    grant_operation(hr_person, "hr.view_people", "all")
    grant_operation(hr_person, "hr.sync_person_attendance", "all")

    _, tenant, config = _make_feishu_setup(settings, "p1-7")
    settings.FEISHU_PERSONAL_ATTENDANCE = {"enabled": True, "employee_type": "employee_id"}
    FeishuPersonMapping.objects.create(
        tenant=tenant,
        app_id=config.app_id,
        person=hr_person,
        open_id="ou_att_7",
        user_id="uid_att_7",
        employee_no_snapshot=hr_person.employee_no,
    )

    # 1a) Empty month (no clocked punches, no stats) -> NO_RECORDS with 0 hours/days (NOT UNMAPPED)
    def empty_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200}
            )
        if "user_tasks/query" in request.url.path:
            return httpx.Response(200, json={"code": 0, "data": {"user_task_results": []}})
        return httpx.Response(200, json={"code": 0, "data": {"user_datas": []}})

    empty_res = personal_attendance.read_personal_attendance(
        hr_person, date(2026, 12, 1), transport=httpx.MockTransport(empty_handler)
    )
    assert empty_res["mapping"]["duration_mode"] == "NO_RECORDS"
    assert empty_res["total_hours"] == "0.000"
    assert empty_res["total_days"] == "0.000"

    # 1b) Stats API error with no daily punches -> raises FeishuError (retryable, NOT UNMAPPED)
    def stats_fail_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200}
            )
        if "user_tasks/query" in request.url.path:
            return httpx.Response(200, json={"code": 0, "data": {"user_task_results": []}})
        return httpx.Response(503, json={"code": 999, "msg": "rate_limited"})

    with pytest.raises(FeishuError):
        personal_attendance.read_personal_attendance(
            hr_person, date(2026, 12, 1), transport=httpx.MockTransport(stats_fail_handler)
        )

    # 2) Monthly schedule excludes PENDING_ONBOARDING and prior-month LEFT,
    # keeping target-month LEFT and EMPLOYED.
    pending = Person.objects.create(
        employee_no="AUD-ATT-PEND",
        name="待入职",
        status="ACTIVE",
        employment_status="PENDING_ONBOARDING",
    )
    old_left = Person.objects.create(
        employee_no="AUD-ATT-OLDLEFT",
        name="历史离职",
        status="ACTIVE",
        employment_status="LEFT",
    )
    old_left_change = PersonnelChange.objects.create(
        person=old_left, change_type="RESIGNATION", status="APPLIED"
    )
    Resignation.objects.create(
        person=old_left,
        change=old_left_change,
        last_working_date=date(2026, 10, 15),
        status="APPLIED",
    )
    month_left = Person.objects.create(
        employee_no="AUD-ATT-MONTHLEFT",
        name="上月离职",
        status="ACTIVE",
        employment_status="LEFT",
    )
    month_left_change = PersonnelChange.objects.create(
        person=month_left, change_type="RESIGNATION", status="APPLIED"
    )
    Resignation.objects.create(
        person=month_left,
        change=month_left_change,
        last_working_date=date(2026, 11, 20),
        status="APPLIED",
    )
    eligible = set(
        personal_attendance_schedule._eligible_person_ids(
            date(2026, 11, 1), include_pending_onboarding=False
        )
    )
    assert hr_person.pk in eligible
    assert month_left.pk in eligible
    assert pending.pk not in eligible
    assert old_left.pk not in eligible

    # 3) Future month has can_refresh=False
    future_month = (timezone.localdate().replace(day=1) + timedelta(days=40)).replace(day=1)
    result = hr_services.person_attendance(actor, hr_person.pk, future_month)
    assert result["can_refresh"] is False


# ---------------------------------------------------------------------------
# #8 (P1): Background sync scope isolation & stale job reaping
# ---------------------------------------------------------------------------
def test_p1_8_background_sync_scope_isolation_and_stale_reaping(settings, monkeypatch):
    activate_granular_permissions()
    settings.FEISHU_PERSONNEL_SOURCE = {"fields": {"employee_no": "f1"}}
    full_actor, full_person = create_ready_actor(settings, suffix="aud-bg-full")
    scoped_actor, scoped_person = create_ready_actor(settings, suffix="aud-bg-scoped")
    grant_operation(full_person, "hr.view_people", "all")
    grant_operation(scoped_person, "hr.view_people", "self")

    monkeypatch.setattr(hr_background_sync, "_enqueue", lambda job_id: None)

    # Scoped user starts a job -> full-scope HR does NOT reuse it and gets separate job
    scoped_res = hr_background_sync.request_personnel_source_sync(scoped_actor)
    full_res = hr_background_sync.request_personnel_source_sync(full_actor)
    assert scoped_res["job_id"] != full_res["job_id"]

    # Scoped user cannot read full-scope job status (404)
    with pytest.raises(Http404):
        hr_background_sync.get_personnel_source_sync_status(scoped_actor, full_res["job_id"])

    # Stale PENDING job (>3 min) is reaped as FAILED on status check
    stale_time = timezone.now() - timedelta(minutes=5)
    HrBackgroundSyncJob.objects.filter(pk=full_res["job_id"]).update(created_at=stale_time)
    status_after = hr_background_sync.get_personnel_source_sync_status(
        full_actor, full_res["job_id"]
    )
    assert status_after["state"] == "failed"
    assert "超时" in status_after["error_message"]


# ---------------------------------------------------------------------------
# #11 (P1): _on_duty_days for PENDING_ONBOARDING and future hire_date
# ---------------------------------------------------------------------------
def test_p1_11_on_duty_days_excludes_pending_onboarding_and_future_hire_date():
    today = timezone.localdate()
    pending = Person.objects.create(
        employee_no="AUD-11-P",
        name="待入职",
        status="ACTIVE",
        employment_status="PENDING_ONBOARDING",
        hire_date=today - timedelta(days=10),
    )
    future = Person.objects.create(
        employee_no="AUD-11-F",
        name="未来入职",
        status="ACTIVE",
        employment_status="EMPLOYED",
        hire_date=today + timedelta(days=10),
    )
    active = Person.objects.create(
        employee_no="AUD-11-A",
        name="正常在职",
        status="ACTIVE",
        employment_status="EMPLOYED",
        hire_date=today - timedelta(days=10),
    )
    days = people_queries._on_duty_days([pending, future, active])
    assert days[pending.pk] is None
    assert days[future.pk] is None
    assert days[active.pk] == 11
