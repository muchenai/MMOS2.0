"""按核准时段归月、封口重验有效来源和线路分段批量读取。"""

from datetime import date
from decimal import Decimal

import pytest
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_payroll_phase1_loop3 import (
    _add_pm_attendance_row,
    _client_for,
    _encryption_settings,
    _ensure_company_and_calendar,
    _grant_loop3_hr,
    _make_person,
    _make_project,
    _ready_actor,
)

from modules.hr.models import Candidate, CandidateNumberReservation
from modules.integration.models import (
    ApprovalDisplayMetadata,
    FeishuPersonalAttendanceRead,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationInboxEvent,
)
from modules.integration.services import hr_approval_codes_snapshot
from modules.payroll import services
from modules.payroll.models import (
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollEntity,
    PayrollLineSegment,
    PayrollPersonProfile,
    TrainingSubsidyPayable,
)

pytestmark = pytest.mark.django_db
MONTH = date(2026, 12, 1)
NEXT = date(2027, 1, 1)


@pytest.fixture
def attendance(settings):
    with override_settings(**_encryption_settings()):
        user, actor = _ready_actor(settings, "fusion_regression")
        _grant_loop3_hr(actor)
        company = _ensure_company_and_calendar(user, 2026, 12)
        person = _make_person(company, "MCE39001", "核对员工")
        profile = PayrollPersonProfile.objects.create(
            person=person,
            payroll_entity=PayrollEntity.objects.get(code="MUCHEN"),
            salary_line="FUNCTIONAL",
        )
        yield user, company, person, profile


def _approval(company, person, kind, **fields):
    tenant, _ = FeishuTenant.objects.get_or_create(tenant_key="fusion-test", name="测试租户")
    config, _ = FeishuSyncConfig.objects.get_or_create(
        company=company, tenant=tenant, app_id="fusion-test"
    )
    mapping, _ = FeishuPersonMapping.objects.get_or_create(
        tenant=tenant,
        app_id=config.app_id,
        person=person,
        open_id="fusion-test",
        employee_no_snapshot=person.employee_no,
    )
    code = hr_approval_codes_snapshot()[kind]
    event = IntegrationInboxEvent.objects.create(
        config=config,
        tenant=tenant,
        app_id=config.app_id,
        instance_code=kind,
        approval_code=code,
        approval_status="APPROVED",
        occurred_at=timezone.now(),
    )
    return ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=1,
        instance_code=kind,
        approval_code=code,
        source_event=event,
        person_mapping=mapping,
        status="READ",
        outing_fields=fields,
    )


def test_cross_year_overtime_requires_evidence_before_seal_and_recovers(attendance):
    user, company, person, profile = attendance
    _ensure_company_and_calendar(user, 2027, 1)
    PayrollLineSegment.objects.create(
        profile=profile,
        salary_line="FUNCTIONAL",
        effective_from=MONTH,
        effective_to=NEXT,
    )
    PayrollLineSegment.objects.create(
        profile=profile,
        salary_line="PROJECT",
        effective_from=date(2027, 1, 2),
    )
    now = timezone.now()
    for month in (MONTH, NEXT):
        FeishuPersonalAttendanceRead.objects.create(
            person=person,
            month=month,
            state="SUCCESS",
            total_days="21",
            source_snapshot={"summary": {"overtime_hours": "8"}},
            daily=[{"date": str(month), "status": "Normal"}],
            attempted_at=now,
            read_at=now,
        )
    ot = _approval(
        company,
        person,
        "OVERTIME",
        start_at="2026-12-31",
        end_at="2027-01-01",
        duration="8",
        duration_unit="HOUR",
        detail_count="2",
    )
    _approval(
        company,
        person,
        "LEAVE",
        start_at="2026-12-31",
        end_at="2026-12-31",
        duration="4",
        duration_unit="HOUR",
        leave_type="病假",
    )
    for month in (MONTH, NEXT):
        services.build_attendance_fusion(user, month=month)
        row = PayrollAttendanceFusionRow.objects.get(person=person, cycle__month=month)
        assert row.feishu_overtime_hours == 0
        assert any("跨月加班" in flag for flag in row.anomaly_flags_json)
        with pytest.raises(HttpError, match="跨月加班") as err:
            services.seal_attendance_cycle(user, month=month)
        assert err.value.status_code == 409
        assert PayrollAttendanceCycle.objects.get(month=month).sealed_at is None

    # 审批起止共 9 小时但只核准 8 小时，不知道休息落在哪一侧。
    ot.outing_fields.update(
        start_at="2026-12-31T21:00:00+08:00", end_at="2027-01-01T06:00:00+08:00"
    )
    ot.save(update_fields=["outing_fields"])
    with pytest.raises(HttpError, match="跨月加班"):
        services.seal_attendance_cycle(user, month=MONTH)

    # 更正为北京时间 22:00 至次日 06:00，跨年两侧分别为 2 小时和 6 小时。
    ot.outing_fields.update(start_at="2026-12-31T14:00:00Z", end_at="2026-12-31T22:00:00Z")
    ot.save(update_fields=["outing_fields"])
    for month, hours in [(MONTH, 2), (NEXT, 6)]:
        services.build_attendance_fusion(user, month=month)
        services.seal_attendance_cycle(user, month=month)
        row = PayrollAttendanceFusionRow.objects.get(person=person, cycle__month=month)
        assert row.feishu_overtime_hours == hours
        assert row.converted_overtime_days == Decimal(hours) / 8
        assert row.leave_sick_days == (Decimal("0.5") if month == MONTH else 0)
        assert not row.anomaly_flags_json


