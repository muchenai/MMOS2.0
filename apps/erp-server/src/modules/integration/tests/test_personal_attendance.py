from datetime import UTC, date, datetime
from types import SimpleNamespace

import httpx
import pytest
from django.utils import timezone

from modules.hr import services as hr_services
from modules.hr.models import Person
from modules.integration.feishu.attendance_client import FeishuAttendanceClient
from modules.integration.feishu.attendance_forms import LEAVE_CODE, OVERTIME_CODE
from modules.integration.models import (
    ApprovalDisplayMetadata,
    FeishuPersonalAttendanceRead,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationInboxEvent,
)
from modules.integration.use_cases import personal_attendance as pa
from modules.integration.use_cases.personal_attendance import _normalize_tasks, _stats_duration
from modules.organization.models import Organization


def test_normalize_user_tasks_converts_epoch_times_and_span_hours():
    daily, snapshot = _normalize_tasks(
        {
            "user_task_results": [
                {
                    "day": 20261125,
                    "group_id": "group-1",
                    "shift_id": "shift-1",
                    "records": [
                        {
                            "check_in_record": {"check_time": "1795597200"},
                            "check_out_record": {"check_time": "1795626000"},
                            "check_in_result": "Normal",
                            "check_out_result": "Normal",
                        }
                    ],
                }
            ]
        },
        date(2026, 11, 1),
    )

    assert daily[0]["date"] == "2026-11-25"
    assert daily[0]["values"]["hours"] == "8"
    assert daily[0]["values"]["check_in_at"].startswith("2026-11-25T")
    assert snapshot == [
        {"day": "2026-11-25", "group_id": "group-1", "shift_id": "shift-1", "record_count": 1}
    ]


def test_stats_duration_uses_configured_or_confirmed_title(monkeypatch):
    from django.conf import settings

    monkeypatch.setattr(settings, "FEISHU_PERSONAL_ATTENDANCE", {"duration_codes": ["50108"]})
    total, field = _stats_duration(
        {"user_datas": [{"datas": [{"code": "50108", "title": "自定义", "value": "160小时30分"}]}]}
    )
    assert str(total) == "160.5"
    assert field == "自定义"


def test_attendance_client_calls_official_query_endpoints(monkeypatch):
    from django.conf import settings

    monkeypatch.setattr(settings, "FEISHU_HR_APP_ID", "hr-app")
    monkeypatch.setattr(settings, "FEISHU_HR_APP_SECRET", "hr-secret")
    seen = []

    def transport(request):
        seen.append((request.method, request.url.path, request.url.params))
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(
                200,
                json={"code": 0, "tenant_access_token": "tenant-token", "expire": 7200},
            )
        if request.url.path.endswith("/attendance/v1/user_tasks/query"):
            return httpx.Response(200, json={"code": 0, "data": {"user_task_results": []}})
        return httpx.Response(200, json={"code": 0, "data": {"user_datas": []}})

    client = FeishuAttendanceClient(httpx.MockTransport(transport))
    client.query_user_tasks("user-1", date(2026, 11, 1), date(2026, 11, 30))
    client.query_user_stats("user-1", date(2026, 11, 1), date(2026, 11, 30))
    assert seen[1][1].endswith("/attendance/v1/user_tasks/query")
    assert seen[2][1].endswith("/attendance/v1/user_stats_datas/query")
    assert seen[1][2]["employee_type"] == "employee_id"


def test_normalize_tasks_caps_daily_hours_at_8_for_single_and_multi_segments():
    # 9.848h single segment (35453s) and 10.591h multi-segment (5.5h + 5.091h)
    base_ts = 1795597200  # 2026-11-25 09:00:00+08:00
    daily, _ = _normalize_tasks(
        {
            "user_task_results": [
                {
                    "day": 20261125,
                    "records": [
                        {
                            "check_in_record": {"check_time": str(base_ts)},
                            "check_out_record": {"check_time": str(base_ts + 35453)},
                            "check_in_result": "Normal",
                            "check_out_result": "Normal",
                        }
                    ],
                },
                {
                    "day": 20261126,
                    "records": [
                        {
                            "check_in_record": {"check_time": str(base_ts + 86400)},
                            "check_out_record": {"check_time": str(base_ts + 86400 + 19800)},
                            "check_in_result": "Normal",
                            "check_out_result": "Normal",
                        },
                        {
                            "check_in_record": {"check_time": str(base_ts + 86400 + 21600)},
                            "check_out_record": {
                                "check_time": str(base_ts + 86400 + 21600 + 18328)
                            },
                            "check_in_result": "Normal",
                            "check_out_result": "Normal",
                        },
                    ],
                },
            ]
        },
        date(2026, 11, 1),
    )
    by_day = {item["date"]: item for item in daily}
    assert by_day["2026-11-25"]["values"]["hours"] == "8"
    assert by_day["2026-11-26"]["values"]["hours"] == "8"


