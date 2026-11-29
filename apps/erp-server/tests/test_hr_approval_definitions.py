"""The navigation catalog describes local read capabilities without activating Feishu."""

import httpx
import pytest
from celery.app.task import Task

from granular_helpers import grant_operation
from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS, MAPPINGS
from modules.integration.feishu.outing import OUTING_CODE
from modules.integration.models import FeishuSyncConfig, FeishuTenant, IntegrationInboxEvent
from modules.integration.use_cases.hr_approval_definitions import DEFINITIONS
from test_hr_display import BASE, allow, event, roster  # noqa: F401 -- roster fixture
from test_sync_queries import sync_roster  # noqa: F401 -- transitive fixture

CATALOG = "/api/v1/integrations/feishu/hr-approval-definitions"
# (category, name, approval_code, records_query_type, records_status)
# 2026-11-27 只读核实补齐个人信息变更 code，并按用户要求并入请假、加班（查询类型与目录分类不同名）。
EXPECTED = [
    ("OUTING_REQUEST", "外出申请", OUTING_CODE, None, "SUPPORTED"),
    (
        "PERSONAL_INFO_CHANGE",
        "主库个人信息变更申请/提交",
        "8E839A6D-2FCF-4DA5-9AB3-642E595C590D",
        "PERSONAL_INFO_CHANGE",
        "SUPPORTED",
    ),
    (
        "BUSINESS_TRIP",
        "出差申请",
        "983AE0B1-8BD9-47D8-85CA-C9CE7C8CA119",
        "BUSINESS_TRIP",
        "SUPPORTED",
    ),
    (
        "SALARY_ADJUSTMENT",
        "薪资变动审批",
        "0E7CBCF2-DDE3-4E99-BF95-0349160D0920",
        "SALARY_ADJUSTMENT",
        "SUPPORTED",
    ),
    (
        "POSITION_TRANSFER",
        "岗位变动申请",
        "BAAD6E8C-6B51-4F1A-A32D-A91499D2AC4F",
        "POSITION_TRANSFER",
        "SUPPORTED",
    ),
    (
        "PROBATION_CONVERSION",
        "转正申请",
        "0A06E29E-2F0D-4BB0-9C5C-95308D9AAF32",
        "PROBATION_CONVERSION",
        "SUPPORTED",
    ),
    (
        "REMOTE_WORK",
        "居家办公申请",
        "DB1DF768-960A-4931-8AD7-9B33C330B5CC",
        "REMOTE_WORK",
        "SUPPORTED",
    ),
    (
        "RESIGNATION",
        "离职申请",
        "852C591F-D3AB-44A3-B5ED-411136B5E9C7",
        "RESIGNATION",
        "SUPPORTED",
    ),
    ("LEAVE_REQUEST", "请假申请", "59E7C88A-6870-46BF-8878-2E69FAFFA051", "LEAVE", "SUPPORTED"),
    (
        "OVERTIME_REQUEST",
        "加班申请",
        "214C10E9-AB5F-468B-A051-380822E7B99D",
        "OVERTIME",
        "SUPPORTED",
    ),
]
EXECUTION_TYPES = {"POSITION_TRANSFER", "PROBATION_CONVERSION", "RESIGNATION"}
QUERY_TYPES = EXECUTION_TYPES | {
    "BUSINESS_TRIP",
    "SALARY_ADJUSTMENT",
    "REMOTE_WORK",
    "PERSONAL_INFO_CHANGE",
    "LEAVE",
    "OVERTIME",
}
# 2026-11-27 的只读核实只登记了 definitionCode 与控件，没有留存表单 schema 哈希。
WITHOUT_SCHEMA_HASH = {"PERSONAL_INFO_CHANGE", "LEAVE_REQUEST", "OVERTIME_REQUEST"}


def test_verified_catalog_metadata_does_not_expand_execution_mappings():
    assert [(row.category, row.name, row.approval_code) for row in DEFINITIONS] == [
        (category, name, code) for category, name, code, _, _ in EXPECTED
    ]
    assert [row.query_type for row in DEFINITIONS] == [query for _, _, _, query, _ in EXPECTED]
    verified = [row for row in DEFINITIONS if row.approval_code]
    assert all(row.verified_at for row in verified)
    assert {row.category for row in verified if row.schema_sha256 is None} == WITHOUT_SCHEMA_HASH
    assert all(
        len(row.schema_sha256) == 64 for row in verified if row.category not in WITHOUT_SCHEMA_HASH
    )
    assert {row.query_type for row in DEFINITIONS if row.query_type} == QUERY_TYPES
    assert set(MAPPINGS) == EXECUTION_TYPES
    assert set(DISPLAY_MAPPINGS) == QUERY_TYPES


