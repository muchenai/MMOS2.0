"""Comprehensive mocked-httpx tests for MMOS 2.0 -> Feishu 1.0 Project Master sync
and recruitment 1254082 reference-option fallback.
"""

from __future__ import annotations

import json
from datetime import timedelta
from io import StringIO
from urllib.parse import parse_qs

import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone

from modules.annotation.models import (
    Customer,
    Project,
    ProjectFeishuMasterSync,
    ProjectOrigin,
    ProjectRequirement,
)
from modules.annotation.project_status import ProjectStatus
from modules.annotation.services import (
    recover_project_feishu_master_syncs,
    schedule_project_feishu_master_sync,
    sync_project_to_feishu_master,
)
from modules.annotation.use_cases import creation as project_creation
from modules.annotation.use_cases import delivery as project_delivery_ops
from modules.annotation.use_cases import projects as project_ops
from modules.hr.models import Person
from modules.hr.models.recruitment_requests import RecruitmentDelivery, RecruitmentRequest
from modules.hr.use_cases import recruitment_delivery as hr_recruitment_delivery
from modules.iam.models import User
from modules.integration.feishu import recruitment_client as recruitment_client_mod
from modules.integration.feishu.recruitment_fields import FIELDS as RECRUITMENT_FIELDS
from modules.integration.models import FeishuPersonMapping, FeishuTenant
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db

MASTER_BASE_ID = "UvQjbxGtSaTvf9sNUppcunlEnyg"
MASTER_TABLE_ID = "tbl4JSVcE1olorFI"
RECRUIT_BASE_ID = recruitment_client_mod.BASE_ID
RECRUIT_TABLE_ID = recruitment_client_mod.TABLE_ID


class FakeFeishuBitable:
    """In-memory mock of Feishu tenant + 1.0 项目主库 + 1.0 招聘表 (with 1254082 ref column)."""

    def __init__(
        self,
        *,
        tenant_key: str = "tenant_test_1",
        name_options: list[dict] | None = None,
        status_options: list[dict] | None = None,
        code_field_type: int = 1,
        customer_field_type: int = 1,
        customer_options: list[dict] | None = None,
        parent_field_type: int = 1,
        parent_options: list[dict] | None = None,
        records: dict[str, dict] | None = None,
        deleted_record_ids: set[str] | None = None,
    ):
        self.tenant_key = tenant_key
        self.requests: list[dict] = []
        self.name_options: list[dict] = (
            list(name_options)
            if name_options is not None
            else [{"id": "opt_init_1", "name": "历史存量项目", "color": 1}]
        )
        self.status_options: list[dict] = (
            list(status_options)
            if status_options is not None
            else [
                {"id": "st_1", "name": "试标中"},
                {"id": "st_2", "name": "报价中"},
                {"id": "st_3", "name": "已立项"},
                {"id": "st_4", "name": "已暂停"},
                {"id": "st_5", "name": "阶段验收"},
                {"id": "st_6", "name": "已交付"},
                {"id": "st_7", "name": "已验收"},
                {"id": "st_8", "name": "试标结束"},
                {"id": "st_9", "name": "放弃入项"},
                {"id": "st_10", "name": "废单"},
            ]
        )
        self.code_field_type = code_field_type
        self.customer_field_type = customer_field_type
        self.customer_options = (
            list(customer_options) if customer_options is not None else [{"name": "已有客户"}]
        )
        self.parent_field_type = parent_field_type
        self.parent_options = (
            list(parent_options) if parent_options is not None else [{"name": "已有主项目"}]
        )
        self.records: dict[str, dict] = {
            rid: dict(fields) for rid, fields in (records or {}).items()
        }
        self.deleted_record_ids: set[str] = set(deleted_record_ids or set())
        self.token_to_record_id: dict[str, str] = {}
        self.next_record_seq = 1
        self.recruit_position_options: list[dict] = [{"name": "既有岗位"}]

    def _master_fields(self) -> list[dict]:
        customer_field: dict = {
            "field_id": "fldCust",
            "field_name": "客户",
            "type": self.customer_field_type,
        }
        if self.customer_field_type == 3:
            customer_field["property"] = {"options": list(self.customer_options)}
        parent_field: dict = {
            "field_id": "fldParent",
            "field_name": "主项目名称",
            "type": self.parent_field_type,
        }
        if self.parent_field_type == 3:
            parent_field["property"] = {"options": list(self.parent_options)}
        return [
            {
                "field_id": "fldName",
                "field_name": "项目名称",
                "type": 3,
                "property": {"options": list(self.name_options), "extra_prop": "must_preserve"},
            },
            {"field_id": "fldCode", "field_name": "项目编号", "type": self.code_field_type},
            {"field_id": "fldPM", "field_name": "PM", "type": 11},
            {
                "field_id": "fldStatus",
                "field_name": "项目状态",
                "type": 3,
                "property": {"options": list(self.status_options)},
            },
            customer_field,
            parent_field,
            {"field_id": "fldManual", "field_name": "人工备注", "type": 1},
        ]

    def _recruit_fields(self) -> list[dict]:
        base_options = [
            {"name": "否"},
            {"name": "是"},
            {"name": "驳回"},
            {"name": "开发部"},
            {"name": "线上"},
            {"name": "AI"},
            {"name": "常规招聘"},
            {"name": "全职"},
            {"name": "不限"},
            {"name": "招聘HR"},
        ]
        items = []
        for key, field_id, kind in RECRUITMENT_FIELDS:
            if field_id == "fldNKpXEOv":
                items.append(
                    {
                        "field_id": field_id,
                        "field_name": "项目名称（职能组填写岗位名称）",
                        "type": 3,
                        "property": {"options": list(self.name_options)},
                    }
                )
            elif field_id == "fld5jGsFex":
                items.append(
                    {
                        "field_id": field_id,
                        "field_name": "岗位名称",
                        "type": kind,
                        "property": {"options": list(self.recruit_position_options)},
                    }
                )
            else:
                entry: dict = {"field_id": field_id, "field_name": key, "type": kind}
                if kind in (3, 4):
                    entry["property"] = {"options": list(base_options)}
                items.append(entry)
        items.append({"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1})
        return items

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            query = parse_qs(request.url.query.decode("utf-8"))
            raw_body = request.content.decode("utf-8") if request.content else ""
            body = json.loads(raw_body) if raw_body else None
            self.requests.append(
                {"method": request.method, "path": path, "query": query, "body": body}
            )

            if path.endswith("/auth/v3/tenant_access_token/internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok_test_123"})

            if path.endswith("/tenant/v2/tenant/query"):
                return httpx.Response(
                    200, json={"code": 0, "data": {"tenant": {"tenant_key": self.tenant_key}}}
                )

            # ---- 1.0 项目主库 endpoints ----
            master_prefix = f"/open-apis/bitable/v1/apps/{MASTER_BASE_ID}/tables/{MASTER_TABLE_ID}"
            if path == f"{master_prefix}/fields" and request.method == "GET":
                return httpx.Response(
                    200,
                    json={"code": 0, "data": {"items": self._master_fields(), "has_more": False}},
                )

            if path == f"{master_prefix}/fields/fldName" and request.method == "PUT":
                prop = (body or {}).get("property") or {}
                assert prop.get("extra_prop") == "must_preserve", (
                    f"expected extra_prop preserved in PUT property, got: {prop}"
                )
                self.name_options = list(prop["options"])
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "field": {
                                "field_id": "fldName",
                                "field_name": "项目名称",
                                "type": 3,
                                "property": {**prop, "options": list(self.name_options)},
                            }
                        },
                    },
                )

            if path == f"{master_prefix}/records/search" and request.method == "POST":
                field_names = (body or {}).get("field_names")
                assert isinstance(field_names, list) and field_names, (
                    f"/records/search must pass non-empty field_names, got {body}"
                )
                allowed_names = set(field_names)
                items = [
                    {
                        "record_id": rid,
                        "fields": {k: v for k, v in flds.items() if k in allowed_names},
                    }
                    for rid, flds in self.records.items()
                ]
                return httpx.Response(
                    200, json={"code": 0, "data": {"items": items, "has_more": False}}
                )

            if path == f"{master_prefix}/records" and request.method == "POST":
                incoming = dict((body or {}).get("fields") or {})
                if self.code_field_type == 20 and "项目编号" in incoming:
                    return httpx.Response(
                        200, json={"code": 1254062, "msg": "FormulaFieldNotWritable"}
                    )
                token = (query.get("client_token") or [""])[0]
                if token and token in self.token_to_record_id:
                    rid = self.token_to_record_id[token]
                    return httpx.Response(
                        200,
                        json={
                            "code": 0,
                            "data": {"record": {"record_id": rid, "fields": self.records[rid]}},
                        },
                    )
                rid = f"recNEW{self.next_record_seq:04d}"
                self.next_record_seq += 1
                self.records[rid] = incoming
                if token:
                    self.token_to_record_id[token] = rid
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {"record": {"record_id": rid, "fields": self.records[rid]}},
                    },
                )

            if path.startswith(f"{master_prefix}/records/") and request.method == "PUT":
                rid = path.rsplit("/", 1)[-1]
                if rid in self.deleted_record_ids or rid not in self.records:
                    return httpx.Response(
                        200,
                        json={"code": 1254043, "msg": "RecordIdNotFound"},
                    )
                incoming = dict((body or {}).get("fields") or {})
                if self.code_field_type == 20 and "项目编号" in incoming:
                    return httpx.Response(
                        200, json={"code": 1254062, "msg": "FormulaFieldNotWritable"}
                    )
                self.records[rid].update(incoming)
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {"record": {"record_id": rid, "fields": self.records[rid]}},
                    },
                )

            # ---- 1.0 招聘表 endpoints ----
            recruit_prefix = (
                f"/open-apis/bitable/v1/apps/{RECRUIT_BASE_ID}/tables/{RECRUIT_TABLE_ID}"
            )
            if path == f"{recruit_prefix}/fields" and request.method == "GET":
                return httpx.Response(
                    200,
                    json={"code": 0, "data": {"items": self._recruit_fields(), "has_more": False}},
                )

            if path == f"{recruit_prefix}/fields/fldNKpXEOv" and request.method == "PUT":
                # Production Feishu behavior: reference column rejects direct PUT with 1254082
                return httpx.Response(
                    200,
                    json={"code": 1254082, "msg": "SingleSelectFieldPropertyError"},
                )

            if path == f"{recruit_prefix}/fields/fld5jGsFex" and request.method == "PUT":
                prop = (body or {}).get("property") or {}
                self.recruit_position_options = list(prop.get("options") or [])
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "field": {
                                "field_id": "fld5jGsFex",
                                "field_name": "岗位名称",
                                "type": 4,
                                "property": {"options": list(self.recruit_position_options)},
                            }
                        },
                    },
                )

            raise AssertionError(f"Unexpected mock HTTP call: {request.method} {request.url}")

        return httpx.MockTransport(handler)


