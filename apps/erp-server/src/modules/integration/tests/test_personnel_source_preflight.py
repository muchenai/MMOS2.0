import json

import httpx
import pytest

from modules.integration.use_cases import personnel_source_preflight
from modules.integration.use_cases.personnel_source_preflight import (
    check_personnel_source,
    read_personnel_record,
)

SOURCE = {
    "tenant_key": "tenant",
    "base_id": "base",
    "table_id": "table",
    "view_id": "view",
    "anchor_fields": {
        "employee_no": "employee",
        "recruitment_number": "recruitment",
        "personnel_stage": "stage",
        "employment_status": "employment",
        "attendance_status": "attendance",
        "feishu_user": "feishu",
        "personal_feishu_account": "personal",
        "id_card": "idcard",
    },
}

FIELDS = [
    {"field_id": "employee", "field_name": "员工编号", "type": 1005},
    {"field_id": "recruitment", "field_name": "招聘入职编号", "type": 1},
    {"field_id": "stage", "field_name": "人员阶段", "type": 3},
    {"field_id": "employment", "field_name": "在职状态", "type": 3},
    {"field_id": "attendance", "field_name": "人员出勤状态同步", "type": 3},
    {"field_id": "feishu", "field_name": "企业账号", "type": 11},
    {"field_id": "personal", "field_name": "个人账号", "type": 19},
    {"field_id": "idcard", "field_name": "身份证号", "type": 1},
]


def test_personnel_source_preflight_validates_live_schema_and_bounded_sample(settings):
    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.FEISHU_PERSONNEL_SOURCE = SOURCE

    def read(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            assert json.loads(request.content)["app_id"] == "sample-hr"
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields"):
            assert request.url.params["view_id"] == "view"
            return httpx.Response(
                200, json={"code": 0, "data": {"items": FIELDS, "has_more": False}}
            )
        assert request.url.path.endswith("/records/search")
        assert json.loads(request.content) == {
            "view_id": "view",
            "field_names": [field["field_name"] for field in FIELDS],
        }
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [
                        {"record_id": "rec1", "fields": {"员工编号": "MCE0001"}},
                        {"record_id": "rec2", "fields": {"员工编号": "MCE0002"}},
                    ],
                    "has_more": True,
                    "page_token": "next",
                },
            },
        )

    result = check_personnel_source(transport=httpx.MockTransport(read))

    assert result == {
        "state": "validated",
        "field_count": 8,
        "anchor_fields": 8,
        "sample_records": 2,
    }


def test_personnel_source_preflight_rejects_changed_anchor_type(settings):
    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.FEISHU_PERSONNEL_SOURCE = SOURCE

    def read(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        changed = [*FIELDS]
        changed[0] = {**changed[0], "type": 1}
        return httpx.Response(200, json={"code": 0, "data": {"items": changed, "has_more": False}})

    with pytest.raises(ValueError, match="personnel_fields_not_verified") as caught:
        check_personnel_source(transport=httpx.MockTransport(read))
    assert caught.value.problems == ("锚点列类型变了：员工编号（应为 1005，现为 1）",)


def test_personnel_source_preflight_validates_complete_mapping(settings, monkeypatch):
    monkeypatch.setattr(personnel_source_preflight, "EXPECTED_MAPPED_FIELD_COUNT", len(FIELDS))
    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.FEISHU_PERSONNEL_SOURCE = {
        **SOURCE,
        "fields": {field["field_name"]: field["field_id"] for field in FIELDS},
    }

    def read(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields"):
            return httpx.Response(
                200, json={"code": 0, "data": {"items": FIELDS, "has_more": False}}
            )
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {"items": [{"record_id": "rec1", "fields": {}}], "has_more": False},
            },
        )

    result = check_personnel_source(transport=httpx.MockTransport(read))
    assert result["mapped_fields"] == len(FIELDS)


