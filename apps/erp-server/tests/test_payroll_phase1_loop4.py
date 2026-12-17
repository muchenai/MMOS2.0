"""MMOS 2.16.0 薪资体系一期 · 闭环四（五险独立台账、两轮增减员与双模板对账）完整回归测试。

覆盖全部验收红线：
1. 独立权限隔离（普通 HR/PM 403，只读账号仅读，明文证件导出需 export_sensitive_payroll）；
2. 五险参保档案、调基历史、乐观锁与人员详情页只读卡片联动；
3. 两轮增减员（15 日切分 + 下半月合并至次月上半月）+ 回执驱动状态机 + 受控 FileObject 鉴权；
4. 倒数第 3 个工作日停保提醒（缺企业工作日历严格 422 阻断）+ 统一通知中心联动；
5. 重庆 16+10 列（真实二进制 .xls，xlrd 解析）+ 成都 7 列（.xlsx，openpyxl 解析）混合导入、
   全文本身份证防科学计数法、去重幂等、跨月补缴、重庆 10 列税票绝不重复扣款、严禁公积金；
6. 5 类智能对账预警全覆盖 + 公司承担离职逾期社保费用台账（二期算薪只读接口自动排除）；
7. CLI 零明文回放、`payroll:social-security:read` 不泄露到 `all:read`、公共审计零敏感明文。
"""

from __future__ import annotations

import calendar
import io
import json
import struct
import uuid
from datetime import date
from decimal import Decimal

import pytest
import xlrd
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from openpyxl import Workbook
from tests.granular_helpers import grant_operation
from tests.test_cli_auth import BASE as CLI_BASE
from tests.test_cli_auth import post as cli_post

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person, Resignation
from modules.iam.models import (
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    UserPersonLink,
)
from modules.organization.models import CompanyCalendarDay, Organization, Position
from modules.payroll import services as payroll_services
from modules.payroll.models import (
    PayrollEntity,
    PayrollPersonIdentity,
    PayrollSensitiveAuditLog,
    PayrollSocialBaseHistory,
    PayrollSocialChangeTask,
    PayrollSocialMonthlySummary,
    PayrollSocialOverdueCompanyExpense,
    PayrollSocialSecurityNotice,
    PayrollSocialSecurityProfile,
    PayrollSocialTaxReceipt,
)
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytestmark = pytest.mark.django_db
User = get_user_model()

# 合法 18 位测试身份证号（通过 GB 11643-1999 校验码）
VALID_ID_1 = "500103199001011235"
VALID_ID_2 = "510104199205062344"
VALID_ID_3 = "50010519950812345X"
VALID_ID_4 = "500106198811224561"
INVALID_ID = "500103199001011230"  # 末位校验码故意错误

# 合法 1x1 PNG 字节（用于回执凭证上传测试）
MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _biff_record(opcode: int, payload: bytes) -> bytes:
    return struct.pack("<HH", opcode, len(payload)) + payload


def _build_biff5_xls(rows: list[list[object]]) -> bytes:
    """构造可被 xlrd 真实解析的二进制 BIFF5 .xls 文件字节（标准 Workbook + Worksheet 流）。"""
    sheet_name = b"Sheet1"
    # Workbook Globals: BOF(0x0005) + CODEPAGE(936=GBK) + BOUNDSHEET(0x0085) + EOF(0x000A)
    wb_bof = _biff_record(0x0809, struct.pack("<HHHH", 0x0500, 0x0005, 0x0000, 0x0000))
    codepage = _biff_record(0x0042, struct.pack("<H", 936))
    wb_eof = _biff_record(0x000A, b"")
    bs_placeholder = _biff_record(0x0085, struct.pack("<IHBB", 0, 0x0000, len(sheet_name), 0)[:7])
    # BOUNDSHEET in BIFF5: offset(4) + grbit(2) + cch(1) + rgch(cch)
    bs_len = 4 + (4 + 2 + 1 + len(sheet_name))
    ws_offset = len(wb_bof) + len(codepage) + bs_len + len(wb_eof)
    boundsheet = _biff_record(
        0x0085, struct.pack("<IHB", ws_offset, 0x0000, len(sheet_name)) + sheet_name
    )
    del bs_placeholder

    ws_chunks = [
        _biff_record(0x0809, struct.pack("<HHHH", 0x0500, 0x0010, 0x0000, 0x0000)),
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            if val is None or val == "":
                continue
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                ws_chunks.append(
                    _biff_record(0x0203, struct.pack("<HHHd", r_idx, c_idx, 0, float(val)))
                )
            else:
                encoded = str(val).encode("gbk")
                ws_chunks.append(
                    _biff_record(
                        0x0204, struct.pack("<HHHH", r_idx, c_idx, 0, len(encoded)) + encoded
                    )
                )
    ws_chunks.append(_biff_record(0x000A, b""))
    raw = wb_bof + codepage + boundsheet + wb_eof + b"".join(ws_chunks)
    # 立即自检确认 xlrd 能无错解析
    wb = xlrd.open_workbook(file_contents=raw)
    assert wb.nsheets == 1
    return raw


def _build_xlsx(rows: list[list[object]], sheet_name: str = "Sheet1") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def identity_keys(settings):
    key = Fernet.generate_key().decode()
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"v1": key}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "k" * 48
    return key