@pytest.fixture
def master_sync_env(settings):
    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "sec_hr_test"
    settings.FEISHU_RECRUITMENT_TENANT_KEY = "tenant_test_1"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant_test_1"]
    settings.FEISHU_PROJECT_MASTER_BASE_ID = MASTER_BASE_ID
    settings.FEISHU_PROJECT_MASTER_TABLE_ID = MASTER_TABLE_ID
    settings.FEISHU_PROJECT_MASTER_WRITE_ENABLED = True
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = True

    company = Organization.objects.create(
        organization_code="COMP-1",
        organization_name="沐晨测试公司",
        organization_type="COMPANY",
    )
    dept = Organization.objects.create(
        organization_code="DEPT-1",
        organization_name="开发部",
        organization_type="DEPARTMENT",
        parent=company,
    )
    pos = Position.objects.create(position_code="POS-PM", position_name="项目经理")
    pm = Person.objects.create(
        name="张PM",
        employee_no="MCE00010001",
        status="ACTIVE",
        person_type="INTERNAL",
        company=company,
        organization=dept,
        position=pos,
    )
    pm2 = Person.objects.create(
        name="李PM",
        employee_no="MCE00010002",
        status="ACTIVE",
        person_type="INTERNAL",
        company=company,
        organization=dept,
        position=pos,
    )
    tenant = FeishuTenant.objects.create(tenant_key="tenant_test_1", name="沐晨测试")
    FeishuPersonMapping.objects.create(
        app_id="cli_hr_test",
        tenant=tenant,
        person=pm,
        user_id="uid_pm_1",
        open_id="ou_pm_1",
        employee_no_snapshot=pm.employee_no,
    )
    FeishuPersonMapping.objects.create(
        app_id="cli_hr_test",
        tenant=tenant,
        person=pm2,
        user_id="uid_pm_2",
        open_id="ou_pm_2",
        employee_no_snapshot=pm2.employee_no,
    )
    customer = Customer.objects.create(
        customer_name="字节测试客户",
        project_prefix="ZJ",
    )
    req = ProjectRequirement.objects.create(
        name="默认测试需求",
        customer=customer,
        business_type="IMAGE",
        status="CLAIMED",
        is_legacy=False,
    )
    actor = User.objects.create_superuser(username="pmo_admin", password="pwd")
    return {
        "company": company,
        "dept": dept,
        "pos": pos,
        "pm": pm,
        "pm2": pm2,
        "tenant": tenant,
        "customer": customer,
        "req": req,
        "actor": actor,
    }


def _make_project(env, *, name="AI视觉新项目", code="ZJ202612160001", **extra) -> Project:
    origin = extra.get("project_origin", ProjectOrigin.NATIVE)
    defaults = {
        "project_name": name,
        "project_code": code,
        "customer": env["customer"],
        "pm": env["pm"],
        "status": ProjectStatus.TRIAL,
        "project_origin": origin,
        "is_legacy": False,
        "requirement": None if origin == ProjectOrigin.HISTORICAL_IMPORT else env["req"],
    }
    defaults.update(extra)
    return Project.objects.create(**defaults)


# ---------------------------------------------------------------------------
# 1. 开关关闭时严禁任何 HTTP 请求或任务入队
# ---------------------------------------------------------------------------
def test_feature_flag_disabled_does_zero_http_and_zero_enqueue(
    master_sync_env, settings, monkeypatch
):
    settings.FEISHU_PROJECT_MASTER_WRITE_ENABLED = False
    project = _make_project(master_sync_env)
    fake = FakeFeishuBitable()

    called_delay = []
    monkeypatch.setattr(
        "modules.annotation.tasks.sync_project_to_feishu_master_task.delay",
        lambda pid: called_delay.append(pid),
    )

    assert schedule_project_feishu_master_sync(project.pk) is False
    res = sync_project_to_feishu_master(project.pk, transport=fake.transport())
    assert res["status"] == ProjectFeishuMasterSync.Status.SKIPPED
    assert res["action"] == "skipped_disabled"
    assert fake.requests == []
    assert called_delay == []
    assert not ProjectFeishuMasterSync.objects.filter(project=project).exists()