@pytest.mark.parametrize("snapshot", [True, False])
def test_missing_approved_duration_blocks_even_with_monthly_fallback(attendance, snapshot):
    user, company, person, _ = attendance
    if snapshot:
        FeishuPersonalAttendanceRead.objects.create(
            person=person,
            month=MONTH,
            state="SUCCESS",
            total_days="21",
            source_snapshot={"summary": {"overtime_hours": "8"}},
            daily=[{"date": str(MONTH), "status": "Normal"}],
            attempted_at=timezone.now(),
            read_at=timezone.now(),
        )
    _approval(
        company,
        person,
        "OVERTIME",
        start_at="2026-12-31T21:00:00+08:00",
        end_at="2027-01-01T05:00:00+08:00",
        duration_unit="HOUR",
    )
    services.build_attendance_fusion(user, month=MONTH)
    row = PayrollAttendanceFusionRow.objects.get(person=person, cycle__month=MONTH)
    assert row.feishu_overtime_hours == 0
    with pytest.raises(HttpError, match="跨月加班"):
        services.seal_attendance_cycle(user, month=MONTH)


@pytest.mark.parametrize("first,expected", [("PROJECT", 6), ("FUNCTIONAL", 2)])
def test_overtime_follows_the_midnight_line_change(attendance, first, expected):
    user, company, person, profile = attendance
    PayrollLineSegment.objects.create(
        profile=profile, salary_line=first, effective_from=MONTH, effective_to=date(2026, 12, 15)
    )
    PayrollLineSegment.objects.create(
        profile=profile,
        salary_line="PROJECT" if first == "FUNCTIONAL" else "FUNCTIONAL",
        effective_from=date(2026, 12, 16),
    )
    ot = _approval(
        company,
        person,
        "OVERTIME",
        start_at="2026-12-15T22:00:00+08:00",
        end_at="2026-12-16T06:00:00+08:00",
        duration="7",
        duration_unit="HOUR",
    )
    services.build_attendance_fusion(user, month=MONTH)
    with pytest.raises(HttpError, match="跨线路加班"):
        services.seal_attendance_cycle(user, month=MONTH)
    ot.outing_fields["duration"] = "8"
    ot.save(update_fields=["outing_fields"])
    services.seal_attendance_cycle(user, month=MONTH)
    row = PayrollAttendanceFusionRow.objects.get(person=person, cycle__month=MONTH)
    assert row.feishu_overtime_hours == expected


def test_minute_rounding_and_mixed_segment_without_punch_snapshot(attendance):
    user, company, person, profile = attendance
    _ensure_company_and_calendar(user, 2027, 1)
    _approval(
        company,
        person,
        "OVERTIME",
        start_at="2026-12-31T23:59:00+08:00",
        end_at="2027-01-01T00:01:00+08:00",
        duration="2",
        duration_unit="MINUTE",
    )
    for month, hours in ((MONTH, "0.017"), (NEXT, "0.016")):
        services.build_attendance_fusion(user, month=month)
        row = PayrollAttendanceFusionRow.objects.get(person=person, cycle__month=month)
        assert row.feishu_overtime_hours == Decimal(hours)

    PayrollLineSegment.objects.create(
        profile=profile, salary_line="PROJECT", effective_from=NEXT, effective_to=NEXT
    )
    PayrollLineSegment.objects.create(
        profile=profile, salary_line="FUNCTIONAL", effective_from=date(2027, 1, 2)
    )
    services.seal_attendance_cycle(user, month=NEXT)
    sealed = PayrollAttendanceFusionRow.objects.get(person=person, cycle__month=NEXT)
    assert sealed.feishu_overtime_hours == 0


