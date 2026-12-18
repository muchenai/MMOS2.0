"""MMOS 2.16.0 薪资体系一期 · 闭环二（补贴资格台账与稳岗累计出勤引擎）全链路自动化测试。"""

from __future__ import annotations

import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from ninja.errors import HttpError
from openpyxl import Workbook

from modules.annotation.use_cases.notification_center import (
    notification_center_list,
    notification_center_read,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import Candidate, EmploymentAssignment, Person
from modules.iam.models import (
    AuthorizationBinding,
    BusinessPermissionCutover,
    RoleProfile,
    UserPersonLink,
)
from modules.iam.services import business_permissions_enabled
from modules.integration.models import (
    FeishuPersonMapping,
    FeishuPersonnelSourceSnapshot,
    FeishuTenant,
)
from modules.organization.models import Organization, Position, WorkLocation
from modules.payroll import services as payroll_services
from modules.payroll.cli import (
    SPECS_BY_ID,
    cli_read,
    cli_upload_command_with_reference,
    cli_upload_result_from_reference,
    cli_write,
    cli_write_result,
)
from modules.payroll.models import (
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollEntity,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollReferralBonusRecord,
    PayrollRetentionMonthlyLog,
    PayrollRetentionTenure,
    PayrollSensitiveAuditLog,
    PayrollSpecialSubsidyRecord,
    PayrollSubsidyAnomaly,
    PayrollSubsidyNotice,
    TrainingSubsidyPayable,
)
from modules.payroll.use_cases.payroll_identity import save_person_identity
from modules.payroll.use_cases.training_subsidy import record_training_subsidy

pytestmark = pytest.mark.django_db


def _make_xlsx(headers: list[str], rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _setup_company_and_actors():
    User = get_user_model()
    company, _ = Organization.objects.get_or_create(
        organization_code="MC-LOOP2-CO",
        defaults={
            "organization_name": "沐晨测试总公司",
            "organization_type": "COMPANY",
            "status": "ACTIVE",
        },
    )
    dept, _ = Organization.objects.get_or_create(
        organization_code="MC-LOOP2-DEPT",
        defaults={
            "organization_name": "标注交付部",
            "organization_type": "DEPARTMENT",
            "company": company,
            "parent": company,
            "status": "ACTIVE",
        },
    )
    entity, _ = PayrollEntity.objects.get_or_create(
        code="MUCHEN",
        defaults={"name": "沐晨", "taxpayer_id": "91500000MUCHEN001", "is_enabled": True},
    )
    admin = User.objects.create_user(username="loop2_admin", password="x", is_superuser=True)
    plain_hr = User.objects.create_user(username="loop2_plain_hr", password="x", is_superuser=False)
    pm_user = User.objects.create_user(username="loop2_pm", password="x", is_superuser=False)
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    assert business_permissions_enabled() is True
    return company, dept, entity, admin, plain_hr, pm_user


def _build_feishu_special_transport(instances_by_code: dict[str, dict]):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "t-loop2-token"})
        if "/approval/v4/instances?" in url or url.endswith("/approval/v4/instances"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "instance_code_list": list(instances_by_code.keys()),
                        "has_more": False,
                        "page_token": "",
                    },
                },
            )
        for code, payload in instances_by_code.items():
            if f"/approval/v4/instances/{code}" in url:
                return httpx.Response(200, json={"code": 0, "data": payload})
        return httpx.Response(404, json={"code": 404})

    return httpx.MockTransport(handler)


def test_loop2_permissions_and_dirty_null_people_safety():
    company, dept, _entity, admin, plain_hr, pm_user = _setup_company_and_actors()

    # 普通无薪资授权人事与 PM 访问全部闭环二接口均被 403 拒绝
    for unauthorized in (plain_hr, pm_user):
        with pytest.raises(PermissionDenied):
            payroll_services.subsidy_ledgers_overview(unauthorized, month="2026-11")
        with pytest.raises(PermissionDenied):
            payroll_services.list_special_subsidies(unauthorized, month="2026-11")
        with pytest.raises(PermissionDenied):
            payroll_services.list_referral_bonuses(unauthorized, month="2026-11")
        with pytest.raises(PermissionDenied):
            payroll_services.list_subsidy_eligibility(unauthorized, month="2026-11")
        with pytest.raises(PermissionDenied):
            payroll_services.list_retention_tenures(unauthorized, month="2026-11")
        with pytest.raises(PermissionDenied):
            payroll_services.list_training_subsidies_readonly(unauthorized, month="2026-11")

    # 构造含 NULL 字段的真实脏数据 Person（employment_status=None, employee_no=None）
    Person.objects.create(
        employee_no=None,
        name="脏数据测试员",
        person_type="INTERNAL",
        company=company,
        organization=dept,
        employment_type="INTERN",
        employment_status=None,
        work_location="",
    )

    ov = payroll_services.subsidy_ledgers_overview(admin, month="2026-11")
    assert ov["month"] == "2026-11"
    assert ov["can_manage"] is True
    assert ov["internship_monthly_standard"] == "200.00"
    assert ov["commute_monthly_standard"] == "500.00"
    assert ov["retention_threshold_days"] == "50"
    elig = payroll_services.list_subsidy_eligibility(admin, month="2026-11")
    assert elig["month"] == "2026-11"