def test_read_all_records_lists_every_changed_column(settings, monkeypatch):
    """O1：飞书表改了列时一次列出锚点列和映射列的全部问题，而不是只报一个原因码。"""
    from modules.integration.use_cases.personnel_source_preflight import (
        PersonnelFieldsNotVerified,
        read_all_personnel_records,
    )

    monkeypatch.setattr(personnel_source_preflight, "EXPECTED_MAPPED_FIELD_COUNT", len(FIELDS))
    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.FEISHU_PERSONNEL_SOURCE = {
        **SOURCE,
        "fields": {field["field_name"]: field["field_id"] for field in FIELDS},
    }
    live = [
        {**field, "field_name": "（辅助）人员出勤状态同步"}
        if field["field_id"] == "attendance"
        else field
        for field in FIELDS
        if field["field_id"] != "feishu"
    ]

    def read(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        assert request.url.path.endswith("/fields"), "列对不上时不应读取人员记录"
        return httpx.Response(200, json={"code": 0, "data": {"items": live, "has_more": False}})

    with pytest.raises(PersonnelFieldsNotVerified, match="personnel_fields_not_verified") as caught:
        read_all_personnel_records(transport=httpx.MockTransport(read))

    # 锚点列“企业账号”也在映射里：同一列只报一次，带上列名。
    assert caught.value.problems == (
        "列改名：人员出勤状态同步 → （辅助）人员出勤状态同步",
        "列找不到或重复：企业账号",
    )


def test_check_personnel_source_command_lists_column_problems(monkeypatch):
    from django.core.management import CommandError, call_command

    from modules.integration import services
    from modules.integration.use_cases.personnel_source_preflight import (
        PersonnelFieldsNotVerified,
    )

    def fail():
        raise PersonnelFieldsNotVerified(["列改名：人员出勤状态同步 → （辅助）人员出勤状态同步"])

    monkeypatch.setattr(services, "check_personnel_source", fail)
    with pytest.raises(
        CommandError, match="personnel_fields_not_verified：列改名：人员出勤状态同步"
    ):
        call_command("check_personnel_source")


def test_read_personnel_record_lists_combined_problems_and_unmapped_only_fields(
    settings, monkeypatch
):
    from modules.integration.use_cases.personnel_source_preflight import (
        PersonnelFieldsNotVerified,
    )

    monkeypatch.setattr(personnel_source_preflight, "EXPECTED_MAPPED_FIELD_COUNT", len(FIELDS))
    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.FEISHU_PERSONNEL_SOURCE = {
        **SOURCE,
        "fields": {field["field_name"]: field["field_id"] for field in FIELDS},
    }
    broken_live = [
        {**field, "field_name": "（辅助）人员出勤状态同步"}
        if field["field_id"] == "attendance"
        else field
        for field in FIELDS
        if field["field_id"] != "feishu"
    ]

    def read_broken(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        assert request.url.path.endswith("/fields")
        return httpx.Response(
            200, json={"code": 0, "data": {"items": broken_live, "has_more": False}}
        )

    with pytest.raises(PersonnelFieldsNotVerified, match="personnel_fields_not_verified") as caught:
        read_personnel_record("MCE0001", transport=httpx.MockTransport(read_broken))
    assert caught.value.problems == (
        "列改名：人员出勤状态同步 → （辅助）人员出勤状态同步",
        "列找不到或重复：企业账号",
    )

    def read_valid(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        assert request.url.path.endswith("/fields")
        return httpx.Response(200, json={"code": 0, "data": {"items": FIELDS, "has_more": False}})

    with pytest.raises(PersonnelFieldsNotVerified, match="personnel_fields_not_verified") as caught:
        read_personnel_record(
            "MCE0001",
            transport=httpx.MockTransport(read_valid),
            only_fields=["不存在的列"],
        )
    assert caught.value.problems == ("列未映射：不存在的列",)


def test_read_personnel_record_command_lists_column_problems(monkeypatch):
    from django.core.management import CommandError, call_command

    from modules.integration import services
    from modules.integration.use_cases.personnel_source_preflight import (
        PersonnelFieldsNotVerified,
    )

    def fail(employee_no):
        raise PersonnelFieldsNotVerified(["列找不到或重复：企业账号"])

    monkeypatch.setattr(services, "read_personnel_record", fail)
    with pytest.raises(
        CommandError, match="personnel_fields_not_verified：列找不到或重复：企业账号"
    ):
        call_command("read_personnel_record", "MCE0001")


def test_personnel_source_preflight_reports_missing_configuration(settings):
    settings.FEISHU_PERSONNEL_SOURCE = {}

    assert check_personnel_source() == {"state": "unconfigured"}


def test_read_personnel_record_uses_employee_number_filter(settings, monkeypatch):
    monkeypatch.setattr(personnel_source_preflight, "EXPECTED_MAPPED_FIELD_COUNT", len(FIELDS))
    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.FEISHU_PERSONNEL_SOURCE = {
        **SOURCE,
        "fields": {field["field_name"]: field["field_id"] for field in FIELDS},
    }

    def read(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields"):
            return httpx.Response(
                200, json={"code": 0, "data": {"items": FIELDS, "has_more": False}}
            )
        body = json.loads(request.content)
        assert body["automatic_fields"] is True
        assert body["filter"] == {
            "conjunction": "and",
            "conditions": [{"field_name": "员工编号", "operator": "is", "value": ["0001"]}],
        }
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [{"record_id": "rec1", "fields": {"员工编号": "MCE0001"}}],
                    "has_more": False,
                },
            },
        )

    result = read_personnel_record("MCE0001", transport=httpx.MockTransport(read))

    assert result == {
        "source_record_id": "rec1",
        "fields": {"员工编号": "MCE0001"},
        "mapped_fields": len(FIELDS),
    }


@pytest.mark.django_db
def test_sync_all_personnel_sources_batches_and_handles_conflicts(settings, monkeypatch):
    from django.contrib.auth import get_user_model

    from modules.hr.models import Person
    from modules.integration.models import FeishuPersonnelSourceSnapshot
    from modules.integration.use_cases.personnel_source import sync_all_personnel_sources

    monkeypatch.setattr(personnel_source_preflight, "EXPECTED_MAPPED_FIELD_COUNT", len(FIELDS))
    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.FEISHU_PERSONNEL_SOURCE = {
        **SOURCE,
        "fields": {field["field_name"]: field["field_id"] for field in FIELDS},
    }

    p_exact = Person.objects.create(name="张一", employee_no="MCE0001")
    p_ambiguous = Person.objects.create(name="张二", employee_no="MCE0002")
    p_unmatched = Person.objects.create(name="张三", employee_no="MCE0003")
    admin = get_user_model().objects.create_superuser("hr_batch_sync", "hr@example.test", "pass")

    def read(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields"):
            return httpx.Response(
                200, json={"code": 0, "data": {"items": FIELDS, "has_more": False}}
            )
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [
                        {
                            "record_id": "rec1",
                            "fields": {"员工编号": "MCE0001", "招聘编号": "RC-1"},
                        },
                        {"record_id": "rec2a", "fields": {"员工编号": "MCE0002"}},
                        {"record_id": "rec2b", "fields": {"员工编号": "MCE0002"}},
                    ],
                    "has_more": False,
                },
            },
        )

    summary = sync_all_personnel_sources(admin, transport=httpx.MockTransport(read))
    assert summary["state"] == "completed"
    assert summary["total_people"] == 3
    assert summary["source_records"] == 3
    assert summary["synced"] == 1
    assert summary["ambiguous"] == 1
    assert summary["unmatched"] == 1

    snap_exact = FeishuPersonnelSourceSnapshot.objects.get(person=p_exact)
    assert snap_exact.state == FeishuPersonnelSourceSnapshot.State.AVAILABLE
    assert snap_exact.source_record_id == "rec1"
    assert snap_exact.snapshot["招聘编号"] == "RC-1"

    snap_amb = FeishuPersonnelSourceSnapshot.objects.get(person=p_ambiguous)
    assert snap_amb.state == FeishuPersonnelSourceSnapshot.State.FAILED
    assert snap_amb.failure_reason == "personnel_record_ambiguous"

    assert not FeishuPersonnelSourceSnapshot.objects.filter(person=p_unmatched).exists()

    # Scheduled beat call (actor=None) is idempotent on repeat runs.
    repeat = sync_all_personnel_sources(None, transport=httpx.MockTransport(read))
    assert repeat["state"] == "completed"
    assert repeat["synced"] == 1