@pytest.mark.django_db
def test_stats_52102_52107_parsing_and_historical_snapshot_hot_compat(settings, monkeypatch):
    month = date(2026, 11, 1)
    person = Person.objects.create(name="统计解析测试", employee_no="ATT-52102")
    stats_payload = {
        "user_datas": [
            {
                "datas": [
                    {"code": "50108", "title": "出勤时长", "value": "139.4"},
                    {"code": "52102", "title": "工作日出勤天数-旧", "value": "17"},
                    {"code": "52107", "title": "加班工作时长", "value": "25 小时 39.00 分钟"},
                    {"code": "52101", "title": "应出勤天数", "value": "17"},
                ]
            }
        ]
    }

    class StatsClient:
        def __init__(self, transport=None):
            pass

        def query_user_tasks(self, *args, **kwargs):
            return {"user_task_results": []}

        def query_user_stats(self, *args, **kwargs):
            return stats_payload

    settings.FEISHU_PERSONAL_ATTENDANCE = {"enabled": True}
    monkeypatch.setattr(pa, "FeishuAttendanceClient", StatsClient)
    monkeypatch.setattr(
        pa,
        "_mapping",
        lambda p: SimpleNamespace(user_id="u-52102", employee_no_snapshot=p.employee_no),
    )

    result = pa.read_personal_attendance(person, month)
    assert result["total_hours"] == "139.4"
    assert result["total_days"] == "17"
    assert result["mapping"]["raw_total_days"] == "17"
    assert result["mapping"]["summary"]["actual_days"] == "17"
    assert result["mapping"]["summary"]["overtime_hours"] == "25.65"

    # Historical snapshot saved before 52102/52107 support & before 8h daily cap
    hist_row = FeishuPersonalAttendanceRead.objects.create(
        person=person,
        month=month,
        source_user_id="u-52102",
        source_employee_type="employee_id",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.PREVIOUS_MONTH,
        state=FeishuPersonalAttendanceRead.State.SUCCESS,
        total_hours="139.400",
        total_days="17.425",
        daily=[
            {"date": "2026-11-01", "status": "Normal", "values": {"hours": "9.848"}},
            {"date": "2026-11-02", "status": "Normal", "values": {"hours": "10.591"}},
            {"date": "2026-11-03", "status": "Normal", "values": {"hours": "7.500"}},
        ],
        source_snapshot={"tasks": [], "stats": stats_payload},
        mapping={
            "duration_mode": "STATS",
            "raw_total_hours": "139.4",
            "raw_total_days": "17.425",
            "summary": {"required_days": "17"},
        },
        attempted_at=timezone.now(),
        read_at=timezone.now(),
        version=1,
    )

    proj = pa._projection(person.pk, month)
    assert proj is not None
    # STATS 模式下月度总工时保留飞书统计口径（去尾部 .000），逐日明细仍执行 8h 封顶
    assert proj["total_hours"] == "139.4"
    assert proj["raw_total_hours"] == "139.4"
    assert proj["total_days"] == "17"
    assert proj["raw_total_days"] == "17"
    assert proj["summary"]["actual_days"] == "17"
    assert proj["summary"]["overtime_hours"] == "25.65"
    assert proj["summary"]["required_days"] == "17"
    assert [d["values"]["hours"] for d in proj["daily"]] == ["8", "8", "7.5"]
    assert [d["values"]["hours"] for d in proj["history"][0]["daily"]] == [
        "8",
        "8",
        "7.5",
    ]
    assert proj["history"][0]["total_hours"] == "139.4"
    # Historical DB record remains untouched
    hist_row.refresh_from_db()
    assert hist_row.daily[0]["values"]["hours"] == "9.848"
    assert hist_row.total_days == "17.425"


