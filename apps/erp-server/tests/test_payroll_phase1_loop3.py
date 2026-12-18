"""MMOS 2.16.0 薪资体系一期闭环三端到端验收测试（覆盖 §6.1–§6.5 与 §12 全部验收用例）。"""

from __future__ import annotations

import io
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.utils import timezone
from ninja.errors import HttpError
from openpyxl import Workbook

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.annotation.models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceMonthRow,
    Customer,
    Project,
    ProjectIncentivePlan,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import (
    Candidate,
    CandidateNumberReservation,
    EmploymentAssignment,
    Person,
)
from modules.iam.models import (
    AuthorizationBinding,
    BusinessPermissionCutover,
    FeishuIdentity,
    RoleProfile,
    User,
)
from modules.integration.models import (
    ApprovalDisplayMetadata,
    FeishuPersonalAttendanceRead,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationInboxEvent,
    ProjectIncentiveSource,
)
from modules.integration.services import attendance_source_columns, hr_approval_codes_snapshot
from modules.organization.models import CompanyCalendarDay, Organization, Position
from modules.payroll.cli import cli_write, cli_write_result
from modules.payroll.models import (
    PayrollAttendanceCycle,
    PayrollEntity,
    PayrollLineSegment,
    PayrollPersonProfile,
    PayrollSensitiveAuditLog,
    TrainingSubsidyPayable,
)
from modules.payroll.services import (
    create_payroll_profile,
    sealed_attendance_fusion_for_month,
)
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytestmark = pytest.mark.django_db
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _encryption_settings():
    return {
        "HR_BANK_ACCOUNT_ENCRYPTION_KEYS": {"v1": Fernet.generate_key().decode()},
        "HR_BANK_ACCOUNT_ACTIVE_KEY": "v1",
        "HR_BANK_ACCOUNT_LOOKUP_KEY": "B" * 40,
        "PAYROLL_IDENTITY_ENCRYPTION_KEYS": {"v1": Fernet.generate_key().decode()},
        "PAYROLL_IDENTITY_ACTIVE_KEY": "v1",
        "PAYROLL_IDENTITY_LOOKUP_KEY": "I" * 40,
    }


def _client_for(user) -> Client:
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


def _ready_actor(settings, suffix: str):
    activate_granular_permissions()
    user, person = create_ready_actor(settings, suffix=suffix)
    attach_company_fixture(person)
    return user, person


def _grant_loop3_hr(actor_person):
    for code in (
        "payroll.view_payroll_entities",
        "payroll.view_salary_profiles",
        "payroll.manage_salary_profiles",
        "payroll.view_attendance_fusion",
        "payroll.manage_attendance_fusion",
    ):
        grant_operation(actor_person, code, scope="all")


def _ensure_company_and_calendar(actor_user, year: int, month: int, workdays: int = 21):
    company = Organization.objects.filter(organization_type="COMPANY").first()
    if company is None:
        company = Organization.objects.create(
            organization_code="MC_LOOP3",
            organization_name="沐晨测试总部",
            organization_type="COMPANY",
        )
    from calendar import monthrange

    last_day = monthrange(year, month)[1]
    for d in range(1, last_day + 1):
        CompanyCalendarDay.objects.update_or_create(
            company=company,
            day=date(year, month, d),
            defaults={"is_working_day": d <= workdays, "updated_by": actor_user},
        )
    return company


def _make_person(
    company: Organization,
    emp_no: str | None,
    name: str,
    *,
    employment_status: str | None = "EMPLOYED",
    employment_type: str = "FULL_TIME",
    dept_name: str = "标注交付部",
    pos_name: str = "标注专员",
    manager: Person | None = None,
) -> Person:
    dept, _ = Organization.objects.get_or_create(
        organization_code=f"L3_DEPT_{dept_name}",
        defaults={
            "organization_name": dept_name,
            "organization_type": "DEPARTMENT",
            "parent": company,
            "company": company,
        },
    )
    pos, _ = Position.objects.get_or_create(
        position_code=f"L3_POS_{pos_name}",
        defaults={"position_name": pos_name, "organization": dept, "company": company},
    )
    person = Person.objects.create(
        employee_no=emp_no,
        name=name,
        employment_status=employment_status,
        employment_type=employment_type,
        company=company,
        organization=dept,
        position=pos,
        manager=manager,
    )
    EmploymentAssignment.objects.create(
        person=person,
        company=company,
        organization=dept,
        position=pos,
        status="ACTIVE",
        effective_from=date(2026, 1, 1),
    )
    return person


def _make_project(company: Organization, pm: Person, code: str, name: str) -> Project:
    del company
    customer, _ = Customer.objects.get_or_create(
        customer_code="CUST_LOOP3",
        defaults={"customer_name": "闭环三测试客户"},
    )
    return Project.objects.create(
        project_code=code,
        project_name=name,
        customer=customer,
        pm=pm,
    )


def _add_pm_attendance_row(
    *,
    actor_user,
    owner_pm: Person,
    month_start: date,
    ordinal: int,
    raw_values: dict,
    values: dict,
    project: Project | None = None,
    department: Organization | None = None,
    person: Person | None = None,
    make_effective: bool = True,
    source_snapshot: dict | None = None,
) -> tuple[
    AttendanceMonth, AttendanceMonthChange, AttendanceMonthRow, AttendanceMonthEffective | None
]:
    att_month, _ = AttendanceMonth.objects.get_or_create(owner_pm=owner_pm, month=month_start)
    change = AttendanceMonthChange.objects.filter(month=att_month).order_by("-pk").first()
    if change is None:
        now = timezone.now()
        change = AttendanceMonthChange.objects.create(
            month=att_month,
            actor=actor_user,
            submitted_at=now,
            kind="ONLINE",
            status="APPLIED",
            source_snapshot=source_snapshot or {},
            idempotency_key=uuid.uuid4(),
        )
    elif source_snapshot:
        change.source_snapshot = {**change.source_snapshot, **source_snapshot}
        change.save(update_fields=["source_snapshot"])

    row = AttendanceMonthRow.objects.create(
        change=change,
        ordinal=ordinal,
        project=project,
        department=department,
        person=person,
        employee_no=str(raw_values.get("employee_no") or "")[:64],
        name=str(raw_values.get("name") or "")[:128],
        values=values,
        raw_values=raw_values,
        source_record_key=str(ordinal),
    )
    eff = None
    if make_effective and person is not None and (project is not None or department is not None):
        eff = AttendanceMonthEffective.objects.create(
            month=att_month,
            project=project,
            department=department,
            person=person,
            row=row,
            values=values,
            effective_at=timezone.now(),
            submitted_at=timezone.now(),
        )
    return att_month, change, row, eff


