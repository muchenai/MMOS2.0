"""End-to-end tests for Feishu historical customer & project import."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from tests.granular_helpers import attach_company_fixture, create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import (
    Customer,
    CustomerNumberSequence,
    HistoricalProjectImportBatch,
    Project,
    ProjectQuote,
    ProjectQuoteEvent,
    ProjectRoleAssignment,
    ProjectSigning,
    ProjectStatusHistory,
)
from modules.annotation.models.project_flow import ProjectWorkItem
from modules.annotation.use_cases.feishu_historical_import import (
    build_import_plan,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import BusinessPermissionCutover, FeishuIdentity
from modules.integration.models import FeishuPersonnelSourceSnapshot

pytestmark = pytest.mark.django_db

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _ms(year: int, month: int, day: int) -> int:
    return int(datetime(year, month, day, 0, 0, tzinfo=SHANGHAI).timestamp() * 1000)


def _feishu_user(open_id: str, name: str) -> list[dict[str, str]]:
    return [{"id": open_id, "name": name}]


def _auth_client(user) -> Client:
    client = Client()
    client.force_login(user)
    session = client.session
    identity = FeishuIdentity.objects.filter(user=user).first()
    if identity is not None:
        session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


def _make_actor(settings, *, suffix: str, name: str, superuser: bool = False):
    actor, person = create_ready_actor(settings, suffix=suffix)
    person.name = name
    person.save(update_fields=["name"])
    if superuser:
        actor.is_superuser = True
        actor.save(update_fields=["is_superuser"])
    return actor, person


@pytest.fixture
def import_env(settings):
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    admin, admin_person = _make_actor(
        settings, suffix="hist-admin", superuser=True, name="导入超管"
    )
    attach_company_fixture(admin_person)
    pm1, pm1_person = _make_actor(settings, suffix="hist-pm1", name="张主项")
    _, pm2_person = _make_actor(settings, suffix="hist-pm2", name="李子项")
    _, pa_person = _make_actor(settings, suffix="hist-pa", name="王助教")
    _, qa_person = _make_actor(settings, suffix="hist-qa", name="赵质检")
    _, mentor_person = _make_actor(settings, suffix="hist-mentor", name="周带教")
    _, deputy_person = _make_actor(settings, suffix="hist-deputy", name="吴代理")
    resigned_pm = Person.objects.create(
        employee_no="MCE099901",
        name="陈离职",
        person_type="INTERNAL",
        status="INACTIVE",
    )
    # Add a same-name colleague to prove PM1 resolves strictly via open_id, not name fallback.
    Person.objects.create(
        employee_no="MCE099902",
        name="张主项",
        person_type="INTERNAL",
        status="ACTIVE",
    )

    # Create HR snapshots mapping open_id -> Person for open_id-first resolution
    for idx, (person, oid) in enumerate(
        [
            (pm1_person, "ou_pm1"),
            (pm2_person, "ou_pm2"),
            (pa_person, "ou_pa1"),
            (qa_person, "ou_qa1"),
            (mentor_person, "ou_mentor1"),
            (deputy_person, "ou_deputy1"),
        ],
        start=1,
    ):
        FeishuPersonnelSourceSnapshot.objects.create(
            person=person,
            source="FEISHU_PERSONNEL_MASTER",
            employee_no_snapshot=person.employee_no,
            source_record_id=f"rec_hr_{idx}",
            snapshot={"工作号": [{"id": oid, "name": person.name}]},
            mapped_field_count=1,
            mapping_digest=f"digest_{idx}",
            state="AVAILABLE",
        )

    # Grant PM1 self-scope project & quotation permissions for API check
    for perm in (
        "annotation.view_project",
        "annotation.view_quotation",
        "annotation.view_project_signing",
        "annotation.view_project_history",
    ):
        grant_operation(pm1_person, perm, "self")
    for perm in (
        "annotation.view_project",
        "annotation.view_quotation",
        "annotation.apply_quotation_amendment",
        "annotation.perform_project_quotation",
        "annotation.view_project_signing",
        "annotation.manage_project_signing",
        "annotation.view_customers",
    ):
        grant_operation(admin_person, perm, "all")

    snapshot = {
        "schema_version": 1,
        "fetched_at": "2026-12-06T02:00:00+08:00",
        "app_token": "UvQjbxGtSaTvf9sNUppcunlEnyg",
        "customer_table_id": "tblH52uhX3DFUXWA",
        "project_table_id": "tbl4JSVcE1olorFI",
        "source_url": "https://zx6w57w0j34.feishu.cn/wiki/TypPwbGZYi9veXkd1pBchLl3nCm?table=tbl4JSVcE1olorFI&view=vewTWcV9DT",
        "source_label": "MMOS v1.0 项目主库",
        "customers": [
            {
                "record_id": "rec_c1",
                "fields": {"客户名称": "字节", "全称": "北京字节跳动", "缩写": "ZJ", "账期": 30},
            },
            {
                "record_id": "rec_c2",
                "fields": {"客户名称": "整数", "全称": "整数智能科技", "缩写": "ZS", "账期": 30},
            },
            {
                "record_id": "rec_c3",
                "fields": {
                    "客户名称": "阶跃星晨",
                    "全称": "芜湖世纪云图",
                    "缩写": "JY",
                    "账期": 30,
                },
            },
            {
                "record_id": "rec_c4",
                "fields": {
                    "客户名称": "阶跃",
                    "全称": "上海阶跃星辰",
                    "缩写": "JY",
                    "账期": 30,
                },
            },
            {
                "record_id": "rec_c5",
                "fields": {
                    "客户名称": "上海逸目(项目）",
                    "全称": "上海逸目（项目）",
                    "缩写": "YM",
                    "账期": 90,
                },
            },
            {
                "record_id": "rec_c6",
                "fields": {
                    "客户名称": "上海逸目(报销）",
                    "全称": "上海逸目（报销）",
                    "缩写": "YM",
                    "账期": 30,
                },
            },
            {
                "record_id": "rec_c7",
                "fields": {"客户名称": "沐晨", "全称": "沐晨科技", "缩写": "MC", "账期": 0},
            },
        ],
        "projects": [
            # 1. Main ByteDance project with full pricing, AIDP IDs, URL dict, roles, active status
            {
                "record_id": "rec_p_main",
                "fields": {
                    "项目编号": "ZJ20260101001",
                    "项目名称": "中文语音评测",
                    "主项目名称": "中文语音评测",
                    "客户": "字节",
                    "项目状态": "已立项",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                    "带教PM": _feishu_user("ou_mentor1", "周带教"),
                    "代理PM": _feishu_user("ou_deputy1", "吴代理"),
                    "PA": _feishu_user("ou_pa1", "王助教"),
                    "QA负责人": [
                        {"id": "ou_qa1", "name": "赵质检"},
                        {"id": "ou_missing_qa", "name": "王子鑫"},
                    ],
                    "起始日期": _ms(2026, 6, 1),
                    "结束日期": _ms(2026, 12, 31),
                    "任务类型": "语音标注",
                    "密级": "L2",
                    "风险等级": "LOW",
                    "项目标记": "重点专项",
                    "终端": "PC",
                    "客户经理": "刘经理",
                    "关键进展": "正常交付中",
                    "备注": "主项目备注",
                    "管理文档": {"text": "项目表显示名", "link": "https://feishu.cn/sheets/abc123"},
                    "项目ID": "7500000000000001",
                    "子项目ID": "7500000000000002",
                    "计价方式": "计件",
                    "单价": 16.6,
                },
            },
            # 2. Direct subproject of 中文语音评测 (level 1), different PM, complete pricing
            {
                "record_id": "rec_p_sub1",
                "fields": {
                    "项目编号": "ZJ20260630237",
                    "项目名称": "Context TTS 数据专项",
                    "主项目名称": "中文语音评测",
                    "客户": "字节",
                    "项目状态": "阶段验收",
                    "PM": _feishu_user("ou_pm2", "李子项"),
                    "起始日期": _ms(2026, 7, 1),
                    "计价方式": "包时",
                    "单价": 85,
                    "项目ID": "7500000000000001",
                    "子项目ID": "7500000000000003",
                },
            },
            # 3. 2-level nested subproject -> must flatten to root 中文语音评测
            {
                "record_id": "rec_p_sub2_nested",
                "fields": {
                    "项目编号": "ZJ20260630251",
                    "项目名称": "名人多风格子项目",
                    "主项目名称": "Context TTS 数据专项",
                    "客户": "字节",
                    "项目状态": "已交付",
                    "PM": _feishu_user("ou_pm2", "李子项"),
                    "起始日期": _ms(2026, 7, 15),
                },
            },
            # 4. Cross-customer subproject (child 字节 -> parent 沐晨)
            {
                "record_id": "rec_p_mc_main",
                "fields": {
                    "项目编号": "MC20260904381",
                    "项目名称": "SCI-ENG 评测集",
                    "主项目名称": "SCI-ENG 评测集",
                    "客户": "沐晨",
                    "项目状态": "已立项",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_p_cross_sub",
                "fields": {
                    "项目编号": "ZJ20261125138",
                    "项目名称": "TB SCI",
                    "主项目名称": "SCI-ENG 评测集",
                    "客户": "字节",
                    "项目状态": "已立项",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                    "计价方式": "包天",
                    "单价": 520,
                },
            },
            # 5. 内定标 -> mapped to CLOSED; name-only fallback to resigned PM
            {
                "record_id": "rec_p_ndb",
                "fields": {
                    "项目编号": "ZJ20261013135",
                    "项目名称": "BigASR内定项目",
                    "主项目名称": "BigASR内定项目",
                    "客户": "字节",
                    "项目状态": "内定标",
                    "PM": [{"id": "ou_unknown_old", "name": "陈离职"}],
                    "起始日期": _ms(2026, 10, 13),
                    "管理文档": {"text": "不是链接", "link": "invalid-url"},
                    "密级": "异常密级",
                },
            },
            # 6. Remaining statuses + customer aliases + synthesized 新睿赢 + incomplete pricing
            {
                "record_id": "rec_p_alias_zs",
                "fields": {
                    "项目编号": "ZS20260101001",
                    "项目名称": "整数别名项目",
                    "主项目名称": "",
                    "客户": "整数智能",
                    "项目状态": "已验收",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                    "起始日期": _ms(2026, 5, 10),
                    "结束日期": _ms(2026, 5, 1),  # ended_on < started_on -> cleared with warning
                    "计价方式": "",
                    "单价": 120,  # price only -> incomplete_pricing
                },
            },
            {
                "record_id": "rec_p_alias_ym",
                "fields": {
                    "项目编号": "YM20260101001",
                    "项目名称": "逸目别名项目",
                    "主项目名称": "",
                    "客户": "逸目",
                    "项目状态": "试标结束",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                    "计价方式": "包月",  # method only -> incomplete_pricing
                },
            },
            {
                "record_id": "rec_p_jy",
                "fields": {
                    "项目编号": "JY20260101001",
                    "项目名称": "阶跃前缀归属项目",
                    "主项目名称": "",
                    "客户": "阶跃",
                    "项目状态": "已暂停",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                    "计价方式": "包月",
                    "单价": 15000,
                },
            },
            {
                "record_id": "rec_p_xry",
                "fields": {
                    "项目编号": "XRY20260101001",
                    "项目名称": "新睿赢补建客户项目",
                    "主项目名称": "",
                    "客户": "新睿赢",
                    "项目状态": "报价中",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_p_trial",
                "fields": {
                    "项目编号": "ZJ20260101009",
                    "项目名称": "试标中项目",
                    "主项目名称": "",
                    "客户": "字节",
                    "项目状态": "试标中",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_p_cancel",
                "fields": {
                    "项目编号": "ZJ20260101010",
                    "项目名称": "放弃入项项目",
                    "主项目名称": "",
                    "客户": "字节",
                    "项目状态": "放弃入项",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_p_void",
                "fields": {
                    "项目编号": "ZJ20260101011",
                    "项目名称": "废单项目",
                    "主项目名称": "",
                    "客户": "字节",
                    "项目状态": "废单",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            # 7. Orphan main group (parent row does not exist in Feishu)
            {
                "record_id": "rec_p_orphan",
                "fields": {
                    "项目编号": "ZJ20260101012",
                    "项目名称": "seedTTS4.0-子任务A",
                    "主项目名称": "seedTTS4.0",
                    "客户": "字节",
                    "项目状态": "已立项",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            # 8. Anomalies (all skipped) + child whose parent is in anomalies (rebind_pending)
            {
                "record_id": "rec_err_dup1",
                "fields": {
                    "项目编号": "ZJ",
                    "项目名称": "行业评测项目",
                    "主项目名称": "行业评测项目",
                    "客户": "字节",
                    "项目状态": "试标结束",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_err_dup2",
                "fields": {
                    "项目编号": "ZJ",
                    "项目名称": "另一残缺编号项目",
                    "主项目名称": "另一残缺编号项目",
                    "客户": "字节",
                    "项目状态": "已验收",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_p_rebind_child",
                "fields": {
                    "项目编号": "ZJ20261201798",
                    "项目名称": "行业评测项目-20条/8h",
                    "主项目名称": "行业评测项目",
                    "客户": "字节",
                    "项目状态": "已立项",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_err_dupname1",
                "fields": {
                    "项目编号": "ZJ20260303502",
                    "项目名称": "重名项目A",
                    "客户": "字节",
                    "项目状态": "试标结束",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_err_dupname2",
                "fields": {
                    "项目编号": "ZJ20260303143",
                    "项目名称": " 重名项目A ",
                    "客户": "字节",
                    "项目状态": "试标结束",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_err_no_cust",
                "fields": {
                    "项目编号": "MC20260101999",
                    "项目名称": "无客户项目",
                    "客户": "",
                    "项目状态": "已立项",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
            {
                "record_id": "rec_err_unmatched_pm",
                "fields": {
                    "项目编号": "ZJ20260101998",
                    "项目名称": "未入库PM项目",
                    "客户": "字节",
                    "项目状态": "已立项",
                    "PM": [{"id": "ou_gone", "name": "李健"}],
                },
            },
            {
                "record_id": "rec_err_no_status",
                "fields": {
                    "项目编号": "ZJ20260101997",
                    "项目名称": "缺状态项目",
                    "客户": "字节",
                    "项目状态": "",
                    "PM": _feishu_user("ou_pm1", "张主项"),
                },
            },
        ],
    }

    return {
        "admin": admin,
        "pm1": pm1,
        "pm1_person": pm1_person,
        "pm2_person": pm2_person,
        "pa_person": pa_person,
        "qa_person": qa_person,
        "mentor_person": mentor_person,
        "deputy_person": deputy_person,
        "resigned_pm": resigned_pm,
        "snapshot": snapshot,
    }


def test_dry_run_apply_idempotency_hierarchy_quotes_signing_and_apis(import_env, tmp_path):
    snapshot_file = tmp_path / "feishu_snapshot.json"
    report_dir = tmp_path / "reports"
    snapshot_file.write_text(
        json.dumps(import_env["snapshot"], ensure_ascii=False), encoding="utf-8"
    )

    # 1. Dry-run preview must not write anything to DB
    call_command(
        "import_feishu_historical_projects",
        snapshot_file=str(snapshot_file),
        report_dir=str(report_dir),
    )
    assert Customer.objects.count() == 0
    assert Project.objects.count() == 0

    summary = json.loads((report_dir / "preview_summary.json").read_text(encoding="utf-8"))
    assert summary["customers"]["planned_total"] == 8  # 7 master + 新睿赢
    assert summary["customers"]["synthesized_missing"] == ["新睿赢"]
    assert summary["projects"]["planned_total"] == 15
    assert summary["projects"]["ordinary_total"] == 12
    assert summary["projects"]["subproject_total"] == 3
    assert summary["projects"]["skipped_exceptions"] == 7
    assert summary["projects"]["rebind_pending_count"] == 1
    assert summary["projects"]["orphan_main_rows"] == 1
    assert summary["quotes"]["planned_succeeded"] == 4
    assert summary["quotes"]["incomplete_skipped"] == 2
    assert summary["signing"]["pmo_todos_created"] == 0

    with (report_dir / "exceptions.csv").open(encoding="utf-8-sig") as f:
        exc_rows = list(csv.DictReader(f))
    assert len(exc_rows) == 7

    with (report_dir / "rebind_pending.csv").open(encoding="utf-8-sig") as f:
        rebind_rows = list(csv.DictReader(f))
    assert [r["project_code"] for r in rebind_rows] == ["ZJ20261201798"]

    with (report_dir / "orphan_main_groups.csv").open(encoding="utf-8-sig") as f:
        orphan_rows = list(csv.DictReader(f))
    assert [r["project_code"] for r in orphan_rows] == ["ZJ20260101012"]

    with (report_dir / "incomplete_pricing.csv").open(encoding="utf-8-sig") as f:
        inc_rows = list(csv.DictReader(f))
    assert {r["project_code"] for r in inc_rows} == {"ZS20260101001", "YM20260101001"}

    # 2. Apply atomically
    admin = import_env["admin"]
    call_command(
        "import_feishu_historical_projects",
        snapshot_file=str(snapshot_file),
        report_dir=str(report_dir),
        apply=True,
        actor_user_id=admin.pk,
        idempotency_key="hist-import-test-001",
    )

    # Verify Customers, prefix conflict resolution, aliases, and sequence
    assert Customer.objects.count() == 8
    assert CustomerNumberSequence.objects.get(key="customer").customer_code_value == 8
    zj = Customer.objects.get(customer_name="字节")
    assert zj.requires_quotation_signing is True
    assert zj.project_prefix == "ZJ"
    assert Customer.objects.get(customer_name="阶跃").project_prefix == "JY"
    assert Customer.objects.get(customer_name="阶跃星晨").project_prefix is None
    assert Customer.objects.get(customer_name="上海逸目(项目）").project_prefix == "YM"
    assert Customer.objects.get(customer_name="上海逸目(报销）").project_prefix is None
    assert Customer.objects.get(customer_name="新睿赢").project_prefix is None
    assert Project.objects.get(project_code="ZS20260101001").customer.customer_name == "整数"
    assert (
        Project.objects.get(project_code="YM20260101001").customer.customer_name
        == "上海逸目(项目）"
    )

    # Verify projects, hierarchy, flattening, cross-customer subprojects, and cleaning
    assert Project.objects.count() == 15
    assert Project.objects.filter(project_origin="HISTORICAL_IMPORT").count() == 15
    assert Project.objects.filter(project_type="ORDINARY", parent__isnull=True).count() == 12
    assert Project.objects.filter(project_type="SUBPROJECT", parent__isnull=False).count() == 3

    main = Project.objects.get(project_code="ZJ20260101001")
    sub1 = Project.objects.get(project_code="ZJ20260630237")
    sub2 = Project.objects.get(project_code="ZJ20260630251")
    cross_sub = Project.objects.get(project_code="ZJ20261125138")
    mc_main = Project.objects.get(project_code="MC20260904381")
    ndb = Project.objects.get(project_code="ZJ20261013135")
    zs_proj = Project.objects.get(project_code="ZS20260101001")

    assert sub1.parent_id == main.pk
    assert sub2.parent_id == main.pk  # Flattened from 2-level nesting to root parent
    assert cross_sub.parent_id == mc_main.pk
    assert cross_sub.customer.customer_name == "字节"
    assert mc_main.customer.customer_name == "沐晨"

    assert main.management_document_url == "https://feishu.cn/sheets/abc123"
    assert main.mentor_pm_id == import_env["mentor_person"].pk
    assert main.deputy_pm_id == import_env["deputy_person"].pk
    assert set(
        ProjectRoleAssignment.objects.filter(project=main).values_list("role", "person_id")
    ) == {
        ("PA", import_env["pa_person"].pk),
        ("QA", import_env["qa_person"].pk),
    }

    assert ndb.status == "CLOSED"
    assert ndb.pm_id == import_env["resigned_pm"].pk
    assert ndb.management_document_url == ""
    assert ndb.confidentiality_level == ""
    assert zs_proj.ended_on is None  # ended_on < started_on cleared

    # Verify all remaining status mappings
    assert Project.objects.get(project_code="YM20260101001").status == "ENDED"
    assert Project.objects.get(project_code="JY20260101001").status == "PAUSED"
    assert Project.objects.get(project_code="XRY20260101001").status == "QUOTING"
    assert Project.objects.get(project_code="ZJ20260101009").status == "TRIAL"
    assert Project.objects.get(project_code="ZJ20260101010").status == "CANCELLED"
    assert Project.objects.get(project_code="ZJ20260101011").status == "VOIDED"

    # Verify ProjectSigning & ZERO PMO signing todos even after sync & reconcile!
    assert ProjectSigning.objects.count() == 15
    main_signing = ProjectSigning.objects.get(project=main)
    assert main_signing.required is True
    assert main_signing.state == "HISTORICAL"
    assert main_signing.aidp_project_id == "7500000000000001"
    assert main_signing.aidp_subproject_id == "7500000000000002"
    assert ProjectSigning.objects.get(project=mc_main).state == "NOT_REQUIRED"
    assert ProjectWorkItem.objects.filter(kind="PROJECT_SIGNING").count() == 0

    services.sync_project_signing_work(main)
    services.reconcile_project_signing(actor=admin, apply=True)
    assert ProjectWorkItem.objects.filter(kind="PROJECT_SIGNING").count() == 0

    # Verify ProjectQuote & ProjectQuoteEvent
    assert ProjectQuote.objects.count() == 4
    assert ProjectQuoteEvent.objects.count() == 4
    main_quote = ProjectQuote.objects.get(project=main)
    assert main_quote.source == "HISTORICAL_IMPORT"
    assert main_quote.status == "SUCCEEDED"
    assert main_quote.is_legacy is False
    assert main_quote.pricing_method == "计件"
    assert main_quote.unit_price == Decimal("16.600000")
    assert ProjectQuote.objects.get(project=sub1).unit_price == Decimal("85.000000")
    assert ProjectQuote.objects.get(project=cross_sub).pricing_method == "包天"

    # Verify Batch, StatusHistory, and Audit
    assert HistoricalProjectImportBatch.objects.count() == 1
    batch = HistoricalProjectImportBatch.objects.first()
    assert main.historical_import_metadata["batch_id"] == batch.pk
    assert set(main.historical_import_metadata.keys()) == {
        "batch_id",
        "row_key",
        "source_url",
        "source_label",
        "original_project_code",
    }
    assert ProjectStatusHistory.objects.count() == 15
    assert BusinessOperation.objects.filter(action="project.historical_imported").count() == 15
    assert (
        BusinessOperation.objects.filter(action="historical_project_import.confirmed").count() == 1
    )

    # 3. Idempotent replay with same idempotency_key must not create duplicates
    call_command(
        "import_feishu_historical_projects",
        snapshot_file=str(snapshot_file),
        apply=True,
        actor_user_id=admin.pk,
        idempotency_key="hist-import-test-001",
    )
    assert Project.objects.count() == 15
    assert Customer.objects.count() == 8
    assert ProjectQuote.objects.count() == 4

    # 4. Real HTTP API checks (admin/PM scopes, children, quotations, and amendment)
    admin_client = _auth_client(admin)
    pm1_client = _auth_client(import_env["pm1"])

    resp_list = admin_client.get("/api/v1/annotation-projects/projects", {"limit": 50})
    assert resp_list.status_code == 200, resp_list.content
    assert resp_list.json()["count"] == 15

    resp_main = admin_client.get(f"/api/v1/annotation-projects/projects/{main.pk}")
    assert resp_main.status_code == 200, resp_main.content
    main_body = resp_main.json()
    assert main_body["project_origin"] == "HISTORICAL_IMPORT"
    assert main_body["quotation_summary"]["pricing_method"] == "计件"
    assert Decimal(main_body["quotation_summary"]["unit_price"]) == Decimal("16.6")
    assert main_body["signing_summary"]["state"] == "HISTORICAL"
    assert main_body["signing_summary"]["aidp_project_id"] == "7500000000000001"

    resp_children = admin_client.get(f"/api/v1/annotation-projects/projects/{main.pk}/children")
    assert resp_children.status_code == 200, resp_children.content
    assert {item["project_code"] for item in resp_children.json()["items"]} == {
        "ZJ20260630237",
        "ZJ20260630251",
    }

    resp_sub = admin_client.get(f"/api/v1/annotation-projects/projects/{sub1.pk}")
    assert resp_sub.status_code == 200, resp_sub.content
    sub_body = resp_sub.json()
    assert sub_body["project_type"] == "SUBPROJECT"
    assert sub_body["project_origin"] == "HISTORICAL_IMPORT"
    assert sub_body["parent"]["project_id"] == main.pk
    assert sub_body["quotation_summary"]["pricing_method"] == "包时"

    # Quotation endpoints & active quote amendment preview
    resp_qlist = admin_client.get("/api/v1/annotation-projects/quotations")
    assert resp_qlist.status_code == 200, resp_qlist.content
    assert resp_qlist.json()["count"] == 4

    resp_qdetail = admin_client.get(f"/api/v1/annotation-projects/quotations/{main_quote.pk}")
    assert resp_qdetail.status_code == 200, resp_qdetail.content
    assert resp_qdetail.json()["source_type"] == "HISTORICAL_IMPORT"

    resp_qctx = admin_client.get(
        f"/api/v1/annotation-projects/projects/{sub1.pk}/quotation-context"
    )
    assert resp_qctx.status_code == 200, resp_qctx.content
    assert resp_qctx.json()["latest_quote"]["source_type"] == "HISTORICAL_IMPORT"

    preview = services.quotation_amendment_preview(
        admin,
        main.pk,
        {
            "version": main_quote.version,
            "pricing_method": "计件",
            "unit_price": "18.5",
            "project_plan": "",
            "theoretical_output": "",
            "profit_file_id": None,
            "profit_url": "",
            "reason": "客户调价",
            "history": [],
        },
    )
    assert preview["after"]["unit_price"] == "18.500000"

    # PM1 sees only own projects (12), not PM2's 2 subprojects or resigned PM's 1 project
    resp_pm1 = pm1_client.get("/api/v1/annotation-projects/projects", {"limit": 50})
    assert resp_pm1.status_code == 200, resp_pm1.content
    assert resp_pm1.json()["count"] == 12
    assert pm1_client.get(f"/api/v1/annotation-projects/projects/{sub1.pk}").status_code == 404


def test_historical_import_rejects_same_key_with_changed_snapshot(import_env, tmp_path):
    admin = import_env["admin"]
    snap = import_env["snapshot"]
    plan1 = build_import_plan(snap)
    from modules.annotation.use_cases.feishu_historical_import import apply_import_plan

    apply_import_plan(plan1, actor=admin, idempotency_key="same-key")

    mutated = json.loads(json.dumps(snap))
    mutated["projects"][0]["fields"]["备注"] = "修改后的备注"
    plan2 = build_import_plan(mutated)
    with pytest.raises(ValueError, match="different fingerprint"):
        apply_import_plan(plan2, actor=admin, idempotency_key="same-key")


def test_historical_import_requires_active_actor(import_env):
    inactive = get_user_model().objects.create_user(username="inactive-op", is_active=False)
    plan = build_import_plan(import_env["snapshot"])
    from modules.annotation.use_cases.feishu_historical_import import apply_import_plan

    with pytest.raises(ValueError, match="active IAM user"):
        apply_import_plan(plan, actor=inactive, idempotency_key="k1")