@pytest.mark.parametrize("prechecked", [False, True])
def test_seal_rechecks_subsidy_and_uses_only_corrected_effective_rows(attendance, prechecked):
    user, company, person, _ = attendance
    client = _client_for(user)
    project = _make_project(company, person, "REG-SEAL", "封口回归")
    _, _, _, effective = _add_pm_attendance_row(
        actor_user=user,
        owner_pm=person,
        month_start=MONTH,
        ordinal=4,
        project=project,
        person=person,
        raw_values={"employee_no": person.employee_no, "name": person.name},
        values={"attendance_days": "2"},
    )

    def post(action):
        return client.post(
            f"/api/v1/payroll/attendance-fusion/{action}",
            data={"month": "2026-12"},
            content_type="application/json",
        )

    if prechecked:
        assert post("precheck/run").json()["blocking_count"] == 0
    candidate = Candidate.objects.create(source_key="cand-reg-seal")
    CandidateNumberReservation.objects.create(
        employee_no=person.employee_no,
        sequence=39001,
        source_key=candidate.source_key,
        person=person,
    )
    payable = TrainingSubsidyPayable.objects.create(
        candidate=candidate,
        basis="confirmed_exit",
        days=2,
        amount=160,
    )
    assert post("build").status_code == 200
    blocked = post("seal")
    assert blocked.status_code == 409 and "培训补贴" in blocked.json()["detail"]
    cycle = PayrollAttendanceCycle.objects.get(month=MONTH)
    assert cycle.sealed_at is None and cycle.last_precheck_run_seq == int(prechecked)
    assert cycle.fusion_rows.get(person=person).project_details_json
    assert post("precheck/run").json()["blocking_count"] == 1
    issue = cycle.precheck_issues.get(rule_code="TRAINING_SUBSIDY_CONFLICT")
    services.resolve_attendance_precheck_issue(
        user, issue_id=issue.pk, resolution_note="已收到反馈"
    )
    assert post("seal").status_code == 409
    effective.is_removed = True
    effective.save(update_fields=["is_removed"])
    assert post("precheck/run").json()["blocking_count"] == 0
    assert post("seal").json()["status"] == "SEALED"
    assert cycle.fusion_rows.get(person=person).project_details_json == []
    payable.refresh_from_db()
    assert payable.downstream_locked_at is None


def test_manual_identity_review_survives_only_the_same_findings(attendance):
    user, company, person, _ = attendance
    _make_person(company, "MCE39002", person.name)
    project = _make_project(company, person, "REG-REVIEW", "人工核验")
    _, _, _, effective = _add_pm_attendance_row(
        actor_user=user,
        owner_pm=person,
        month_start=MONTH,
        ordinal=4,
        project=project,
        person=person,
        raw_values={"employee_no": person.employee_no, "name": person.name, "attendance_days": "2"},
        values={"attendance_days": "2"},
    )
    services.run_attendance_precheck(user, month=MONTH)
    cycle = PayrollAttendanceCycle.objects.get(month=MONTH)
    issue = cycle.precheck_issues.get(rule_code="RULE_8")
    services.resolve_attendance_precheck_issue(
        user, issue_id=issue.pk, resolution_note="已人工核对"
    )
    services.build_attendance_fusion(user, month=MONTH)
    effective.values = {"attendance_days": "-1"}
    effective.save(update_fields=["values"])
    with pytest.raises(HttpError, match="阻断"):
        services.seal_attendance_cycle(user, month=MONTH)
    effective.values = {"attendance_days": "2"}
    effective.save(update_fields=["values"])
    assert services.seal_attendance_cycle(user, month=MONTH)["status"] == "SEALED"


def test_segments_are_loaded_once_and_clipped_for_build_and_seal(attendance):
    user, company, person, profile = attendance
    for i in range(3):
        other = _make_person(company, f"MCE3910{i}", f"项目员工{i}")
        other_profile = PayrollPersonProfile.objects.create(
            person=other,
            payroll_entity=profile.payroll_entity,
            salary_line="PROJECT",
        )
        PayrollLineSegment.objects.create(
            profile=other_profile,
            salary_line="PROJECT",
            effective_from=date(2026, 11, 20),
            effective_to=date(2026, 12, 15),
        )
        PayrollLineSegment.objects.create(
            profile=other_profile,
            salary_line="FUNCTIONAL",
            effective_from=date(2026, 12, 16),
            effective_to=NEXT,
        )
    for operation in (services.build_attendance_fusion, services.seal_attendance_cycle):
        with CaptureQueriesContext(connection) as queries:
            operation(user, month=MONTH)
        table = connection.ops.quote_name(PayrollLineSegment._meta.db_table)
        assert sum(f"FROM {table}" in query["sql"] for query in queries) == 1
        rows = PayrollAttendanceFusionRow.objects.filter(cycle__month=MONTH)
        assert rows.get(person=person).salary_line == "FUNCTIONAL"
        assert rows.filter(salary_line="MIXED_MID_MONTH").count() == 3
        assert rows.get(person=other).line_segments_json == [
            {
                "salary_line": "PROJECT",
                "effective_from": "2026-12-01",
                "effective_to": "2026-12-15",
                "project_attendance_days": "0.000",
            },
            {
                "salary_line": "FUNCTIONAL",
                "effective_from": "2026-12-16",
                "effective_to": "2026-12-31",
            },
        ]