@pytest.mark.django_db
def test_person_attendance_monthly_leave_and_overtime_summary_and_fallback(settings, monkeypatch):
    from django.contrib.auth import get_user_model

    User = get_user_model()
    actor = User.objects.create_superuser("att_sum_admin", "att@example.test", "pw")
    settings.FEISHU_PERSONAL_ATTENDANCE = {"enabled": True}
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "hr-app-sum"
    settings.FEISHU_HR_APP_SECRET = "synthetic"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-sum"]

    company = Organization.objects.create(
        organization_code="SUM-CORP",
        organization_name="汇总测试公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    tenant = FeishuTenant.objects.create(tenant_key="tenant-sum", status="ACTIVE")
    config = FeishuSyncConfig.objects.create(
        app_id="hr-app-sum", tenant=tenant, company=company, read_enabled=True
    )
    person = Person.objects.create(
        name="月度汇总员工", employee_no="MCE-SUM-1", company=company, person_type="INTERNAL"
    )
    mapping = FeishuPersonMapping.objects.create(
        app_id="hr-app-sum",
        tenant=tenant,
        person=person,
        employee_no_snapshot="MCE-SUM-1",
        open_id="ou-sum-1",
        user_id="u-sum-1",
    )
    month = date(2026, 11, 1)

    # Save attendance snapshot with 52107 overtime = 25.65h
    FeishuPersonalAttendanceRead.objects.create(
        person=person,
        month=month,
        source_user_id="u-sum-1",
        source_employee_type="employee_id",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.MANUAL,
        state=FeishuPersonalAttendanceRead.State.SUCCESS,
        total_hours="136.000",
        total_days="17.000",
        daily=[],
        source_snapshot={
            "tasks": [],
            "stats": {
                "user_datas": [
                    {
                        "datas": [
                            {"code": "52102", "title": "工作日出勤天数-旧", "value": "17"},
                            {
                                "code": "52107",
                                "title": "加班工作时长",
                                "value": "25 小时 39.00 分钟",
                            },
                        ]
                    }
                ]
            },
        },
        mapping={"duration_mode": "STATS", "raw_total_hours": "136", "raw_total_days": "17"},
        attempted_at=timezone.now(),
        read_at=timezone.now(),
        version=1,
    )

    # Case 1: No approvals -> leave_days == "0", overtime falls back to 52107 ("25.65")
    res_fallback = hr_services.person_attendance(actor, person.pk, month)
    assert res_fallback["summary"]["leave_days"] == "0"
    assert res_fallback["summary"]["overtime_hours"] == "25.65"

    # Case 2: Neither approval nor stats (different month with no read) -> "0" and "0"
    res_empty = hr_services.person_attendance(actor, person.pk, date(2026, 10, 1))
    assert res_empty["summary"]["leave_days"] == "0"
    assert res_empty["summary"]["overtime_hours"] == "0"

    def _add_approval(instance_code, approval_code, fields, *, approval_status="APPROVED"):
        ev = IntegrationInboxEvent.objects.create(
            config=config,
            config_version=config.version,
            app_id=config.app_id,
            tenant=tenant,
            external_event_id=f"ev-{instance_code}",
            instance_code=instance_code,
            approval_code=approval_code,
            approval_status=approval_status,
            occurred_at=datetime(2026, 11, 10, 2, 0, tzinfo=UTC),
        )
        return ApprovalDisplayMetadata.objects.create(
            config=config,
            config_version=config.version,
            source_event=ev,
            instance_code=instance_code,
            approval_code=approval_code,
            person_mapping=mapping,
            mapping_version=mapping.version,
            status="READ",
            outing_fields=fields,
        )

    # Approved leaves: 1d + 4h (0.5d) + cross-month 4d (Nov 29..Dec 2 -> 2d in Nov)
    # Plus a REVERTED leave that must be ignored
    _add_approval(
        "lv-1",
        LEAVE_CODE,
        {
            "leave_type": "事假",
            "duration": "1",
            "duration_unit": "DAY",
            "start_at": "2026-11-05T09:00:00+08:00",
            "end_at": "2026-11-05T18:00:00+08:00",
            "feishu_status": "APPROVED",
        },
    )
    _add_approval(
        "lv-2",
        LEAVE_CODE,
        {
            "leave_type": "年假",
            "duration": "4",
            "duration_unit": "HOUR",
            "start_at": "2026-11-12T13:30:00+08:00",
            "end_at": "2026-11-12T17:30:00+08:00",
            "feishu_status": "APPROVED",
        },
    )
    _add_approval(
        "lv-cross",
        LEAVE_CODE,
        {
            "leave_type": "病假",
            "duration": "4",
            "duration_unit": "DAY",
            "start_at": "2026-11-29T09:00:00+08:00",
            "end_at": "2026-12-02T18:00:00+08:00",
            "feishu_status": "APPROVED",
        },
    )
    _add_approval(
        "lv-reverted",
        LEAVE_CODE,
        {
            "leave_type": "事假",
            "duration": "3",
            "duration_unit": "DAY",
            "start_at": "2026-11-18T09:00:00+08:00",
            "end_at": "2026-11-20T18:00:00+08:00",
            "feishu_status": "REVERTED",
        },
    )
    # Approved overtime: 3.5 hours (overrides 52107 fallback of 25.65)
    _add_approval(
        "ot-1",
        OVERTIME_CODE,
        {
            "overtime_type": "工作日加班",
            "duration": "3.5",
            "duration_unit": "HOUR",
            "start_at": "2026-11-10T18:30:00+08:00",
            "end_at": "2026-11-10T22:00:00+08:00",
            "feishu_status": "APPROVED",
        },
    )

    res_approved = hr_services.person_attendance(actor, person.pk, month)
    assert res_approved["summary"]["leave_days"] == "3.5"
    assert res_approved["summary"]["overtime_hours"] == "3.5"

    # Cross-month leave clipped portion in December = 2 days, no overtime in Dec -> "0"
    res_dec = hr_services.person_attendance(actor, person.pk, date(2026, 12, 1))
    assert res_dec["summary"]["leave_days"] == "2"
    assert res_dec["summary"]["overtime_hours"] == "0"