# ---------------------------------------------------------------------------
# 2. 历史导入项目（HISTORICAL_IMPORT）认领 row_key 并走更新不新建重复行
# ---------------------------------------------------------------------------
def test_historical_import_project_claims_row_key_and_updates_without_duplicate(master_sync_env):
    fake = FakeFeishuBitable(
        name_options=[{"id": "opt_hist", "name": "历史迁入项目"}],
        records={
            "recHIST001": {
                "项目名称": "历史迁入项目",
                "项目编号": "ZJ202501010001",
                "人工备注": "1.0手工维护备注不可丢失",
            }
        },
    )
    project = _make_project(
        master_sync_env,
        name="历史迁入项目",
        code="ZJ202501010001",
        status=ProjectStatus.OPERATING,
        project_origin=ProjectOrigin.HISTORICAL_IMPORT,
        historical_import_metadata={"row_key": "recHIST001"},
    )

    res = sync_project_to_feishu_master(project.pk, transport=fake.transport())
    assert res["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res["action"] == "updated"
    assert res["external_record_id"] == "recHIST001"
    assert res["matched_by"] == "historical_row_key"
    assert list(fake.records.keys()) == ["recHIST001"]
    assert fake.records["recHIST001"]["项目状态"] == "已立项"
    assert fake.records["recHIST001"]["人工备注"] == "1.0手工维护备注不可丢失"
    assert not any(r["method"] == "POST" and r["path"].endswith("/records") for r in fake.requests)


# ---------------------------------------------------------------------------
# 3. 远端按项目编号 / 归一化项目名称查重命中，绑定后仅增量更新精简字段
# ---------------------------------------------------------------------------
def test_remote_dedup_by_project_code_and_normalized_name_preserves_manual_columns(
    master_sync_env,
):
    fake = FakeFeishuBitable(
        name_options=[
            {"id": "opt1", "name": "老名称A"},
            {"id": "opt2", "name": "Alpha Project"},
        ],
        records={
            "recBYCODE": {
                "项目名称": "老名称A",
                "项目编号": " zj202612160010 ",
                "人工备注": "勿覆盖A",
            },
            "recBYNAME": {
                "项目名称": "  Alpha Project ",
                "项目编号": "OLD-CODE",
                "人工备注": "勿覆盖B",
            },
        },
    )
    proj_by_code = _make_project(
        master_sync_env,
        name="新名称A",
        code="ZJ202612160010",
        status=ProjectStatus.OPERATING,
    )
    proj_by_name = _make_project(
        master_sync_env,
        name="\u3000alpha project\u00a0",
        code="ZJ202612160011",
        status=ProjectStatus.PAUSED,
    )

    res1 = sync_project_to_feishu_master(proj_by_code.pk, transport=fake.transport())
    assert res1["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res1["external_record_id"] == "recBYCODE"
    assert res1["matched_by"] == "project_code"
    assert fake.records["recBYCODE"]["项目名称"] == "新名称A"
    assert fake.records["recBYCODE"]["人工备注"] == "勿覆盖A"

    res2 = sync_project_to_feishu_master(proj_by_name.pk, transport=fake.transport())
    assert res2["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res2["external_record_id"] == "recBYNAME"
    assert res2["matched_by"] == "project_name"
    # Reused existing option casing "Alpha Project"
    assert fake.records["recBYNAME"]["项目名称"] == "Alpha Project"
    assert fake.records["recBYNAME"]["项目编号"] == "ZJ202612160011"
    assert fake.records["recBYNAME"]["项目状态"] == "已暂停"
    assert fake.records["recBYNAME"]["人工备注"] == "勿覆盖B"
    assert set(fake.records.keys()) == {"recBYCODE", "recBYNAME"}


# ---------------------------------------------------------------------------
# 4. 新建 + 选项只增不删 + client_token 幂等 + 哈希短路 + 远端误删 1254043 自愈
# ---------------------------------------------------------------------------
def test_create_append_only_option_hash_shortcircuit_and_deleted_self_heal(master_sync_env):
    fake = FakeFeishuBitable(
        name_options=[{"id": "opt_keep", "name": "保留历史选项", "color": 3}],
    )
    parent = _make_project(master_sync_env, name="主项目P", code="ZJ202612160020")
    child = _make_project(
        master_sync_env,
        name="子项目C",
        code="ZJ202612160021",
        parent=parent,
        status=ProjectStatus.QUOTING,
    )

    res1 = sync_project_to_feishu_master(child.pk, transport=fake.transport())
    assert res1["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res1["action"] == "created"
    first_rid = res1["external_record_id"]
    assert first_rid == "recNEW0001"

    # Old option preserved, new option appended
    option_names = [opt["name"] for opt in fake.name_options]
    assert "保留历史选项" in option_names
    assert "子项目C" in option_names
    assert fake.records[first_rid]["主项目名称"] == "主项目P"
    assert fake.records[first_rid]["PM"] == [{"id": "uid_pm_1"}]
    assert fake.records[first_rid]["项目状态"] == "报价中"

    sync_row = ProjectFeishuMasterSync.objects.get(project=child)
    first_token = sync_row.client_token

    # Second sync with unchanged payload -> hash short-circuit, zero POST/PUT write calls
    before_count = len(fake.requests)
    res2 = sync_project_to_feishu_master(child.pk, transport=fake.transport())
    assert res2["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res2["action"] == "unchanged"
    new_calls = fake.requests[before_count:]
    assert not any(c["method"] in ("POST", "PUT") and "/records" in c["path"] for c in new_calls)
    assert not any(c["method"] == "PUT" and "/fields/" in c["path"] for c in new_calls)

    # Simulate remote manual deletion -> 1254043 -> re-check remote, rotate client_token, recreate
    del fake.records[first_rid]
    fake.deleted_record_ids.add(first_rid)
    child.status = ProjectStatus.OPERATING
    child.save(update_fields=["status"])

    res3 = sync_project_to_feishu_master(child.pk, transport=fake.transport())
    assert res3["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res3["action"] == "recreated"
    assert res3["external_record_id"] != first_rid
    sync_row.refresh_from_db()
    assert sync_row.external_record_id == res3["external_record_id"]
    assert sync_row.client_token != first_token
    assert fake.records[res3["external_record_id"]]["项目状态"] == "已立项"


# ---------------------------------------------------------------------------
# 5. 全生命周期联动：建项 / 改名 / 换PM / 状态流转触发同步；改 remarks 不触发
# ---------------------------------------------------------------------------
def test_lifecycle_hooks_trigger_only_on_synced_field_changes(
    master_sync_env, settings, monkeypatch, django_capture_on_commit_callbacks
):
    settings.IAM_BUSINESS_PERMISSIONS_ENABLED = False
    enqueued: list[int] = []
    monkeypatch.setattr(
        "modules.annotation.tasks.sync_project_to_feishu_master_task.delay",
        lambda pid: enqueued.append(pid),
    )

    project = _make_project(master_sync_env, name="原名项目", code="ZJ202612160030")

    # 1) Update remarks only -> MUST NOT schedule sync
    with django_capture_on_commit_callbacks(execute=True):
        project_ops.update_project(
            master_sync_env["actor"],
            project.pk,
            {"version": project.version, "remarks": "只改备注不该触发飞书同步"},
        )
    assert enqueued == []

    # 2) Rename project -> MUST schedule sync
    project.refresh_from_db()
    with django_capture_on_commit_callbacks(execute=True):
        project_ops.update_project(
            master_sync_env["actor"],
            project.pk,
            {"version": project.version, "project_name": "改名后项目"},
        )
    assert enqueued == [project.pk]

    # 3) Reassign PM -> MUST schedule sync
    enqueued.clear()
    project.refresh_from_db()
    with django_capture_on_commit_callbacks(execute=True):
        project_ops.reassign_project(
            master_sync_env["actor"],
            project.pk,
            {"version": project.version, "pm_id": master_sync_env["pm2"].pk, "reason": "交接"},
        )
    assert enqueued == [project.pk]

    # 4) Status transition -> MUST schedule sync
    enqueued.clear()
    project.refresh_from_db()
    with (
        django_capture_on_commit_callbacks(execute=True),
        transaction.atomic(),
    ):
        project_delivery_ops._transition(
            master_sync_env["actor"],
            project,
            ProjectStatus.OPERATING,
            "进入运行",
            {},
        )
    assert enqueued == [project.pk]

    # 5) Verify rename keeps old option and updates the SAME external_record_id
    fake = FakeFeishuBitable()
    p_rename = _make_project(master_sync_env, name="一期名称", code="ZJ202612160031")
    first = sync_project_to_feishu_master(p_rename.pk, transport=fake.transport())
    p_rename.project_name = "二期新名称"
    p_rename.pm = master_sync_env["pm2"]
    p_rename.status = ProjectStatus.OPERATING
    p_rename.save(update_fields=["project_name", "pm", "status"])
    second = sync_project_to_feishu_master(p_rename.pk, transport=fake.transport())

    assert second["external_record_id"] == first["external_record_id"]
    assert second["action"] == "updated"
    names = [opt["name"] for opt in fake.name_options]
    assert "一期名称" in names and "二期新名称" in names
    rec = fake.records[first["external_record_id"]]
    assert rec["项目名称"] == "二期新名称"
    assert rec["PM"] == [{"id": "uid_pm_2"}]
    assert rec["项目状态"] == "已立项"


# ---------------------------------------------------------------------------
# 6. 防御性降级：缺 PM 映射 / 缺状态选项 / 客户列为不兼容类型时不阻塞建档
# ---------------------------------------------------------------------------
def test_defensive_degradation_skips_missing_optional_fields_without_blocking(
    master_sync_env, caplog
):
    unmapped_pm = Person.objects.create(
        name="无映射PM",
        employee_no="MCE00019999",
        status="ACTIVE",
        person_type="INTERNAL",
        company=master_sync_env["company"],
        organization=master_sync_env["dept"],
        position=master_sync_env["pos"],
    )
    fake = FakeFeishuBitable(
        status_options=[{"id": "st_only", "name": "已立项"}],  # Missing "试标中"
        customer_field_type=18,  # Unsupported relation field type -> safely skipped
    )
    project = _make_project(
        master_sync_env,
        name="降级测试项目",
        code="ZJ202612160040",
        pm=unmapped_pm,
        status=ProjectStatus.TRIAL,
    )

    with caplog.at_level("WARNING"):
        res = sync_project_to_feishu_master(project.pk, transport=fake.transport())

    assert res["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    rec = fake.records[res["external_record_id"]]
    assert rec["项目名称"] == "降级测试项目"
    assert rec["项目编号"] == "ZJ202612160040"
    assert "PM" not in rec
    assert "项目状态" not in rec
    assert "客户" not in rec


# ---------------------------------------------------------------------------
# 7 & 8. 招聘提报 1254082 兜底：项目招聘同步项目主库；职能招聘仅补选项不插假行
# ---------------------------------------------------------------------------
def _make_recruitment_snapshot(env, *, ownership: dict, position_name: str) -> dict:
    now = timezone.now()
    return {
        "form": {
            "capability_direction": "AI",
            "priority": "常规招聘",
            "headcount": 1,
            "earliest_entry_date": "2026-12-01",
            "deadline": "2026-12-31",
            "employment_types": ["全职"],
            "age": "不限",
            "currently_employed": "不限",
            "majors": ["不限"],
            "institution_levels": ["不限"],
            "keywords": ["不限"],
            "gender": "不限",
            "job_hopping": "不限",
            "education": ["不限"],
            "experience": ["不限"],
        },
        "applicant": {
            "id": env["pm"].pk,
            "employee_no": env["pm"].employee_no,
            "name": env["pm"].name,
        },
        "department": {"id": env["dept"].pk, "name": "开发部"},
        "position": {"id": env["pos"].pk, "name": position_name},
        "ownership": ownership,
        "work_locations": [{"name": "线上"}],
        "test_reviewers": [],
        "submitted_at": now.isoformat(),
    }


def test_recruitment_project_ownership_fallback_syncs_project_master_without_1254082(
    master_sync_env, monkeypatch
):
    fake = FakeFeishuBitable()
    transport = fake.transport()

    from modules.integration.feishu.project_master_client import FeishuProjectMasterClient
    from modules.integration.feishu.recruitment_client import FeishuRecruitmentClient

    orig_rec_init = FeishuRecruitmentClient.__init__
    orig_pm_init = FeishuProjectMasterClient.__init__
    monkeypatch.setattr(
        FeishuRecruitmentClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_rec_init(self, transport=transport or _t),
    )
    monkeypatch.setattr(
        FeishuProjectMasterClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_pm_init(self, transport=transport or _t),
    )

    project = _make_project(
        master_sync_env,
        name="招聘兜底新项目",
        code="ZJ202612160050",
        status=ProjectStatus.OPERATING,
    )
    snapshot = _make_recruitment_snapshot(
        master_sync_env,
        ownership={"type": "PROJECT", "id": project.pk, "name": project.project_name},
        position_name="既有岗位",
    )
    req = RecruitmentRequest.objects.create(
        applicant=master_sync_env["actor"],
        applicant_person=master_sync_env["pm"],
        department=master_sync_env["dept"],
        position=master_sync_env["pos"],
        project=project,
        ownership_type="PROJECT",
        ownership_id=project.pk,
        headcount=1,
        deadline=timezone.localdate() + timedelta(days=5),
        status="ACTIVE",
        assignment_version=1,
        assigned_at=timezone.now(),
        hr_person=master_sync_env["pm"],
        hr_snapshot={"id": master_sync_env["pm"].pk, "name": "招聘HR"},
        idempotency_key="rec-proj-fallback",
        request_hash="h1",
        submitted_at=timezone.now(),
        latest_submitted_at=timezone.now(),
        snapshot=snapshot,
    )
    job = RecruitmentDelivery.objects.create(
        request=req,
        version=1,
        assignment_version=1,
        operation="CREATE",
        hr_snapshot=req.hr_snapshot,
    )

    sent_payloads = []
    monkeypatch.setattr(
        hr_recruitment_delivery,
        "send_recruitment_delivery",
        lambda fields, **kw: (
            sent_payloads.append(fields) or {"record_id": "recRECRUIT1", "external_number": "HC-1"}
        ),
    )
    monkeypatch.setattr(
        hr_recruitment_delivery,
        "notify_recruitment_delivery_failure",
        lambda job_id: None,
    )

    hr_recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert job.status == "SUCCEEDED", job.error_message
    assert sent_payloads[0]["项目名称（职能组填写岗位名称）"] == "招聘兜底新项目"

    # Must NEVER call PUT /fields/fldNKpXEOv on recruitment table
    assert not any(
        r["method"] == "PUT" and r["path"].endswith("/fields/fldNKpXEOv") for r in fake.requests
    )
    # Project master row was synced and bound
    sync_row = ProjectFeishuMasterSync.objects.get(project=project)
    assert sync_row.status == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert sync_row.external_record_id in fake.records
    assert fake.records[sync_row.external_record_id]["项目名称"] == "招聘兜底新项目"


def test_recruitment_department_ownership_adds_option_only_without_fake_project_row(
    master_sync_env, monkeypatch
):
    fake = FakeFeishuBitable()
    transport = fake.transport()

    from modules.integration.feishu.project_master_client import FeishuProjectMasterClient
    from modules.integration.feishu.recruitment_client import FeishuRecruitmentClient

    orig_rec_init = FeishuRecruitmentClient.__init__
    orig_pm_init = FeishuProjectMasterClient.__init__
    monkeypatch.setattr(
        FeishuRecruitmentClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_rec_init(self, transport=transport or _t),
    )
    monkeypatch.setattr(
        FeishuProjectMasterClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_pm_init(self, transport=transport or _t),
    )

    snapshot = _make_recruitment_snapshot(
        master_sync_env,
        ownership={"type": "DEPARTMENT", "id": master_sync_env["dept"].pk, "name": "开发部"},
        position_name="高级前端架构师",
    )
    req = RecruitmentRequest.objects.create(
        applicant=master_sync_env["actor"],
        applicant_person=master_sync_env["pm"],
        department=master_sync_env["dept"],
        position=master_sync_env["pos"],
        ownership_type="DEPARTMENT",
        ownership_id=master_sync_env["dept"].pk,
        headcount=1,
        deadline=timezone.localdate() + timedelta(days=5),
        status="ACTIVE",
        assignment_version=1,
        assigned_at=timezone.now(),
        hr_person=master_sync_env["pm"],
        hr_snapshot={"id": master_sync_env["pm"].pk, "name": "招聘HR"},
        idempotency_key="rec-dept-fallback",
        request_hash="h2",
        submitted_at=timezone.now(),
        latest_submitted_at=timezone.now(),
        snapshot=snapshot,
    )
    job = RecruitmentDelivery.objects.create(
        request=req,
        version=1,
        assignment_version=1,
        operation="CREATE",
        hr_snapshot=req.hr_snapshot,
    )

    sent_payloads = []
    monkeypatch.setattr(
        hr_recruitment_delivery,
        "send_recruitment_delivery",
        lambda fields, **kw: (
            sent_payloads.append(fields) or {"record_id": "recRECRUIT2", "external_number": "HC-2"}
        ),
    )
    monkeypatch.setattr(
        hr_recruitment_delivery,
        "notify_recruitment_delivery_failure",
        lambda job_id: None,
    )

    hr_recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert job.status == "SUCCEEDED", job.error_message
    assert sent_payloads[0]["项目名称（职能组填写岗位名称）"] == "高级前端架构师"
    # Option added to 项目主库 -> 项目名称
    assert "高级前端架构师" in [o["name"] for o in fake.name_options]
    # ZERO rows inserted into 1.0 项目主库!
    assert fake.records == {}
    assert not any(
        r["method"] == "POST" and f"/{MASTER_TABLE_ID}/records" in r["path"] for r in fake.requests
    )
    assert not any(
        r["method"] == "PUT" and r["path"].endswith("/fields/fldNKpXEOv") for r in fake.requests
    )


def test_recruitment_1254082_reports_clear_chinese_error_when_master_switch_disabled(
    master_sync_env, settings, monkeypatch
):
    settings.FEISHU_PROJECT_MASTER_WRITE_ENABLED = False
    fake = FakeFeishuBitable()
    transport = fake.transport()

    from modules.integration.feishu.recruitment_client import FeishuRecruitmentClient

    orig_rec_init = FeishuRecruitmentClient.__init__
    monkeypatch.setattr(
        FeishuRecruitmentClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_rec_init(self, transport=transport or _t),
    )

    project = _make_project(master_sync_env, name="开关关闭项目", code="ZJ202612160055")
    snapshot = _make_recruitment_snapshot(
        master_sync_env,
        ownership={"type": "PROJECT", "id": project.pk, "name": project.project_name},
        position_name="既有岗位",
    )
    req = RecruitmentRequest.objects.create(
        applicant=master_sync_env["actor"],
        applicant_person=master_sync_env["pm"],
        department=master_sync_env["dept"],
        position=master_sync_env["pos"],
        project=project,
        ownership_type="PROJECT",
        ownership_id=project.pk,
        headcount=1,
        deadline=timezone.localdate() + timedelta(days=5),
        status="ACTIVE",
        assignment_version=1,
        assigned_at=timezone.now(),
        hr_person=master_sync_env["pm"],
        hr_snapshot={"id": master_sync_env["pm"].pk, "name": "招聘HR"},
        idempotency_key="rec-proj-switch-off",
        request_hash="h3",
        submitted_at=timezone.now(),
        latest_submitted_at=timezone.now(),
        snapshot=snapshot,
    )
    job = RecruitmentDelivery.objects.create(
        request=req,
        version=1,
        assignment_version=1,
        operation="CREATE",
        hr_snapshot=req.hr_snapshot,
    )
    monkeypatch.setattr(
        hr_recruitment_delivery,
        "notify_recruitment_delivery_failure",
        lambda job_id: None,
    )

    hr_recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert job.status == "FAILED"
    assert job.error_code == "option_sync_failed"
    assert "1254082" in job.error_message
    assert "项目主库" in job.error_message


# ---------------------------------------------------------------------------
# 9. 管理命令 sync_projects_to_feishu_master (--dry-run & --apply)
# ---------------------------------------------------------------------------
def test_management_command_dry_run_and_apply(master_sync_env, settings, monkeypatch):
    fake = FakeFeishuBitable(
        name_options=[{"id": "opt_ex", "name": "已存在远端项目"}],
        records={"recEXIST1": {"项目名称": "已存在远端项目", "项目编号": "ZJ202612160060"}},
    )
    transport = fake.transport()
    from modules.integration.feishu.project_master_client import FeishuProjectMasterClient

    orig_pm_init = FeishuProjectMasterClient.__init__
    monkeypatch.setattr(
        FeishuProjectMasterClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_pm_init(self, transport=transport or _t),
    )

    p_bind = _make_project(master_sync_env, name="已存在远端项目", code="ZJ202612160060")
    p_new = _make_project(master_sync_env, name="待新建项目", code="ZJ202612160061")

    # Default --dry-run executes zero write calls even when switch is off
    settings.FEISHU_PROJECT_MASTER_WRITE_ENABLED = False
    out = StringIO()
    call_command("sync_projects_to_feishu_master", stdout=out)
    text = out.getvalue()
    assert "DRY-RUN" in text
    assert "bind_existing=1" in text
    assert "to_create=1" in text
    assert any(
        r["method"] == "POST"
        and r["path"].endswith("/records/search")
        and (r["body"] or {}).get("field_names") == ["项目名称", "项目编号"]
        for r in fake.requests
    )
    assert not any(
        (r["method"] == "POST" and r["path"].endswith("/records"))
        or (r["method"] == "PUT" and "/bitable/" in r["path"])
        for r in fake.requests
    )

    # --apply while switch is off -> CommandError
    with pytest.raises(CommandError, match="FEISHU_PROJECT_MASTER_WRITE_ENABLED"):
        call_command("sync_projects_to_feishu_master", "--apply", stdout=StringIO())

    # --apply with switch enabled -> binds existing & creates missing
    settings.FEISHU_PROJECT_MASTER_WRITE_ENABLED = True
    out2 = StringIO()
    call_command("sync_projects_to_feishu_master", "--apply", stdout=out2)
    apply_out = out2.getvalue()
    assert "created=1" in apply_out
    assert "updated=1" in apply_out
    assert "failed=0" in apply_out
    assert ProjectFeishuMasterSync.objects.get(project=p_bind).external_record_id == "recEXIST1"
    new_rid = ProjectFeishuMasterSync.objects.get(project=p_new).external_record_id
    assert new_rid and new_rid != "recEXIST1"


# ---------------------------------------------------------------------------
# 10. 温和补偿任务 recover_project_feishu_master_syncs
# ---------------------------------------------------------------------------
def test_recover_task_retries_failed_below_cap_and_skips_exhausted(master_sync_env, settings):
    fake = FakeFeishuBitable()
    p_retry = _make_project(master_sync_env, name="待补偿项目", code="ZJ202612160070")
    p_exhausted = _make_project(master_sync_env, name="超限项目", code="ZJ202612160071")

    ProjectFeishuMasterSync.objects.create(
        project=p_retry,
        status=ProjectFeishuMasterSync.Status.FAILED,
        attempt_count=2,
        last_error_code="upstream_unavailable",
    )
    ProjectFeishuMasterSync.objects.create(
        project=p_exhausted,
        status=ProjectFeishuMasterSync.Status.FAILED,
        attempt_count=10,
        last_error_code="upstream_unavailable",
    )

    # Disabled -> skips cleanly
    settings.FEISHU_PROJECT_MASTER_WRITE_ENABLED = False
    disabled_res = recover_project_feishu_master_syncs(transport=fake.transport())
    assert disabled_res["skipped_disabled"] is True
    assert disabled_res["processed"] == 0

    # Enabled -> retries p_retry only, skips p_exhausted
    settings.FEISHU_PROJECT_MASTER_WRITE_ENABLED = True
    res = recover_project_feishu_master_syncs(transport=fake.transport())
    assert res["skipped_disabled"] is False
    assert res["processed"] == 1
    assert res["succeeded"] == 1
    assert (
        ProjectFeishuMasterSync.objects.get(project=p_retry).status
        == ProjectFeishuMasterSync.Status.SUCCEEDED
    )
    assert (
        ProjectFeishuMasterSync.objects.get(project=p_exhausted).status
        == ProjectFeishuMasterSync.Status.FAILED
    )


# ---------------------------------------------------------------------------
# Extra: create_project lifecycle hook check
# ---------------------------------------------------------------------------
def test_create_project_schedules_feishu_master_sync(
    master_sync_env, settings, monkeypatch, django_capture_on_commit_callbacks
):
    settings.PROJECT_FLOW_REVISION = 6
    settings.IAM_BUSINESS_PERMISSIONS_ENABLED = False
    enqueued: list[int] = []
    monkeypatch.setattr(
        "modules.annotation.tasks.sync_project_to_feishu_master_task.delay",
        lambda pid: enqueued.append(pid),
    )
    monkeypatch.setattr(project_creation, "project_direct_eligibility", lambda actor: "PMO_DIRECT")
    req = ProjectRequirement.objects.create(
        name="直建测试需求",
        customer=master_sync_env["customer"],
        business_type="IMAGE",
        status="ACTIVE",
        is_legacy=False,
    )
    with django_capture_on_commit_callbacks(execute=True):
        result = project_creation.create_project(
            master_sync_env["actor"],
            {
                "idempotency_key": "create-hook-1",
                "requirement_id": req.pk,
                "project_name": "直建联动项目",
                "purpose": "测试项目目的",
                "pm_id": master_sync_env["pm"].pk,
                "parent_id": None,
                "started_on": None,
                "ended_on": None,
                "management_document_url": "",
            },
        )
    assert enqueued == [result["project_id"]]


# ---------------------------------------------------------------------------
# 11. 并发等锁重试 + 超时返回中文友好提示 & 招聘兜底透传等锁参数
# ---------------------------------------------------------------------------
def test_sync_wait_for_lock_retries_until_acquired_and_formats_timeout_in_chinese(
    master_sync_env, monkeypatch
):
    from modules.annotation.use_cases import feishu_project_master_sync as sync_mod

    fake = FakeFeishuBitable()
    project = _make_project(master_sync_env, name="并发等锁项目", code="ZJ202612160080")

    # Case A: lock busy twice, acquired on 3rd try within wait window -> succeeds
    attempts = {"n": 0}

    def fake_try_lock(pid):
        attempts["n"] += 1
        return attempts["n"] >= 3

    monkeypatch.setattr(sync_mod, "_acquire_project_lock", fake_try_lock)
    monkeypatch.setattr(sync_mod, "_release_project_lock", lambda pid: None)
    monkeypatch.setattr(sync_mod.time, "sleep", lambda sec: None)

    res = sync_project_to_feishu_master(
        project.pk, wait_for_lock_seconds=1.0, transport=fake.transport()
    )
    assert attempts["n"] == 3
    assert res["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED

    # Case B: lock never acquired before deadline -> friendly Chinese message
    clock = {"t": 0.0}
    monkeypatch.setattr(sync_mod, "_acquire_project_lock", lambda pid: False)
    monkeypatch.setattr(sync_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(
        sync_mod.time, "sleep", lambda sec: clock.__setitem__("t", clock["t"] + sec)
    )

    locked_res = sync_project_to_feishu_master(
        project.pk, wait_for_lock_seconds=0.5, transport=fake.transport()
    )
    assert locked_res["status"] == ProjectFeishuMasterSync.Status.SKIPPED
    assert locked_res["action"] == "locked"
    assert locked_res["error_message"] == "该项目正在同步至 1.0 项目主库，请稍后重试"


def test_recruitment_fallback_passes_wait_for_lock_and_surfaces_friendly_chinese_error(
    master_sync_env, monkeypatch
):
    fake = FakeFeishuBitable()
    transport = fake.transport()

    from modules.annotation import services as annotation_services
    from modules.integration.feishu.recruitment_client import FeishuRecruitmentClient

    orig_rec_init = FeishuRecruitmentClient.__init__
    monkeypatch.setattr(
        FeishuRecruitmentClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_rec_init(self, transport=transport or _t),
    )

    recorded_kwargs = []

    def fake_sync(project_id, **kwargs):
        recorded_kwargs.append((project_id, kwargs))
        return {
            "project_id": project_id,
            "status": ProjectFeishuMasterSync.Status.SKIPPED,
            "action": "locked",
            "external_record_id": "",
            "matched_by": "",
            "error_code": "sync_in_progress",
            "error_message": "该项目正在同步至 1.0 项目主库，请稍后重试",
        }

    monkeypatch.setattr(annotation_services, "sync_project_to_feishu_master", fake_sync)

    project = _make_project(master_sync_env, name="并发锁住项目", code="ZJ202612160081")
    snapshot = _make_recruitment_snapshot(
        master_sync_env,
        ownership={"type": "PROJECT", "id": project.pk, "name": project.project_name},
        position_name="既有岗位",
    )
    req = RecruitmentRequest.objects.create(
        applicant=master_sync_env["actor"],
        applicant_person=master_sync_env["pm"],
        department=master_sync_env["dept"],
        position=master_sync_env["pos"],
        project=project,
        ownership_type="PROJECT",
        ownership_id=project.pk,
        headcount=1,
        deadline=timezone.localdate() + timedelta(days=5),
        status="ACTIVE",
        assignment_version=1,
        assigned_at=timezone.now(),
        hr_person=master_sync_env["pm"],
        hr_snapshot={"id": master_sync_env["pm"].pk, "name": "招聘HR"},
        idempotency_key="rec-proj-locked",
        request_hash="h4",
        submitted_at=timezone.now(),
        latest_submitted_at=timezone.now(),
        snapshot=snapshot,
    )
    job = RecruitmentDelivery.objects.create(
        request=req,
        version=1,
        assignment_version=1,
        operation="CREATE",
        hr_snapshot=req.hr_snapshot,
    )
    monkeypatch.setattr(
        hr_recruitment_delivery,
        "notify_recruitment_delivery_failure",
        lambda job_id: None,
    )

    hr_recruitment_delivery.dispatch_recruitment_delivery(job.pk)
    job.refresh_from_db()
    assert recorded_kwargs == [(project.pk, {"force": True, "wait_for_lock_seconds": 5.0})]
    assert job.status == "FAILED"
    assert job.error_code == "option_sync_failed"
    assert "正在同步至 1.0 项目主库" in job.error_message
    assert "locked" not in job.error_message


# ---------------------------------------------------------------------------
# 12. 入队失败时 PENDING 状态落盘 + 重置 attempt_count，5 分钟补偿任务可自动捞回
# ---------------------------------------------------------------------------
def test_schedule_persists_pending_and_resets_attempts_for_recovery_when_enqueue_fails(
    master_sync_env, monkeypatch, django_capture_on_commit_callbacks
):
    fake = FakeFeishuBitable()
    project = _make_project(master_sync_env, name="入队失败补偿项目", code="ZJ202612160082")
    ProjectFeishuMasterSync.objects.create(
        project=project,
        status=ProjectFeishuMasterSync.Status.FAILED,
        attempt_count=10,
        last_error_code="upstream_unavailable",
    )

    def broken_delay(pid):
        raise RuntimeError("redis connection lost")

    monkeypatch.setattr(
        "modules.annotation.tasks.sync_project_to_feishu_master_task.delay",
        broken_delay,
    )

    with (
        django_capture_on_commit_callbacks(execute=True),
        transaction.atomic(),
    ):
        assert schedule_project_feishu_master_sync(project.pk) is True

    sync_row = ProjectFeishuMasterSync.objects.get(project=project)
    assert sync_row.status == ProjectFeishuMasterSync.Status.PENDING
    assert sync_row.attempt_count == 0

    recovered = recover_project_feishu_master_syncs(transport=fake.transport())
    assert recovered["processed"] == 1
    assert recovered["succeeded"] == 1
    sync_row.refresh_from_db()
    assert sync_row.status == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert sync_row.external_record_id in fake.records


# ---------------------------------------------------------------------------
# 13. P2 细节：补充状态映射（ESTABLISHED/WAITING_START/DELIVERY_COMPLETED）与非法 row_key 忽略
# ---------------------------------------------------------------------------
def test_additional_status_mappings_and_invalid_historical_row_key_ignored(master_sync_env):
    from modules.integration.use_cases.project_master_sync import PROJECT_STATUS_TO_FEISHU

    assert PROJECT_STATUS_TO_FEISHU["ESTABLISHED"] == "已立项"
    assert PROJECT_STATUS_TO_FEISHU["WAITING_START"] == "已立项"
    assert PROJECT_STATUS_TO_FEISHU["DELIVERY_COMPLETED"] == "已交付"

    fake = FakeFeishuBitable()
    p_wait = _make_project(
        master_sync_env,
        name="待启动状态项目",
        code="ZJ202612160083",
        status=ProjectStatus.WAITING_START,
    )
    p_deliv = _make_project(
        master_sync_env,
        name="已交付状态项目",
        code="ZJ202612160084",
        status=ProjectStatus.DELIVERY_COMPLETED,
    )
    p_dirty_hist = _make_project(
        master_sync_env,
        name="历史脏row_key项目",
        code="ZJ202612160085",
        status=ProjectStatus.OPERATING,
        project_origin=ProjectOrigin.HISTORICAL_IMPORT,
        historical_import_metadata={"row_key": "bad/row key with spaces!"},
    )

    res_wait = sync_project_to_feishu_master(p_wait.pk, transport=fake.transport())
    res_deliv = sync_project_to_feishu_master(p_deliv.pk, transport=fake.transport())
    res_hist = sync_project_to_feishu_master(p_dirty_hist.pk, transport=fake.transport())

    assert fake.records[res_wait["external_record_id"]]["项目状态"] == "已立项"
    assert fake.records[res_deliv["external_record_id"]]["项目状态"] == "已交付"
    assert res_hist["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res_hist["action"] == "created"
    assert res_hist["external_record_id"] != "bad/row key with spaces!"


# ---------------------------------------------------------------------------
# 14. 真实 1.0 Schema：项目编号为只读公式列 type=20 时跳过写入且 /records/search 公式查重命中
# ---------------------------------------------------------------------------
def test_real_1_0_formula_project_code_skips_write_and_dedups_via_search_formula_payload(
    master_sync_env,
):
    from modules.integration.feishu.project_master_client import (
        MAX_RESPONSE_BYTES,
        extract_cell_text,
    )

    assert MAX_RESPONSE_BYTES == 5_242_880
    assert extract_cell_text(
        [{"type": "text", "text": "Alpha "}, {"type": "text", "text": "1"}]
    ) == ("Alpha 1")
    assert (
        extract_cell_text({"type": 1, "value": [{"type": "text", "text": " ZJ202612160090 "}]})
        == "ZJ202612160090"
    )

    fake = FakeFeishuBitable(
        name_options=[{"id": "opt_f1", "name": "真实公式表旧名"}],
        code_field_type=20,
        customer_field_type=3,
        customer_options=[{"name": "字节测试客户"}],
        parent_field_type=3,
        parent_options=[{"name": "真实主项目"}],
        records={
            "recFORMULA1": {
                "项目名称": [{"type": "text", "text": "真实公式表旧名"}],
                "项目编号": {"type": 1, "value": [{"type": "text", "text": "ZJ202612160090"}]},
                "人工备注": "不可丢失的人工列",
            }
        },
    )

    parent = _make_project(master_sync_env, name="真实主项目", code="ZJ202612160089")
    p_existing = _make_project(
        master_sync_env,
        name="真实公式表新名",
        code="ZJ202612160090",
        status=ProjectStatus.OPERATING,
        parent=parent,
    )
    p_new = _make_project(
        master_sync_env,
        name="真实公式表新建项目",
        code="ZJ202612160091",
        status=ProjectStatus.TRIAL,
    )

    # 1) Match existing record via formula 项目编号 returned by POST /records/search
    res1 = sync_project_to_feishu_master(p_existing.pk, transport=fake.transport())
    assert res1["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res1["external_record_id"] == "recFORMULA1"
    assert res1["matched_by"] == "project_code"
    put_calls = [
        r for r in fake.requests if r["method"] == "PUT" and "/records/recFORMULA1" in r["path"]
    ]
    assert len(put_calls) == 1
    assert "项目编号" not in put_calls[0]["body"]["fields"]
    assert put_calls[0]["body"]["fields"]["项目名称"] == "真实公式表新名"
    assert put_calls[0]["body"]["fields"]["客户"] == "字节测试客户"
    assert put_calls[0]["body"]["fields"]["主项目名称"] == "真实主项目"
    assert fake.records["recFORMULA1"]["人工备注"] == "不可丢失的人工列"

    # 2) Create new record when 项目编号 is formula (type=20) -> omits 项目编号 cleanly
    res2 = sync_project_to_feishu_master(p_new.pk, transport=fake.transport())
    assert res2["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res2["action"] == "created"
    post_create_calls = [
        r for r in fake.requests if r["method"] == "POST" and r["path"].endswith("/records")
    ]
    assert len(post_create_calls) == 1
    assert "项目编号" not in post_create_calls[0]["body"]["fields"]
    assert post_create_calls[0]["body"]["fields"]["项目名称"] == "真实公式表新建项目"

    # 3) Verify /records/search was called with explicit field_names subset
    search_calls = [
        r for r in fake.requests if r["method"] == "POST" and r["path"].endswith("/records/search")
    ]
    assert len(search_calls) >= 2
    assert all(
        (c["body"] or {}).get("field_names") == ["项目名称", "项目编号"] for c in search_calls
    )


# ---------------------------------------------------------------------------
# 15. 招聘表其余 4 个引用选项列（部门/岗位/工作地点/对接HR）遇 1254082 自动向源表补选项
# ---------------------------------------------------------------------------
def test_recruitment_four_reference_fields_fallback_to_source_tables_without_fake_rows(
    master_sync_env, settings, monkeypatch
):
    from modules.integration.feishu.recruitment_client import (
        PRODUCTION_BASE_ID,
        FeishuRecruitmentClient,
    )
    from modules.integration.use_cases import recruitment_delivery as int_recruitment_delivery

    settings.FEISHU_RECRUITMENT_BASE_ID = PRODUCTION_BASE_ID
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = True
    monkeypatch.setattr(recruitment_client_mod, "BASE_ID", PRODUCTION_BASE_ID)
    monkeypatch.setattr(
        recruitment_client_mod,
        "TABLE_URL",
        f"https://open.feishu.cn/open-apis/bitable/v1/apps/{PRODUCTION_BASE_ID}/tables/{RECRUIT_TABLE_ID}",
    )

    source_options = {
        ("tblqW1ViWlbDVTCv", "fldSrcDept"): {
            "field_name": "部门",
            "type": 3,
            "options": [{"id": "opt_d1", "name": "既有部门", "color": 1}],
        },
        ("tblqW1ViWlbDVTCv", "fldSrcPos"): {
            "field_name": "职位",
            "type": 3,
            "options": [{"id": "opt_p1", "name": "既有岗位", "color": 2}],
        },
        ("tblDvKJOstv91rYr", "fldSrcLoc"): {
            "field_name": "工作地点",
            "type": 3,
            "options": [{"id": "opt_l1", "name": "线上", "color": 3}],
        },
        ("tblbFkI1IlhzhrTt", "fldSrcHr"): {
            "field_name": "招聘HR",
            "type": 3,
            "options": [{"id": "opt_h1", "name": "既有HR", "color": 4}],
        },
    }
    requests_log: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        requests_log.append({"method": request.method, "path": path, "body": body})

        if path.endswith("/auth/v3/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok_ref_1"})
        if path.endswith("/tenant/v2/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant_test_1"}}}
            )

        base_prefix = f"/open-apis/bitable/v1/apps/{PRODUCTION_BASE_ID}"
        recruit_prefix = f"{base_prefix}/tables/{RECRUIT_TABLE_ID}"
        if path == f"{recruit_prefix}/fields" and request.method == "GET":
            base_opts = [
                {"name": "否"},
                {"name": "是"},
                {"name": "AI"},
                {"name": "常规招聘"},
                {"name": "全职"},
                {"name": "不限"},
                {"name": "历史存量项目"},
            ]
            items = []
            for key, fid, kind in RECRUITMENT_FIELDS:
                if fid == "fldS5TeF5t":
                    opts = list(source_options[("tblqW1ViWlbDVTCv", "fldSrcDept")]["options"])
                elif fid == "fld5jGsFex":
                    opts = list(source_options[("tblqW1ViWlbDVTCv", "fldSrcPos")]["options"])
                elif fid == "fld74fnPMf":
                    opts = list(source_options[("tblDvKJOstv91rYr", "fldSrcLoc")]["options"])
                elif fid == "fldklnKdsO":
                    opts = list(source_options[("tblbFkI1IlhzhrTt", "fldSrcHr")]["options"])
                else:
                    opts = list(base_opts)
                entry = {"field_id": fid, "field_name": key, "type": kind}
                if kind in (3, 4):
                    entry["property"] = {"options": opts}
                items.append(entry)
            items.append({"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1})
            return httpx.Response(
                200, json={"code": 0, "data": {"items": items, "has_more": False}}
            )

        # Recruitment table rejects direct PUT on all 4 reference-option columns with 1254082
        if request.method == "PUT" and path.startswith(f"{recruit_prefix}/fields/"):
            return httpx.Response(
                200, json={"code": 1254082, "msg": "SingleSelectFieldPropertyError"}
            )

        # Source table field reads & writes
        for (tbl_id, fld_id), meta in source_options.items():
            if path == f"{base_prefix}/tables/{tbl_id}/fields" and request.method == "GET":
                tbl_fields = [
                    {
                        "field_id": fid,
                        "field_name": m["field_name"],
                        "type": m["type"],
                        "property": {"options": list(m["options"]), "source_extra": "keep_me"},
                    }
                    for (tid, fid), m in source_options.items()
                    if tid == tbl_id
                ]
                return httpx.Response(
                    200, json={"code": 0, "data": {"items": tbl_fields, "has_more": False}}
                )
            if path == f"{base_prefix}/tables/{tbl_id}/fields/{fld_id}" and request.method == "PUT":
                prop = (body or {}).get("property") or {}
                assert prop.get("source_extra") == "keep_me"
                meta["options"] = list(prop["options"])
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "field": {
                                "field_id": fld_id,
                                "field_name": meta["field_name"],
                                "type": meta["type"],
                                "property": {**prop, "options": list(meta["options"])},
                            }
                        },
                    },
                )

        raise AssertionError(f"Unexpected HTTP call: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    orig_init = FeishuRecruitmentClient.__init__
    monkeypatch.setattr(
        FeishuRecruitmentClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_init(self, transport=transport or _t),
    )

    snapshot = _make_recruitment_snapshot(
        master_sync_env,
        ownership={"type": "PROJECT", "id": 1, "name": "历史存量项目"},
        position_name="新算法架构师",
    )
    snapshot["department"]["name"] = "新交付业务部"
    snapshot["work_locations"] = [{"name": "渝-金山中心"}]

    prepared = int_recruitment_delivery.prepare_recruitment_delivery(
        snapshot,
        hr_person_id=master_sync_env["pm"].pk,
        operation="CREATE",
        hr_snapshot={"id": master_sync_env["pm"].pk, "name": "新招聘HR小王"},
        sync_options=True,
    )

    assert prepared["department"] == "新交付业务部"
    assert prepared["position"] == ["新算法架构师"]
    assert prepared["work_locations"] == ["渝-金山中心"]
    assert prepared["hr"] == "新招聘HR小王"

    # Old options preserved & new options appended on all 4 source fields
    assert [o["name"] for o in source_options[("tblqW1ViWlbDVTCv", "fldSrcDept")]["options"]] == [
        "既有部门",
        "新交付业务部",
    ]
    assert [o["name"] for o in source_options[("tblqW1ViWlbDVTCv", "fldSrcPos")]["options"]] == [
        "既有岗位",
        "新算法架构师",
    ]
    assert [o["name"] for o in source_options[("tblDvKJOstv91rYr", "fldSrcLoc")]["options"]] == [
        "线上",
        "渝-金山中心",
    ]
    assert [o["name"] for o in source_options[("tblbFkI1IlhzhrTt", "fldSrcHr")]["options"]] == [
        "既有HR",
        "新招聘HR小王",
    ]
    # Zero /records writes and zero /tables lookups in production Base
    assert not any(r["method"] == "POST" and "/records" in r["path"] for r in requests_log)
    assert not any(r["method"] == "GET" and r["path"].endswith("/tables") for r in requests_log)


def test_recruitment_reference_source_resolves_copy_base_by_table_prefix_and_reports_errors(
    master_sync_env, settings, monkeypatch
):
    from modules.integration.feishu.recruitment_client import (
        FeishuRecruitmentClient,
        RecruitmentDeliveryError,
    )
    from modules.integration.use_cases import recruitment_delivery as int_recruitment_delivery

    copy_base_id = "ZUxCbvAKgaUOaEsH5xycB21EnLe"
    settings.FEISHU_RECRUITMENT_BASE_ID = copy_base_id
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = True
    monkeypatch.setattr(recruitment_client_mod, "BASE_ID", copy_base_id)
    monkeypatch.setattr(
        recruitment_client_mod,
        "TABLE_URL",
        f"https://open.feishu.cn/open-apis/bitable/v1/apps/{copy_base_id}/tables/{RECRUIT_TABLE_ID}",
    )

    copy_pos_options = [{"id": "cp_1", "name": "既有岗位", "color": 1}]
    copy_loc_options = [{"id": "cl_1", "name": "线上", "color": 2}]
    mode = {"fail_pos_put": False, "stale_loc_reread": False, "hide_hr_table": False}
    requests_log: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        requests_log.append({"method": request.method, "path": path, "body": body})

        if path.endswith("/auth/v3/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok_copy_1"})
        if path.endswith("/tenant/v2/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant_test_1"}}}
            )

        base_prefix = f"/open-apis/bitable/v1/apps/{copy_base_id}"
        recruit_prefix = f"{base_prefix}/tables/{RECRUIT_TABLE_ID}"

        if path == f"{base_prefix}/tables" and request.method == "GET":
            tables = [
                {"table_id": "tblCOPY_POS", "name": "岗位信息表（责任人：肖顺）"},
                {"table_id": "tblCOPY_LOC", "name": "工作地点主库"},
            ]
            if not mode["hide_hr_table"]:
                tables.append({"table_id": "tblCOPY_HR", "name": "招聘HR人员账号对照"})
            return httpx.Response(
                200, json={"code": 0, "data": {"items": tables, "has_more": False}}
            )

        if path == f"{base_prefix}/tables/tblCOPY_POS/fields" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "field_id": "fldCopyPos",
                                "field_name": "职位",
                                "type": 3,
                                "property": {"options": list(copy_pos_options)},
                            }
                        ],
                        "has_more": False,
                    },
                },
            )
        if (
            path == f"{base_prefix}/tables/tblCOPY_POS/fields/fldCopyPos"
            and request.method == "PUT"
        ):
            if mode["fail_pos_put"]:
                return httpx.Response(200, json={"code": 1254099, "msg": "OptionLimitExceeded"})
            copy_pos_options[:] = list((body or {})["property"]["options"])
            return httpx.Response(
                200, json={"code": 0, "data": {"field": {"field_id": "fldCopyPos"}}}
            )

        if path == f"{base_prefix}/tables/tblCOPY_LOC/fields" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "field_id": "fldCopyLoc",
                                "field_name": "工作地点",
                                "type": 3,
                                "property": {"options": list(copy_loc_options)},
                            }
                        ],
                        "has_more": False,
                    },
                },
            )
        if (
            path == f"{base_prefix}/tables/tblCOPY_LOC/fields/fldCopyLoc"
            and request.method == "PUT"
        ):
            copy_loc_options[:] = list((body or {})["property"]["options"])
            return httpx.Response(
                200, json={"code": 0, "data": {"field": {"field_id": "fldCopyLoc"}}}
            )

        if path == f"{recruit_prefix}/fields" and request.method == "GET":
            base_opts = [
                {"name": "否"},
                {"name": "是"},
                {"name": "AI"},
                {"name": "常规招聘"},
                {"name": "全职"},
                {"name": "不限"},
                {"name": "开发部"},
                {"name": "历史存量项目"},
            ]
            items = []
            for key, fid, kind in RECRUITMENT_FIELDS:
                if fid == "fld5jGsFex":
                    opts = list(copy_pos_options)
                elif fid == "fld74fnPMf":
                    opts = (
                        [{"name": "线上"}] if mode["stale_loc_reread"] else list(copy_loc_options)
                    )
                else:
                    opts = list(base_opts)
                entry = {"field_id": fid, "field_name": key, "type": kind}
                if kind in (3, 4):
                    entry["property"] = {"options": opts}
                items.append(entry)
            items.append({"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1})
            return httpx.Response(
                200, json={"code": 0, "data": {"items": items, "has_more": False}}
            )

        if request.method == "PUT" and path.startswith(f"{recruit_prefix}/fields/"):
            return httpx.Response(
                200, json={"code": 1254082, "msg": "SingleSelectFieldPropertyError"}
            )

        raise AssertionError(f"Unexpected HTTP call: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    client = FeishuRecruitmentClient(transport=transport)

    # 1) Copy Base resolves source table by prefix and appends option without inserting rows
    info = client.ensure_reference_source_options("fld5jGsFex", ["副本新岗位"])
    assert info["source_table_id"] == "tblCOPY_POS"
    assert info["source_field_name"] == "职位"
    assert info["added"] == 1
    assert [o["name"] for o in copy_pos_options] == ["既有岗位", "副本新岗位"]
    assert any(r["method"] == "GET" and r["path"].endswith("/tables") for r in requests_log)
    assert not any(r["method"] == "POST" and "/records" in r["path"] for r in requests_log)

    # 2) Source PUT failure surfaces clear Chinese message with source table & field names
    mode["fail_pos_put"] = True
    with pytest.raises(RecruitmentDeliveryError) as exc_info:
        client.ensure_reference_source_options("fld5jGsFex", ["超限岗位"])
    assert exc_info.value.code == "option_sync_failed"
    assert "岗位信息表（责任人：肖顺）" in exc_info.value.message
    assert "职位" in exc_info.value.message
    assert "超限岗位" in exc_info.value.message
    mode["fail_pos_put"] = False

    # 3) Missing source table in copy Base surfaces clear Chinese error
    mode["hide_hr_table"] = True
    with pytest.raises(RecruitmentDeliveryError) as missing_tbl_exc:
        client.ensure_reference_source_options("fldklnKdsO", ["新HR"])
    assert missing_tbl_exc.value.code == "option_sync_failed"
    assert "招聘HR人员账号对照" in missing_tbl_exc.value.message
    assert "招聘HR" in missing_tbl_exc.value.message
    mode["hide_hr_table"] = False

    # 4) Source updated but re-read of recruitment table still missing option -> clear Chinese error
    mode["stale_loc_reread"] = True
    orig_init = FeishuRecruitmentClient.__init__
    monkeypatch.setattr(
        FeishuRecruitmentClient,
        "__init__",
        lambda self, transport=None, _t=transport: orig_init(self, transport=transport or _t),
    )
    snapshot = _make_recruitment_snapshot(
        master_sync_env,
        ownership={"type": "PROJECT", "id": 1, "name": "历史存量项目"},
        position_name="既有岗位",
    )
    snapshot["work_locations"] = [{"name": "成-高新中心"}]
    with pytest.raises(RecruitmentDeliveryError) as stale_exc:
        int_recruitment_delivery.prepare_recruitment_delivery(
            snapshot, operation="CREATE", sync_options=True
        )
    assert stale_exc.value.code == "option_sync_failed"
    assert "工作地点主库" in stale_exc.value.message
    assert "工作地点" in stale_exc.value.message
    assert "成-高新中心" in stale_exc.value.message


# ---------------------------------------------------------------------------
# 16. 实例级认证头缓存（仅鉴权 1 次）+ 读操作瞬时抖动重试 1 次（写操作不盲目重试）
# ---------------------------------------------------------------------------
def test_project_master_client_caches_verified_headers_per_sync_instance(master_sync_env):
    fake = FakeFeishuBitable()
    project = _make_project(master_sync_env, name="缓存鉴权测试项目", code="ZJ202612160095")

    res = sync_project_to_feishu_master(project.pk, transport=fake.transport())
    assert res["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED
    assert res["action"] == "created"

    token_calls = [
        r for r in fake.requests if r["path"].endswith("/auth/v3/tenant_access_token/internal")
    ]
    tenant_calls = [r for r in fake.requests if r["path"].endswith("/tenant/v2/tenant/query")]
    # Single create: token + tenant + GET fields + (lock re-fetch GET fields) + PUT field
    # + POST search + POST record = 7 calls (auth headers still cached at 1x)
    assert len(token_calls) == 1
    assert len(tenant_calls) == 1
    assert len(fake.requests) == 7


def test_project_master_client_retries_transient_read_errors_once_and_never_retries_writes(
    master_sync_env, monkeypatch
):
    from modules.integration.feishu import project_master_client as pm_client_mod
    from modules.integration.feishu.project_master_client import (
        FeishuProjectMasterClient,
        ProjectMasterSyncError,
    )

    sleeps: list[float] = []
    monkeypatch.setattr(pm_client_mod.time, "sleep", lambda sec: sleeps.append(sec))

    state = {"fields_attempts": 0, "search_attempts": 0, "create_attempts": 0}

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/auth/v3/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok_retry_1"})
        if path.endswith("/tenant/v2/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant_test_1"}}}
            )
        if path.endswith("/fields") and request.method == "GET":
            state["fields_attempts"] += 1
            if state["fields_attempts"] == 1:
                raise httpx.ConnectError("transient tcp reset", request=request)
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [{"field_id": "fldName", "field_name": "项目名称", "type": 3}],
                        "has_more": False,
                    },
                },
            )
        if path.endswith("/records/search") and request.method == "POST":
            state["search_attempts"] += 1
            if state["search_attempts"] == 1:
                return httpx.Response(502, text="bad gateway")
            return httpx.Response(200, json={"code": 0, "data": {"items": [], "has_more": False}})
        if path.endswith("/records") and request.method == "POST":
            state["create_attempts"] += 1
            raise httpx.ReadTimeout("timeout during write", request=request)
        raise AssertionError(f"Unexpected call: {request.method} {request.url}")

    client = FeishuProjectMasterClient(transport=httpx.MockTransport(flaky_handler))

    # 1) Read GET /fields retries once on transient httpx.HTTPError and succeeds
    fields = client.fields()
    assert len(fields) == 1
    assert state["fields_attempts"] == 2

    # 2) Read POST /records/search retries once on HTTP 502 and succeeds
    rows = client.list_records()
    assert rows == []
    assert state["search_attempts"] == 2
    assert sleeps == [0.5, 0.5]

    # 3) Write POST /records NEVER blindly retries on transient network timeout
    with pytest.raises(ProjectMasterSyncError) as exc_info:
        client.create_record(
            {"项目名称": "写超时测试"},
            client_token="11111111-1111-4111-8111-111111111111",
        )
    assert exc_info.value.code == "upstream_unavailable"
    assert exc_info.value.unknown is True
    assert state["create_attempts"] == 1