def test_loop2_special_subsidy_sync_multibeneficiary_discontinued_reverted_and_recurring(settings):
    company, dept, _entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    settings.FEISHU_SPECIAL_SUBSIDY_APPROVAL_CODES = ["21CE312F-EE90-4F32-9304-477E56D121E8"]
    settings.FEISHU_APPROVAL_APP_PROFILE = "legacy"
    settings.FEISHU_CLIENT_ID = "cli_loop2_test"
    settings.FEISHU_CLIENT_SECRET = "sec_loop2_test"

    tenant = FeishuTenant.objects.create(tenant_key="tenant_loop2", name="沐晨租户")
    p1 = Person.objects.create(
        employee_no="MCE00020001",
        name="张三",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    p2 = Person.objects.create(
        employee_no="MCE00020002",
        name="李四",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    p_left = Person.objects.create(
        employee_no="MCE00020003",
        name="离职王五",
        company=company,
        organization=dept,
        employment_status="LEFT",
    )
    FeishuPersonMapping.objects.create(
        app_id="cli_loop2_test",
        tenant=tenant,
        person=p1,
        open_id="ou_person_1",
        employee_no_snapshot="MCE00020001",
    )
    FeishuPersonMapping.objects.create(
        app_id="cli_loop2_test",
        tenant=tenant,
        person=p2,
        open_id="ou_person_2",
        employee_no_snapshot="MCE00020002",
    )
    FeishuPersonMapping.objects.create(
        app_id="cli_loop2_test",
        tenant=tenant,
        person=p_left,
        open_id="ou_person_left",
        employee_no_snapshot="MCE00020003",
    )

    end_ms = int(datetime(2026, 11, 10, 10, 0, tzinfo=UTC).timestamp() * 1000)

    # 1. 多行明细 + multi contact open_id 列表 + MCE 文本兜底 + 周期性补贴（2026-11 至 2026-12）
    inst_recurring = {
        "instance_code": "INST_RECUR_01",
        "approval_code": "21CE312F-EE90-4F32-9304-477E56D121E8",
        "serial_number": "202611100001",
        "status": "APPROVED",
        "reverted": False,
        "open_id": "ou_initiator",
        "end_time": str(end_ms),
        "form": json.dumps(
            [
                {"id": "w1", "type": "textarea", "name": "申请理由", "value": "兼任组织建设补贴"},
                {
                    "id": "w2",
                    "type": "radioV2",
                    "name": "申请类型",
                    "value": {"text": "其他组织共建或兼任补贴"},
                },
                {
                    "id": "w3",
                    "type": "radioV2",
                    "name": "补贴/奖金类型",
                    "value": {"text": "周期性（每月）"},
                },
                {
                    "id": "w4",
                    "type": "fieldList",
                    "name": "明细信息（工作号填补贴受益人）",
                    "value": [
                        [
                            {
                                "id": "c1",
                                "type": "contact",
                                "name": "工作号",
                                "value": ["ou_person_1", "ou_person_2"],
                            },
                            {"id": "c2", "type": "amount", "name": "补贴金额", "value": "600"},
                            {"id": "c3", "type": "textarea", "name": "备注", "value": "组织共建"},
                        ],
                        [
                            {
                                "id": "c1",
                                "type": "contact",
                                "name": "工作号",
                                "value": "MCE00020003",
                            },
                            {"id": "c2", "type": "amount", "name": "补贴金额", "value": "400"},
                            {
                                "id": "c3",
                                "type": "textarea",
                                "name": "备注",
                                "value": "离职员工验证止付",
                            },
                        ],
                    ],
                },
                {
                    "id": "w5",
                    "type": "date",
                    "name": "首期补贴的发放月份（每月15日）",
                    "value": "2026-11-15",
                },
                {"id": "w6", "type": "date", "name": "预计最后一期发放时间", "value": "2026-12-15"},
                {
                    "id": "w7",
                    "type": "attachmentV2",
                    "name": "补充附件/截图",
                    "value": ["https://internal-api-drive-stream.feishu.cn/a.png"],
                    "ext": "'证据截图.png'",
                },
            ],
            ensure_ascii=False,
        ),
    }
    # 2. 历史停发类型：PMO方案入库奖 → 必须显式排除留痕
    inst_pmo_discontinued = {
        "instance_code": "INST_PMO_OLD_02",
        "approval_code": "21CE312F-EE90-4F32-9304-477E56D121E8",
        "serial_number": "202611100002",
        "status": "APPROVED",
        "reverted": False,
        "open_id": "ou_initiator",
        "end_time": str(end_ms),
        "form": json.dumps(
            [
                {"id": "w1", "type": "textarea", "name": "申请理由", "value": "历史旧单"},
                {"id": "w2", "type": "radioV2", "name": "申请类型", "value": "PMO方案入库奖"},
                {
                    "id": "w3",
                    "type": "radioV2",
                    "name": "补贴/奖金类型",
                    "value": "一次性奖金/补贴",
                },
                {
                    "id": "w4",
                    "type": "fieldList",
                    "name": "明细信息（工作号填补贴受益人）",
                    "value": [
                        [
                            {
                                "id": "c1",
                                "type": "contact",
                                "name": "工作号",
                                "value": ["ou_person_1"],
                            },
                            {"id": "c2", "type": "amount", "name": "补贴金额", "value": "1000"},
                            {"id": "c3", "type": "textarea", "name": "备注", "value": "旧奖金"},
                        ]
                    ],
                },
                {
                    "id": "w5",
                    "type": "date",
                    "name": "首期补贴的发放月份（每月15日）",
                    "value": "2026-11-15",
                },
            ],
            ensure_ascii=False,
        ),
    }
    # 3. 已撤销审批（reverted=True）→ 必须排除失效
    inst_reverted = {
        "instance_code": "INST_REVERT_03",
        "approval_code": "21CE312F-EE90-4F32-9304-477E56D121E8",
        "serial_number": "202611100003",
        "status": "APPROVED",
        "reverted": True,
        "open_id": "ou_initiator",
        "end_time": str(end_ms),
        "form": json.dumps(
            [
                {"id": "w1", "type": "textarea", "name": "申请理由", "value": "撤销出差补贴"},
                {"id": "w2", "type": "radioV2", "name": "申请类型", "value": "出差补贴"},
                {
                    "id": "w3",
                    "type": "radioV2",
                    "name": "补贴/奖金类型",
                    "value": "一次性奖金/补贴",
                },
                {
                    "id": "w4",
                    "type": "fieldList",
                    "name": "明细信息（工作号填补贴受益人）",
                    "value": [
                        [
                            {
                                "id": "c1",
                                "type": "contact",
                                "name": "工作号",
                                "value": ["ou_person_1"],
                            },
                            {"id": "c2", "type": "amount", "name": "补贴金额", "value": "300"},
                            {"id": "c3", "type": "textarea", "name": "备注", "value": ""},
                        ]
                    ],
                },
                {
                    "id": "w5",
                    "type": "date",
                    "name": "首期补贴的发放月份（每月15日）",
                    "value": "2026-11-15",
                },
            ],
            ensure_ascii=False,
        ),
    }

    transport = _build_feishu_special_transport(
        {
            "INST_RECUR_01": inst_recurring,
            "INST_PMO_OLD_02": inst_pmo_discontinued,
            "INST_REVERT_03": inst_reverted,
        }
    )
    sync_out = payroll_services.sync_special_subsidy_approvals(
        admin,
        start_date="2026-11-01",
        end_date="2026-11-15",
        month="2026-11",
        transport=transport,
    )
    assert sync_out["fetched_instances"] == 3
    assert sync_out["synced_rows"] == 5  # 2 (multi contact) + 1 (MCE left) + 1 (PMO) + 1 (reverted)
    assert sync_out["excluded_discontinued_rows"] == 1
    assert sync_out["reverted_rows"] == 1

    # 2026-11 视图：张三、李四 2 条有效（共 1200.00）；离职王五自动止付；PMO 排除；撤销失效
    nov_list = payroll_services.list_special_subsidies(admin, month="2026-11")
    assert nov_list["active_count"] == 2
    assert nov_list["active_amount"] == "1200.00"
    assert nov_list["excluded_count"] == 2
    by_key = {(r["instance_code"], r["employee_no"]): r for r in nov_list["items"]}
    assert by_key[("INST_RECUR_01", "MCE00020001")]["status"] == "ACTIVE"
    assert by_key[("INST_RECUR_01", "MCE00020002")]["status"] == "ACTIVE"
    assert by_key[("INST_RECUR_01", "MCE00020003")]["status"] == "RESIGNED_STOPPED"
    assert by_key[("INST_PMO_OLD_02", "MCE00020001")]["status"] == "EXCLUDED_DISCONTINUED"
    assert "已停发类型" in by_key[("INST_PMO_OLD_02", "MCE00020001")]["status_note"]
    assert by_key[("INST_REVERT_03", "MCE00020001")]["status"] == "REVERTED_VOID"

    # 周期性补贴确认本月暂不领取
    p1_rec_id = by_key[("INST_RECUR_01", "MCE00020001")]["id"]
    chk = payroll_services.confirm_special_subsidy_monthly_check(
        admin,
        record_id=p1_rec_id,
        month="2026-11",
        eligible_to_receive=False,
        note="11月休假暂停发放",
    )
    assert chk["month_eligible_to_receive"] is False
    nov_after_skip = payroll_services.list_special_subsidies(admin, month="2026-11")
    assert nov_after_skip["active_count"] == 1
    assert nov_after_skip["active_amount"] == "600.00"

    # 2027-01 视图（超过最后一期 2026-12）→ 自动到期止付
    jan_list = payroll_services.list_special_subsidies(admin, month="2027-01")
    assert jan_list["active_count"] == 0
    jan_by_key = {(r["instance_code"], r["employee_no"]): r for r in jan_list["items"]}
    assert jan_by_key[("INST_RECUR_01", "MCE00020001")]["status"] == "EXPIRED_STOPPED"


def test_loop2_referral_bonus_import_dedup_blocking_and_corrupt_file(settings):
    company, dept, _entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    from cryptography.fernet import Fernet

    key = Fernet.generate_key().decode()
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"v1": key}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "k" * 40

    p1 = Person.objects.create(
        employee_no="MCE00020101",
        name="内推达人",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    save_person_identity(person_id=p1.person_id, id_number="500101199901011234", actor=admin)

    # 1. 损坏的 .xlsx → 返回 422
    with pytest.raises(HttpError) as exc_info:
        payroll_services.import_referral_bonuses_file(
            admin, month="2026-11", filename="broken.xlsx", raw_bytes=b"not-a-zip-file"
        )
    assert exc_info.value.status_code == 422

    # 2. 含异常行（1 行正确 + 1 行工号不存在）→ 整批阻断，0 条落库
    bad_xlsx = _make_xlsx(
        ["员工编号", "姓名", "身份证号", "内推奖励", "被推荐人"],
        [
            ["MCE00020101", "内推达人", "500101199901011234", "500", "候选人A"],
            ["MCE99999999", "不存在", "", "300", "候选人B"],
        ],
    )
    blocked = payroll_services.import_referral_bonuses_file(
        admin, month="2026-11", filename="bad.xlsx", raw_bytes=bad_xlsx
    )
    assert blocked["status"] == "BLOCKED_ERRORS"
    assert blocked["error_count"] == 1
    assert blocked["imported_count"] == 0
    assert PayrollReferralBonusRecord.objects.count() == 0

    # 3. 合法文件（仅凭文本身份证号匹配也支持）导入 + 重复上传幂等防重
    good_xlsx = _make_xlsx(
        ["员工编号", "姓名", "身份证号", "内推奖励", "被推荐人"],
        [
            ["", "内推达人", "500101199901011234", "800.00", "新员工甲"],
        ],
    )
    ok1 = payroll_services.import_referral_bonuses_file(
        admin, month="2026-11", filename="good.xlsx", raw_bytes=good_xlsx
    )
    assert ok1["status"] == "SUCCEEDED"
    assert ok1["imported_count"] == 1
    assert ok1["skipped_duplicate_count"] == 0

    ok2 = payroll_services.import_referral_bonuses_file(
        admin, month="2026-11", filename="good.xlsx", raw_bytes=good_xlsx
    )
    assert ok2["imported_count"] == 0
    assert ok2["skipped_duplicate_count"] == 1
    assert PayrollReferralBonusRecord.objects.count() == 1
    assert PayrollSpecialSubsidyRecord.objects.count() == 0  # 与专项补贴 AK 彻底隔离


def test_loop2_internship_and_minor_language_commute_and_notification_push():
    company, dept, _entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    User = get_user_model()

    # 配置目标角色「人事运营与薪酬部负责人」成员
    hr_lead_user = User.objects.create_user(username="hr_payroll_lead", password="x")
    hr_lead_person = Person.objects.create(
        employee_no="MCE00020200",
        name="薪酬负责人",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    UserPersonLink.objects.create(user=hr_lead_user, person=hr_lead_person, created_by=admin)
    grp = Group.objects.create(name="人事运营与薪酬部负责人")
    role = RoleProfile.objects.create(group=grp, is_active=True)
    AuthorizationBinding.objects.create(
        role=role, target_type="person", person=hr_lead_person, is_active=True
    )

    import uuid

    loc_offline, _ = WorkLocation.objects.get_or_create(
        name="渝-金山中心",
        defaults={
            "code": "LOC-OFFLINE",
            "status": "IN_USE",
            "validity_mode": "ALWAYS_ENABLED",
            "creation_key": uuid.uuid4(),
            "created_by": admin,
        },
    )
    loc_online, _ = WorkLocation.objects.get_or_create(
        name="线上",
        defaults={
            "code": "LOC-ONLINE",
            "status": "IN_USE",
            "validity_mode": "ALWAYS_ENABLED",
            "creation_key": uuid.uuid4(),
            "created_by": admin,
        },
    )

    pos_minor_offline = Position.objects.create(
        position_code="POS-MINOR-OFF",
        position_name="小语种实习生（线下）",
        company=company,
        organization=dept,
        status="ACTIVE",
    )
    pos_normal_offline = Position.objects.create(
        position_code="POS-NORM-OFF",
        position_name="标注实习生（线下）",
        company=company,
        organization=dept,
        status="ACTIVE",
    )

    # 1. 见习在职人员 + 见习离职人员
    p_intern_active = Person.objects.create(
        employee_no="MCE00020201",
        name="见习在职",
        company=company,
        organization=dept,
        position=pos_normal_offline,
        work_location_ref=loc_offline,
        employment_type="INTERN",
        employment_status="EMPLOYED",
    )
    p_intern_left = Person.objects.create(
        employee_no="MCE00020202",
        name="见习已离职",
        company=company,
        organization=dept,
        position=pos_normal_offline,
        work_location_ref=loc_offline,
        employment_type="INTERN",
        employment_status="LEFT",
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p_intern_active,
        employee_no_snapshot="MCE00020201",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        snapshot={"雇主责任险": "见习人员"},
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p_intern_left,
        employee_no_snapshot="MCE00020202",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        snapshot={"雇主责任险": "见习人员"},
    )

    # 2. 线下小语种实习生（合规纳入 AL）+ 地点矛盾（标红）+ 普通线下实习生（绝不纳入）
    p_minor_ok = Person.objects.create(
        employee_no="MCE00020203",
        name="日语线下实习生",
        company=company,
        organization=dept,
        position=pos_minor_offline,
        work_location_ref=loc_offline,
        employment_type="INTERN",
        employment_status="EMPLOYED",
    )
    p_minor_conflict = Person.objects.create(
        employee_no="MCE00020204",
        name="韩语地点矛盾实习生",
        company=company,
        organization=dept,
        position=pos_minor_offline,
        work_location_ref=loc_online,
        employment_type="INTERN",
        employment_status="EMPLOYED",
    )

    # 2026-11：只读 GET 不写库；见习 1 有效/1 离职；小语种 1 有效；矛盾 1 条
    assert PayrollSubsidyAnomaly.objects.count() == 0
    elig = payroll_services.list_subsidy_eligibility(admin, month="2026-11")
    assert PayrollSubsidyAnomaly.objects.count() == 0
    assert elig["internship_eligible_count"] == 1
    assert elig["internship_excluded_count"] == 1
    assert any("见习人员不买雇主责任险" in r["note"] for r in elig["internship_items"])
    assert elig["commute_eligible_count"] == 1
    assert elig["commute_items"][0]["person_id"] == p_minor_ok.person_id
    assert elig["commute_items"][0]["monthly_standard"] == "500.00"
    assert elig["open_anomaly_count"] == 1
    assert elig["anomalies"][0]["person_id"] == p_minor_conflict.person_id
    assert elig["anomalies"][0]["anomaly_kind"] == "COMMUTE_LOCATION_CONFLICT"

    # 2027-01：见习超过默认有效期 2026-12 自动止付
    elig_expired = payroll_services.list_subsidy_eligibility(admin, month="2027-01")
    assert elig_expired["internship_eligible_count"] == 0
    assert elig_expired["internship_excluded_count"] == 2

    # 一键推送矛盾异常 → 落库并真实送达站内通知中心，收件人可读可标已读
    push = payroll_services.push_subsidy_anomalies(admin, month="2026-11")
    assert push["status"] == "SENT"
    assert push["recipient_count"] == 1
    assert (
        PayrollSubsidyAnomaly.objects.filter(month=date(2026, 11, 1), is_resolved=False).count()
        == 1
    )
    assert (
        PayrollSubsidyNotice.objects.filter(recipient=hr_lead_user, read_at__isnull=True).count()
        == 1
    )

    nc = notification_center_list(hr_lead_user, category="operating")
    sub_notices = [it for it in nc["items"] if it["kind"] == "payroll_subsidy_push"]
    assert len(sub_notices) == 1
    assert "/payroll/subsidies?month=2026-11&tab=eligibility" in sub_notices[0]["target_url"]
    notification_center_read(hr_lead_user, sub_notices[0]["id"])
    assert (
        PayrollSubsidyNotice.objects.filter(recipient=hr_lead_user, read_at__isnull=True).count()
        == 0
    )

    # 人工标记已落库的异常为已核正
    persisted_anomaly = PayrollSubsidyAnomaly.objects.get(
        month=date(2026, 11, 1), person=p_minor_conflict
    )
    resolved = payroll_services.resolve_subsidy_anomaly(
        admin, anomaly_id=persisted_anomaly.pk, resolution_note="已走地点变更审批核正"
    )
    assert resolved["is_resolved"] is True


def test_retention_opening_corrections_revoke_restore_and_delay_profile_eligibility():
    company, dept, entity, admin, _, _ = _setup_company_and_actors()
    person = Person.objects.create(
        employee_no="MCE00020303",
        name="期初更正实习生",
        company=company,
        organization=dept,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 7, 1),
    )
    payroll_services.create_payroll_profile(
        admin,
        person_id=person.pk,
        payroll_entity_id=entity.pk,
        salary_line="PROJECT",
        p_amount=Decimal("100.00"),
        p_unit="DAILY",
        effective_from=person.hire_date,
    )
    profile = PayrollPersonProfile.objects.get(person=person)

    def import_opening(days):
        batch = payroll_services.import_retention_opening_days(
            admin,
            cutoff_month="2026-11",
            filename="opening.xlsx",
            raw_bytes=_make_xlsx(["员工编号", "期初累计出勤天数"], [[person.employee_no, days]]),
        )
        assert batch["status"] == "SUCCEEDED"
        profile.refresh_from_db()
        return PayrollRetentionTenure.objects.get(person=person, is_current=True)

    tenure = import_opening(50)
    assert tenure.effective_month == profile.retention_subsidy_effective_month == date(2026, 12, 1)
    assert profile.retention_subsidy_active

    corrected = import_opening(40)
    assert corrected.pk == tenure.pk
    assert corrected.status == PayrollRetentionTenure.Status.ACCUMULATING
    assert corrected.qualified_month is None
    assert corrected.effective_month is None
    assert corrected.synced_to_profile_at is None
    assert not profile.retention_subsidy_active
    assert profile.retention_subsidy_effective_month is None
    assert profile.retention_subsidy_cancelled_month is None
    audit = PayrollSensitiveAuditLog.objects.filter(
        person=person, action="payroll_profile.retention_subsidy_updated"
    ).latest("pk")
    assert audit.detail_json["active"] is False
    assert audit.detail_json["effective_month"] is None
    revoked_version = profile.version
    import_opening(40)
    assert profile.version == revoked_version

    restored = import_opening(50)
    assert restored.synced_to_profile_at is not None
    assert profile.retention_subsidy_active
    assert profile.retention_subsidy_effective_month == date(2026, 12, 1)

    # 12 月上调门槛不影响 11 月的真实达标。更正期初后按 12 月门槛重新达标。
    policy = payroll_services.get_subsidy_policy(admin, "RETENTION_SUBSIDY")
    payroll_services.update_subsidy_policy(
        admin,
        policy_key="RETENTION_SUBSIDY",
        monthly_amount="500.00",
        threshold_days="60",
        effective_from_month="2026-12",
        reason="12 月调整门槛",
        expected_version=policy["version"],
    )
    cycle = PayrollAttendanceCycle.objects.create(
        month=date(2026, 12, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cycle,
        person=person,
        employee_no=person.employee_no,
        person_name=person.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("20.0000"),
    )
    payroll_services.sync_retention_month(admin, month="2026-12")
    profile.refresh_from_db()
    assert profile.retention_subsidy_effective_month == date(2026, 12, 1)
    delayed = import_opening(40)
    assert delayed.qualified_month == date(2026, 12, 1)
    assert delayed.effective_month == date(2027, 1, 1)
    assert profile.retention_subsidy_active
    assert profile.retention_subsidy_effective_month == delayed.effective_month


def test_loop2_retention_50_days_next_month_profile_sync_conversion_and_resign_reset():
    company, dept, entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    import uuid

    loc_online, _ = WorkLocation.objects.get_or_create(
        name="线上",
        defaults={
            "code": "LOC-ONLINE-RET",
            "status": "IN_USE",
            "validity_mode": "ALWAYS_ENABLED",
            "creation_key": uuid.uuid4(),
            "created_by": admin,
        },
    )
    pos_intern = Position.objects.create(
        position_code="POS-AI-ONLINE",
        position_name="AI标注实习生（线上）",
        company=company,
        organization=dept,
        status="ACTIVE",
    )
    EmploymentAssignment.objects.all()

    p_intern = Person.objects.create(
        employee_no="MCE00020301",
        name="稳岗测试实习生",
        company=company,
        organization=dept,
        position=pos_intern,
        work_location_ref=loc_online,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 7, 1),
    )
    # 建闭环一个人薪资档案（日薪 100 元/天）
    profile = PayrollPersonProfile.objects.create(
        person=p_intern,
        payroll_entity=entity,
        salary_line=PayrollPersonProfile.SalaryLine.PROJECT,
        tax_type=PayrollPersonProfile.TaxType.INTERN_STIPEND,
        retention_subsidy_active=False,
        retention_subsidy_amount=Decimal("500.00"),
    )
    PayrollProfileVersion.objects.create(
        profile=profile,
        version_no=1,
        effective_from=date(2026, 7, 1),
        change_type=PayrollProfileVersion.ChangeType.INITIAL,
        status=PayrollProfileVersion.Status.EFFECTIVE,
        payroll_entity=entity,
        payroll_entity_name_snapshot="沐晨",
        salary_line=PayrollPersonProfile.SalaryLine.PROJECT,
        p_amount=Decimal("100.00"),
        p_unit=PayrollProfileVersion.PayUnit.DAILY,
    )

    # 1. 导入截至 2026-09 期初累计 35 天
    open_xlsx = _make_xlsx(
        ["员工编号", "姓名", "期初累计出勤天数", "备注"],
        [["MCE00020301", "稳岗测试实习生", "35", "上线前期初累计"]],
    )
    open_batch = payroll_services.import_retention_opening_days(
        admin, cutoff_month="2026-09", filename="opening.xlsx", raw_bytes=open_xlsx
    )
    assert open_batch["status"] == "SUCCEEDED"
    assert open_batch["imported_count"] == 1

    # 2. 未封口月份尝试累加 → 409 拦截
    with pytest.raises(HttpError) as exc_unsealed:
        payroll_services.sync_retention_month(admin, month="2026-10")
    assert exc_unsealed.value.status_code == 409

    # 3. 构造闭环三 2026-10 已封口融合底表：总出勤（含加班）18 天 → 累计 35 + 18 = 53 天
    c_oct = PayrollAttendanceCycle.objects.create(
        month=date(2026, 10, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=c_oct,
        person=p_intern,
        employee_no="MCE00020301",
        person_name="稳岗测试实习生",
        salary_line=PayrollAttendanceFusionRow.SalaryLineMode.PROJECT,
        project_attendance_days=Decimal("18.000"),
        total_attendance_days=Decimal("18.0000"),
    )

    sync_oct = payroll_services.sync_retention_month(admin, month="2026-10")
    assert sync_oct["newly_qualified_count"] == 1
    assert sync_oct["synced_to_profile_count"] == 1

    # 幂等重跑 2026-10 不得重复累加（仍是 53 天，不是 71 天）
    payroll_services.sync_retention_month(admin, month="2026-10")
    tenure = PayrollRetentionTenure.objects.get(person=p_intern, is_current=True)
    assert tenure.cumulative_days == Decimal("53.0000")
    assert tenure.qualified_month == date(2026, 10, 1)
    assert tenure.effective_month == date(2026, 11, 1)

    # 闭环一档案已自动写入：自 2026-11-01 起生效（10 月不享受！）
    profile.refresh_from_db()
    assert profile.retention_subsidy_active is True
    assert profile.retention_subsidy_amount == Decimal("500.00")
    assert profile.retention_subsidy_effective_month == date(2026, 11, 1)

    # 查询 2026-10：当月不享受；查询 2026-11：当月具备发放资格
    oct_list = payroll_services.list_retention_tenures(admin, month="2026-10")
    assert oct_list["items"][0]["payout_eligible_for_month"] is False
    nov_list = payroll_services.list_retention_tenures(admin, month="2026-11")
    assert nov_list["items"][0]["payout_eligible_for_month"] is True

    # 导出 2026-11 稳岗达标资格清单（写薪资审计 + SHA256，不写 CSV 明文到公共 BusinessOperation）
    exp = payroll_services.export_retention_qualified_csv(admin, month="2026-11")
    assert exp["row_count"] == 1
    assert "MCE00020301" in exp["content_csv"]
    assert "EMPLOYED" not in exp["content_csv"]
    assert PayrollSensitiveAuditLog.objects.filter(
        pk=exp["audit_log_id"], export_sha256=exp["export_sha256"]
    ).exists()
    pub_op = BusinessOperation.objects.filter(action="payroll_retention.qualified_exported").latest(
        "id"
    )
    assert "content_csv" not in json.dumps(pub_op.after)

    # 4. 2026-12 月中办理「实习留任转全职」→ 转全职当月即取消稳岗并同步闭环一档案
    PayrollProfileVersion.objects.create(
        profile=profile,
        version_no=2,
        effective_from=date(2026, 12, 15),
        change_type=PayrollProfileVersion.ChangeType.INTERN_RETENTION,
        status=PayrollProfileVersion.Status.EFFECTIVE,
        payroll_entity=entity,
        payroll_entity_name_snapshot="沐晨",
        salary_line=PayrollPersonProfile.SalaryLine.PROJECT,
        p_amount=Decimal("6000.00"),
        p_unit=PayrollProfileVersion.PayUnit.MONTHLY,
    )
    c_dec = PayrollAttendanceCycle.objects.create(
        month=date(2026, 12, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=c_dec,
        person=p_intern,
        employee_no="MCE00020301",
        person_name="稳岗测试实习生",
        salary_line=PayrollAttendanceFusionRow.SalaryLineMode.PROJECT,
        total_attendance_days=Decimal("20.0000"),
    )
    sync_dec = payroll_services.sync_retention_month(admin, month="2026-12")
    assert sync_dec["cancelled_conversion_count"] == 1
    tenure.refresh_from_db()
    assert tenure.status == PayrollRetentionTenure.Status.CANCELLED_CONVERSION
    assert tenure.terminated_month == date(2026, 12, 1)
    profile.refresh_from_db()
    assert profile.retention_subsidy_active is False
    assert profile.retention_subsidy_effective_month == date(2026, 11, 1)
    assert profile.retention_subsidy_cancelled_month == date(2026, 12, 1)

    # 5. 另一名实习生离职清零 + 再次入职从 0 重新累计（不得继承离职前出勤）
    p_rehire = Person.objects.create(
        employee_no="MCE00020302",
        name="离职再入职实习生",
        company=company,
        organization=dept,
        position=pos_intern,
        work_location_ref=loc_online,
        employment_type="INTERN",
        employment_status="EMPLOYED",
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=c_oct,
        person=p_rehire,
        employee_no="MCE00020302",
        person_name="离职再入职实习生",
        salary_line=PayrollAttendanceFusionRow.SalaryLineMode.PROJECT,
        total_attendance_days=Decimal("22.0000"),
    )
    payroll_services.sync_retention_month(admin, month="2026-10")
    t1 = PayrollRetentionTenure.objects.get(person=p_rehire, tenure_seq=1)
    assert t1.cumulative_days == Decimal("22.0000")

    # 2026-12 离职 → 归档清零
    p_rehire.employment_status = "LEFT"
    p_rehire.save(update_fields=["employment_status"])
    res_left = payroll_services.sync_retention_month(admin, month="2026-12")
    assert res_left["resigned_reset_count"] == 1
    t1.refresh_from_db()
    assert t1.status == PayrollRetentionTenure.Status.RESIGNED_RESET
    assert t1.is_current is False

    # 2027-01 再次入职并出勤 10 天 → 建第 2 段任职，累计 = 10 天（绝非 32 天！）
    p_rehire.employment_status = "EMPLOYED"
    p_rehire.hire_date = date(2027, 1, 5)
    p_rehire.save(update_fields=["employment_status", "hire_date"])
    c_jan = PayrollAttendanceCycle.objects.create(
        month=date(2027, 1, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=c_jan,
        person=p_rehire,
        employee_no="MCE00020302",
        person_name="离职再入职实习生",
        salary_line=PayrollAttendanceFusionRow.SalaryLineMode.PROJECT,
        total_attendance_days=Decimal("10.0000"),
    )
    res_rehire = payroll_services.sync_retention_month(admin, month="2027-01")
    assert res_rehire["rehire_new_tenure_count"] == 1
    detail = payroll_services.retention_person_detail(admin, person_id=p_rehire.person_id)
    assert len(detail["tenures"]) == 2
    assert detail["tenures"][0]["tenure_seq"] == 2
    assert detail["tenures"][0]["cumulative_days"] == "10"
    assert detail["tenures"][1]["tenure_seq"] == 1
    assert detail["tenures"][1]["status"] == "RESIGNED_RESET"


def test_retention_replaying_pre_rehire_month_preserves_both_tenures():
    company, dept, entity, admin, _, _ = _setup_company_and_actors()
    person = Person.objects.create(
        employee_no="MCE-REHIRE",
        name="复聘实习生",
        company=company,
        organization=dept,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 10, 1),
    )
    payroll_services.create_payroll_profile(
        admin,
        person_id=person.pk,
        payroll_entity_id=entity.pk,
        salary_line="PROJECT",
        p_amount=Decimal("100.00"),
        p_unit="DAILY",
        effective_from=person.hire_date,
    )

    def seal_and_sync(month, days):
        cycle = PayrollAttendanceCycle.objects.create(month=month, status="SEALED")
        PayrollAttendanceFusionRow.objects.create(
            cycle=cycle,
            person=person,
            employee_no=person.employee_no,
            person_name=person.name,
            salary_line="PROJECT",
            total_attendance_days=Decimal(days),
        )
        return payroll_services.sync_retention_month(admin, month=month.strftime("%Y-%m"))

    seal_and_sync(date(2026, 10, 1), 22)
    person.employment_status = "LEFT"
    person.save(update_fields=["employment_status"])
    seal_and_sync(date(2026, 12, 1), 5)
    archived = PayrollRetentionTenure.objects.get(person=person, is_current=False)
    assert archived.cumulative_days == 22

    person.employment_status = "EMPLOYED"
    person.hire_date = date(2027, 1, 5)
    person.save(update_fields=["employment_status", "hire_date"])
    # 在新任职段尚未建立时，旧月重放也不能创建新段。
    payroll_services.sync_retention_month(admin, month="2026-10")
    assert not PayrollRetentionTenure.objects.filter(person=person, is_current=True).exists()
    assert seal_and_sync(date(2027, 1, 1), 10)["rehire_new_tenure_count"] == 1
    current = PayrollRetentionTenure.objects.get(person=person, is_current=True)
    for month in ("2026-10", "2026-12", "2026-10"):
        payroll_services.sync_retention_month(admin, month=month)
    archived_version = archived.version
    archived.refresh_from_db()
    current.refresh_from_db()
    assert (archived.version, archived.cumulative_days) == (archived_version, 22)
    assert current.cumulative_days == 10
    assert list(current.monthly_logs.values_list("month", flat=True)) == [date(2027, 1, 1)]
    # 旧版曾误写入的记录保留供追溯，后续正常月份也不能拿它凑足 50 天。
    misplaced = current.monthly_logs.create(month=date(2026, 10, 1), monthly_days=Decimal(22))
    assert seal_and_sync(date(2027, 2, 1), 18)["newly_qualified_count"] == 0
    assert seal_and_sync(date(2027, 3, 1), 22)["newly_qualified_count"] == 1
    assert current.monthly_logs.filter(pk=misplaced.pk).exists()
    current.refresh_from_db()
    assert current.cumulative_days == 50
    assert current.qualified_month == date(2027, 3, 1)
    profile = PayrollPersonProfile.objects.get(person=person)
    assert profile.retention_subsidy_effective_month == date(2027, 4, 1)


def test_loop2_training_subsidies_readonly_and_cli_replay_schema_fidelity():
    company, dept, _entity, admin, _plain_hr, _pm = _setup_company_and_actors()

    cand = Candidate.objects.create(
        source_key="cand-loop2-001",
        training_department=dept,
        details={"name": "培训退出候选人", "employee_no": "MCE00020401"},
    )
    record_training_subsidy(
        cand.pk, basis="confirmed_exit", days=Decimal("2"), actor_id=admin.pk, reason="超72小时放弃"
    )
    payable = TrainingSubsidyPayable.objects.get(candidate=cand)
    assert payable.downstream_locked_at is None

    # 只读列表与导出绝不改写 downstream_locked_at
    tr_list = payroll_services.list_training_subsidies_readonly(admin)
    assert tr_list["total_count"] == 1
    assert tr_list["total_amount"] == "160.00"
    exp = payroll_services.export_training_subsidies_csv(admin)
    assert exp["row_count"] == 1
    payable.refresh_from_db()
    assert payable.downstream_locked_at is None

    # CLI 读写与上传回放严格校验：reference 零明文且回放 100% 匹配 output_schema
    read_out = cli_read(admin, "payroll.subsidies.overview", {"month": "2026-11"})
    SPECS_BY_ID["payroll.subsidies.overview"].output_schema.model_validate(read_out)

    # 策略更新 CLI 回放
    pol_before = payroll_services.get_subsidy_policy(admin, "COMMUTE_SUBSIDY")
    ref_pol, out_pol = cli_write(
        admin,
        "payroll.subsidies.policies.update",
        {
            "policy_key": "COMMUTE_SUBSIDY",
            "monthly_amount": "550.00",
            "reason": "年度通勤调标测试",
            "expected_version": pol_before["version"],
        },
    )
    assert "550" not in json.dumps(ref_pol)
    SPECS_BY_ID["payroll.subsidies.policies.update"].output_schema.model_validate(out_pol)
    replay_pol = cli_write_result(admin, "payroll.subsidies.policies.update", ref_pol)
    SPECS_BY_ID["payroll.subsidies.policies.update"].output_schema.model_validate(replay_pol)
    assert replay_pol["monthly_amount"] == "550.00"

    # 培训补贴导出 CLI 回放（reference 仅含 audit_log_id，绝不存 content_csv）
    ref_exp, out_exp = cli_write(
        admin, "payroll.subsidies.training.export", {"reason": "CLI导出测试"}
    )
    assert list(ref_exp.keys()) == ["audit_log_id"]
    SPECS_BY_ID["payroll.subsidies.training.export"].output_schema.model_validate(out_exp)
    replay_exp = cli_write_result(admin, "payroll.subsidies.training.export", ref_exp)
    SPECS_BY_ID["payroll.subsidies.training.export"].output_schema.model_validate(replay_exp)
    assert replay_exp["content_csv"] == ""
    assert replay_exp["export_sha256"] == out_exp["export_sha256"]

    # 内推上传 CLI 回放
    p_ref = Person.objects.create(
        employee_no="MCE00020402",
        name="CLI内推员工",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    xlsx_bytes = _make_xlsx(
        ["员工编号", "姓名", "内推奖励"], [[p_ref.employee_no, "CLI内推员工", "300"]]
    )
    upload_file = SimpleUploadedFile("ref_cli.xlsx", xlsx_bytes)
    ref_up, out_up = cli_upload_command_with_reference(
        admin,
        "payroll.subsidies.referrals.import",
        {"month": "2026-11", "file": "ref_cli.xlsx", "note": "cli"},
        idempotency_key="k1",
        operation_revision="r1",
        upload=upload_file,
        grant_id=None,
        request_id=None,
    )
    assert list(ref_up.keys()) == ["batch_id"]
    SPECS_BY_ID["payroll.subsidies.referrals.import"].output_schema.model_validate(out_up)
    replay_up = cli_upload_result_from_reference(
        admin, "payroll.subsidies.referrals.import", ref_up
    )
    SPECS_BY_ID["payroll.subsidies.referrals.import"].output_schema.model_validate(replay_up)
    assert replay_up["imported_count"] == 1


def test_loop2_p0_contact_no_ghost_rows_radio_ext_tz_date_and_sync_validation(settings):
    import httpx

    from modules.integration.feishu.special_subsidy_client import (
        _parse_month_date,
        _resolve_radio_label,
    )

    settings.FEISHU_SPECIAL_SUBSIDY_APPROVAL_CODES = ["21CE312F-EE90-4F32-9304-477E56D121E8"]
    settings.FEISHU_APPROVAL_APP_PROFILE = "legacy"
    settings.FEISHU_CLIENT_ID = "cli_test_app"
    settings.FEISHU_CLIENT_SECRET = "cli_test_secret"

    company, dept, _entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    p1 = Person.objects.create(
        employee_no="MCE00020501",
        name="受益人甲",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    p2 = Person.objects.create(
        employee_no="MCE00020502",
        name="受益人乙",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    p3 = Person.objects.create(
        employee_no="MCE00020503",
        name="仅user_id受益人",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    tenant, _ = FeishuTenant.objects.get_or_create(
        tenant_key="tenant-loop2-p0", defaults={"name": "测试租户"}
    )
    FeishuPersonMapping.objects.create(
        app_id="cli_test_app",
        tenant=tenant,
        person=p1,
        open_id="ou_sub_a",
        user_id="uid_sub_a",
        employee_no_snapshot="MCE00020501",
    )
    FeishuPersonMapping.objects.create(
        app_id="cli_test_app",
        tenant=tenant,
        person=p2,
        open_id="ou_sub_b",
        user_id="uid_sub_b",
        employee_no_snapshot="MCE00020502",
    )
    FeishuPersonMapping.objects.create(
        app_id="cli_test_app",
        tenant=tenant,
        person=p3,
        open_id="ou_unused_c",
        user_id="uid_only_c",
        employee_no_snapshot="MCE00020503",
    )

    # 验证 radioV2 ext / 单对象 option，及 UTC 按北京时间解析月份（10-31T16:00Z -> 11月）
    assert (
        _resolve_radio_label(
            {
                "type": "radioV2",
                "value": "opt_ext_1",
                "ext": json.dumps({"options": [{"value": "opt_ext_1", "text": "出差补贴"}]}),
            }
        )
        == "出差补贴"
    )
    assert (
        _resolve_radio_label(
            {
                "type": "radioV2",
                "value": "opt_single",
                "option": {"key": "opt_single", "label": "周期性（每月）"},
            }
        )
        == "周期性（每月）"
    )
    assert _parse_month_date("2026-10-31T16:00:00Z") == date(2026, 11, 1)

    seen_instance_params: list[dict] = []
    form_controls = [
        {"name": "申请理由", "type": "textarea", "value": "测试真实飞书 contact 报文"},
        {
            "name": "申请类型",
            "type": "radioV2",
            "value": "k_trip",
            "ext": json.dumps({"options": [{"key": "k_trip", "text": "出差补贴"}]}),
        },
        {"name": "补贴/奖金类型", "type": "radioV2", "value": "一次性奖金/补贴"},
        {
            "name": "首期补贴的发放月份（每月15日）",
            "type": "date",
            "value": "2026-10-31T16:00:00Z",
        },
        {
            "name": "明细信息（工作号填补贴受益人）",
            "type": "fieldList",
            "value": [
                [
                    # 真实飞书同时返回 open_ids 与 value(user_id 列表)，绝不重复拆出 4 行幽灵受益人
                    {
                        "name": "工作号",
                        "type": "contact",
                        "open_ids": ["ou_sub_a", "ou_sub_b"],
                        "value": ["uid_sub_a", "uid_sub_b"],
                    },
                    {"name": "补贴金额", "type": "amount", "value": "500"},
                    {"name": "备注", "type": "textarea", "value": "两人各500"},
                ],
                [
                    # open_ids 为空时回退 value(user_id) 匹配 FeishuPersonMapping.user_id
                    {
                        "name": "工作号",
                        "type": "contact",
                        "value": ["uid_only_c"],
                    },
                    {"name": "补贴金额", "type": "amount", "value": "300"},
                    {"name": "备注", "type": "textarea", "value": "仅user_id兜底"},
                ],
            ],
        },
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok_test"})
        if request.url.path.endswith("/approval/v4/instances"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"instance_code_list": ["INST_REAL_001"], "has_more": False},
                },
            )
        if request.url.path.endswith("/approval/v4/instances/INST_REAL_001"):
            seen_instance_params.append(dict(request.url.params))
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "instance_code": "INST_REAL_001",
                        "approval_code": "21CE312F-EE90-4F32-9304-477E56D121E8",
                        "serial_number": "202611150099",
                        "status": "APPROVED",
                        "reverted": False,
                        "open_id": "ou_initiator",
                        "end_time": "1794700800000",
                        "form": json.dumps(form_controls, ensure_ascii=False),
                    },
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    res = payroll_services.sync_special_subsidy_approvals(
        admin,
        start_date="2026-11-01",
        end_date="2026-11-16",
        month="2026-11",
        transport=transport,
    )
    assert res["synced_rows"] == 3
    assert res["unmatched_rows"] == 0
    assert seen_instance_params[0].get("nested_mutable_group") == "false"
    assert "open_id_type" not in seen_instance_params[0]
    recs = list(
        PayrollSpecialSubsidyRecord.objects.filter(instance_code="INST_REAL_001").order_by(
            "detail_index", "beneficiary_index"
        )
    )
    assert len(recs) == 3
    assert [r.person_id for r in recs] == [p1.person_id, p2.person_id, p3.person_id]
    assert all(r.first_payout_month == date(2026, 11, 1) for r in recs)
    assert all(r.application_type == "出差补贴" for r in recs)

    # 非法日历日期 2026-02-31 与只填一半日期返回 422（不抛 500）
    with pytest.raises(HttpError) as exc_bad_date:
        payroll_services.sync_special_subsidy_approvals(
            admin, start_date="2026-02-31", end_date="2026-03-01", transport=transport
        )
    assert exc_bad_date.value.status_code == 422

    with pytest.raises(HttpError) as exc_half_date:
        payroll_services.sync_special_subsidy_approvals(
            admin, start_date="2026-11-01", transport=transport
        )
    assert exc_half_date.value.status_code == 422

    # 选择未来月份且未传日期区间不报 s_date > e_date 422
    future_res = payroll_services.sync_special_subsidy_approvals(
        admin, month="2099-05", transport=transport
    )
    assert future_res["start_date"] <= future_res["end_date"]


def test_loop2_p0_referral_candidate_col_exclusion_id_crosscheck_and_corrupt_files(settings):
    import zipfile

    from cryptography.fernet import Fernet

    key = Fernet.generate_key().decode()
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"v1": key}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "k" * 40

    company, dept, _entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    p_ref = Person.objects.create(
        employee_no="MCE00020601",
        name="真实内推人",
        company=company,
        organization=dept,
        employment_status="EMPLOYED",
    )
    save_person_identity(person_id=p_ref.person_id, id_number="500101199801011234", actor=admin)

    # 1. 「被推荐人姓名」在最左列，「内推人姓名」在右侧 + Excel date 单元格归属月
    xlsx_ok = _make_xlsx(
        [
            "被推荐人姓名",
            "被推荐人工号",
            "员工编号",
            "内推人姓名",
            "身份证号",
            "归属月",
            "内推奖励",
        ],
        [
            [
                "候选人小明",
                "MCE99999999",
                "MCE00020601",
                "真实内推人",
                "500101199801011234",
                date(2026, 11, 15),
                "600",
            ]
        ],
    )
    batch_ok = payroll_services.import_referral_bonuses_file(
        admin, month="2026-11", filename="referral_left_candidate.xlsx", raw_bytes=xlsx_ok
    )
    assert batch_ok["status"] == "SUCCEEDED"
    assert batch_ok["imported_count"] == 1
    assert batch_ok["error_count"] == 0

    # 2. 同时填工号与未建档错误身份证号 → 与该工号本人已登记摘要不一致，必须整批阻断
    xlsx_bad_id = _make_xlsx(
        ["员工编号", "内推人姓名", "身份证号", "内推奖励"],
        [["MCE00020601", "真实内推人", "500101199801019999", "500"]],
    )
    batch_bad_id = payroll_services.import_referral_bonuses_file(
        admin, month="2026-11", filename="referral_wrong_id.xlsx", raw_bytes=xlsx_bad_id
    )
    assert batch_bad_id["status"] == "BLOCKED_ERRORS"
    assert batch_bad_id["error_count"] == 1
    assert "已登记身份证号不一致" in batch_bad_id["errors"][0]["reason"]

    # 3. 损坏 .xlsx（ZIP 内含非法 XML，在 iter_rows 阶段触发 ParseError）返回 422 而非 500
    corrupt_zip_buf = io.BytesIO()
    with zipfile.ZipFile(corrupt_zip_buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<broken")
    with pytest.raises(HttpError) as exc_corrupt_xlsx:
        payroll_services.import_referral_bonuses_file(
            admin, month="2026-11", filename="broken_xml.xlsx", raw_bytes=corrupt_zip_buf.getvalue()
        )
    assert exc_corrupt_xlsx.value.status_code == 422

    # 4. 非法 CSV（含 NUL 字节触发 csv.Error）返回 422 而非 500
    with pytest.raises(HttpError) as exc_corrupt_csv:
        payroll_services.import_referral_bonuses_file(
            admin, month="2026-11", filename="broken.csv", raw_bytes=b"a,b\x00,c\n1,2,3"
        )
    assert exc_corrupt_csv.value.status_code == 422


def test_loop2_p0_retention_opening_cutoff_policy_effective_month_and_policy_unset():
    company, dept, entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    pos_intern = Position.objects.create(
        position_code="POS-RET-P0",
        position_name="标注实习生（线上）",
        company=company,
        organization=dept,
        status="ACTIVE",
    )
    p_a = Person.objects.create(
        employee_no="MCE00020701",
        name="老政策达标实习生A",
        company=company,
        organization=dept,
        position=pos_intern,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 8, 1),
    )
    p_b = Person.objects.create(
        employee_no="MCE00020702",
        name="新政策门槛实习生B",
        company=company,
        organization=dept,
        position=pos_intern,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 8, 1),
    )
    payroll_services.create_payroll_profile(
        admin,
        person_id=p_a.person_id,
        salary_line="PROJECT",
        payroll_entity_id=entity.pk,
        p_amount=Decimal("120.00"),
        p_unit="DAILY",
        effective_from=date(2026, 8, 1),
        reason="建档",
    )

    # 1. 期初导入截至 2026-10（A=40天，B=40天），随后 sync 2026-10 严禁重复叠加 2026-10 出勤
    opening_xlsx = _make_xlsx(
        ["员工编号", "姓名", "期初累计出勤天数"],
        [[p_a.employee_no, p_a.name, "40"], [p_b.employee_no, p_b.name, "40"]],
    )
    payroll_services.import_retention_opening_days(
        admin, cutoff_month="2026-10", filename="open_10.xlsx", raw_bytes=opening_xlsx
    )
    cyc_10 = PayrollAttendanceCycle.objects.create(
        month=date(2026, 10, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_10,
        person=p_a,
        employee_no=p_a.employee_no,
        person_name=p_a.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("20.0000"),
    )
    payroll_services.sync_retention_month(admin, month="2026-10")
    t_a = PayrollRetentionTenure.objects.get(person=p_a, is_current=True)
    assert t_a.cumulative_days == Decimal("40.0000")
    assert t_a.qualified_month is None

    # 2. 重导不同截止月（2026-09）清理旧截止月 2026-10 的孤儿 OPENING_IMPORT 日志
    opening_09 = _make_xlsx(
        ["员工编号", "姓名", "期初累计出勤天数"], [[p_b.employee_no, p_b.name, "35"]]
    )
    payroll_services.import_retention_opening_days(
        admin, cutoff_month="2026-09", filename="open_09.xlsx", raw_bytes=opening_09
    )
    t_b = PayrollRetentionTenure.objects.get(person=p_b, is_current=True)
    opening_logs_b = list(
        PayrollRetentionMonthlyLog.objects.filter(
            tenure=t_b, source_kind=PayrollRetentionMonthlyLog.SourceKind.OPENING_IMPORT
        )
    )
    assert len(opening_logs_b) == 1
    assert opening_logs_b[0].month == date(2026, 9, 1)

    # 3. 2026-11 封口：A 再增 12 天（累计 52 达标，2026-12 生效）；B 再增 10 天（45 < 50）
    cyc_11 = PayrollAttendanceCycle.objects.create(
        month=date(2026, 11, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_11,
        person=p_a,
        employee_no=p_a.employee_no,
        person_name=p_a.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("12.0000"),
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_11,
        person=p_b,
        employee_no=p_b.employee_no,
        person_name=p_b.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("10.0000"),
    )
    payroll_services.sync_retention_month(admin, month="2026-11")
    t_a.refresh_from_db()
    assert t_a.qualified_month == date(2026, 11, 1)
    assert t_a.effective_month == date(2026, 12, 1)

    # 4. 调高稳岗门槛至 60 天、标准 600 元，自 2026-12 生效；sync 2026-12 绝不回溯撤销 A 的历史达标
    ret_pol = payroll_services.get_subsidy_policy(admin, "RETENTION_SUBSIDY")
    payroll_services.update_subsidy_policy(
        admin,
        policy_key="RETENTION_SUBSIDY",
        monthly_amount="600.00",
        threshold_days="60",
        effective_from_month="2026-12",
        reason="12月起上调稳岗门槛与标准",
        expected_version=ret_pol["version"],
    )
    cyc_12 = PayrollAttendanceCycle.objects.create(
        month=date(2026, 12, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_12,
        person=p_a,
        employee_no=p_a.employee_no,
        person_name=p_a.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("5.0000"),
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_12,
        person=p_b,
        employee_no=p_b.employee_no,
        person_name=p_b.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("10.0000"),
    )
    payroll_services.sync_retention_month(admin, month="2026-12")
    t_a.refresh_from_db()
    t_b.refresh_from_db()
    # A 累计 57 < 60，但因 2026-11 已在旧门槛(50)下达标，绝不被回溯撤销，且档案标准同步更新为 600
    assert t_a.qualified_month == date(2026, 11, 1)
    assert t_a.effective_month == date(2026, 12, 1)
    assert t_a.monthly_standard_amount == Decimal("600.00")
    prof_a = PayrollPersonProfile.objects.get(person=p_a)
    assert prof_a.retention_subsidy_active is True
    assert prof_a.retention_subsidy_amount == Decimal("600.00")
    # B 在 2026-12 累计 55 < 新门槛 60，保持累计中
    assert t_b.cumulative_days == Decimal("55.0000")
    assert t_b.qualified_month is None

    # 5. update_subsidy_policy 省略 valid_until_month 时保留见习补贴 2026-12 截止月不误清空
    int_pol = payroll_services.get_subsidy_policy(admin, "INTERNSHIP_SUBSIDY")
    assert int_pol["valid_until_month"] == "2026-12"
    updated_int = payroll_services.update_subsidy_policy(
        admin,
        policy_key="INTERNSHIP_SUBSIDY",
        monthly_amount="220.00",
        reason="仅调整金额不改截止月",
        expected_version=int_pol["version"],
    )
    assert updated_int["monthly_amount"] == "220.00"
    assert updated_int["valid_until_month"] == "2026-12"


def test_loop2_p1_assignment_precedence_full_time_exclusion_auto_resolve_rehire_and_exports():
    import uuid
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from modules.hr.models import PersonnelChange

    company, dept, entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    loc_offline, _ = WorkLocation.objects.get_or_create(
        name="渝-金山中心",
        defaults={
            "code": "LOC-OFF-P1",
            "status": "IN_USE",
            "validity_mode": "ALWAYS_ENABLED",
            "creation_key": uuid.uuid4(),
            "created_by": admin,
        },
    )
    loc_online, _ = WorkLocation.objects.get_or_create(
        name="线上",
        defaults={
            "code": "LOC-ON-P1",
            "status": "IN_USE",
            "validity_mode": "ALWAYS_ENABLED",
            "creation_key": uuid.uuid4(),
            "created_by": admin,
        },
    )
    pos_minor = Position.objects.create(
        position_code="POS-MIN-P1",
        position_name="小语种实习生（线下）",
        company=company,
        organization=dept,
        status="ACTIVE",
    )

    # 1. Person 主表岗位/地点为空，但生效 EmploymentAssignment 有小语种岗位与线下地点 -> 正确纳入 AL
    p_assign = Person.objects.create(
        employee_no="MCE00020801",
        name="任职优先小语种",
        company=company,
        employment_type="INTERN",
        employment_status="EMPLOYED",
    )
    assign_minor = EmploymentAssignment.objects.create(
        person=p_assign,
        company=company,
        organization=dept,
        position=pos_minor,
        work_location=loc_online,  # 初始为线上，触发矛盾异常
        status="ACTIVE",
        effective_from=date(2026, 9, 1),
    )

    # 2. 全职（中文「全职」）即使岗位含「实习」也绝不误判为日薪实习生
    p_ft = Person.objects.create(
        employee_no="MCE00020802",
        name="全职带教",
        company=company,
        organization=dept,
        position=pos_minor,
        work_location_ref=loc_offline,
        employment_type="全职",
        employment_status="EMPLOYED",
    )

    # GET 不写库；显式 scan 落库并检测矛盾，核正地点后再次 scan 自动消警，再改回线上自动重新打开
    assert PayrollSubsidyAnomaly.objects.count() == 0
    _ = payroll_services.list_subsidy_eligibility(admin, month="2026-11")
    assert PayrollSubsidyAnomaly.objects.count() == 0

    scanned1 = payroll_services.scan_subsidy_anomalies(admin, month="2026-11")
    assert scanned1["open_anomaly_count"] == 1
    assert scanned1["commute_eligible_count"] == 0  # p_ft 全职不纳入，p_assign 地点矛盾不纳入
    assert (
        PayrollSubsidyAnomaly.objects.filter(month=date(2026, 11, 1), is_resolved=False).count()
        == 1
    )

    assign_minor.work_location = loc_offline
    assign_minor.save(update_fields=["work_location"])
    scanned2 = payroll_services.scan_subsidy_anomalies(admin, month="2026-11")
    assert scanned2["open_anomaly_count"] == 0
    assert scanned2["commute_eligible_count"] == 1
    assert scanned2["commute_items"][0]["person_id"] == p_assign.person_id
    assert p_ft.person_id not in {r["person_id"] for r in scanned2["commute_items"]}
    anm = PayrollSubsidyAnomaly.objects.get(month=date(2026, 11, 1), person=p_assign)
    assert anm.is_resolved is True
    assert "自动消警" in anm.resolved_note

    # 矛盾复发时：只读 GET 投影立即反映 is_resolved=False（不写库），显式 scan 后再落库重开
    assign_minor.work_location = loc_online
    assign_minor.save(update_fields=["work_location"])
    readonly_recurred = payroll_services.list_subsidy_eligibility(admin, month="2026-11")
    assert readonly_recurred["open_anomaly_count"] == 1
    assert readonly_recurred["anomalies"][0]["is_resolved"] is False
    anm.refresh_from_db()
    assert anm.is_resolved is True  # GET 严格不写库

    scanned3 = payroll_services.scan_subsidy_anomalies(admin, month="2026-11")
    assert scanned3["open_anomaly_count"] == 1
    anm.refresh_from_db()
    assert anm.is_resolved is False

    # 3. 同周期离职再入职清零 + 已归档 INTERN_RETENTION 版本仍正确触发转全职取消
    p_rehire = Person.objects.create(
        employee_no="MCE00020803",
        name="同周期再入职实习生",
        company=company,
        organization=dept,
        position=pos_minor,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 8, 1),
    )
    p_conv = Person.objects.create(
        employee_no="MCE00020804",
        name="同月转正又调薪实习生",
        company=company,
        organization=dept,
        position=pos_minor,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 8, 1),
    )
    prof_conv = payroll_services.create_payroll_profile(
        admin,
        person_id=p_conv.person_id,
        salary_line="PROJECT",
        payroll_entity_id=entity.pk,
        p_amount=Decimal("100.00"),
        p_unit="DAILY",
        effective_from=date(2026, 8, 1),
        reason="初始实习档",
    )
    cyc_10 = PayrollAttendanceCycle.objects.create(
        month=date(2026, 10, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_10,
        person=p_rehire,
        employee_no=p_rehire.employee_no,
        person_name=p_rehire.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("30.0000"),
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_10,
        person=p_conv,
        employee_no=p_conv.employee_no,
        person_name=p_conv.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("30.0000"),
    )
    payroll_services.sync_retention_month(admin, month="2026-10")

    # 模拟 p_rehire 同月离职后再入职（在职状态，但 hire_date 前进且有 APPLIED 离职异动）
    PersonnelChange.objects.create(
        person=p_rehire,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=datetime(2026, 11, 5, 10, 0, tzinfo=ZoneInfo("Asia/Shanghai")),
    )
    p_rehire.hire_date = date(2026, 11, 20)
    p_rehire.save(update_fields=["hire_date"])

    # 模拟 p_conv 在 2026-11-05 实习留任转全职，随后 11-20 调岗使原版本变为 SUPERSEDED
    payroll_services.create_payroll_profile_version(
        admin,
        person_id=p_conv.person_id,
        change_type="INTERN_RETENTION",
        effective_from=date(2026, 11, 5),
        p_amount=Decimal("5000.00"),
        p_unit="MONTHLY",
        reason="实习留任转全职",
        expected_version=prof_conv["version"],
    )
    prof_conv_v2 = payroll_services.payroll_profile_detail(admin, p_conv.person_id)
    payroll_services.create_payroll_profile_version(
        admin,
        person_id=p_conv.person_id,
        change_type="TRANSFER",
        effective_from=date(2026, 11, 20),
        p_amount=Decimal("5500.00"),
        p_unit="MONTHLY",
        reason="同月调岗调薪",
        expected_version=prof_conv_v2["version"],
    )

    cyc_11 = PayrollAttendanceCycle.objects.create(
        month=date(2026, 11, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_11,
        person=p_rehire,
        employee_no=p_rehire.employee_no,
        person_name=p_rehire.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("6.0000"),
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_11,
        person=p_conv,
        employee_no=p_conv.employee_no,
        person_name=p_conv.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("20.0000"),
    )
    res_11 = payroll_services.sync_retention_month(admin, month="2026-11")
    assert res_11["resigned_reset_count"] == 1
    assert res_11["rehire_new_tenure_count"] == 1
    assert res_11["cancelled_conversion_count"] == 1

    t_rehire_new = PayrollRetentionTenure.objects.get(person=p_rehire, is_current=True)
    assert t_rehire_new.tenure_seq == 2
    assert t_rehire_new.cumulative_days == Decimal("6.0000")

    t_conv = PayrollRetentionTenure.objects.get(person=p_conv)
    assert t_conv.status == PayrollRetentionTenure.Status.CANCELLED_CONVERSION
    assert t_conv.terminated_month == date(2026, 11, 1)

    # 4. 四类新增受控 CSV 导出（AK / 内推 / 见习 AP / 通勤 AL）及 CLI 回放校验
    for cmd_id in (
        "payroll.subsidies.special.export",
        "payroll.subsidies.referrals.export",
        "payroll.subsidies.internship.export",
        "payroll.subsidies.commute.export",
    ):
        ref, out = cli_write(admin, cmd_id, {"month": "2026-11", "reason": "受控导出单测"})
        assert list(ref.keys()) == ["audit_log_id"]
        assert out["export_sha256"]
        SPECS_BY_ID[cmd_id].output_schema.model_validate(out)
        replay = cli_write_result(admin, cmd_id, ref)
        SPECS_BY_ID[cmd_id].output_schema.model_validate(replay)
        assert replay["content_csv"] == ""
        assert replay["export_sha256"] == out["export_sha256"]


def test_loop2_no_hire_date_retention_idempotent_no_reset_loop():
    """无 hire_date / probation_start_date 的实习生重复同步同一月份绝不触发反复清零死循环。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from modules.hr.models import PersonnelChange

    company, dept, _entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    pos_intern = Position.objects.create(
        position_code="POS-NOHIRE",
        position_name="标注实习生（线上）",
        company=company,
        organization=dept,
        status="ACTIVE",
    )
    p_no_hire = Person.objects.create(
        employee_no="MCE00020901",
        name="无入职日实习生",
        company=company,
        organization=dept,
        position=pos_intern,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=None,
        probation_start_date=None,
    )
    cyc_10 = PayrollAttendanceCycle.objects.create(
        month=date(2026, 10, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_10,
        person=p_no_hire,
        employee_no=p_no_hire.employee_no,
        person_name=p_no_hire.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("20.0000"),
    )
    payroll_services.sync_retention_month(admin, month="2026-10")
    t1 = PayrollRetentionTenure.objects.get(person=p_no_hire, is_current=True)
    assert t1.tenure_seq == 1
    # 将第 1 段创建时间回拨至 2026-10-15，模拟 2026-11-05 发生新的离职后再入职
    PayrollRetentionTenure.objects.filter(pk=t1.pk).update(
        created_at=datetime(2026, 10, 15, 10, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    )
    PersonnelChange.objects.create(
        person=p_no_hire,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=datetime(2026, 11, 5, 10, 0, tzinfo=ZoneInfo("Asia/Shanghai")),
    )
    cyc_11 = PayrollAttendanceCycle.objects.create(
        month=date(2026, 11, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_11,
        person=p_no_hire,
        employee_no=p_no_hire.employee_no,
        person_name=p_no_hire.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("8.0000"),
    )

    # 首次同步 2026-11：检测到晚于第 1 段创建日的离职记录，归档第 1 段并新建第 2 段从 0 起算
    res1 = payroll_services.sync_retention_month(admin, month="2026-11")
    assert res1["resigned_reset_count"] == 1
    assert res1["rehire_new_tenure_count"] == 1
    t2 = PayrollRetentionTenure.objects.get(person=p_no_hire, is_current=True)
    assert t2.tenure_seq == 2
    assert t2.cumulative_days == Decimal("8.0000")

    # 重复同步 2026-11 两次：严禁再次把第 2 段清零，保持幂等且 tenure_seq 仍为 2
    res2 = payroll_services.sync_retention_month(admin, month="2026-11")
    assert res2["resigned_reset_count"] == 0
    assert res2["rehire_new_tenure_count"] == 0
    res3 = payroll_services.sync_retention_month(admin, month="2026-11")
    assert res3["resigned_reset_count"] == 0
    # 历史段没有入职日期，也能按已归档的离职月份隔离更早的出勤。
    payroll_services.sync_retention_month(admin, month="2026-10")
    t_final = PayrollRetentionTenure.objects.get(person=p_no_hire, is_current=True)
    assert t_final.pk == t2.pk
    assert t_final.tenure_seq == 2
    assert t_final.cumulative_days == Decimal("8.0000")


def test_loop2_retention_http_routes_not_shadowed_by_person_id(settings):
    """BUG-1 回归：稳岗 3 个静态 POST 路由严禁被 GET retention/{int:person_id} 遮蔽报 405。"""
    from django.test import Client

    from modules.iam.models import FeishuIdentity, LoginGrant

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "loop2-http-tests"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["loop2-tenant"]

    company, dept, _entity, admin, _plain_hr, _pm = _setup_company_and_actors()
    pos_intern = Position.objects.create(
        position_code="POS-RET-HTTP",
        position_name="标注实习生（线上）",
        company=company,
        organization=dept,
        status="ACTIVE",
    )
    intern = Person.objects.create(
        employee_no="MCE00029901",
        name="稳岗路由测试生",
        company=company,
        organization=dept,
        position=pos_intern,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 7, 1),
    )
    cyc_10 = PayrollAttendanceCycle.objects.create(
        month=date(2026, 10, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_10,
        person=intern,
        employee_no=intern.employee_no,
        person_name=intern.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("15.0000"),
    )

    LoginGrant.objects.create(
        user=admin,
        tenant_key="loop2-tenant",
        employee_no="MCE00029999",
        display_name="管理员",
    )
    ident = FeishuIdentity.objects.create(
        user=admin,
        app_id="loop2-http-tests",
        tenant_key="loop2-tenant",
        employee_no="MCE00029999",
        open_id="open-loop2-admin",
    )

    client = Client()
    client.force_login(admin)
    session = client.session
    session["iam_identity_id"] = ident.pk
    session["iam_auth_version"] = admin.auth_version
    session.save()

    # 1. POST /opening-import 不应被 {person_id} 抢占报 405
    csv_bytes = f"员工编号,姓名,累计出勤天数\n{intern.employee_no},{intern.name},40\n".encode(
        "utf-8-sig"
    )
    r_open = client.post(
        "/api/v1/payroll/subsidies/retention/opening-import?cutoff_month=2026-09",
        data={
            "file": SimpleUploadedFile("opening.csv", csv_bytes, content_type="text/csv"),
        },
    )
    assert r_open.status_code == 200, r_open.content
    assert r_open.json()["imported_count"] == 1

    # 2. POST /sync-month 不应报 405
    r_sync = client.post(
        "/api/v1/payroll/subsidies/retention/sync-month",
        data=json.dumps({"month": "2026-10"}),
        content_type="application/json",
    )
    assert r_sync.status_code == 200, r_sync.content
    assert r_sync.json()["newly_qualified_count"] == 1

    # 3. POST /export 不应报 405
    r_export = client.post(
        "/api/v1/payroll/subsidies/retention/export",
        data=json.dumps({"month": "2026-11"}),
        content_type="application/json",
    )
    assert r_export.status_code == 200, r_export.content
    assert intern.employee_no in r_export.json()["content_csv"]

    # 4. 原有 GET /retention/{int:person_id} 正常返回
    r_detail = client.get(f"/api/v1/payroll/subsidies/retention/{intern.pk}")
    assert r_detail.status_code == 200, r_detail.content
    assert r_detail.json()["employee_no"] == intern.employee_no
    assert Decimal(r_detail.json()["tenures"][0]["cumulative_days"]) == Decimal("55")

    # 5. 非整数路径不再命中 {int:person_id}
    r_bad = client.get("/api/v1/payroll/subsidies/retention/not-an-int")
    assert r_bad.status_code == 404