def _build_resigned_xlsx_bytes(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_loop3_permissions_isolation_and_capabilities(settings):
    """权限隔离验收：普通人事/PM 403；财务仅只读融合底表；HR 全通；capabilities 同步暴露。"""
    from modules.annotation.services import capabilities

    with override_settings(**_encryption_settings()):
        # LEGACY 模式超管可见、普通账号不可见
        BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
        super_user = User.objects.create(username="l3_super", is_superuser=True, is_active=True)
        plain_user = User.objects.create(username="l3_plain", is_superuser=False, is_active=True)
        assert capabilities(super_user)["operations"]["payroll.view_attendance_fusion"] is True
        assert capabilities(super_user)["operations"]["payroll.manage_attendance_fusion"] is True
        assert capabilities(plain_user)["operations"]["payroll.view_attendance_fusion"] is False

        # GRANULAR 模式：普通 HR 403
        hr_user, hr_person = _ready_actor(settings, "l3_plain_hr")
        grant_operation(hr_person, "hr.view_people", scope="all")
        hr_client = _client_for(hr_user)
        assert (
            hr_client.get(
                "/api/v1/payroll/attendance-fusion/overview", {"month": "2026-11"}
            ).status_code
            == 403
        )
        assert (
            hr_client.post(
                "/api/v1/payroll/attendance-fusion/precheck/run",
                data={"month": "2026-11"},
                content_type="application/json",
            ).status_code
            == 403
        )

        # 仅有 manage 缺少前置依赖 view -> 403
        dep_user, dep_person = _ready_actor(settings, "l3_dep_only")
        grant_operation(dep_person, "payroll.manage_attendance_fusion", scope="all")
        dep_client = _client_for(dep_user)
        assert (
            dep_client.post(
                "/api/v1/payroll/attendance-fusion/precheck/run",
                data={"month": "2026-11"},
                content_type="application/json",
            ).status_code
            == 403
        )

        # 财务仅持有 view_attendance_fusion：可读不可写
        fin_user, fin_person = _ready_actor(settings, "l3_finance_ro")
        grant_operation(fin_person, "payroll.view_attendance_fusion", scope="all")
        fin_client = _client_for(fin_user)
        assert capabilities(fin_user)["operations"]["payroll.view_attendance_fusion"] is True
        assert capabilities(fin_user)["operations"]["payroll.manage_attendance_fusion"] is False
        assert (
            fin_client.get(
                "/api/v1/payroll/attendance-fusion/overview", {"month": "2026-11"}
            ).status_code
            == 200
        )
        assert (
            fin_client.get(
                "/api/v1/payroll/attendance-fusion/rows", {"month": "2026-11"}
            ).status_code
            == 200
        )
        assert (
            fin_client.post(
                "/api/v1/payroll/attendance-fusion/precheck/run",
                data={"month": "2026-11"},
                content_type="application/json",
            ).status_code
            == 403
        )


def test_loop3_new_8_rules_and_grouped_push_to_hr_role(settings):
    """§6.1 + §12 新版 8 条出勤校验完整验收（含规则 6/7/8 与一键推送）。"""
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "l3_rule8_admin")
        _grant_loop3_hr(admin_person)
        client = _client_for(admin_user)
        company = _ensure_company_and_calendar(admin_user, 2026, 11, workdays=21)

        # 配置「人事运营与薪酬部负责人」角色与收件人
        role_group = Group.objects.create(name="人事运营与薪酬部负责人")
        role_profile = RoleProfile.objects.create(group=role_group, is_active=True)
        AuthorizationBinding.objects.create(
            role=role_profile,
            target_type="person",
            person=admin_person,
            is_active=True,
            reason="测试接收预检推送",
        )

        pm = _make_person(
            company, "MCE30001", "王经理", dept_name="项目管理部", pos_name="项目经理"
        )
        p_ok = _make_person(company, "MCE30002", "张三")
        _make_person(company, "MCE30003", "唯一反查人")
        _make_person(company, "MCE30004", "重名反查人")
        _make_person(company, "MCE30005", "重名反查人")

        # 规则 8 三态样本：
        # ① 身份证相同 + 在职编号（正常不报警）
        same_id_active = _make_person(company, "MCE30101", "陈同名", employment_status="EMPLOYED")
        same_id_old = _make_person(company, "MCE30100", "陈同名", employment_status="LEFT")
        save_person_identity(
            person_id=same_id_active.pk, id_number="510104199501011234", actor=admin_user
        )
        save_person_identity(
            person_id=same_id_old.pk, id_number="510104199501011234", actor=admin_user
        )

        # ③ 身份证不同（转人工核验）
        diff_id_a = _make_person(company, "MCE30201", "李重名", employment_status="EMPLOYED")
        diff_id_b = _make_person(company, "MCE30202", "李重名", employment_status="EMPLOYED")
        save_person_identity(
            person_id=diff_id_a.pk, id_number="510104199602022222", actor=admin_user
        )
        save_person_identity(
            person_id=diff_id_b.pk, id_number="510104199703033333", actor=admin_user
        )

        proj_no_plan = _make_project(company, pm, "PRJ-NOPLAN", "无激励审批项目")
        proj_with_plan = _make_project(company, pm, "PRJ-PLAN", "有激励审批项目")
        inc_source = ProjectIncentiveSource.objects.create(
            company=company,
            app_id="app_l3",
            tenant_key="tenant_l3",
            approval_code="INC_CODE",
        )
        ProjectIncentivePlan.objects.create(
            source=inc_source,
            company=company,
            app_id="app_l3",
            tenant_key="tenant_l3",
            approval_code="INC_CODE",
            instance_code="INST-INC-1",
            generation=1,
            project=proj_with_plan,
            source_project_name="有激励审批项目",
            execution_date=date(2026, 11, 1),
            source_status="APPROVED",
            digest="d" * 64,
            is_current=True,
            association_status="LINKED",
        )

        m_start = date(2026, 11, 1)
        bad_headers = list(attendance_source_columns())
        bad_headers[3] = "工资天数*"  # 规则 1：D3 错填旧版工资天数

        # Row 4: 规则 2（工号与姓名不符）+ 规则 5（有提成无激励审批表）+ 含历史 wage_days 不引用
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=4,
            project=proj_no_plan,
            person=p_ok,
            raw_values={
                "employee_no": "MCE30002",
                "name": "写错的姓名",
                "project_code": "PRJ-NOPLAN",
                "project_name": "无激励审批项目",
                "attendance_days": "20",
                "wage_days": "99",
                "performance_amount": "800",
                "remarks": "含培训天数2天待核",
            },
            values={
                "attendance_days": "20",
                "wage_days": "99",
                "performance_amount": "800",
                "remarks": "含培训天数2天待核",
            },
            source_snapshot={
                "spreadsheet_title": "11月交付出勤表",
                "sheet_title": "王经理-11月",
                "header_row": bad_headers,
                "hidden_rows": [18],
                "hidden_columns": [11],
            },
        )
        # Row 5: 规则 3（项目名非空但项目编号空）+ 规则 4（出勤总天数为空）
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=5,
            raw_values={
                "employee_no": "MCE99999",
                "name": "不存在员工",
                "project_code": "",
                "project_name": "标注一部部门归集",
                "attendance_days": "",
            },
            values={"attendance_days": None},
            make_effective=False,
        )
        # Row 6: 规则 7（符号工号唯一匹配，仅给建议工号绝不自动回填）
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=6,
            raw_values={
                "employee_no": " - / ",
                "name": "唯一反查人",
                "project_code": "PRJ-PLAN",
                "project_name": "有激励审批项目",
                "attendance_days": "15",
                "performance_amount": "500",
            },
            values={"attendance_days": "15", "performance_amount": "500"},
            project=proj_with_plan,
            make_effective=False,
        )
        # Row 7: 规则 7（空工号多匹配 → 待人工核验）+ 规则 2（编号为空但姓名可匹配）
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=7,
            raw_values={
                "employee_no": "",
                "name": "重名反查人",
                "project_code": "PRJ-PLAN",
                "project_name": "有激励审批项目",
                "attendance_days": "12",
            },
            values={"attendance_days": "12"},
            project=proj_with_plan,
            make_effective=False,
        )
        # Row 8: 规则 8 态①（身份证相同 + 使用在职编号 → 正常不报警）
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=8,
            project=proj_with_plan,
            person=same_id_active,
            raw_values={
                "employee_no": "MCE30101",
                "name": "陈同名",
                "project_code": "PRJ-PLAN",
                "project_name": "有激励审批项目",
                "attendance_days": "21",
            },
            values={"attendance_days": "21"},
        )
        # Row 9: 规则 8 态②（身份证相同 + 使用了离职旧编号 → 报异常）
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=9,
            project=proj_with_plan,
            person=same_id_old,
            raw_values={
                "employee_no": "MCE30100",
                "name": "陈同名",
                "project_code": "PRJ-PLAN",
                "project_name": "有激励审批项目",
                "attendance_days": "10",
            },
            values={"attendance_days": "10"},
        )
        # Row 10: 规则 8 态③（同名不同编号且身份证不同 → 转人工核验）
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=10,
            project=proj_with_plan,
            person=diff_id_a,
            raw_values={
                "employee_no": "MCE30201",
                "name": "李重名",
                "project_code": "PRJ-PLAN",
                "project_name": "有激励审批项目",
                "attendance_days": "19",
            },
            values={"attendance_days": "19"},
        )

        res = client.post(
            "/api/v1/payroll/attendance-fusion/precheck/run",
            data={"month": "2026-11"},
            content_type="application/json",
        )
        assert res.status_code == 200, res.content
        body = res.json()
        by_rule = {g["rule_code"]: g["items"] for g in body["groups"]}

        # 规则 1：D3 表头不一致
        assert any(i["details"].get("cell") == "D3" for i in by_rule["RULE_1"])
        # 规则 2：不匹配（不静默覆盖）、编号不存在、编号为空但姓名可匹配
        r2_types = {i["issue_type"] for i in by_rule["RULE_2"]}
        assert {"emp_no_name_mismatch", "emp_no_not_found", "emp_no_blank_matched"} <= r2_types
        mismatch = next(i for i in by_rule["RULE_2"] if i["issue_type"] == "emp_no_name_mismatch")
        assert mismatch["employee_name"] == "写错的姓名"
        assert mismatch["details"]["master_name"] == "张三"
        # 规则 3：项目名非空但编号空
        assert any(i["issue_type"] == "missing_project_code" for i in by_rule["RULE_3"])
        # 规则 4：出勤为空阻断 + 备注含「培训天数」提醒
        r4_types = {i["issue_type"] for i in by_rule["RULE_4"]}
        assert {"attendance_days_empty", "remarks_training_days"} <= r4_types
        # 规则 5：无激励审批表项目报错，有审批表项目（PRJ-PLAN）不报错
        assert len(by_rule["RULE_5"]) == 1
        assert by_rule["RULE_5"][0]["project_code"] == "PRJ-NOPLAN"
        # 规则 6：隐藏行 18 + 隐藏列 K列
        r6_locs = {i["details"].get("location") for i in by_rule["RULE_6"]}
        assert {"第18行", "K列"} <= r6_locs
        # 规则 7：唯一匹配输出建议工号且不自动回填；多匹配标待人工核验
        r7_unique = next(
            i for i in by_rule["RULE_7"] if i["issue_type"] == "emp_no_invalid_unique_match"
        )
        assert r7_unique["details"]["suggested_employee_no"] == "MCE30003"
        assert r7_unique["details"]["auto_backfill"] is False
        assert any(i["issue_type"] == "emp_no_invalid_manual_review" for i in by_rule["RULE_7"])
        # 规则 8：三态精确判定 + 17 项完整明细 + 零身份证明文泄露
        r8_by_verdict = {i["details"]["tri_state_verdict"]: i for i in by_rule["RULE_8"]}
        assert r8_by_verdict["SAME_PERSON_ACTIVE_OK"]["severity"] == "NORMAL"
        assert r8_by_verdict["SAME_PERSON_NON_ACTIVE_ERROR"]["severity"] == "BLOCKING"
        assert r8_by_verdict["DIFFERENT_ID_MANUAL_REVIEW"]["severity"] == "WARNING"
        for item in by_rule["RULE_8"]:
            assert len(item["details"]) == 17
            assert "510104199501011234" not in str(item["details"])
            assert "510104199602022222" not in str(item["details"])

        # 一键推送给「人事运营与薪酬部负责人」角色
        push_res = client.post(
            "/api/v1/payroll/attendance-fusion/precheck/push",
            data={"month": "2026-11", "push_kind": "PRECHECK_ISSUES"},
            content_type="application/json",
        )
        assert push_res.status_code == 200, push_res.content
        push_body = push_res.json()
        assert push_body["status"] == "SENT"
        assert push_body["recipient_count"] >= 1
        assert push_body["target_role_name"] == "人事运营与薪酬部负责人"