# ---------------------------------------------------------------------------
# 17. 热修回归：严禁丢弃存量 option.id / 防缩水硬断言 / 锁内重拉 / property 保留
# ---------------------------------------------------------------------------
def test_project_master_ensure_name_option_preserves_case_and_whitespace_near_duplicate_ids(
    master_sync_env,
):
    from modules.integration.feishu.project_master_client import FeishuProjectMasterClient

    historical_options = [
        {"id": "opt1", "name": "视频caption标注项目", "color": 1},
        {"id": "opt2", "name": "视频Caption标注项目", "color": 2},
        {"id": "opt3", "name": "中文语音评测", "color": 3},
        {"id": "opt4", "name": "中文语音评测 ", "color": 4},
    ]
    fake = FakeFeishuBitable(name_options=historical_options)
    client = FeishuProjectMasterClient(transport=fake.transport())

    res = client.ensure_name_option("全新待追加项目")
    assert res["added"] is True
    assert res["option_name"] == "全新待追加项目"

    put_calls = [
        r for r in fake.requests if r["method"] == "PUT" and r["path"].endswith("/fields/fldName")
    ]
    assert len(put_calls) == 1
    sent_prop = put_calls[0]["body"]["property"]
    assert sent_prop["extra_prop"] == "must_preserve"
    assert sent_prop["options"] == [
        {"id": "opt1", "name": "视频caption标注项目", "color": 1},
        {"id": "opt2", "name": "视频Caption标注项目", "color": 2},
        {"id": "opt3", "name": "中文语音评测", "color": 3},
        {"id": "opt4", "name": "中文语音评测 ", "color": 4},
        {"name": "全新待追加项目"},
    ]


