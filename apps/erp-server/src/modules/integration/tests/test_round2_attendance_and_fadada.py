from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import timezone

from modules.hr.models import (
    ContractSigningEntityConfig,
    EmploymentContract,
    PendingOnboarding,
    Person,
)
from modules.hr.use_cases import direct_onboarding_contract as direct_contract
from modules.integration.adapters.fadada import FadadaClient
from modules.integration.adapters.fadada_provider import FadadaOnboardingProvider
from modules.integration.models import FeishuPersonalAttendanceRead
from modules.integration.use_cases import personal_attendance as pa
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


def test_hxfp161_fadada_blocks_launch_when_template_fill_field_missing(settings):
    """HXFP-161: 合同模板必填业务字段解析为空时不自动发起，保留缺项与来源；补齐后仅发起一次。"""
    settings.FADADA_SERVICE_URL = "https://fasc.example.test/api/v5"
    settings.FADADA_APP_ID = "uat-app"
    settings.FADADA_APP_SECRET = "uat-secret"
    settings.FADADA_OPEN_CORP_ID = "corp-open-id"
    settings.FADADA_OWNER_OPEN_ID = "corp-open-id"
    settings.FADADA_SIGN_TEMPLATE_ID = "tpl-161"
    settings.FADADA_ONBOARDING_TEMPLATE_PAYLOAD = {
        "initiator": {"idType": "corp", "openId": "${config.openCorpId}"},
        "signTaskSubject": "入职-${person.name}",
        "actors": [
            {
                "actor": {
                    "actorId": "劳动者",
                    "actorType": "person",
                    "actorName": "${person.name}",
                    "accountName": "signer@example.test",
                    "permissions": ["sign"],
                },
                "fillFields": [
                    {"fieldDocId": "doc-1", "fieldId": "name", "fieldValue": "${person.name}"},
                    {
                        "fieldDocId": "doc-1",
                        "fieldId": "hire_date",
                        "fieldValue": "${person.hire_date}",
                    },
                ],
                "signFields": [{"fieldDocId": "doc-1", "fieldId": "sign-1"}],
            }
        ],
    }
    FadadaClient.clear_token_cache()

    company = Organization.objects.create(
        organization_code="HXFP-161-CORP",
        organization_name="HXFP161签约公司",
        organization_type="COMPANY",
    )
    ContractSigningEntityConfig.objects.create(
        company=company,
        fadada_corp_open_id="corp-open-id",
        default_seal_id="seal-161",
        is_enabled=True,
        silent_sign_enabled=True,
    )
    person = Person.objects.create(
        name="缺项员工",
        employee_no="MCE161001",
        company=company,
        employment_type="FULL_TIME",
        hire_date=None,
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    onboarding = PendingOnboarding.objects.create(
        person=person,
        details={
            "local_registered_at": "2026-12-01T10:00:00+08:00",
            "feishu_account": {"activation_status": "activated"},
        },
    )
    provider = FadadaOnboardingProvider()

    prep_missing = provider.prepare(onboarding.pk)
    assert prep_missing is not None
    assert prep_missing.materials_ready is False
    assert prep_missing.configuration_verified is False
    assert prep_missing.missing_fields == ({"field": "hire_date", "source": "person.hire_date"},)

    # 直接触发入职合同认领：必须处于 waiting，不创建签署任务，并保留具体缺项与来源
    outcome, contract_id, _ = direct_contract._claim(onboarding.pk, prep_missing)
    assert outcome == "waiting"
    assert contract_id is None
    assert not EmploymentContract.objects.exists()
    onboarding.refresh_from_db()
    assert onboarding.details["contract_missing_fields"] == [
        {"field": "hire_date", "source": "person.hire_date"}
    ]

    # 补齐入职日期后就绪并正常认领，仅生成一份主合同任务且清理缺项标记
    person.hire_date = date(2026, 12, 5)
    person.save(update_fields=["hire_date"])
    prep_ready = provider.prepare(onboarding.pk)
    assert prep_ready is not None
    assert prep_ready.materials_ready is True
    assert prep_ready.configuration_verified is True
    assert prep_ready.missing_fields == ()

    outcome_ok, created_id, _ = direct_contract._claim(onboarding.pk, prep_ready)
    assert outcome_ok == "claimed"
    assert created_id is not None
    assert EmploymentContract.objects.count() == 1
    onboarding.refresh_from_db()
    assert "contract_missing_fields" not in onboarding.details


def test_hxfp172_personal_attendance_retains_raw_values_and_formats_three_decimals(monkeypatch):
    """HXFP-172: 9h->1.125、80h->10.000 三位小数展示，保留未舍入原值；区分真实 0 与缺失。"""
    month = date(2026, 11, 1)
    person = Person.objects.create(name="工时测试", employee_no="ATT172")

    def run_with_hours(hours_value):
        class FakeClient:
            def __init__(self, transport=None):
                pass

            def query_user_tasks(self, *args, **kwargs):
                return {"user_task_results": []}

            def query_user_stats(self, *args, **kwargs):
                return {
                    "user_datas": [
                        {"datas": [{"code": "d", "title": "出勤时长", "value": hours_value}]}
                    ]
                }

        monkeypatch.setattr(pa, "FeishuAttendanceClient", FakeClient)
        monkeypatch.setattr(
            pa,
            "_mapping",
            lambda p: SimpleNamespace(user_id="u-172", employee_no_snapshot=p.employee_no),
        )
        return pa.read_personal_attendance(person, month)

    nine = run_with_hours("9")
    assert (nine["total_hours"], nine["total_days"]) == ("9.000", "1.125")
    assert nine["mapping"]["raw_total_hours"] == "9"
    assert nine["mapping"]["raw_total_days"] == "1.125"

    eighty = run_with_hours("80")
    assert (eighty["total_hours"], eighty["total_days"]) == ("80.000", "10.000")

    unrounded = run_with_hours("1.001")
    assert unrounded["total_days"] == "0.125"
    assert unrounded["mapping"]["raw_total_hours"] == "1.001"
    assert unrounded["mapping"]["raw_total_days"] == str(Decimal("1.001") / Decimal("8"))

    zero = run_with_hours("0")
    assert (zero["total_hours"], zero["total_days"]) == ("0.000", "0.000")
    assert zero["mapping"]["duration_mode"] == "STATS"
    assert zero["mapping"]["raw_total_hours"] == "0"


def test_hxfp153_175_unmapped_empty_preserves_previous_success_and_history_keeps_daily():
    """HXFP-153 & HXFP-175: 历史批次保留逐日明细；UNMAPPED 空响应不覆盖上次成功数据。"""
    month = date(2026, 11, 1)
    person = Person.objects.create(name="快照测试", employee_no="ATT153")
    t1 = timezone.make_aware(datetime(2026, 12, 3, 3, 0))
    t2 = t1 + timedelta(hours=2)
    t3 = t1 + timedelta(hours=4)

    # 3 日原始快照：11-01 4h + 11-02 8h = 12h
    pa.save_attendance_result(
        person,
        month,
        result={
            "source_user_id": "u1",
            "source_employee_type": "employee_id",
            "daily": [
                {"date": "2026-11-01", "status": "Normal", "values": {"hours": "4.000"}},
                {"date": "2026-11-02", "status": "Normal", "values": {"hours": "8.000"}},
            ],
            "total_hours": "12.000",
            "total_days": "1.500",
            "source_snapshot": {"v": 1},
            "mapping": {
                "duration_mode": "STATS",
                "raw_total_hours": "12",
                "raw_total_days": "1.5",
            },
        },
        failure_reason="",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.PREVIOUS_MONTH,
        attempted_at=t1,
    )
    # 重读版本：两日期对调 11-01 8h + 11-02 4h，总工时仍为 12h
    pa.save_attendance_result(
        person,
        month,
        result={
            "source_user_id": "u1",
            "source_employee_type": "employee_id",
            "daily": [
                {"date": "2026-11-01", "status": "Normal", "values": {"hours": "8.000"}},
                {"date": "2026-11-02", "status": "Normal", "values": {"hours": "4.000"}},
            ],
            "total_hours": "12.000",
            "total_days": "1.500",
            "source_snapshot": {"v": 2},
            "mapping": {
                "duration_mode": "STATS",
                "raw_total_hours": "12",
                "raw_total_days": "1.5",
            },
        },
        failure_reason="",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.REREAD,
        attempted_at=t2,
    )
    # 第三次合法响应但 UNMAPPED 空结果 -> 必须记 FAILED 且保留上次成功数据
    unmapped_row = pa.save_attendance_result(
        person,
        month,
        result={
            "source_user_id": "u1",
            "source_employee_type": "employee_id",
            "daily": [],
            "total_hours": None,
            "total_days": None,
            "source_snapshot": {"v": 3},
            "mapping": {
                "duration_mode": "UNMAPPED",
                "raw_total_hours": None,
                "raw_total_days": None,
            },
        },
        failure_reason="",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.REREAD,
        attempted_at=t3,
    )
    assert unmapped_row.state == FeishuPersonalAttendanceRead.State.FAILED
    assert unmapped_row.failure_reason == "attendance_duration_unmapped"

    proj = pa._projection(person.pk, month)
    assert proj is not None
    assert proj["state"] == "AVAILABLE"
    assert proj["total_hours"] == "12.000"
    assert proj["total_days"] == "1.500"
    assert proj["raw_total_hours"] == "12"
    assert proj["failure_reason"] == "attendance_duration_unmapped"
    assert proj["last_success_at"] is not None
    assert len(proj["daily"]) == 2
    assert proj["daily"][0]["values"]["hours"] == "8.000"

    # 历史批次包含 3 条且原始 3 日快照与重读版本各自保留逐日明细
    assert len(proj["history"]) == 3
    original = next(h for h in proj["history"] if h["is_original_snapshot"])
    reread_ok = next(
        h for h in proj["history"] if not h["is_original_snapshot"] and h["state"] == "SUCCESS"
    )
    assert original["daily"][0]["values"]["hours"] == "4.000"
    assert reread_ok["daily"][0]["values"]["hours"] == "8.000"
    assert proj["history"][0]["state"] == "FAILED"
    assert proj["history"][0]["failure_reason"] == "attendance_duration_unmapped"
    assert SimpleNamespace(**proj).state == "AVAILABLE"


def test_personal_attendance_title_normalization_summary_partial_hours_and_status_priority(
    settings, monkeypatch
):
    from modules.integration.feishu.attendance_client import FeishuAttendanceClient

    captured_payloads = []
    client = FeishuAttendanceClient()
    monkeypatch.setattr(
        client,
        "_request",
        lambda method, path, *, params, json: captured_payloads.append((path, json)) or {},
    )
    client.query_user_stats("u-1", date(2026, 11, 1), date(2026, 11, 30))
    assert captured_payloads[0][1]["current_group_only"] is False

    person = Person.objects.create(name="考勤补全测试", employee_no="ATT-FIX-1")
    month = date(2026, 11, 1)

    class RichFakeClient:
        def __init__(self, transport=None):
            pass

        def query_user_tasks(self, *args, **kwargs):
            return {
                "user_task_results": [
                    {
                        "day": "20261101",
                        "records": [
                            {
                                "check_in_record": {
                                    "check_time": "1761958800",
                                    "location_name": "渝中办公室",
                                },
                                "check_out_record": {
                                    "check_time": "1761973200",
                                    "comment": "早退打卡",
                                },
                                "check_in_result": "Normal",
                                "check_out_result": "Early",
                            },
                            {
                                "check_in_record": {"check_time": "1761976800"},
                                "check_out_record": {"check_time": "1761991200"},
                                "check_in_result": "Normal",
                                "check_out_result": "Normal",
                            },
                        ],
                    },
                    {"day": "20261102", "result": "OffDuty", "records": []},
                    {
                        "day": "20261103",
                        "records": [
                            {
                                "check_in_record": {"check_time": "1762131600"},
                                "check_in_result": "Normal",
                                "check_out_result": "Lack",
                            }
                        ],
                    },
                ]
            }

        def query_user_stats(self, *args, **kwargs):
            return {
                "user_datas": [
                    {
                        "datas": [
                            {"code": "dur_alias", "title": "实际出勤时长(小时)", "value": "160"},
                            {"code": "custom_code", "title": "自定义工时", "value": "168"},
                            {"code": "req", "title": "应出勤天数（天）", "value": "21天"},
                            {"code": "act", "title": " 实际出勤天数(天) ", "value": "20"},
                            {"code": "leave", "title": "请假时长（小时）", "value": "4小时"},
                            {"code": "ot", "title": "加班时长(小时)", "value": "6"},
                            {"code": "late", "title": "迟到次数", "value": "1次"},
                            {"code": "early", "title": "早退次数", "value": "1"},
                            {"code": "lack", "title": "缺卡次数", "value": "1"},
                            {"code": "abs", "title": "旷工天数", "value": "0"},
                        ]
                    }
                ]
            }

    settings.FEISHU_PERSONAL_ATTENDANCE = {
        "enabled": True,
        "duration_codes": ["custom_code"],
        "duration_titles": [],
    }
    monkeypatch.setattr(pa, "FeishuAttendanceClient", RichFakeClient)
    monkeypatch.setattr(
        pa,
        "_mapping",
        lambda p: SimpleNamespace(user_id="u-rich", employee_no_snapshot=p.employee_no),
    )

    res = pa.read_personal_attendance(person, month)
    # Custom duration_codes overrides built-in alias; actual_days overrides total_hours/8.
    assert res["total_hours"] == "168.000"
    assert res["total_days"] == "20.000"
    assert res["mapping"]["raw_total_days"] == "20"
    assert res["mapping"]["summary"] == {
        "actual_days": "20",
        "required_days": "21",
        "leave_hours": "4",
        "overtime_hours": "6",
        "late_count": "1",
        "early_count": "1",
        "lack_count": "1",
        "absent_days": "0",
    }
    by_day = {item["date"]: item for item in res["daily"]}
    # Early overrides Normal, multi-segment & OffDuty & Lack rows are all preserved.
    assert by_day["2026-11-01"]["status"] == "Early"
    assert len(by_day["2026-11-01"]["values"]["segments"]) == 2
    assert by_day["2026-11-01"]["values"]["segments"][0]["check_in_location"] == "渝中办公室"
    assert by_day["2026-11-02"]["status"] == "OffDuty"
    assert by_day["2026-11-03"]["status"] == "Lack"

    # Partial-month task-span fallback does not drop hours when a day lacks punch hours.
    class TaskFallbackClient(RichFakeClient):
        def query_user_stats(self, *args, **kwargs):
            return {"user_datas": []}

    settings.FEISHU_PERSONAL_ATTENDANCE = {"enabled": True}
    monkeypatch.setattr(pa, "FeishuAttendanceClient", TaskFallbackClient)
    fallback = pa.read_personal_attendance(person, month)
    assert fallback["mapping"]["duration_mode"] == "TASK_SPAN"
    assert fallback["total_hours"] == "8.000"