def test_loop3_training_subsidy_block_probation_warning_and_baseline_diff(settings):
    """§6.2 + §6.3 + §12 培训补贴防重发强拦截、转正卡滞预警与 4–8 日基线差异高亮。"""
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "l3_diff_admin")
        _grant_loop3_hr(admin_person)
        client = _client_for(admin_user)
        company = _ensure_company_and_calendar(admin_user, 2026, 11, workdays=21)
        muchen = PayrollEntity.objects.get(code="MUCHEN")

        pm = _make_person(
            company, "MCE31001", "赵经理", dept_name="项目管理部", pos_name="项目经理"
        )
        trainee = _make_person(company, "MCE31002", "培训淘汰员")
        emp_edit = _make_person(company, "MCE31003", "修正员甲")
        emp_add = _make_person(company, "MCE31004", "新增员乙")
        prob_stalled = _make_person(company, "MCE31005", "超期转正员", manager=pm)
        proj = _make_project(company, pm, "PRJ-DIFF", "核对演示项目")

        # 培训补贴应发记录（严禁被闭环三改写 downstream_locked_at）
        cand = Candidate.objects.create(
            source_key="cand-trainee-1",
            details={"name": "培训淘汰员", "employee_no": "MCE31002"},
        )
        CandidateNumberReservation.objects.create(
            employee_no="MCE31002",
            sequence=31002,
            source_key="cand-trainee-1",
            person=trainee,
        )
        payable = TrainingSubsidyPayable.objects.create(
            candidate=cand,
            basis="confirmed_exit",
            days=Decimal("2.0"),
            amount=Decimal("160.0"),
        )

        # 到期未完结转正的试用期全职员工（闭环一档案维护预计转正日期）
        create_payroll_profile(
            admin_user,
            person_id=prob_stalled.pk,
            effective_from=date(2026, 8, 1),
            payroll_entity_id=muchen.pk,
            is_probation=True,
            probation_end_date=date(2026, 11, 10),
            p_amount=Decimal("6000.00"),
        )
        # 构造一条卡在 PM 审批节点的飞书转正审批
        tenant = FeishuTenant.objects.create(tenant_key="t_l3", name="测试租户")
        sync_cfg = FeishuSyncConfig.objects.create(
            tenant=tenant,
            app_id="app_hr_l3",
            company=company,
        )
        pmap = FeishuPersonMapping.objects.create(
            tenant=tenant,
            app_id="app_hr_l3",
            person=prob_stalled,
            open_id="ou_prob_stalled",
            employee_no_snapshot="MCE31005",
        )
        prob_code = hr_approval_codes_snapshot()["PROBATION_CONVERSION"]
        ev = IntegrationInboxEvent.objects.create(
            config=sync_cfg,
            tenant=tenant,
            app_id="app_hr_l3",
            instance_code="INST-PROB-01",
            approval_code=prob_code,
            approval_status="PENDING",
            event_type="PROBATION_CONVERSION",
            details={"current_node": "PM审批节点", "serial_number": "202611150001"},
        )
        ApprovalDisplayMetadata.objects.create(
            config=sync_cfg,
            config_version=1,
            instance_code="INST-PROB-01",
            approval_code=prob_code,
            source_event=ev,
            person_mapping=pmap,
            serial_number="202611150001",
            status="READ",
        )

        # PM 错报培训补贴人员 + 正常人员入 11 月出勤表
        m_start = date(2026, 11, 1)
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=4,
            project=proj,
            person=trainee,
            raw_values={
                "employee_no": "MCE31002",
                "name": "培训淘汰员",
                "project_code": "PRJ-DIFF",
                "project_name": "核对演示项目",
                "attendance_days": "2",
            },
            values={"attendance_days": "2"},
        )
        _, _, _, eff_edit = _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=5,
            project=proj,
            person=emp_edit,
            raw_values={
                "employee_no": "MCE31003",
                "name": "修正员甲",
                "project_code": "PRJ-DIFF",
                "project_name": "核对演示项目",
                "attendance_days": "18",
            },
            values={"attendance_days": "18", "performance_amount": "0"},
        )

        # 执行预检（以 2026-12-04 巡检转正到期）
        pre_res = client.post(
            "/api/v1/payroll/attendance-fusion/precheck/run",
            data={"month": "2026-11", "as_of": "2026-12-04"},
            content_type="application/json",
        )
        assert pre_res.status_code == 200, pre_res.content
        pre_body = pre_res.json()
        by_rule = {g["rule_code"]: g["items"] for g in pre_body["groups"]}
        assert len(by_rule["TRAINING_SUBSIDY_CONFLICT"]) == 1
        assert by_rule["TRAINING_SUBSIDY_CONFLICT"][0]["severity"] == "BLOCKING"
        payable.refresh_from_db()
        assert payable.downstream_locked_at is None  # 严禁回写锁账时间

        assert len(by_rule["PROBATION_STALLED"]) == 1
        stalled_item = by_rule["PROBATION_STALLED"][0]
        assert stalled_item["issue_type"] == "probation_stuck_at_pm"
        assert stalled_item["details"]["pm_name"] == "赵经理"
        assert stalled_item["details"]["stuck_node"] == "PM审批节点"

        # 存在培训补贴阻断异常时，8 日封口必须被 409 拦截
        assert (
            client.post(
                "/api/v1/payroll/attendance-fusion/seal",
                data={"month": "2026-11"},
                content_type="application/json",
            ).status_code
            == 409
        )

        # 冻结 4 日初检基线快照
        freeze_res = client.post(
            "/api/v1/payroll/attendance-fusion/baseline/freeze",
            data={"month": "2026-11", "mode": "MANUAL"},
            content_type="application/json",
        )
        assert freeze_res.status_code == 200, freeze_res.content
        assert freeze_res.json()["baseline_frozen"] is True

        # 4–8 日 PM 修改修正员甲出勤（18 -> 20），并新增新增员乙（15 天）
        assert eff_edit is not None
        eff_edit.values = {"attendance_days": "20", "performance_amount": "0"}
        eff_edit.version += 1
        eff_edit.save(update_fields=["values", "version"])
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm,
            month_start=m_start,
            ordinal=6,
            project=proj,
            person=emp_add,
            raw_values={
                "employee_no": "MCE31004",
                "name": "新增员乙",
                "project_code": "PRJ-DIFF",
                "project_name": "核对演示项目",
                "attendance_days": "15",
            },
            values={"attendance_days": "15"},
        )

        diff_res = client.get(
            "/api/v1/payroll/attendance-fusion/baseline/diff",
            {"month": "2026-11", "only_changed": "true"},
        )
        assert diff_res.status_code == 200, diff_res.content
        diff_body = diff_res.json()
        assert diff_body["modified_count"] == 1
        assert diff_body["added_count"] == 1
        mod_row = next(r for r in diff_body["items"] if r["employee_no"] == "MCE31003")
        assert mod_row["diff_status"] == "MODIFIED"
        assert any(
            cf["field"] == "attendance_days"
            and cf["before"] == "18.000"
            and cf["after"] == "20.000"
            for cf in mod_row["changed_fields"]
        )

        # 方案 B：一键导出线下「月度考勤核对表」并记审计
        exp_res = client.post(
            "/api/v1/payroll/attendance-fusion/verification/export",
            data={"month": "2026-11", "reason": "4-8日线下分发核对"},
            content_type="application/json",
        )
        assert exp_res.status_code == 200, exp_res.content
        assert "修正员甲" in exp_res.json()["content_csv"]
        assert exp_res.json()["export_sha256"]


