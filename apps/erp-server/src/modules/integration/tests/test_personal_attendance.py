from datetime import date

import httpx

from modules.integration.feishu.attendance_client import FeishuAttendanceClient
from modules.integration.use_cases.personal_attendance import _normalize_tasks, _stats_duration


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
    assert daily[0]["values"]["hours"] == "8.000"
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