def test_project_master_ensure_name_option_fail_closed_guard_blocks_put_on_dropped_id(
    master_sync_env, monkeypatch
):
    from modules.integration.feishu import project_master_client as pm_mod
    from modules.integration.feishu.project_master_client import (
        FeishuProjectMasterClient,
        ProjectMasterSyncError,
    )

    fake = FakeFeishuBitable(
        name_options=[
            {"id": "opt1", "name": "视频caption标注项目", "color": 1},
            {"id": "opt2", "name": "视频Caption标注项目", "color": 2},
        ]
    )
    monkeypatch.setattr(
        pm_mod,
        "_clean_select_options",
        lambda existing, missing: ([existing[0], {"name": "新A"}, {"name": "新B"}], 2),
    )

    with pytest.raises(ProjectMasterSyncError) as exc_info:
        FeishuProjectMasterClient(transport=fake.transport()).ensure_name_option("新A")
    assert exc_info.value.code == "option_sync_failed"
    assert "opt2" in exc_info.value.message
    assert not any(
        r["method"] == "PUT" and r["path"].endswith("/fields/fldName") for r in fake.requests
    )


def test_project_master_ensure_name_option_lock_refetch_merges_and_skips_when_present(
    master_sync_env,
):
    from modules.integration.feishu.project_master_client import FeishuProjectMasterClient

    # 远端已由并发任务写入了「选项B」，但调用方持有的 field_meta 仍只含「选项A」
    stale_field_meta = {
        "field_id": "fldName",
        "field_name": "项目名称",
        "type": 3,
        "property": {
            "options": [{"id": "opt_a", "name": "选项A", "color": 1}],
            "extra_prop": "must_preserve",
        },
    }
    fake = FakeFeishuBitable(
        name_options=[
            {"id": "opt_a", "name": "选项A", "color": 1},
            {"id": "opt_b", "name": "选项B", "color": 2},
        ]
    )
    client = FeishuProjectMasterClient(transport=fake.transport())

    # 1) 快速路径：stale_field_meta 已包含「选项A」，0 次 HTTP 请求
    fast = client.ensure_name_option("选项A", field_meta=stale_field_meta)
    assert fast["added"] is False
    assert fast["option_name"] == "选项A"
    assert fake.requests == []

    # 2) 传入过期 stale_field_meta 追加「选项C」-> 锁内重拉拿到 B，PUT 同时保留 A、B 与 C
    res_c = client.ensure_name_option("选项C", field_meta=stale_field_meta)
    assert res_c["added"] is True
    assert res_c["option_name"] == "选项C"
    put_calls = [
        r for r in fake.requests if r["method"] == "PUT" and r["path"].endswith("/fields/fldName")
    ]
    assert len(put_calls) == 1
    assert put_calls[0]["body"]["property"]["extra_prop"] == "must_preserve"
    assert put_calls[0]["body"]["property"]["options"] == [
        {"id": "opt_a", "name": "选项A", "color": 1},
        {"id": "opt_b", "name": "选项B", "color": 2},
        {"name": "选项C"},
    ]

    # 3) 再次传入过期 stale_field_meta 追加「选项C」-> 锁内重拉发现已存在，跳过 PUT（0 新增写请求）
    res_dup = client.ensure_name_option("选项C", field_meta=stale_field_meta)
    assert res_dup["added"] is False
    assert res_dup["option_name"] == "选项C"
    put_calls_after = [
        r for r in fake.requests if r["method"] == "PUT" and r["path"].endswith("/fields/fldName")
    ]
    assert len(put_calls_after) == 1