def test_loop3_functional_overtime_resigned_import_fusion_anti_error_and_seal(settings):
    """§6.4 + §6.5 + §12 职能线加班先补缺勤、历史离职补导、跨线只取金额与 8 日封口。"""
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "l3_fusion_admin")
        _grant_loop3_hr(admin_person)
        client = _client_for(admin_user)
        muchen = PayrollEntity.objects.get(code="MUCHEN")

        company = Organization.objects.filter(organization_type="COMPANY").first()
        if company is None:
            company = Organization.objects.create(
                organization_code="MC_L3_FUS",
                organization_name="沐晨融合总部",
                organization_type="COMPANY",
            )

        # 1. Fail-closed：未配置 2026-11 企业工作日历时，build 与 seal 显式 422 阻断
        ov_missing = client.get("/api/v1/payroll/attendance-fusion/overview", {"month": "2026-11"})
        assert ov_missing.status_code == 200
        assert ov_missing.json()["calendar_ready"] is False
        assert len(ov_missing.json()["calendar_missing_days"]) == 30
        assert (
            client.post(
                "/api/v1/payroll/attendance-fusion/build",
                data={"month": "2026-11"},
                content_type="application/json",
            ).status_code
            == 422
        )

        # 补齐 2026-11 企业工作日历（应出勤 21 天）
        _ensure_company_and_calendar(admin_user, 2026, 11, workdays=21)

        # 2. 构造 4 类核心员工样本（含 employment_status=None 脏数据行！）
        pm_func = _make_person(
            company, "MCE32001", "职能PM", dept_name="项目管理部", pos_name="项目经理"
        )
        mid_cross = _make_person(company, "MCE32002", "月中跨线员")
        resigned_emp = _make_person(
            company,
            "MCE32003",
            "上线前离职员",
            employment_status="LEFT",
            dept_name="人事部",
            pos_name="人事专员",
        )
        nullable_emp = _make_person(company, "MCE32004", "空状态项目员", employment_status=None)
        Person.objects.filter(pk=nullable_emp.pk).update(employment_status=None)

        # 闭环一档案配置线路
        create_payroll_profile(
            admin_user,
            person_id=pm_func.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=muchen.pk,
            salary_line="FUNCTIONAL",
            p_amount=Decimal("10000.00"),
        )
        create_payroll_profile(
            admin_user,
            person_id=mid_cross.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=muchen.pk,
            salary_line="PROJECT",
            p_amount=Decimal("5000.00"),
        )
        # 月中 11 月 16 日跨线转为职能线
        mid_prof = PayrollPersonProfile.objects.get(person=mid_cross)
        PayrollLineSegment.objects.filter(profile=mid_prof).update(effective_to=date(2026, 11, 15))
        PayrollLineSegment.objects.create(
            profile=mid_prof,
            salary_line="FUNCTIONAL",
            effective_from=date(2026, 11, 16),
            effective_to=None,
            reason="月中转职能线",
            created_by=admin_user,
        )
        create_payroll_profile(
            admin_user,
            person_id=resigned_emp.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=muchen.pk,
            salary_line="FUNCTIONAL",
            p_amount=Decimal("6000.00"),
        )
        create_payroll_profile(
            admin_user,
            person_id=nullable_emp.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=muchen.pk,
            salary_line="PROJECT",
            p_amount=Decimal("4500.00"),
        )

        # 飞书个人考勤快照：职能PM 工作日出勤 19 天（含迟到不扣减），加班审批 24 小时（折 3 天）
        # -> 总出勤 22 天，应出勤 21 天 -> 有效加班 1 天（先补足 2 天缺勤）！
        m_start = date(2026, 11, 1)
        now = timezone.now()
        FeishuPersonalAttendanceRead.objects.create(
            person=pm_func,
            month=m_start,
            state=FeishuPersonalAttendanceRead.State.SUCCESS,
            total_days="19",
            source_snapshot={
                "summary": {"actual_days": "19", "late_count": "3", "lack_count": "2"}
            },
            daily=[],
            attempted_at=now,
            read_at=now,
        )
        # 月中跨线员 11 月 16–30 日飞书打卡 10 天
        FeishuPersonalAttendanceRead.objects.create(
            person=mid_cross,
            month=m_start,
            state=FeishuPersonalAttendanceRead.State.SUCCESS,
            total_days="10",
            source_snapshot={"summary": {"actual_days": "10"}},
            daily=[{"date": f"2026-11-{d:02d}", "status": "Normal"} for d in range(16, 26)],
            attempted_at=now,
            read_at=now,
        )

        # 飞书加班审批（24小时）与请假审批（年假1天 + 病假0.5天）
        tenant = FeishuTenant.objects.create(tenant_key="t_l3_f", name="融合租户")
        sync_cfg = FeishuSyncConfig.objects.create(
            tenant=tenant, app_id="app_l3_f", company=company
        )
        pm_map = FeishuPersonMapping.objects.create(
            tenant=tenant,
            app_id="app_l3_f",
            person=pm_func,
            open_id="ou_pm_func",
            employee_no_snapshot="MCE32001",
        )
        codes = hr_approval_codes_snapshot()
        ev_ot = IntegrationInboxEvent.objects.create(
            config=sync_cfg,
            tenant=tenant,
            app_id="app_l3_f",
            instance_code="OT-01",
            approval_code=codes["OVERTIME"],
            approval_status="APPROVED",
            occurred_at=datetime(2026, 11, 20, 10, 0, tzinfo=SHANGHAI),
        )
        ApprovalDisplayMetadata.objects.create(
            config=sync_cfg,
            config_version=1,
            instance_code="OT-01",
            approval_code=codes["OVERTIME"],
            source_event=ev_ot,
            person_mapping=pm_map,
            status="READ",
            outing_fields={
                "start_at": "2026-11-20",
                "end_at": "2026-11-22",
                "duration": "24",
                "duration_unit": "HOUR",
            },
        )
        ev_lv1 = IntegrationInboxEvent.objects.create(
            config=sync_cfg,
            tenant=tenant,
            app_id="app_l3_f",
            instance_code="LV-01",
            approval_code=codes["LEAVE"],
            approval_status="APPROVED",
            occurred_at=datetime(2026, 11, 5, 10, 0, tzinfo=SHANGHAI),
        )
        ApprovalDisplayMetadata.objects.create(
            config=sync_cfg,
            config_version=1,
            instance_code="LV-01",
            approval_code=codes["LEAVE"],
            source_event=ev_lv1,
            person_mapping=pm_map,
            status="READ",
            outing_fields={
                "leave_type": "年假",
                "start_at": "2026-11-05",
                "end_at": "2026-11-05",
                "duration": "1",
                "duration_unit": "DAY",
            },
        )
        ev_lv2 = IntegrationInboxEvent.objects.create(
            config=sync_cfg,
            tenant=tenant,
            app_id="app_l3_f",
            instance_code="LV-02",
            approval_code=codes["LEAVE"],
            approval_status="APPROVED",
            occurred_at=datetime(2026, 11, 8, 10, 0, tzinfo=SHANGHAI),
        )
        ApprovalDisplayMetadata.objects.create(
            config=sync_cfg,
            config_version=1,
            instance_code="LV-02",
            approval_code=codes["LEAVE"],
            source_event=ev_lv2,
            person_mapping=pm_map,
            status="READ",
            outing_fields={
                "leave_type": "病假",
                "start_at": "2026-11-08",
                "end_at": "2026-11-08",
                "duration": "4",
                "duration_unit": "HOUR",
            },
        )

        # PM 将本人报入项目表（4 天出勤 + 2000 提成 + 300 额外）+ 跨线员 11 天 + 空状态 20 天
        proj = _make_project(company, pm_func, "PRJ-FUS", "融合测试项目")
        inc_src = ProjectIncentiveSource.objects.create(
            company=company,
            app_id="app_l3_f",
            tenant_key="t_l3_f",
            approval_code="INC_FUS",
        )
        ProjectIncentivePlan.objects.create(
            source=inc_src,
            company=company,
            app_id="app_l3_f",
            tenant_key="t_l3_f",
            approval_code="INC_FUS",
            instance_code="INST-FUS-1",
            generation=1,
            project=proj,
            source_project_name="融合测试项目",
            execution_date=date(2026, 11, 1),
            source_status="APPROVED",
            digest="f" * 64,
            is_current=True,
            association_status="LINKED",
        )
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm_func,
            month_start=m_start,
            ordinal=4,
            project=proj,
            person=pm_func,
            raw_values={
                "employee_no": "MCE32001",
                "name": "职能PM",
                "project_code": "PRJ-FUS",
                "project_name": "融合测试项目",
                "attendance_days": "4",
                "performance_amount": "2000",
                "extra_amount": "300",
            },
            values={"attendance_days": "4", "performance_amount": "2000", "extra_amount": "300"},
        )
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm_func,
            month_start=m_start,
            ordinal=5,
            project=proj,
            person=mid_cross,
            raw_values={
                "employee_no": "MCE32002",
                "name": "月中跨线员",
                "project_code": "PRJ-FUS",
                "project_name": "融合测试项目",
                "attendance_days": "11",
            },
            values={"attendance_days": "11"},
        )
        _add_pm_attendance_row(
            actor_user=admin_user,
            owner_pm=pm_func,
            month_start=m_start,
            ordinal=6,
            project=proj,
            person=nullable_emp,
            raw_values={
                "employee_no": "MCE32004",
                "name": "空状态项目员",
                "project_code": "PRJ-FUS",
                "project_name": "融合测试项目",
                "attendance_days": "20",
            },
            values={"attendance_days": "20"},
        )

        # 3. 历史离职人员 Excel 补导（含 18 位长数字身份证严格文本解析）
        xlsx_bytes = _build_resigned_xlsx_bytes(
            [
                ["员工编号", "姓名", "身份证号", "工作日出勤天数", "加班时长", "年假", "病假"],
                ["MCE32003", "上线前离职员", "510104199001019876", "14", "8", "1", "0"],
            ]
        )
        upload_file = SimpleUploadedFile(
            "resigned-2026-11.xlsx",
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        imp_res = client.post(
            "/api/v1/payroll/attendance-fusion/functional/resigned-import?month=2026-11",
            data={"file": upload_file},
        )
        assert imp_res.status_code == 200, imp_res.content
        assert imp_res.json()["matched_count"] == 1
        assert imp_res.json()["error_count"] == 0

        # 4. 预检零阻断 → 8 日封口确认（乐观锁版本冲突拦截 409，正确版本封口成功）
        pre = client.post(
            "/api/v1/payroll/attendance-fusion/precheck/run",
            data={"month": "2026-11"},
            content_type="application/json",
        )
        assert pre.status_code == 200
        assert pre.json()["blocking_count"] == 0

        cycle = PayrollAttendanceCycle.objects.get(month=m_start)
        assert (
            client.post(
                "/api/v1/payroll/attendance-fusion/seal",
                data={"month": "2026-11", "expected_version": cycle.version + 99},
                content_type="application/json",
            ).status_code
            == 409
        )
        # 未生成融合底表前直接封口被 409 拦截
        pre_build_seal = client.post(
            "/api/v1/payroll/attendance-fusion/seal",
            data={"month": "2026-11", "expected_version": cycle.version},
            content_type="application/json",
        )
        assert pre_build_seal.status_code == 409
        assert "尚未生成双线融合底表" in pre_build_seal.json()["detail"]

        build_res = client.post(
            "/api/v1/payroll/attendance-fusion/build",
            data={"month": "2026-11"},
            content_type="application/json",
        )
        assert build_res.status_code == 200, build_res.content
        cycle.refresh_from_db()

        seal_res = client.post(
            "/api/v1/payroll/attendance-fusion/seal",
            data={"month": "2026-11", "expected_version": cycle.version, "note": "8日正式封口"},
            content_type="application/json",
        )
        assert seal_res.status_code == 200, seal_res.content
        assert seal_res.json()["status"] == "SEALED"

        # 5. 验证双线融合核心断言
        rows_res = client.get(
            "/api/v1/payroll/attendance-fusion/rows", {"month": "2026-11", "limit": 50}
        )
        assert rows_res.status_code == 200, rows_res.content
        by_emp = {r["employee_no"]: r for r in rows_res.json()["items"]}

        # 职能PM：剔除项目 4 天，唯一取飞书 19+3=22 天，有效加班 1 天，保留合并 ¥2000+¥300！
        pm_row = by_emp["MCE32001"]
        assert pm_row["salary_line"] == "FUNCTIONAL"
        assert pm_row["project_attendance_days"] == "0.000"
        assert pm_row["discarded_project_attendance_days"] == "4.000"
        assert pm_row["feishu_workday_days"] == "19.000"
        assert pm_row["converted_overtime_days"] == "3.0000"
        assert pm_row["total_attendance_days"] == "22.0000"
        assert pm_row["effective_overtime_days"] == "1.0000"
        assert pm_row["leave_annual_days"] == "1.000"
        assert pm_row["leave_sick_days"] == "0.500"
        assert pm_row["project_performance_amount"] == "2000.00"
        assert pm_row["project_extra_amount"] == "300.00"
        assert pm_row["cross_line_reward_retained"] is True

        # 月中跨线员：保留两段起止日，项目 11 天 + 职能 10 天 = 21 天
        mid_row = by_emp["MCE32002"]
        assert mid_row["salary_line"] == "MIXED_MID_MONTH"
        assert len(mid_row["line_segments"]) == 2
        assert mid_row["total_attendance_days"] == "21.0000"

        # 历史离职补导员：14 + 8/8 = 15 天（应出勤 21 -> 有效加班 0）
        res_row = by_emp["MCE32003"]
        assert res_row["functional_source"] == "RESIGNED_EXCEL_IMPORT"
        assert res_row["total_attendance_days"] == "15.0000"
        assert res_row["effective_overtime_days"] == "0.0000"

        # NULL 在职状态员工零报错
        null_row = by_emp["MCE32004"]
        assert null_row["employment_status"] == ""
        assert null_row["total_attendance_days"] == "20.0000"

        # 6. 下游闭环二单向只读接口 + 标准底表导出审计 + CLI 回放禁存 CSV 原文
        sealed_handoff = sealed_attendance_fusion_for_month("2026-11")
        assert sealed_handoff[pm_func.pk]["total_attendance_days"] == Decimal("22.0000")

        exp_ref, exp_out = cli_write(
            admin_user,
            "payroll.attendance-fusion.export",
            {"month": "2026-11", "reason": "交付人事标准底表"},
        )
        assert "content_csv" not in exp_ref
        assert "跨线保留奖励" in exp_out["content_csv"]
        assert "\tMCE32001" in exp_out["content_csv"]
        replayed = cli_write_result(admin_user, "payroll.attendance-fusion.export", exp_ref)
        assert replayed["content_csv"] == ""
        assert replayed["export_sha256"] == exp_out["export_sha256"]
        assert PayrollSensitiveAuditLog.objects.filter(pk=exp_out["audit_log_id"]).exists()
        # 公共日志不含身份证或 CSV 明文
        for op in BusinessOperation.objects.filter(object_type="payroll_attendance_cycle"):
            assert "510104199001019876" not in str(op.after)
            assert "content_csv" not in str(op.after)
        # P1-5: 导出 CSV 均采用规范中文状态，不含英文枚举或内部前缀
        assert "NO_PAYROLL_PROFILE:" not in exp_out["content_csv"]
        assert ",EMPLOYED," not in exp_out["content_csv"]
        assert ",SEALED," not in exp_out["content_csv"]
        assert "已封口" in exp_out["content_csv"]
        assert "在职" in exp_out["content_csv"]


def test_loop3_p0_reread_live_sheet_export_notifications_and_collector(settings):
    """P0-1/P0-2/P0-3/P0-5/P0-7 + P1-2/P1-3 真实链路专项回归验证。"""
    import httpx
    from openpyxl import Workbook

    from modules.annotation.models import AttendanceDuplicateReview
    from modules.hr.models import PendingOnboarding
    from modules.integration.services import ProjectTableLocator, inspect_attendance_sheet_structure
    from modules.payroll.models import PayrollAttendanceNotice
    from modules.payroll.services import (
        reread_functional_attendance,
        resolve_attendance_precheck_issue,
        run_attendance_precheck,
        seal_attendance_cycle,
    )

    with override_settings(
        **_encryption_settings(),
        FEISHU_PERSONAL_ATTENDANCE={
            "enabled": True,
            "employee_type": "employee_id",
        },
        FEISHU_HR_APP_ID="cli_hr_test",
        FEISHU_HR_APP_SECRET="sec_hr_test",
        FEISHU_PROJECT_APP_ID="cli_proj_test",
        FEISHU_PROJECT_APP_SECRET="sec_proj_test",
    ):
        admin_user, admin_person = _ready_actor(settings, "l3_p0_admin")
        _grant_loop3_hr(admin_person)  # 仅持独立薪资权限，无 hr.sync_person_attendance
        client = _client_for(admin_user)
        company = _ensure_company_and_calendar(admin_user, 2026, 11, workdays=21)
        muchen = PayrollEntity.objects.get(code="MUCHEN")

        # --- P0-1: 独立薪资角色真实调用 reread_functional_attendance（mock httpx transport） ---
        func_emp = _make_person(
            company, "MCE34001", "职能重读员", dept_name="财务部", pos_name="薪资专员"
        )
        create_payroll_profile(
            admin_user,
            person_id=func_emp.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=muchen.pk,
            salary_line="FUNCTIONAL",
            p_amount=Decimal("8000.00"),
        )
        tenant, _ = FeishuTenant.objects.get_or_create(
            tenant_key="test-tenant", defaults={"name": "P0租户"}
        )
        FeishuPersonMapping.objects.create(
            tenant=tenant,
            app_id="cli_hr_test",
            person=func_emp,
            open_id="ou_reread_1",
            user_id="uid_reread_1",
            employee_no_snapshot="MCE34001",
        )

        def _reread_handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "tenant_access_token" in url:
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "t_tok", "expire": 3600}
                )
            if "user_tasks/query" in url:
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "user_task_results": [
                                {
                                    "user_id": "uid_reread_1",
                                    "day": 20261102,
                                    "records": [
                                        {
                                            "check_in_result": "Normal",
                                            "check_out_result": "Normal",
                                            "check_in_record": {"check_time": "1793581200"},
                                            "check_out_record": {"check_time": "1793613600"},
                                        }
                                    ],
                                }
                            ]
                        },
                    },
                )
            if "user_stats_datas/query" in url:
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "user_datas": [
                                {
                                    "user_id": "uid_reread_1",
                                    "datas": [
                                        {"title": "实际出勤天数", "value": "20"},
                                        {"title": "出勤时长", "value": "160小时"},
                                    ],
                                }
                            ]
                        },
                    },
                )
            return httpx.Response(404, json={"code": 404})

        reread_out = reread_functional_attendance(
            admin_user,
            month="2026-11",
            person_ids=[func_emp.pk],
            note="P0-1真实重读测试",
            transport=httpx.MockTransport(_reread_handler),
        )
        assert reread_out["matched_count"] == 1, reread_out
        assert reread_out["error_count"] == 0, reread_out
        latest_read = FeishuPersonalAttendanceRead.objects.filter(
            person=func_emp, month=date(2026, 11, 1)
        ).latest("pk")
        assert latest_read.state == FeishuPersonalAttendanceRead.State.SUCCESS, (
            latest_read.failure_reason
        )
        assert latest_read.mapping.get("summary", {}).get("actual_days") == "20"

        # --- P0-2: 飞书源表真实 .xlsx 导出解析隐藏行/隐藏列 + 失败不静默吞错 ---
        wb = Workbook()
        ws = wb.active
        ws.title = "2026-11"
        for idx, col_title in enumerate(attendance_source_columns(), start=1):
            ws.cell(row=3, column=idx, value=col_title)
        ws.row_dimensions[7].hidden = True
        ws.column_dimensions["K"].hidden = True
        xlsx_buf = io.BytesIO()
        wb.save(xlsx_buf)
        xlsx_payload = xlsx_buf.getvalue()

        def _sheet_ok_handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "tenant_access_token" in url:
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "p_tok", "expire": 3600}
                )
            if "sheets/query" in url:
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "sheets": [
                                {
                                    "sheet_id": "sh_11",
                                    "title": "2026-11",
                                    "grid_properties": {"column_count": 12},
                                }
                            ]
                        },
                    },
                )
            if "metainfo" in url:
                return httpx.Response(
                    200, json={"code": 0, "data": {"properties": {"title": "王PM11月考勤源表"}}}
                )
            if "values/" in url:
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {"valueRange": {"values": [list(attendance_source_columns())]}},
                    },
                )
            if request.method == "POST" and "drive/v1/export_tasks" in url:
                return httpx.Response(200, json={"code": 0, "data": {"ticket": "tk_01"}})
            if "drive/v1/export_tasks/tk_01" in url:
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "data": {"result": {"job_status": 0, "file_token": "ft_01"}},
                    },
                )
            if "drive/v1/export_tasks/file/ft_01/download" in url:
                return httpx.Response(200, content=xlsx_payload)
            return httpx.Response(404, json={"code": 404})

        loc = ProjectTableLocator(kind="SHEETS", document_id="doc_p0", table_id="sh_11")
        insp = inspect_attendance_sheet_structure(
            loc, transport=httpx.MockTransport(_sheet_ok_handler)
        )
        assert insp["hidden_scan_status"] == "OK"
        assert insp["hidden_rows"] == [7]
        assert insp["hidden_columns"] == [11]

        def _sheet_export_denied(request: httpx.Request) -> httpx.Response:
            if "drive/v1/export_tasks" in str(request.url):
                return httpx.Response(403, json={"code": 99991672})
            return _sheet_ok_handler(request)

        insp_fail = inspect_attendance_sheet_structure(
            loc, transport=httpx.MockTransport(_sheet_export_denied)
        )
        assert insp_fail["hidden_scan_status"] == "FAILED"
        assert insp_fail["hidden_scan_error"] == "source_permission_denied"

        # 表头扫描失败返回 header_row=None，预检仅报 1 条 header_scan_failed 警告而非 10 条误报
        def _sheet_header_denied(request: httpx.Request) -> httpx.Response:
            if "values/" in str(request.url):
                return httpx.Response(403, json={"code": 99991672})
            return _sheet_ok_handler(request)

        insp_hdr_fail = inspect_attendance_sheet_structure(
            loc, transport=httpx.MockTransport(_sheet_header_denied)
        )
        assert insp_hdr_fail["header_scan_status"] == "FAILED"
        assert insp_hdr_fail["header_row"] is None
        pre_hdr_fail = run_attendance_precheck(
            admin_user,
            month="2026-10",
            sheet_inspections=[insp_hdr_fail],
            scan_live_sheets=False,
        )
        r1_fail_items = [i for i in pre_hdr_fail["items"] if i["rule_code"] == "RULE_1"]
        assert len(r1_fail_items) == 1
        assert r1_fail_items[0]["issue_type"] == "header_scan_failed"
        assert r1_fail_items[0]["severity"] == "WARNING"

        # --- P0-5 + P0-7 + P1-2 + P1-3: 补贴关联 + 作废过滤 + 3人同名 + 排除中文实习 ---
        pm = _make_person(company, "MCE34010", "李PM", dept_name="项目部", pos_name="项目经理")
        proj = _make_project(company, pm, "PRJ-P0", "P0验证项目")
        m_start = date(2026, 11, 1)

        # P0-5: PendingOnboarding 使用真实字段 local_training_candidate_id
        sub_emp = _make_person(company, "MCE34011", "补贴防重员")
        cand = Candidate.objects.create(
            source_key="cand-p0-sub",
            details={"name": "补贴防重员"},
        )
        TrainingSubsidyPayable.objects.create(
            candidate=cand,
            basis="confirmed_exit",
            days=Decimal("2.0"),
            amount=Decimal("160.0"),
        )
        PendingOnboarding.objects.create(
            person=sub_emp,
            details={"local_training_candidate_id": cand.pk},
        )

        # P1-2: 3 人同名（2 同证：在职 + 离职，1 异证），提交历史离职编号必须仍为 BLOCKING！
        tri_active = _make_person(company, "MCE34021", "王三名", employment_status="EMPLOYED")
        tri_old = _make_person(company, "MCE34020", "王三名", employment_status="LEFT")
        tri_other = _make_person(company, "MCE34022", "王三名", employment_status="EMPLOYED")
        save_person_identity(
            person_id=tri_active.pk, id_number="510104199401011111", actor=admin_user
        )
        save_person_identity(person_id=tri_old.pk, id_number="510104199401011111", actor=admin_user)
        save_person_identity(
            person_id=tri_other.pk, id_number="510104199808088888", actor=admin_user
        )

        # P1-3: 中文「实习生」不触发转正卡滞；全职无当前节点不硬编码「PM 审批节点」
        cn_intern = _make_person(company, "MCE34030", "中文实习生", employment_status="EMPLOYED")
        Person.objects.filter(pk=cn_intern.pk).update(employment_type="在校实习生")
        create_payroll_profile(
            admin_user,
            person_id=cn_intern.pk,
            effective_from=date(2026, 6, 1),
            payroll_entity_id=muchen.pk,
            is_probation=True,
            probation_end_date=date(2026, 11, 10),
        )
        ft_prob = _make_person(company, "MCE34031", "全职卡滞员", employment_status="EMPLOYED")
        create_payroll_profile(
            admin_user,
            person_id=ft_prob.pk,
            effective_from=date(2026, 5, 1),
            payroll_entity_id=muchen.pk,
            is_probation=True,
            probation_end_date=date(2026, 11, 10),
        )
        sync_cfg = FeishuSyncConfig.objects.create(
            tenant=tenant, app_id="cli_hr_test", company=company
        )
        ft_map = FeishuPersonMapping.objects.create(
            tenant=tenant,
            app_id="cli_hr_test",
            person=ft_prob,
            open_id="ou_ft_prob",
            employee_no_snapshot="MCE34031",
        )
        prob_code = hr_approval_codes_snapshot()["PROBATION_CONVERSION"]
        ev_prob = IntegrationInboxEvent.objects.create(
            config=sync_cfg,
            tenant=tenant,
            app_id="cli_hr_test",
            instance_code="PROB-NONODE-1",
            approval_code=prob_code,
            approval_status="PENDING",
            occurred_at=datetime(2026, 11, 12, 10, 0, tzinfo=SHANGHAI),
            details={},  # 无 current_node
        )
        ApprovalDisplayMetadata.objects.create(
            config=sync_cfg,
            config_version=1,
            instance_code="PROB-NONODE-1",
            approval_code=prob_code,
            source_event=ev_prob,
            person_mapping=ft_map,
            status="READ",
        )

        # P0-7: 先有 ONLINE 变更，后有 MANUAL 变更，再有 CANCELLED 作废变更（含负天数不应检出）
        att_month, _ = AttendanceMonth.objects.get_or_create(owner_pm=pm, month=m_start)
        ch_online = AttendanceMonthChange.objects.create(
            month=att_month,
            actor=admin_user,
            submitted_at=datetime(2026, 12, 1, 10, 0, tzinfo=SHANGHAI),
            kind="ONLINE",
            status="EFFECTIVE",
            source_snapshot={
                "locator": {"kind": "SHEETS", "document_id": "doc_p0", "table_id": "sh_11"}
            },
            idempotency_key=uuid.uuid4(),
        )
        row_sub = AttendanceMonthRow.objects.create(
            change=ch_online,
            ordinal=4,
            project=proj,
            person=sub_emp,
            employee_no="MCE34011",
            name="补贴防重员",
            raw_values={
                "employee_no": "MCE34011",
                "name": "补贴防重员",
                "project_code": "PRJ-P0",
                "project_name": "P0验证项目",
                "attendance_days": "5",
            },
            values={"attendance_days": "5"},
        )
        AttendanceMonthEffective.objects.create(
            month=att_month,
            project=proj,
            person=sub_emp,
            row=row_sub,
            values={"attendance_days": "5"},
            effective_at=timezone.now(),
            submitted_at=timezone.now(),
        )
        row_tri = AttendanceMonthRow.objects.create(
            change=ch_online,
            ordinal=5,
            project=proj,
            person=tri_old,
            employee_no="MCE34020",
            name="王三名",
            raw_values={
                "employee_no": "MCE34020",
                "name": "王三名",
                "project_code": "PRJ-P0",
                "project_name": "P0验证项目",
                "attendance_days": "-2",  # 规则 4 负天数阻断
            },
            values={"attendance_days": "-2"},
        )
        AttendanceMonthEffective.objects.create(
            month=att_month,
            project=proj,
            person=tri_old,
            row=row_tri,
            values={"attendance_days": "-2"},
            effective_at=timezone.now(),
            submitted_at=timezone.now(),
        )
        # 后续 MANUAL 变更不得掩盖前面 ONLINE 的 locator
        AttendanceMonthChange.objects.create(
            month=att_month,
            actor=admin_user,
            submitted_at=datetime(2026, 12, 2, 10, 0, tzinfo=SHANGHAI),
            kind="MANUAL",
            status="EFFECTIVE",
            source_snapshot={},
            idempotency_key=uuid.uuid4(),
        )
        # CANCELLED 作废变更不得混入预检
        ch_cancelled = AttendanceMonthChange.objects.create(
            month=att_month,
            actor=admin_user,
            submitted_at=datetime(2026, 12, 3, 10, 0, tzinfo=SHANGHAI),
            kind="MANUAL",
            status="CANCELLED",
            source_snapshot={},
            idempotency_key=uuid.uuid4(),
        )
        AttendanceMonthRow.objects.create(
            change=ch_cancelled,
            ordinal=99,
            employee_no="CANCELLED_999",
            name="已作废行",
            raw_values={"employee_no": "CANCELLED_999", "name": "已作废行", "attendance_days": ""},
        )

        pre_out = run_attendance_precheck(
            admin_user,
            month="2026-11",
            scan_live_sheets=True,
            as_of=date(2026, 11, 20),
            transport=httpx.MockTransport(_sheet_ok_handler),
        )
        by_rule = {g["rule_code"]: g["items"] for g in pre_out["groups"]}
        # P0-2 + P0-7: 即使后面有 MANUAL 变更，依然扫描了 ONLINE 源表的隐藏行 7 & 隐藏列 K！
        assert "RULE_6" in by_rule
        assert any(
            i["issue_type"] == "hidden_row" and i["row_location"] == "第7行"
            for i in by_rule["RULE_6"]
        )
        assert any(
            i["issue_type"] == "hidden_col" and i["row_location"] == "K列"
            for i in by_rule["RULE_6"]
        )
        # P0-7: CANCELLED 行未混入
        with pytest.raises(HttpError, match="在线扫描"):
            run_attendance_precheck(admin_user, month="2026-11", scan_live_sheets=False)
        assert (
            PayrollAttendanceCycle.objects.get(month=date(2026, 11, 1))
            .precheck_issues.filter(issue_type="hidden_row", is_resolved=False)
            .exists()
        )
        assert all(i["employee_no"] != "CANCELLED_999" for i in pre_out["items"])
        # P0-5: 通过 local_training_candidate_id 成功拦截补贴重发
        assert any(
            i["employee_no"] == "MCE34011" for i in by_rule.get("TRAINING_SUBSIDY_CONFLICT", [])
        )
        # P1-2: 3 人同名提交旧离职编号，保持 BLOCKING
        r8_old = next(i for i in by_rule["RULE_8"] if i["employee_no"] == "MCE34020")
        assert r8_old["severity"] == "BLOCKING"
        # P1-5: 负天数阻断
        assert any(i["issue_type"] == "attendance_days_negative" for i in by_rule["RULE_4"])
        # P1-3: 中文实习生已排除；全职无节点展示「审批进行中（待查当前节点）」
        prob_items = by_rule.get("PROBATION_STALLED", [])
        assert all(i["employee_no"] != "MCE34030" for i in prob_items)
        ft_warn = next(i for i in prob_items if i["employee_no"] == "MCE34031")
        assert ft_warn["details"]["stuck_node"] == "审批进行中（待查当前节点）"

        # P1-2: 人工核验放行 + CLI 回放校验 + warning_issue_count 同步递减
        from modules.payroll.schemas_attendance_fusion import AttendancePrecheckIssueResolveOut

        res_ref, resolved = cli_write(
            admin_user,
            "payroll.attendance-fusion.precheck.resolve",
            {"issue_id": r8_old["id"], "resolution_note": "已与人事核对确认该历史编号情况"},
        )
        assert res_ref == {"issue_id": r8_old["id"]}
        assert resolved["is_resolved"] is True
        replayed_resolve = cli_write_result(
            admin_user, "payroll.attendance-fusion.precheck.resolve", res_ref
        )
        validated_replay = AttendancePrecheckIssueResolveOut.model_validate(replayed_resolve)
        assert validated_replay.id == r8_old["id"]
        assert validated_replay.is_resolved is True

        # 核验放行一条 WARNING 预警时，cycle.warning_issue_count 同步递减
        cycle_before_warn = PayrollAttendanceCycle.objects.get(month=m_start)
        warn_before = cycle_before_warn.warning_issue_count
        assert warn_before >= 1
        resolve_attendance_precheck_issue(
            admin_user, issue_id=ft_warn["id"], resolution_note="已线下催办转正审批"
        )
        cycle_after_warn = PayrollAttendanceCycle.objects.get(month=m_start)
        assert cycle_after_warn.warning_issue_count == warn_before - 1

        # --- P0-3: 真实站内通知投递 + AuthorizationBinding 有效期与部门绑定解析 ---
        dept_hr = Organization.objects.create(
            organization_code="DEPT_HR_PAY",
            organization_name="人事运营与薪酬部",
            organization_type="DEPARTMENT",
            parent=company,
        )
        pos_head = Position.objects.create(position_code="POS_HR_HEAD", position_name="部门负责人")
        hr_head_user, hr_head_person = _ready_actor(settings, "l3_hr_head")
        EmploymentAssignment.objects.filter(person=hr_head_person, is_primary=True).update(
            organization=dept_hr,
            position=pos_head,
        )
        expired_user, expired_person = _ready_actor(settings, "l3_expired_hr")
        role_group = Group.objects.create(name="人事运营与薪酬部负责人")
        role_profile = RoleProfile.objects.create(group=role_group, is_active=True)
        # 有效部门绑定
        AuthorizationBinding.objects.create(
            role=role_profile,
            target_type="department",
            department=dept_hr,
            is_active=True,
            valid_from=timezone.now() - timedelta(days=1),
            valid_until=timezone.now() + timedelta(days=30),
            reason="部门负责人有效绑定",
        )
        # 已过期个人绑定（必须被排除）
        AuthorizationBinding.objects.create(
            role=role_profile,
            target_type="person",
            person=expired_person,
            is_active=True,
            valid_until=timezone.now() - timedelta(days=1),
            reason="已过期绑定",
        )
        push_res = client.post(
            "/api/v1/payroll/attendance-fusion/precheck/push",
            data={
                "month": "2026-11",
                "push_kind": "PRECHECK_ISSUES",
                "target_role_name": "人事运营与薪酬部负责人",
            },
            content_type="application/json",
        )
        assert push_res.status_code == 200, push_res.content
        rec_uids = {r["user_id"] for r in push_res.json()["recipients"]}
        assert hr_head_user.pk in rec_uids
        assert expired_user.pk not in rec_uids
        assert PayrollAttendanceNotice.objects.filter(recipient=hr_head_user).count() == 1

        # 接收人打开站内通知中心可见且计入未读，标记已读后归零
        head_client = _client_for(hr_head_user)
        unread_res = head_client.get("/api/v1/annotation-projects/notifications/unread-count")
        assert unread_res.status_code == 200
        assert unread_res.json()["unread_count"] >= 1
        center_res = head_client.get("/api/v1/annotation-projects/notifications")
        assert center_res.status_code == 200
        payroll_items = [
            it for it in center_res.json()["items"] if it["kind"] == "payroll_attendance_push"
        ]
        assert len(payroll_items) == 1
        assert payroll_items[0]["target_url"] == "/payroll/attendance-fusion?month=2026-11"
        mark_res = head_client.post(
            f"/api/v1/annotation-projects/notifications/{payroll_items[0]['id']}/read"
        )
        assert mark_res.status_code == 200
        assert (
            PayrollAttendanceNotice.objects.filter(
                recipient=hr_head_user, read_at__isnull=True
            ).count()
            == 0
        )

        # --- P1-4: 4–8 日 PM 修改导致 version 递增，旧重复核对指纹失效阻断封口 ---
        pm2 = _make_person(company, "MCE34050", "赵PM2", dept_name="项目部", pos_name="项目经理")
        dup_emp = _make_person(company, "MCE34051", "跨PM重复员")
        m2, _ = AttendanceMonth.objects.get_or_create(owner_pm=pm2, month=m_start)
        ch2 = AttendanceMonthChange.objects.create(
            month=m2,
            actor=admin_user,
            submitted_at=datetime(2026, 12, 2, 10, 0, tzinfo=SHANGHAI),
            kind="MANUAL",
            status="EFFECTIVE",
            idempotency_key=uuid.uuid4(),
        )
        r_dup1 = AttendanceMonthRow.objects.create(
            change=ch_online,
            ordinal=10,
            project=proj,
            person=dup_emp,
            employee_no="MCE34051",
            name="跨PM重复员",
            values={"attendance_days": "10"},
        )
        r_dup2 = AttendanceMonthRow.objects.create(
            change=ch2,
            ordinal=10,
            project=proj,
            person=dup_emp,
            employee_no="MCE34051",
            name="跨PM重复员",
            values={"attendance_days": "10"},
        )
        e1 = AttendanceMonthEffective.objects.create(
            month=att_month,
            project=proj,
            person=dup_emp,
            row=r_dup1,
            values={"attendance_days": "10"},
            effective_at=timezone.now(),
            submitted_at=timezone.now(),
            version=1,
        )
        e2 = AttendanceMonthEffective.objects.create(
            month=m2,
            project=proj,
            person=dup_emp,
            row=r_dup2,
            values={"attendance_days": "10"},
            effective_at=timezone.now(),
            submitted_at=timezone.now(),
            version=1,
        )
        # 仅留存旧 fingerprint（version=1），随后 e1 被修改至 version=2
        AttendanceDuplicateReview.objects.create(
            month=m_start,
            person=dup_emp,
            project=proj,
            fingerprint="stale_fingerprint_from_version_1",
            outcome="NORMAL_SEGMENT",
            note="旧核对",
            actor=admin_user,
        )
        e1.version = 2
        e1.save(update_fields=["version"])
        # 先从有效表移除前面的补贴错报和负天数，再单独验证重复出勤指纹。
        AttendanceMonthEffective.objects.filter(row__in=[row_sub, row_tri]).update(is_removed=True)
        with pytest.raises(HttpError, match="在线扫描"):
            run_attendance_precheck(admin_user, month=m_start, scan_live_sheets=False)
        with pytest.raises(HttpError, match="阻断"):
            seal_attendance_cycle(admin_user, month=m_start)
        ws.row_dimensions[7].hidden = False
        ws.column_dimensions["K"].hidden = False
        fixed_sheet = io.BytesIO()
        wb.save(fixed_sheet)
        xlsx_payload = fixed_sheet.getvalue()
        assert (
            run_attendance_precheck(
                admin_user,
                month=m_start,
                scan_live_sheets=True,
                transport=httpx.MockTransport(_sheet_ok_handler),
            )["blocking_count"]
            == 0
        )
        seal_dup_res = client.post(
            "/api/v1/payroll/attendance-fusion/seal",
            data={"month": "2026-11"},
            content_type="application/json",
        )
        assert seal_dup_res.status_code == 409
        assert "疑似重复出勤" in seal_dup_res.json()["detail"]
        # 即使指纹一致，但标记为 NEEDS_CORRECTION 仍必须阻断封口
        import hashlib
        import json as _json

        fresh_fp = hashlib.sha256(
            _json.dumps(
                sorted([(e1.pk, e1.version), (e2.pk, e2.version)]), separators=(",", ":")
            ).encode()
        ).hexdigest()
        rev = AttendanceDuplicateReview.objects.create(
            month=m_start,
            person=dup_emp,
            project=proj,
            fingerprint=fresh_fp,
            outcome="NEEDS_CORRECTION",
            note="疑似重复需修正",
            actor=admin_user,
        )
        assert (
            client.post(
                "/api/v1/payroll/attendance-fusion/seal",
                data={"month": "2026-11"},
                content_type="application/json",
            ).status_code
            == 409
        )
        # 核对结论为 NORMAL_SEGMENT 且指纹匹配当前有效行时，生成融合底表后才放行封口
        rev.outcome = "NORMAL_SEGMENT"
        rev.save(update_fields=["outcome"])
        build_ok = client.post(
            "/api/v1/payroll/attendance-fusion/build",
            data={"month": "2026-11"},
            content_type="application/json",
        )
        assert build_ok.status_code == 200, build_ok.content
        seal_ok = client.post(
            "/api/v1/payroll/attendance-fusion/seal",
            data={"month": "2026-11"},
            content_type="application/json",
        )
        assert seal_ok.status_code == 200