@pytest.fixture
def catalog_roster(request):
    return request.getfixturevalue("roster")


@pytest.fixture
def directory_config(catalog_roster, settings):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_catalog_hr"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    return FeishuSyncConfig.objects.create(
        app_id=settings.FEISHU_HR_APP_ID,
        company=catalog_roster.company,
        tenant=catalog_roster.tenant,
        read_enabled=True,
    )


@pytest.mark.django_db
def test_catalog_reads_all_local_definitions_without_external_side_effects(
    catalog_roster, directory_config, monkeypatch
):
    r = catalog_roster

    def fail(*_args, **_kwargs):
        pytest.fail("a directory GET contacted Feishu or queued a task")

    monkeypatch.setattr(httpx.Client, "send", fail)
    monkeypatch.setattr(Task, "apply_async", fail)
    allow(r, approval_scope="department", people_scope="department")
    assert IntegrationInboxEvent.objects.count() == 0

    response = r.client.get(CATALOG)
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == len(EXPECTED) == 10
    for row, (category, name, code, query, status) in zip(items, EXPECTED, strict=True):
        assert (row["category"], row["name"], row["route"], row["records_status"]) == (
            category,
            name,
            f"/hr-approvals/types/{category}",
            status,
        )
        assert row["definition_status"] == ("VERIFIED" if code else "PENDING")
        assert bool(row["verified_at"]) == bool(code)
        assert row["can_read_records"] is (status == "SUPPORTED")
        assert row["records_query_type"] == (query if status == "SUPPORTED" else None)
        assert not row["can_create"] and not row["can_handle"]
        assert row["reason_code"] and row["reason_text"]
        assert not {"approval_code", "app_id", "tenant_key", "schema_sha256", "fields"} & row.keys()
    assert IntegrationInboxEvent.objects.count() == 0
    assert r.client.get(BASE, {"approval_type": "OUTING_REQUEST"}).status_code == 422
    assert r.client.get(BASE, {"approval_type": "RESIGNATION"}).json()["count"] == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    "operation",
    ["integration.view_approval_events", "hr.view_people", "annotation.view_project"],
)
def test_catalog_requires_both_hr_grants(catalog_roster, client, operation):
    assert client.get(CATALOG).status_code == 401
    grant_operation(catalog_roster.person, operation, "all")
    assert catalog_roster.client.get(CATALOG).status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize("change", ["disabled", "wrong_tenant", "wrong_app"])
def test_verified_definitions_are_unavailable_with_mismatched_read_configuration(
    catalog_roster, directory_config, change
):
    allow(catalog_roster)
    catalog_roster.config.read_enabled = False
    catalog_roster.config.save(update_fields=["read_enabled"])
    if change == "disabled":
        directory_config.read_enabled = False
        directory_config.save(update_fields=["read_enabled"])
    elif change == "wrong_tenant":
        directory_config.tenant = FeishuTenant.objects.create(tenant_key="other-tenant")
        directory_config.save(update_fields=["tenant"])
    else:
        directory_config.app_id = "cli_unverified_hr"
        directory_config.save(update_fields=["app_id"])

    response = catalog_roster.client.get(CATALOG)
    assert response.status_code == 200
    rows = response.json()["items"]
    for row, (_, _, _, _, status) in zip(rows, EXPECTED, strict=True):
        assert row["records_status"] == ("UNAVAILABLE" if status == "SUPPORTED" else status)
        assert not row["can_read_records"]
        assert row["records_query_type"] is None


@pytest.mark.django_db
def test_directory_keeps_authorized_legacy_history_readable(catalog_roster, directory_config):
    allow(catalog_roster)
    older = event(catalog_roster)
    directory_config.read_enabled = False
    directory_config.save(update_fields=["read_enabled"])

    response = catalog_roster.client.get(CATALOG)
    assert response.status_code == 200
    items = response.json()["items"]
    assert {row["records_query_type"] for row in items if row["can_read_records"]} == QUERY_TYPES
    records = catalog_roster.client.get(BASE, {"approval_type": "RESIGNATION"}).json()
    assert [row["latest_event_id"] for row in records["items"]] == [older.pk]