def test_recruitment_reference_source_preserves_near_duplicate_ids_and_guards_against_shrink(
    master_sync_env, settings, monkeypatch
):
    from modules.integration.feishu import recruitment_client as rc_mod
    from modules.integration.feishu.recruitment_client import (
        PRODUCTION_BASE_ID,
        FeishuRecruitmentClient,
        RecruitmentDeliveryError,
    )

    settings.FEISHU_RECRUITMENT_BASE_ID = PRODUCTION_BASE_ID
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = True
    monkeypatch.setattr(rc_mod, "BASE_ID", PRODUCTION_BASE_ID)

    remote_opts = [
        {"id": "opt1", "name": "视频caption标注项目", "color": 1},
        {"id": "opt2", "name": "视频Caption标注项目", "color": 2},
        {"id": "opt3", "name": "中文语音评测", "color": 3},
        {"id": "opt4", "name": "中文语音评测 ", "color": 4},
    ]
    get_count = {"n": 0}
    put_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        if path.endswith("/auth/v3/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok_src_1"})
        if path.endswith("/tenant/v2/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant_test_1"}}}
            )
        if path.endswith("/tables/tblqW1ViWlbDVTCv/fields") and request.method == "GET":
            get_count["n"] += 1
            # 第 2 次 GET（锁内重拉）模拟并发任务已插入 opt_b
            opts = list(remote_opts)
            if get_count["n"] >= 2 and not any(o.get("id") == "opt_b" for o in opts):
                opts.append({"id": "opt_b", "name": "并发新增职位B", "color": 5})
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "field_id": "fldSrcPos",
                                "field_name": "职位",
                                "type": 3,
                                "property": {"options": opts, "keep_flag": True},
                            }
                        ],
                        "has_more": False,
                    },
                },
            )
        if path.endswith("/tables/tblqW1ViWlbDVTCv/fields/fldSrcPos") and request.method == "PUT":
            put_payloads.append(body)
            remote_opts[:] = list(body["property"]["options"])
            return httpx.Response(
                200, json={"code": 0, "data": {"field": {"field_id": "fldSrcPos"}}}
            )
        raise AssertionError(f"Unexpected call: {request.method} {request.url}")

    client = FeishuRecruitmentClient(transport=httpx.MockTransport(handler))
    info = client.ensure_reference_source_options("fld5jGsFex", ["新增职位C"])
    assert info["added"] == 1
    assert get_count["n"] == 2
    assert len(put_payloads) == 1
    sent_prop = put_payloads[0]["property"]
    assert sent_prop["keep_flag"] is True
    assert sent_prop["options"] == [
        {"id": "opt1", "name": "视频caption标注项目", "color": 1},
        {"id": "opt2", "name": "视频Caption标注项目", "color": 2},
        {"id": "opt3", "name": "中文语音评测", "color": 3},
        {"id": "opt4", "name": "中文语音评测 ", "color": 4},
        {"id": "opt_b", "name": "并发新增职位B", "color": 5},
        {"name": "新增职位C"},
    ]

    # 防缩水硬断言阻断异常缩水列表（0 新增 PUT）
    monkeypatch.setattr(
        rc_mod,
        "_clean_select_options",
        lambda existing, missing: ([existing[0], {"name": "新X"}, {"name": "新Y"}], 2),
    )
    with pytest.raises(RecruitmentDeliveryError) as exc_info:
        client.ensure_reference_source_options("fld5jGsFex", ["新X"])
    assert exc_info.value.code == "option_sync_failed"
    assert len(put_payloads) == 1