def test_loop3_p0_resigned_import_guards_and_feishu_read_fixes(settings):
    """P0-4（应出勤防误读/禁在职/整批阻断/损坏xlsx/10MB）+ P0-6（mapping/REVERTED/NoNeedCheck）。"""
    from openpyxl import Workbook

    from modules.payroll.models import PayrollFunctionalAttendanceOverride

    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "l3_p0_imp")
        _grant_loop3_hr(admin_person)
        client = _client_for(admin_user)
        company = _ensure_company_and_calendar(admin_user, 2026, 11, workdays=21)
        muchen = PayrollEntity.objects.get(code="MUCHEN")

        _make_person(company, "MCE35001", "在职禁补导员", employment_status="EMPLOYED")
        resigned_emp = _make_person(company, "MCE35002", "合规离职员", employment_status="LEFT")
        save_person_identity(
            person_id=resigned_emp.pk, id_number="510104199303034444", actor=admin_user
        )
        create_payroll_profile(
            admin_user,
            person_id=resigned_emp.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=muchen.pk,
            salary_line="FUNCTIONAL",
        )

        # 1. 损坏的 .xlsx 文件必须返回 422 友好提示
        bad_file = SimpleUploadedFile("broken.xlsx", b"NOT_A_VALID_ZIP_XLSX")
        bad_res = client.post(
            "/api/v1/payroll/attendance-fusion/functional/resigned-import?month=2026-11",
            data={"file": bad_file},
        )
        assert bad_res.status_code == 422

        # 2. 超过 10MB 文件必须返回 422
        oversize = SimpleUploadedFile("huge.csv", b"a" * (10 * 1024 * 1024 + 5))
        over_res = client.post(
            "/api/v1/payroll/attendance-fusion/functional/resigned-import?month=2026-11",
            data={"file": oversize},
        )
        assert over_res.status_code == 422

        # 3. 含在职员工的混合文件：必须阻断整批落库（合离职员也不得部分写入！）
        mixed_csv = (
            "员工编号,姓名,应出勤天数,工作日出勤天数,加班次数,加班时长(小时)\n"
            "MCE35002,合规离职员,21,15,2,16\n"
            "MCE35001,在职禁补导员,21,20,1,8\n"
        ).encode("utf-8-sig")
        mixed_res = client.post(
            "/api/v1/payroll/attendance-fusion/functional/resigned-import?month=2026-11",
            data={"file": SimpleUploadedFile("mixed.csv", mixed_csv)},
        )
        assert mixed_res.status_code == 200
        body = mixed_res.json()
        assert body["error_count"] == 1
        assert body["matched_count"] == 0
        assert "在职" in body["errors"][0]["reason"]
        assert PayrollFunctionalAttendanceOverride.objects.filter(person=resigned_emp).count() == 0

        # 4. 身份证号与密文档案不一致：阻断整批落库
        wrong_id_csv = (
            "员工编号,姓名,身份证号,工作日出勤天数\nMCE35002,合规离职员,510104199999999999,15\n"
        ).encode("utf-8-sig")
        wid_res = client.post(
            "/api/v1/payroll/attendance-fusion/functional/resigned-import?month=2026-11",
            data={"file": SimpleUploadedFile("wrong_id.csv", wrong_id_csv)},
        )
        assert wid_res.status_code == 200
        assert wid_res.json()["error_count"] == 1
        assert "身份证" in wid_res.json()["errors"][0]["reason"]

        # 5. 「应出勤天数」在前+「工作日出勤天数」在后，及「加班次数」在前+「加班时长」在后
        wb = Workbook()
        ws = wb.active
        ws.append(
            [
                "员工编号",
                "姓名",
                "身份证号",
                "应出勤天数",
                "工作日出勤天数",
                "加班次数",
                "加班时长(小时)",
            ]
        )
        ws.append(["MCE35002", "合规离职员", "510104199303034444", 21, 15, 4, 16])
        buf = io.BytesIO()
        wb.save(buf)
        ok_res = client.post(
            "/api/v1/payroll/attendance-fusion/functional/resigned-import?month=2026-11",
            data={"file": SimpleUploadedFile("ok.xlsx", buf.getvalue())},
        )
        assert ok_res.status_code == 200, ok_res.content
        assert ok_res.json()["error_count"] == 0
        assert ok_res.json()["matched_count"] == 1
        ov = PayrollFunctionalAttendanceOverride.objects.get(person=resigned_emp)
        assert ov.workday_attendance_days == Decimal("15.000")  # 绝非 21（应出勤天数）
        assert ov.overtime_hours == Decimal("16.000")  # 绝非 4（加班次数）

        # 6. P0-6: mapping.summary 优先、REVERTED 审批排除、NoNeedCheck 不计出勤
        p_map = _make_person(company, "MCE35010", "映射统计员", employment_status="EMPLOYED")
        create_payroll_profile(
            admin_user,
            person_id=p_map.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=muchen.pk,
            salary_line="FUNCTIONAL",
        )
        p_mid = _make_person(company, "MCE35011", "跨线免打卡员", employment_status="EMPLOYED")
        create_payroll_profile(
            admin_user,
            person_id=p_mid.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=muchen.pk,
            salary_line="PROJECT",
        )
        mid_prof = PayrollPersonProfile.objects.get(person=p_mid)
        PayrollLineSegment.objects.filter(profile=mid_prof).update(effective_to=date(2026, 11, 15))
        PayrollLineSegment.objects.create(
            profile=mid_prof,
            salary_line="FUNCTIONAL",
            effective_from=date(2026, 11, 16),
            effective_to=None,
            reason="月中转职能",
            created_by=admin_user,
        )

        now = timezone.now()
        m_start = date(2026, 11, 1)
        # mapping.summary 存 18 天，source_snapshot 无 summary
        FeishuPersonalAttendanceRead.objects.create(
            person=p_map,
            month=m_start,
            state=FeishuPersonalAttendanceRead.State.SUCCESS,
            total_days="12",
            mapping={"summary": {"actual_days": "18"}},
            source_snapshot={"tasks": {}, "stats": {}},
            daily=[],
            attempted_at=now,
            read_at=now,
        )
        # 月中跨线：11-16..11-20 共 5 天 Normal，11-21..11-22 为 NoNeedCheck（周末免打卡）
        FeishuPersonalAttendanceRead.objects.create(
            person=p_mid,
            month=m_start,
            state=FeishuPersonalAttendanceRead.State.SUCCESS,
            total_days="7",
            mapping={},
            source_snapshot={},
            daily=[
                *[{"date": f"2026-11-{d:02d}", "status": "Normal"} for d in range(16, 21)],
                {"date": "2026-11-21", "status": "NoNeedCheck"},
                {"date": "2026-11-22", "status": "NoNeedCheck"},
            ],
            attempted_at=now,
            read_at=now,
        )
        # 已撤销加班审批（feishu_status="REVERTED"）不得计入加班时长
        tenant = FeishuTenant.objects.create(tenant_key="t_p06", name="P06租户")
        sync_cfg = FeishuSyncConfig.objects.create(tenant=tenant, app_id="app_p06", company=company)
        map_p = FeishuPersonMapping.objects.create(
            tenant=tenant,
            app_id="app_p06",
            person=p_map,
            open_id="ou_p06",
            employee_no_snapshot="MCE35010",
        )
        ot_code = hr_approval_codes_snapshot()["OVERTIME"]
        ev_rev = IntegrationInboxEvent.objects.create(
            config=sync_cfg,
            tenant=tenant,
            app_id="app_p06",
            instance_code="OT-REVERTED-1",
            approval_code=ot_code,
            approval_status="APPROVED",
            occurred_at=datetime(2026, 11, 10, 10, 0, tzinfo=SHANGHAI),
        )
        ApprovalDisplayMetadata.objects.create(
            config=sync_cfg,
            config_version=1,
            instance_code="OT-REVERTED-1",
            approval_code=ot_code,
            source_event=ev_rev,
            person_mapping=map_p,
            status="READ",
            outing_fields={
                "feishu_status": "REVERTED",
                "start_at": "2026-11-10",
                "end_at": "2026-11-10",
                "duration": "16",
                "duration_unit": "HOUR",
            },
        )

        build_res = client.post(
            "/api/v1/payroll/attendance-fusion/build",
            data={"month": "2026-11"},
            content_type="application/json",
        )
        assert build_res.status_code == 200, build_res.content
        rows_out = client.get(
            "/api/v1/payroll/attendance-fusion/rows", {"month": "2026-11", "limit": 50}
        )
        by_emp = {r["employee_no"]: r for r in rows_out.json()["items"]}
        assert by_emp["MCE35010"]["feishu_workday_days"] == "18.000"  # 来自 mapping.summary
        assert by_emp["MCE35010"]["feishu_overtime_hours"] == "0.000"  # REVERTED 已排除
        assert by_emp["MCE35011"]["feishu_workday_days"] == "5.000"  # NoNeedCheck 未计入出勤