@pytest.fixture
def loop4_env(identity_keys, settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "loop4-tests"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["loop4-tenant"]
    settings.MMOS_CLI_INSTANCE_ID = "loop4-test-instance"
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    company = Organization.objects.create(
        organization_code="COMP_LOOP4",
        organization_name="沐晨测试集团",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept = Organization.objects.create(
        organization_code="DEPT_LOOP4",
        organization_name="薪酬社保部",
        organization_type="DEPARTMENT",
        parent=company,
        company=company,
        status="ACTIVE",
    )
    pos = Position.objects.create(
        position_code="POS_LOOP4",
        position_name="社保专员",
        organization=dept,
        status="ACTIVE",
    )
    entity_cq = PayrollEntity.objects.create(
        code="MC_CQ",
        name="重庆沐晨人工智能科技有限公司",
        taxpayer_id="91500000MA5U000001",
        region_note="重庆与成都地区参保主体",
        is_enabled=True,
    )
    entity_cc = PayrollEntity.objects.create(
        code="CC_CQ",
        name="重庆橙晨科技有限公司",
        taxpayer_id="91500000MA5U000002",
        region_note="重庆橙晨发薪主体",
        is_enabled=True,
    )
    admin = User.objects.create_user(username="loop4_admin", password="x", is_superuser=True)

    def _make_user(
        username: str, emp_no: str, name: str, perm_codes: tuple[str, ...], *, superuser=False
    ):
        user = User.objects.create_user(
            username=username, password="Password123!", is_active=True, is_superuser=superuser
        )
        person = Person.objects.create(
            employee_no=emp_no,
            name=name,
            company=company,
            organization=dept,
            position=pos,
            person_type="INTERNAL",
            status="ACTIVE",
            employment_status="EMPLOYED",
            employment_type="FULL_TIME",
        )
        EmploymentAssignment.objects.create(
            person=person,
            company=company,
            organization=dept,
            position=pos,
            effective_from=date(2026, 1, 1),
            status="ACTIVE",
        )
        LoginGrant.objects.create(
            user=user,
            tenant_key="loop4-tenant",
            employee_no=emp_no,
            display_name=name,
        )
        FeishuIdentity.objects.create(
            user=user,
            app_id="loop4-tests",
            tenant_key="loop4-tenant",
            employee_no=emp_no,
            open_id=f"open-{emp_no}",
        )
        UserPersonLink.objects.create(user=user, person=person, created_by=admin)
        for full_code in perm_codes:
            grant_operation(person, full_code, scope="all")
        return user, person

    hr_user, _ = _make_user(
        "loop4_hr", "MCE40009000", "普通人事", ("hr.view_people", "hr.manage_people")
    )
    viewer, _ = _make_user(
        "loop4_viewer", "MCE40009001", "五险只读员", ("payroll.view_social_security",)
    )
    manager, _ = _make_user(
        "loop4_manager",
        "MCE40009002",
        "五险经办人",
        ("payroll.view_social_security", "payroll.manage_social_security"),
    )
    sensitive_manager, _ = _make_user(
        "loop4_sensitive",
        "MCE40009003",
        "薪酬敏导负责人",
        (
            "payroll.view_social_security",
            "payroll.manage_social_security",
            "payroll.view_salary_profiles",
            "payroll.export_sensitive_payroll",
        ),
    )

    # 业务测试员工
    emp_a = Person.objects.create(
        employee_no="MCE40001",
        name="张早入",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        employment_type="FULL_TIME",
        hire_date=date(2026, 11, 10),  # <= 15日 -> 上半月批次
    )
    emp_b = Person.objects.create(
        employee_no="MCE40002",
        name="李晚入",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        employment_type="FULL_TIME",
        hire_date=date(2026, 11, 20),  # > 15日 -> 下半月批次（次月月初）
    )
    emp_c = Person.objects.create(
        employee_no="MCE40003",
        name="王当月离",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="LEAVING",
        employment_type="FULL_TIME",
        hire_date=date(2025, 3, 1),
    )
    emp_d = Person.objects.create(
        employee_no="MCE40004",
        name="赵前月离",
        person_type="INTERNAL",
        status="INACTIVE",
        employment_status="LEFT",
        employment_type="FULL_TIME",
        hire_date=date(2025, 1, 5),
    )

    save_person_identity(person_id=emp_a.pk, id_number=VALID_ID_1, actor=manager)
    save_person_identity(person_id=emp_b.pk, id_number=VALID_ID_2, actor=manager)
    save_person_identity(person_id=emp_c.pk, id_number=VALID_ID_3, actor=manager)
    save_person_identity(person_id=emp_d.pk, id_number=VALID_ID_4, actor=manager)

    Resignation.objects.create(
        person=emp_c, last_working_date=date(2026, 11, 18), status="APPROVED"
    )
    Resignation.objects.create(
        person=emp_d, last_working_date=date(2026, 10, 20), status="APPROVED"
    )

    return {
        "company": company,
        "entity_cq": entity_cq,
        "entity_cc": entity_cc,
        "hr_user": hr_user,
        "viewer": viewer,
        "manager": manager,
        "sensitive_manager": sensitive_manager,
        "emp_a": emp_a,
        "emp_b": emp_b,
        "emp_c": emp_c,
        "emp_d": emp_d,
    }


def _seed_month_calendar(company: Organization, actor, year: int, month: int) -> list[date]:
    days_in_month = calendar.monthrange(year, month)[1]
    workdays: list[date] = []
    for d in range(1, days_in_month + 1):
        day = date(year, month, d)
        is_work = day.weekday() < 5
        CompanyCalendarDay.objects.update_or_create(
            company=company,
            day=day,
            defaults={"is_working_day": is_work, "source": "MANUAL", "updated_by": actor},
        )
        if is_work:
            workdays.append(day)
    return workdays


def _client_for(user) -> Client:
    c = Client()
    c.force_login(user)
    ident = FeishuIdentity.objects.filter(user=user).first()
    if ident is not None:
        session = c.session
        session["iam_identity_id"] = ident.pk
        session["iam_auth_version"] = user.auth_version
        session.save()
    return c


def test_permission_isolation_and_plaintext_id_export_redline(loop4_env):
    hr_c = _client_for(loop4_env["hr_user"])
    viewer_c = _client_for(loop4_env["viewer"])
    mgr_c = _client_for(loop4_env["manager"])
    sens_c = _client_for(loop4_env["sensitive_manager"])
    emp_a = loop4_env["emp_a"]
    ent = loop4_env["entity_cq"]

    # 普通人事完全无权访问任何五险接口（含人员详情五险接口）
    assert hr_c.get("/api/v1/payroll/social-security/overview?month=2026-11").status_code == 403
    assert hr_c.get(f"/api/v1/payroll/social-security/people/{emp_a.pk}/summary").status_code == 403
    assert hr_c.get("/api/v1/payroll/social-security/profiles").status_code == 403

    # 只读账号可查但写操作一律 403
    ov = viewer_c.get("/api/v1/payroll/social-security/overview?month=2026-11")
    assert ov.status_code == 200
    assert ov.json()["capabilities"]["can_view"] is True
    assert ov.json()["capabilities"]["can_manage"] is False
    assert (
        viewer_c.post(
            "/api/v1/payroll/social-security/profiles/save",
            data=json.dumps(
                {
                    "person_id": emp_a.pk,
                    "payroll_entity_id": ent.pk,
                    "city": "重庆",
                    "contribution_base": "5000.00",
                }
            ),
            content_type="application/json",
        ).status_code
        == 403
    )

    # 先由经办人生成待办
    assert (
        mgr_c.post(
            "/api/v1/payroll/social-security/tasks/sync",
            data=json.dumps({"month": "2026-11"}),
            content_type="application/json",
        ).status_code
        == 200
    )

    # 默认脱敏导出：只读员可导出，且不含明文身份证
    masked_exp = viewer_c.post(
        "/api/v1/payroll/social-security/tasks/export",
        data=json.dumps({"month": "2026-11", "include_plaintext_id": False}),
        content_type="application/json",
    )
    assert masked_exp.status_code == 200
    csv_masked = masked_exp.json()["content_csv"]
    assert csv_masked.startswith("\ufeff")
    assert VALID_ID_1 not in csv_masked
    assert "500103********1235" in csv_masked

    # 无 export_sensitive_payroll 权限请求明文身份证导出 -> 403
    assert (
        mgr_c.post(
            "/api/v1/payroll/social-security/tasks/export",
            data=json.dumps({"month": "2026-11", "include_plaintext_id": True}),
            content_type="application/json",
        ).status_code
        == 403
    )

    # 具备 export_sensitive_payroll 权限可受控明文导出，且公共 BusinessOperation 不含明文
    plain_exp = sens_c.post(
        "/api/v1/payroll/social-security/tasks/export",
        data=json.dumps({"month": "2026-11", "include_plaintext_id": True}),
        content_type="application/json",
    )
    assert plain_exp.status_code == 200
    assert VALID_ID_1 in plain_exp.json()["content_csv"]
    op = (
        BusinessOperation.objects.filter(action="payroll_social.tasks_exported")
        .order_by("-id")
        .first()
    )
    assert op is not None
    assert VALID_ID_1 not in json.dumps(op.after, ensure_ascii=False)


def test_profile_base_history_optimistic_lock_and_person_summary(loop4_env):
    mgr_c = _client_for(loop4_env["manager"])
    ent = loop4_env["entity_cq"]
    emp_a = loop4_env["emp_a"]

    # 新建五险档案并记录初始基数
    res1 = mgr_c.post(
        "/api/v1/payroll/social-security/profiles/save",
        data=json.dumps(
            {
                "person_id": emp_a.pk,
                "payroll_entity_id": ent.pk,
                "city": "重庆",
                "agency": "重庆两江新区社保局",
                "contribution_base": "4800.00",
                "base_effective_month": "2026-11",
                "base_change_reason": "入职初始基数",
                "status": "PENDING_ADD",
            }
        ),
        content_type="application/json",
    )
    assert res1.status_code == 200, res1.content
    p1 = res1.json()
    assert p1["version"] == 1
    assert p1["contribution_base"] == "4800.00"
    assert len(p1["base_histories"]) == 1

    # 调基 -> 新增调基历史，版本递增
    res2 = mgr_c.post(
        "/api/v1/payroll/social-security/profiles/save",
        data=json.dumps(
            {
                "person_id": emp_a.pk,
                "payroll_entity_id": ent.pk,
                "city": "重庆",
                "agency": "重庆两江新区社保局",
                "contribution_base": "5600.00",
                "base_effective_month": "2026-12",
                "base_change_reason": "年度基数调整",
                "status": "INSURED",
                "version": 1,
            }
        ),
        content_type="application/json",
    )
    assert res2.status_code == 200
    p2 = res2.json()
    assert p2["version"] == 2
    assert len(p2["base_histories"]) == 2
    assert PayrollSocialBaseHistory.objects.filter(profile_id=p2["id"]).count() == 2

    # 乐观锁冲突 -> 409
    stale = mgr_c.post(
        "/api/v1/payroll/social-security/profiles/save",
        data=json.dumps(
            {
                "person_id": emp_a.pk,
                "payroll_entity_id": ent.pk,
                "city": "重庆",
                "contribution_base": "6000.00",
                "version": 1,
            }
        ),
        content_type="application/json",
    )
    assert stale.status_code == 409

    # 人员详情页只读接口返回档案
    summary = mgr_c.get(f"/api/v1/payroll/social-security/people/{emp_a.pk}/summary")
    assert summary.status_code == 200
    assert summary.json()["has_profile"] is True
    assert summary.json()["profile"]["contribution_base"] == "5600.00"

    # 公共审计严禁含基数明文金额
    op = (
        BusinessOperation.objects.filter(action="payroll_social.profile_saved")
        .order_by("-id")
        .first()
    )
    assert op is not None
    assert "5600" not in json.dumps(op.after, ensure_ascii=False)


def test_two_round_tasks_receipt_driven_state_machine_and_controlled_file_access(loop4_env):
    mgr_c = _client_for(loop4_env["manager"])
    viewer_c = _client_for(loop4_env["viewer"])
    hr_c = _client_for(loop4_env["hr_user"])
    ent = loop4_env["entity_cq"]
    emp_a = loop4_env["emp_a"]
    emp_b = loop4_env["emp_b"]
    emp_c = loop4_env["emp_c"]

    # 预设 emp_c 为在保，触发当月离职减员待办
    PayrollSocialSecurityProfile.objects.create(
        person=emp_c,
        payroll_entity=ent,
        city="重庆",
        start_month=date(2025, 3, 1),
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.INSURED,
    )

    # 同步生成 2026-11 两轮增减员待办（幂等）
    sync1 = mgr_c.post(
        "/api/v1/payroll/social-security/tasks/sync",
        data=json.dumps({"month": "2026-11"}),
        content_type="application/json",
    )
    assert sync1.status_code == 200, sync1.content
    d1 = sync1.json()
    assert d1["first_half_created"] >= 1
    assert d1["second_half_created"] == 1
    assert d1["remove_created"] == 1

    # 二次同步幂等，不重复创建
    sync2 = mgr_c.post(
        "/api/v1/payroll/social-security/tasks/sync",
        data=json.dumps({"month": "2026-11"}),
        content_type="application/json",
    )
    assert sync2.status_code == 200
    assert sync2.json()["created_count"] == 0

    # 红线校验：入离职同步绝不自动将档案改为 INSURED 或 STOPPED！
    prof_a = PayrollSocialSecurityProfile.objects.get(person=emp_a)
    prof_b = PayrollSocialSecurityProfile.objects.get(person=emp_b)
    prof_c = PayrollSocialSecurityProfile.objects.get(person=emp_c)
    assert prof_a.status == PayrollSocialSecurityProfile.Status.PENDING_ADD
    assert prof_b.status == PayrollSocialSecurityProfile.Status.PENDING_ADD
    assert prof_c.status == PayrollSocialSecurityProfile.Status.PENDING_REMOVE

    task_a = PayrollSocialChangeTask.objects.get(
        person=emp_a, month=date(2026, 11, 1), task_type="ADD"
    )
    task_b = PayrollSocialChangeTask.objects.get(
        person=emp_b, month=date(2026, 11, 1), task_type="ADD"
    )
    task_c = PayrollSocialChangeTask.objects.get(
        person=emp_c, month=date(2026, 11, 1), task_type="REMOVE"
    )
    assert task_a.batch_round == PayrollSocialChangeTask.BatchRound.FIRST_HALF
    assert task_b.batch_round == PayrollSocialChangeTask.BatchRound.SECOND_HALF_NEXT_MONTH
    assert task_c.batch_round == PayrollSocialChangeTask.BatchRound.MONTHLY_REMOVE

    # 下半月一键合并至次月上半月
    merge_res = mgr_c.post(
        "/api/v1/payroll/social-security/tasks/merge-next-month",
        data=json.dumps({"month": "2026-11", "task_ids": [task_b.pk]}),
        content_type="application/json",
    )
    assert merge_res.status_code == 200
    assert merge_res.json()["merged_count"] == 1
    task_b.refresh_from_db()
    assert task_b.batch_round == PayrollSocialChangeTask.BatchRound.MERGED_NEXT_FIRST_HALF
    assert task_b.merged_into_month == date(2026, 12, 1)
    assert PayrollSocialChangeTask.objects.filter(
        person=emp_b,
        month=date(2026, 12, 1),
        task_type="ADD",
        batch_round=PayrollSocialChangeTask.BatchRound.FIRST_HALF,
    ).exists()

    # 1) emp_a: 标记已提交 -> 上传受控 PNG 回执确认办结 -> 驱动档案转为 INSURED
    sub_res = mgr_c.post(
        f"/api/v1/payroll/social-security/tasks/{task_a.pk}/submit",
        data=json.dumps({"version": task_a.version, "note": "网报已提交"}),
        content_type="application/json",
    )
    assert sub_res.status_code == 200
    assert sub_res.json()["status"] == "SUBMITTED"
    new_ver = sub_res.json()["version"]

    comp_res = mgr_c.post(
        f"/api/v1/payroll/social-security/tasks/{task_a.pk}/complete",
        data={
            "version": str(new_ver),
            "effective_month": "2026-11",
            "note": "增员回执已下载归档",
            "receipt": SimpleUploadedFile("add-receipt.png", MINIMAL_PNG, content_type="image/png"),
        },
    )
    assert comp_res.status_code == 200, comp_res.content
    comp_body = comp_res.json()
    assert comp_body["status"] == "SUCCEEDED"
    receipt_file_id = comp_body["receipt_file_id"]
    assert receipt_file_id is not None

    prof_a.refresh_from_db()
    assert prof_a.status == PayrollSocialSecurityProfile.Status.INSURED
    assert prof_a.start_month == date(2026, 11, 1)

    # 已办结锁定：禁止重复提交、办结或标失败
    assert (
        mgr_c.post(
            f"/api/v1/payroll/social-security/tasks/{task_a.pk}/fail",
            data=json.dumps({"version": comp_body["version"], "failure_reason": "误操作"}),
            content_type="application/json",
        ).status_code
        == 409
    )

    # 受控回执文件鉴权：有五险只读权可下载（200），普通 HR 403！
    assert (
        comp_body["receipt_download_url"]
        == f"/api/v1/integrations/files/{receipt_file_id}/download"
    )
    assert viewer_c.get(comp_body["receipt_download_url"]).status_code == 200
    assert hr_c.get(comp_body["receipt_download_url"]).status_code == 403

    # 2) emp_c: 登记办理失败 -> 档案置为 EXCEPTION -> 重新提交 -> 回执办结 -> STOPPED
    fail_res = mgr_c.post(
        f"/api/v1/payroll/social-security/tasks/{task_c.pk}/fail",
        data=json.dumps({"version": task_c.version, "failure_reason": "医保系统维护驳回"}),
        content_type="application/json",
    )
    assert fail_res.status_code == 200
    prof_c.refresh_from_db()
    assert prof_c.status == PayrollSocialSecurityProfile.Status.EXCEPTION

    resub = mgr_c.post(
        f"/api/v1/payroll/social-security/tasks/{task_c.pk}/submit",
        data=json.dumps({"version": fail_res.json()["version"], "note": "重新提交停保"}),
        content_type="application/json",
    )
    assert resub.status_code == 200
    comp_c = mgr_c.post(
        f"/api/v1/payroll/social-security/tasks/{task_c.pk}/complete",
        data={
            "version": str(resub.json()["version"]),
            "effective_month": "2026-11",
            "receipt": SimpleUploadedFile(
                "stop-receipt.png", MINIMAL_PNG, content_type="image/png"
            ),
        },
    )
    assert comp_c.status_code == 200
    prof_c.refresh_from_db()
    assert prof_c.status == PayrollSocialSecurityProfile.Status.STOPPED
    assert prof_c.stop_month == date(2026, 11, 1)


def test_stop_reminder_fail_closed_and_unified_notification_center(loop4_env):
    mgr_c = _client_for(loop4_env["manager"])
    hr_c = _client_for(loop4_env["hr_user"])
    ent = loop4_env["entity_cq"]
    emp_c = loop4_env["emp_c"]

    PayrollSocialSecurityProfile.objects.create(
        person=emp_c,
        payroll_entity=ent,
        city="重庆",
        start_month=date(2025, 3, 1),
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.INSURED,
    )

    # 未配置企业工作日历 -> 严格 422 阻断
    missing_cal = mgr_c.get("/api/v1/payroll/social-security/stop-reminders?month=2026-11")
    assert missing_cal.status_code == 422

    # 补齐 2026-11 企业工作日历
    workdays = _seed_month_calendar(loop4_env["company"], loop4_env["manager"], 2026, 11)
    rem_res = mgr_c.get("/api/v1/payroll/social-security/stop-reminders?month=2026-11")
    assert rem_res.status_code == 200
    body = rem_res.json()
    assert body["third_last_working_day"] == workdays[-3].isoformat()
    assert body["pending_count"] == 1
    assert body["items"][0]["person_id"] == emp_c.pk

    # 推送停保预警 -> 统一通知中心可见（且仅五险权限用户可见，普通 HR 不可见）
    push_res = mgr_c.post(
        "/api/v1/payroll/social-security/stop-reminders/push",
        data=json.dumps({"month": "2026-11"}),
        content_type="application/json",
    )
    assert push_res.status_code == 200
    assert push_res.json()["recipient_count"] >= 1
    assert PayrollSocialSecurityNotice.objects.filter(notice_kind="STOP_REMINDER").exists()

    notif_mgr = mgr_c.get("/api/v1/annotation-projects/notifications?status=unread").json()
    assert any(item["kind"] == "payroll_social_security_push" for item in notif_mgr["items"])
    notif_hr = hr_c.get("/api/v1/annotation-projects/notifications?status=unread").json()
    assert not any(item["kind"] == "payroll_social_security_push" for item in notif_hr["items"])


def test_mixed_cq_xls_and_cd_xlsx_import_reconciliation_overdue_and_no_housing_fund(loop4_env):
    mgr_c = _client_for(loop4_env["manager"])
    ent = loop4_env["entity_cq"]
    emp_a = loop4_env["emp_a"]
    emp_b = loop4_env["emp_b"]
    emp_c = loop4_env["emp_c"]
    emp_d = loop4_env["emp_d"]

    # 档案设置：emp_a 在保（正常），emp_b 在保（故意漏缴触发预警1），
    # emp_c 已停保（多缴触发预警2），emp_d 10月已离职（逾期公司承担）
    PayrollSocialSecurityProfile.objects.create(
        person=emp_a,
        payroll_entity=ent,
        city="重庆",
        start_month=date(2026, 10, 1),
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.INSURED,
    )
    PayrollSocialSecurityProfile.objects.create(
        person=emp_b,
        payroll_entity=ent,
        city="重庆",
        start_month=date(2026, 10, 1),
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.INSURED,
    )
    PayrollSocialSecurityProfile.objects.create(
        person=emp_c,
        payroll_entity=ent,
        city="重庆",
        start_month=date(2025, 3, 1),
        stop_month=date(2026, 10, 1),
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.STOPPED,
    )
    PayrollSocialSecurityProfile.objects.create(
        person=emp_d,
        payroll_entity=ent,
        city="重庆",
        start_month=date(2025, 1, 1),
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.INSURED,
    )

    # 先写入 emp_a 上月（2026-10）汇总 300 元，使本月（2026-11）总额大幅波动触发 AMOUNT_FLUCTUATION
    ident_a = PayrollPersonIdentity.objects.get(person=emp_a)
    PayrollSocialMonthlySummary.objects.create(
        payroll_entity=ent,
        fee_month=date(2026, 10, 1),
        person=emp_a,
        id_number_digest=ident_a.id_number_digest,
        id_number_masked=ident_a.id_number_masked,
        employee_no_snapshot=emp_a.employee_no,
        person_name_snapshot=emp_a.name,
        personal_pension=Decimal("100.00"),
        personal_medical=Decimal("50.00"),
        personal_unemployment=Decimal("10.00"),
        personal_total=Decimal("160.00"),
        company_total=Decimal("140.00"),
        detail_row_count=3,
    )

    # (1) 公积金文件强拦截测试
    hf_xlsx = _build_xlsx(
        [
            ["姓名", "证件号码", "缴费工资", "缴费基数", "费率", "应缴费额"],
            ["张早入", VALID_ID_1, 5000, 5000, "0.05", 250],
        ]
    )
    hf_preview = mgr_c.post(
        f"/api/v1/payroll/social-security/payments/preview?payroll_entity_id={ent.pk}&default_month=2026-11",
        data={
            "files": SimpleUploadedFile(
                "2026-11——住房公积金（个人）.xlsx",
                hf_xlsx,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert hf_preview.status_code == 200
    assert hf_preview.json()["can_confirm"] is False
    assert hf_preview.json()["error_count"] >= 1
    assert "公积金" in hf_preview.json()["errors"][0]["message"]

    # (2) 构造真实二进制重庆 16 列 .xls + 重庆 10 列税票 .xls + 成都 7 列 .xlsx 混合导入
    cq16_xls = _build_biff5_xls(
        [
            [
                "姓名",
                "证件类型",
                "证件号码",
                "社保经办机构",
                "征收项目",
                "征收品目",
                "费款所属期起",
                "费款所属期止",
                "缴费工资",
                "缴费基数",
                "费率",
                "应缴费额",
            ],
            # emp_a: 养老个人 400 + 单位 800 + 基本医疗个人 100 + 大额个人 5 + 失业个人 25 + 工伤 20
            [
                "张早入",
                "居民身份证",
                VALID_ID_1,
                "两江社保",
                "社会保险费",
                "基本养老保险(个人)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.08,
                400,
            ],
            [
                "张早入",
                "居民身份证",
                VALID_ID_1,
                "两江社保",
                "社会保险费",
                "基本养老保险(单位)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.16,
                800,
            ],
            [
                "张早入",
                "居民身份证",
                VALID_ID_1,
                "两江社保",
                "社会保险费",
                "基本医疗保险(个人)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.02,
                100,
            ],
            [
                "张早入",
                "居民身份证",
                VALID_ID_1,
                "两江社保",
                "社会保险费",
                "大额医疗互助(个人)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.001,
                5,
            ],
            [
                "张早入",
                "居民身份证",
                VALID_ID_1,
                "两江社保",
                "社会保险费",
                "失业保险(个人)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.005,
                25,
            ],
            [
                "张早入",
                "居民身份证",
                VALID_ID_1,
                "两江社保",
                "社会保险费",
                "工伤保险(单位)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.004,
                20,
            ],
            # emp_a 跨月补缴 2026-10 养老个人 100（归属 2026-10 且标 is_backpay=True）
            [
                "张早入",
                "居民身份证",
                VALID_ID_1,
                "两江社保",
                "社会保险费",
                "基本养老保险(个人)",
                "2026-10-01",
                "2026-10-31",
                5000,
                5000,
                0.08,
                100,
            ],
            # emp_c: 姓名写错（NAME_MISMATCH）且状态已停保（STOPPED_OR_UNENROLLED_OVERPAID）
            [
                "王错名",
                "居民身份证",
                VALID_ID_3,
                "两江社保",
                "社会保险费",
                "基本养老保险(个人)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.08,
                300,
            ],
            # emp_d: 10月已离职却在11月有实缴 -> 触发离职逾期公司承担费用台账
            [
                "赵前月离",
                "居民身份证",
                VALID_ID_4,
                "两江社保",
                "社会保险费",
                "基本养老保险(个人)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.08,
                400,
            ],
            [
                "赵前月离",
                "居民身份证",
                VALID_ID_4,
                "两江社保",
                "社会保险费",
                "基本养老保险(单位)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.16,
                800,
            ],
            # 异常身份证校验码 -> 触发 IDENTITY_OR_DUPLICATE + 不在册多缴
            [
                "未知人",
                "居民身份证",
                INVALID_ID,
                "两江社保",
                "社会保险费",
                "基本养老保险(个人)",
                "2026-11-01",
                "2026-11-30",
                5000,
                5000,
                0.08,
                200,
            ],
            ["合计", "", "", "", "", "", "", "", "", "", "", 3150],
        ]
    )

    cq10_tax_xls = _build_biff5_xls(
        [
            [
                "电子税票号码",
                "征收项目",
                "征收品目",
                "实缴金额",
                "费款所属期起",
                "费款所属期止",
                "入库日期",
                "缴款日期",
                "开票日期",
                "经办机构",
            ],
            [
                "CQTAX2026110001",
                "社会保险费",
                "五险合计",
                3050.00,
                "2026-11-01",
                "2026-11-30",
                "2026-11-20",
                "2026-11-20",
                "2026-11-20",
                "重庆税务",
            ],
        ]
    )

    # 成都 7 列 .xlsx（先测试无法自动解析文件名，再用 file_overrides_json 覆盖）
    cd7_xlsx = _build_xlsx(
        [
            ["姓名", "证件类型", "证件号码", "缴费工资", "缴费基数", "费率", "应缴费额"],
            ["张早入", "居民身份证", VALID_ID_1, 5000, 5000, "0.069", 345],
        ]
    )

    # 未传 override 时，成都未知文件名报 needs_label_confirmation
    need_ov = mgr_c.post(
        f"/api/v1/payroll/social-security/payments/preview?payroll_entity_id={ent.pk}&default_month=2026-11",
        data={
            "files": SimpleUploadedFile(
                "chengdu_unknown.xlsx",
                cd7_xlsx,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert need_ov.status_code == 200
    assert need_ov.json()["can_confirm"] is False
    assert need_ov.json()["files"][0]["needs_label_confirmation"] is True

    # 带 override 混合上传全部 3 个文件（.xls + .xls + .xlsx）
    overrides = {
        "chengdu_unknown.xlsx": {
            "fee_month": "2026-11",
            "insurance_type": "MEDICAL",
            "payer_side": "COMPANY",
        }
    }
    upload_files = [
        SimpleUploadedFile("cq16-202611.xls", cq16_xls, content_type="application/vnd.ms-excel"),
        SimpleUploadedFile(
            "cq10-tax-202611.xls", cq10_tax_xls, content_type="application/vnd.ms-excel"
        ),
        SimpleUploadedFile(
            "chengdu_unknown.xlsx",
            cd7_xlsx,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    ]
    preview_ok = mgr_c.post(
        f"/api/v1/payroll/social-security/payments/preview?payroll_entity_id={ent.pk}&default_month=2026-11",
        data={"files": upload_files, "file_overrides_json": json.dumps(overrides)},
    )
    assert preview_ok.status_code == 200, preview_ok.content
    pv = preview_ok.json()
    assert pv["can_confirm"] is True
    assert pv["file_count"] == 3
    assert pv["new_detail_rows"] == 12  # CQ16 11条 + CD7 1条（合计行自动跳过）
    assert pv["backpay_row_count"] == 1
    assert pv["tax_receipt_count"] == 1

    # 确认导入入库
    confirm_files = [
        SimpleUploadedFile("cq16-202611.xls", cq16_xls, content_type="application/vnd.ms-excel"),
        SimpleUploadedFile(
            "cq10-tax-202611.xls", cq10_tax_xls, content_type="application/vnd.ms-excel"
        ),
        SimpleUploadedFile(
            "chengdu_unknown.xlsx",
            cd7_xlsx,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    ]
    confirm_res = mgr_c.post(
        f"/api/v1/payroll/social-security/payments/confirm?payroll_entity_id={ent.pk}&default_month=2026-11",
        data={
            "files": confirm_files,
            "file_overrides_json": json.dumps(overrides),
            "note": "11月重庆+成都混合导入",
        },
    )
    assert confirm_res.status_code == 200, confirm_res.content
    cf = confirm_res.json()
    assert cf["batch"]["imported_detail_rows"] == 12
    assert cf["batch"]["tax_receipt_count"] == 1
    assert "2026-10" in cf["affected_fee_months"]
    assert "2026-11" in cf["affected_fee_months"]

    # 验证幂等去重：原样再次上传应全部跳过重复（confirm 409）
    dup_files = [
        SimpleUploadedFile("cq16-202611.xls", cq16_xls, content_type="application/vnd.ms-excel"),
        SimpleUploadedFile(
            "cq10-tax-202611.xls", cq10_tax_xls, content_type="application/vnd.ms-excel"
        ),
    ]
    dup_confirm = mgr_c.post(
        f"/api/v1/payroll/social-security/payments/confirm?payroll_entity_id={ent.pk}&default_month=2026-11",
        data={"files": dup_files},
    )
    assert dup_confirm.status_code == 409

    # 验证按人五险月度台账：emp_a 的基本医疗(100)+大额医疗(5)=105，税票(3050)绝不重复计入按人扣款！
    ledger_res = mgr_c.get(
        f"/api/v1/payroll/social-security/payments/ledger?fee_month=2026-11&entity_id={ent.pk}"
    )
    assert ledger_res.status_code == 200
    ledger = ledger_res.json()
    assert ledger["tax_receipt_count"] == 1
    assert ledger["tax_receipt_total"] == "3050.00"
    assert PayrollSocialTaxReceipt.objects.count() == 1

    sum_a = next(s for s in ledger["summaries"] if s["person_id"] == emp_a.pk)
    assert sum_a["personal_pension"] == "400.00"
    assert sum_a["personal_medical"] == "105.00"  # 基本医疗 100 + 大额医疗 5
    assert sum_a["personal_unemployment"] == "25.00"
    assert sum_a["personal_total"] == "530.00"
    assert sum_a["company_total"] == "1165.00"  # 养老单位 800 + 工伤 20 + 成都医疗单位 345

    # 验证全部 5 类智能对账预警均准确命中！
    alert_kinds = {a["alert_kind"] for a in ledger["alerts"]}
    assert alert_kinds == {
        "INSURED_MISSING_PAYMENT",  # emp_b 在保漏缴
        "STOPPED_OR_UNENROLLED_OVERPAID",  # emp_c 停保多缴 / emp_d 离职逾期 / 未知人不在册
        "NAME_MISMATCH",  # emp_c 王错名 != 王当月离
        "IDENTITY_OR_DUPLICATE",  # INVALID_ID 校验码错误
        "AMOUNT_FLUCTUATION",  # emp_a 300 -> 1695 波动超标
    }

    # 验证离职逾期公司承担费用台账（emp_d 10月离职却在11月有实缴 400+800=1200）
    assert ledger["overdue_expense_count"] == 1
    assert ledger["overdue_expense_total"] == "1200.00"
    overdue = PayrollSocialOverdueCompanyExpense.objects.get(
        person=emp_d, fee_month=date(2026, 11, 1)
    )
    assert overdue.personal_amount == Decimal("400.00")
    assert overdue.company_amount == Decimal("800.00")
    assert overdue.total_amount == Decimal("1200.00")

    # 验证薪资二期只读接口自动排除离职逾期公司承担记录（绝不向离职员工扣成负实发）
    phase2_rows = payroll_services.read_social_security_monthly_ledger(
        fee_month="2026-11", entity_id=ent.pk
    )
    phase2_pids = {r["person_id"] for r in phase2_rows}
    assert emp_a.pk in phase2_pids
    assert emp_d.pk not in phase2_pids

    # 验证核验关闭预警 & 推送预警通知 & 导出月度台账和离职逾期 CSV
    target_alert = ledger["alerts"][0]
    res_alert = mgr_c.post(
        f"/api/v1/payroll/social-security/alerts/{target_alert['id']}/resolve",
        data=json.dumps({"resolve_note": "已与社保专员核对确认"}),
        content_type="application/json",
    )
    assert res_alert.status_code == 200
    assert res_alert.json()["is_resolved"] is True

    push_alerts = mgr_c.post(
        "/api/v1/payroll/social-security/alerts/push",
        data=json.dumps({"fee_month": "2026-11", "entity_id": ent.pk}),
        content_type="application/json",
    )
    assert push_alerts.status_code == 200

    exp_ledger = mgr_c.post(
        "/api/v1/payroll/social-security/ledger/export",
        data=json.dumps({"fee_month": "2026-11", "entity_id": ent.pk}),
        content_type="application/json",
    )
    assert exp_ledger.status_code == 200
    assert exp_ledger.json()["content_csv"].startswith("\ufeff")
    assert VALID_ID_1 not in exp_ledger.json()["content_csv"]

    exp_overdue = mgr_c.post(
        "/api/v1/payroll/social-security/overdue-expenses/export",
        data=json.dumps({"fee_month": "2026-11", "entity_id": ent.pk}),
        content_type="application/json",
    )
    assert exp_overdue.status_code == 200
    assert "赵前月离" in exp_overdue.json()["content_csv"]


def test_cli_restricted_scope_and_zero_plaintext_replay_including_receipt_upload(loop4_env):
    from modules.assistant.models import CommandExecution
    from modules.assistant.services import command_manifest

    manifest = command_manifest()
    by_id = {c["command_id"]: c for c in manifest["commands"]}
    for preset in manifest["scope_presets"]:
        assert "payroll:social-security:read" not in set(preset["scopes"]), preset["name"]

    mgr = loop4_env["manager"]
    browser = _client_for(mgr)
    anon = Client()
    scopes = [
        "payroll:social-security:read",
        "payroll:social-security:write",
        "payroll:social-security:export",
    ]
    device = cli_post(
        anon, CLI_BASE + "/device-requests", {"device_name": "Loop4-CLI", "scopes": scopes}
    ).json()["data"]
    path = f"{CLI_BASE}/device-requests/{device['id']}"
    consent = cli_post(browser, path + "/consent", {"approved": True, "scopes": scopes})
    assert consent.status_code == 200, consent.content
    tokens = cli_post(anon, path + "/token", {"device_secret": device["device_secret"]}).json()[
        "data"
    ]
    auth = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}

    # 1) CLI 同步两轮待办
    idem_sync = f"loop4-sync-{uuid.uuid4()}"
    r_sync = anon.post(
        "/api/v1/assistant/commands/payroll.social-security.tasks.sync/invoke",
        data=json.dumps(
            {
                "params": {"month": "2026-11"},
                "idempotency_key": idem_sync,
                "operation_revision": by_id["payroll.social-security.tasks.sync"][
                    "operation_revision"
                ],
            }
        ),
        content_type="application/json",
        **auth,
    )
    assert r_sync.status_code == 200, r_sync.content

    task_a = PayrollSocialChangeTask.objects.get(
        person=loop4_env["emp_a"], month=date(2026, 11, 1), task_type="ADD"
    )

    # 2) CLI 上传受控回执办结（验证 staged=True 不会报 durable atomic 嵌套错，且支持幂等回放）
    idem_comp = f"loop4-comp-{uuid.uuid4()}"
    comp_url = "/api/v1/assistant/commands/payroll.social-security.tasks.complete/upload"
    comp_rev = by_id["payroll.social-security.tasks.complete"]["operation_revision"]
    r_comp1 = anon.post(
        comp_url,
        data={
            "params_json": json.dumps(
                {
                    "task_id": task_a.pk,
                    "version": task_a.version,
                    "receipt": "cli-receipt.png",
                    "effective_month": "2026-11",
                }
            ),
            "idempotency_key": idem_comp,
            "operation_revision": comp_rev,
            "file": SimpleUploadedFile("cli-receipt.png", MINIMAL_PNG, content_type="image/png"),
        },
        **auth,
    )
    assert r_comp1.status_code == 200, r_comp1.content
    assert r_comp1.json()["data"]["status"] == "SUCCEEDED"

    # 幂等重放
    r_comp2 = anon.post(
        comp_url,
        data={
            "params_json": json.dumps(
                {
                    "task_id": task_a.pk,
                    "version": task_a.version,
                    "receipt": "cli-receipt.png",
                    "effective_month": "2026-11",
                }
            ),
            "idempotency_key": idem_comp,
            "operation_revision": comp_rev,
            "file": SimpleUploadedFile("cli-receipt.png", MINIMAL_PNG, content_type="image/png"),
        },
        **auth,
    )
    assert r_comp2.status_code == 200, r_comp2.content
    assert r_comp2.json()["data"]["id"] == task_a.pk

    # 3) CLI 导出月度台账并验证 CommandExecution.result_reference 零明文（不存 CSV 正文）
    idem_exp = f"loop4-exp-{uuid.uuid4()}"
    exp_rev = by_id["payroll.social-security.tasks.export"]["operation_revision"]
    r_exp1 = anon.post(
        "/api/v1/assistant/commands/payroll.social-security.tasks.export/invoke",
        data=json.dumps(
            {
                "params": {"month": "2026-11", "include_plaintext_id": False},
                "idempotency_key": idem_exp,
                "operation_revision": exp_rev,
            }
        ),
        content_type="application/json",
        **auth,
    )
    assert r_exp1.status_code == 200, r_exp1.content
    exec_row = CommandExecution.objects.get(
        command_id="payroll.social-security.tasks.export", idempotency_key=idem_exp
    )
    assert set(exec_row.result_reference.keys()) == {"audit_log_id"}

    # 回放绝不返回明文 CSV，仅返回审计摘要与 SHA256
    r_exp2 = anon.post(
        "/api/v1/assistant/commands/payroll.social-security.tasks.export/invoke",
        data=json.dumps(
            {
                "params": {"month": "2026-11", "include_plaintext_id": False},
                "idempotency_key": idem_exp,
                "operation_revision": exp_rev,
            }
        ),
        content_type="application/json",
        **auth,
    )
    assert r_exp2.status_code == 200
    assert r_exp2.json()["data"]["content_csv"] == ""
    assert r_exp2.json()["data"]["export_sha256"] == r_exp1.json()["data"]["export_sha256"]

    # 敏感审计日志中已留存完整审计记录
    assert PayrollSensitiveAuditLog.objects.filter(action="payroll_social.tasks_exported").exists()