def test_loop3_empty_export_returns_chinese_409_and_blocks_empty_seal(settings):
    """P2 回归：未生成融合底表导出返回 409 中文提示；空表（0 人）禁止封口；只读权限可导出。"""
    with override_settings(**_encryption_settings()):
        admin_user, admin_person = _ready_actor(settings, "l3_p2_empty")
        _grant_loop3_hr(admin_person)
        viewer_user, viewer_person = _ready_actor(settings, "l3_p2_viewer")
        grant_operation(viewer_person, "payroll.view_attendance_fusion", "all")

        admin_client = _client_for(admin_user)
        viewer_client = _client_for(viewer_user)
        company = _ensure_company_and_calendar(admin_user, 2026, 8, workdays=21)

        # 1. 周期记录尚未创建时直接导出：返回 409 中文提示，不再返回 404 英文 Not Found
        empty_export = viewer_client.post(
            "/api/v1/payroll/attendance-fusion/export",
            data={"month": "2026-08"},
            content_type="application/json",
        )
        assert empty_export.status_code == 409
        assert "尚未生成双线融合底表" in empty_export.json()["detail"]

        # 2. 未生成融合底表直接封口：返回 409 中文提示
        seal_unbuilt = admin_client.post(
            "/api/v1/payroll/attendance-fusion/seal",
            data={"month": "2026-08"},
            content_type="application/json",
        )
        assert seal_unbuilt.status_code == 409
        assert "尚未生成双线融合底表" in seal_unbuilt.json()["detail"]

        # 3. 即使已执行生成融合底表但人数为 0，仍禁止封口且状态保持未封口
        build_empty = admin_client.post(
            "/api/v1/payroll/attendance-fusion/build",
            data={"month": "2026-08"},
            content_type="application/json",
        )
        assert build_empty.status_code == 200
        assert build_empty.json()["fusion_row_count"] == 0

        seal_zero = admin_client.post(
            "/api/v1/payroll/attendance-fusion/seal",
            data={"month": "2026-08"},
            content_type="application/json",
        )
        assert seal_zero.status_code == 409
        assert "融合人数为 0" in seal_zero.json()["detail"]
        cycle = PayrollAttendanceCycle.objects.get(month=date(2026, 8, 1))
        assert cycle.status != PayrollAttendanceCycle.Status.SEALED

        # 4. 生成有效融合底表后，仅持 payroll.view_attendance_fusion 的只读用户仍可按口径导出
        emp = _make_person(company, "MCE36001", "只读导出测试员", employment_status="EMPLOYED")
        muchen = PayrollEntity.objects.get(code="MUCHEN")
        create_payroll_profile(
            admin_user,
            person_id=emp.pk,
            effective_from=date(2026, 8, 1),
            payroll_entity_id=muchen.pk,
            salary_line="FUNCTIONAL",
        )
        build_ok = admin_client.post(
            "/api/v1/payroll/attendance-fusion/build",
            data={"month": "2026-08"},
            content_type="application/json",
        )
        assert build_ok.status_code == 200
        assert build_ok.json()["fusion_row_count"] >= 1

        export_ok = viewer_client.post(
            "/api/v1/payroll/attendance-fusion/export",
            data={"month": "2026-08"},
            content_type="application/json",
        )
        assert export_ok.status_code == 200
        assert export_ok.json()["row_count"] >= 1
        assert export_ok.json()["audit_log_id"] > 0
