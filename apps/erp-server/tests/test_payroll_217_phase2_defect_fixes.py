"""MMOS 2.17.1 薪资体系二期手测缺陷（MJ-BC84913975C7）后端定向回归测试。"""

import io
from datetime import date
from decimal import Decimal
from uuid import uuid4

import openpyxl
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation
from tests.test_monthly_salary_trial import _attendance, _cycle, _employee, _grant

from modules.hr.models import Person
from modules.iam.models import User
from modules.organization import services as org_services
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset, Organization
from modules.payroll import commissions_services, coverage_services, services
from modules.payroll import models as m
from modules.payroll.models.benefit_coverage import CoverageProfile, CoverageTask
from modules.payroll.models.payslips import (
    PayslipDeliveryLog,
    PayslipEligibility,
    PayslipExport,
    PayslipVersion,
)
from modules.payroll.use_cases import coverage_read, coverage_tasks
from modules.payroll.use_cases.commission_performance import validate_assessment_fields
from modules.payroll.use_cases.commission_workflow import _enrich_display_labels
from modules.payroll.use_cases.monthly_salary_trial import humanize_salary_issue
from modules.payroll.use_cases.payslip_exports import status_dict
from modules.payroll.use_cases.payslip_register import period as payslip_period
from modules.payroll.use_cases.payslip_register import reconcile as payslip_reconcile

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


def test_06_calendar_statutory_paid_recalculates_unarchived_and_blocks_locked(identity):
    user, actor, company = identity
    _grant(identity)
    grant_operation(actor, "organization.manage_operating_calendar", scope="all")
    ds = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="a" * 64,
        source_url="https://example.invalid/cal-06",
        papers=[],
        days=[],
    )
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company,
                day=date(2026, 12, d),
                is_working_day=d <= 21,
                category="WEEKDAY" if d <= 21 else "WEEKEND",
                source="HOLIDAY_CN",
                dataset=ds,
                updated_by=user,
            )
            for d in range(1, 32)
        ]
    )
    cycle = _cycle()
    draft = m.MonthlyPayrollDraft.objects.create(
        cycle=cycle,
        revision=1,
        state=m.MonthlyPayrollDraft.State.CALCULATED,
    )

    before = org_services.get_statutory_paid_holidays(user, month="2026-12", company_id=company.pk)
    assert before["editable"] is True
    assert before["locked"] is False

    saved = org_services.save_statutory_paid_holidays(
        user,
        month="2026-12",
        paid_dates=["2026-12-25"],
        source_ref="GOV-2026-12",
        company_id=company.pk,
    )
    assert saved["paid_dates"] == [date(2026, 12, 25)]
    assert saved["recalculated_trial"] is True
    draft.refresh_from_db()
    assert draft.state == m.MonthlyPayrollDraft.State.COLLECTING
    assert draft.revision == 2

    draft.state = m.MonthlyPayrollDraft.State.LOCKED
    draft.save(update_fields=["state"])

    locked_view = org_services.get_statutory_paid_holidays(
        user, month="2026-12", company_id=company.pk
    )
    assert locked_view["editable"] is False
    assert locked_view["locked"] is True
    assert "归档" in locked_view["lock_reason"]

    with pytest.raises(HttpError) as exc_info:
        org_services.save_statutory_paid_holidays(
            user,
            month="2026-12",
            paid_dates=["2026-12-26"],
            source_ref="GOV-LOCKED",
            company_id=company.pk,
        )
    assert exc_info.value.status_code == 409


def test_16_humanize_salary_issue_replaces_internal_codes():
    text = humanize_salary_issue(
        "FULL_TIME 须有生效月薪底薪(p_unit=MONTHLY)，考勤尚未封口，参考 1@9"
    )
    assert "FULL_TIME" not in text
    assert "p_unit" not in text
    assert "封口" not in text
    assert "全职员工" in text
    assert "锁定" in text


def test_29_31_33_closing_revisions_candidates_and_split_waiver_errors(identity):
    user, actor, company = identity
    _grant(identity)
    grant_operation(actor, "payroll.view_monthly_salary_trial", scope="all")
    grant_operation(actor, "payroll.prepare_monthly_salary", scope="all")
    grant_operation(actor, "payroll.waive_monthly_income_tax", scope="all")
    grant_operation(actor, "payroll.view_subsidy_ledgers", scope="all")

    cycle = _cycle()
    p1, _ = _employee(company, no="MCE-CLS-01")
    p1.name = "张核对"
    p1.save(update_fields=["name"])
    _attendance(p1, cycle, m=21)
    draft = m.MonthlyPayrollDraft.objects.create(cycle=cycle, revision=1)
    m.PayrollCloseAction.objects.create(
        draft=draft,
        actor=user,
        key=uuid4(),
        action="COLLECT",
        payload_digest="d" * 64,
        reference=1,
        evidence_ref="FS-APPROVAL-01",
        reason="同步补贴数据",
    )

    revs = services.closing_revisions(user, month="2026-12")
    assert len(revs["items"]) == 1
    assert revs["items"][0]["action_label"] == "同步补贴与培训数据"
    assert revs["items"][0]["evidence_ref"] == "FS-APPROVAL-01"

    cands = services.closing_waiver_candidates(user, month="2026-12", keyword="张核对")
    assert len(cands["items"]) == 1
    assert cands["items"][0]["employee_no"] == "MCE-CLS-01"

    opts = services.closing_training_options(user, month="2026-12")
    assert opts["items"] == []

    # Missing AU gives distinct plain-Chinese error rather than technical combined error
    with pytest.raises(HttpError) as exc_info:
        services.set_tax_waiver(
            user,
            month="2026-12",
            person_id=p1.pk,
            expected_revision=draft.revision,
            active=True,
            reason="低收入免扣",
            authority_ref="EX-001",
            idempotency_key=uuid4(),
        )
    assert exc_info.value.status_code == 409
    assert "尚未算出报税工资" in exc_info.value.message


def test_43_46_48_52_53_commissions_excel_labels_and_validation(identity, monkeypatch):
    user, actor, company = identity
    grant_operation(actor, "payroll.view_profit_commissions", scope="all")
    grant_operation(actor, "payroll.manage_profit_commissions", scope="all")
    p_mgr = Person.objects.create(
        name="陈经理",
        employee_no="MCE-CM-01",
        employment_status="EMPLOYED",
        company=company,
    )

    # Person options (#47)
    opts = commissions_services.commission_person_options(user, keyword="陈经理")
    assert len(opts["items"]) == 1
    assert opts["items"][0]["employee_no"] == "MCE-CM-01"

    # Assessments validation gives exact missing Chinese field names (#53)
    with pytest.raises(HttpError) as exc_info:
        validate_assessment_fields({"kind": "MANAGER", "leverage": "1.0"})
    assert "经理基础达标分" in exc_info.value.message
    assert "经理价值举证分" in exc_info.value.message

    # Assessments Excel template & parse (#48)
    tpl_resp = commissions_services.build_assessments_template(user, "2026-11")
    assert tpl_resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(tpl_resp.content))
    assert "职能绩效模板" in wb.sheetnames
    ws = wb["职能绩效模板"]
    ws.append(["MCE-CM-01", "专员/主管", "", "", "", "1000", "0.8", "800", "是", "月度考核A档"])
    buf = io.BytesIO()
    wb.save(buf)
    upload = SimpleUploadedFile(
        "assessments.xlsx",
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    parsed = commissions_services.parse_assessments_file(user, "2026-11", uploaded_file=upload)
    assert len(parsed["rows"]) == 1
    assert parsed["rows"][0]["employee_no"] == "MCE-CM-01"
    assert parsed["rows"][0]["kind"] == "STAFF"
    assert parsed["rows"][0]["no_project_commission"] is True

    # Cost evidence Excel template (#46)
    monkeypatch.setattr(
        "modules.annotation.services.profit_commission_sources",
        lambda *, start, end_exclusive: {
            "lines": [
                {
                    "subject": "acceptance:152",
                    "project_id": 10,
                    "project_name": "示例项目",
                    "period_start": "2026-10-20",
                    "period_end": "2026-11-19",
                    "costs": {
                        "employee_theory": Decimal("100"),
                        "part_time": None,
                        "overage": None,
                        "subsidy": Decimal("0"),
                        "performance": None,
                        "other": Decimal("0"),
                    },
                }
            ],
            "issues": [],
        },
    )
    cost_tpl = commissions_services.build_cost_evidence_template(user, "2026-11")
    assert cost_tpl.status_code == 200
    cwb = openpyxl.load_workbook(io.BytesIO(cost_tpl.content))
    assert "待核定成本表" in cwb.sheetnames
    cws = cwb["待核定成本表"]
    assert cws.cell(row=2, column=1).value == "示例项目"
    assert cws.cell(row=2, column=6).value == "已自动获取"

    # Display label enrichment (#43)
    out_data = {
        "lines": [
            {
                "source": "invoice:99999",
                "line": "allocation:88888",
                "subject": "acceptance:77777",
                "project_name": "测试项目",
                "sources": [
                    f"billing-request:64:pm:{p_mgr.pk}",
                    "weekly:1:v2:calc3:abcdef",
                ],
            }
        ],
        "allocations": [
            {
                "source": "invoice:99999",
                "line": "allocation:88888",
                "person_id": p_mgr.pk,
            }
        ],
        "losses": [{"person_id": p_mgr.pk, "basis": "loss:12:2026-10"}],
        "results": [
            {
                "person_id": p_mgr.pk,
                "name": "陈经理",
                "employee_no": "MCE-CM-01",
                "basis": ["payroll-profile-version:3"],
            }
        ],
        "issues": [f"allocation:88888（测试项目）：人员 #{p_mgr.pk} 缺少核定成本：overage"],
    }
    _enrich_display_labels(out_data)
    assert "invoice:" not in out_data["lines"][0]["source_label"]
    assert "billing-request:" not in out_data["lines"][0]["source_labels"][0]
    assert "陈经理" in out_data["lines"][0]["source_labels"][0]
    assert out_data["losses"][0]["basis_label"] == "结转自 2026-10 亏损台账"
    assert out_data["results"][0]["basis_labels"] == ["薪资档案保底政策"]
    assert "陈经理（MCE-CM-01）" in out_data["issue_labels"][0]
    assert "超量提成" in out_data["issue_labels"][0]


def test_54_58_59_62_coverage_search_person_options_and_precheck_names(settings, monkeypatch):
    user = User.objects.create(username="cov-test-op", is_active=True, is_superuser=True)
    entity = m.PayrollEntity.objects.create(code="COV-T1", name="沐晨主主体")
    p1 = Person.objects.create(
        name="李实习", employee_no="MCE-INT-01", employment_status="EMPLOYED"
    )
    p2 = Person.objects.create(name="王全职", employee_no="MCE-FT-02", employment_status="EMPLOYED")
    prof1 = CoverageProfile.objects.create(kind="FUND", person=p1, entity=entity, state="ACTIVE")
    CoverageTask.objects.create(
        profile=prof1,
        action="ADD",
        status="PENDING",
        round="MID_MONTH",
        event_on=date(2026, 12, 10),
        batch_month=date(2026, 12, 1),
        source="MANUAL",
        source_key="k1",
        rule_digest="r" * 64,
    )
    settings.PAYROLL_BENEFIT_COVERAGE_CONFIG = {}
    for mod in (coverage_read, coverage_tasks):
        monkeypatch.setattr(mod, "current_day", lambda: date(2026, 12, 15))

    # Unconfigured month raises friendly message (#59)
    with pytest.raises(HttpError) as exc_info:
        coverage_services.precheck(user, "FUND")
    assert exc_info.value.status_code == 409
    assert "配置办理规则" in exc_info.value.message

    # Workspace search by name preserves entities/notices and enriches names (#54/#63-#65)
    ws = coverage_services.workspace(user, kind="FUND", month="2026-12", search="李实习")
    assert len(ws["tasks"]) == 1
    assert ws["tasks"][0]["person_name"] == "李实习"
    assert ws["tasks"][0]["employee_no"] == "MCE-INT-01"
    assert ws["tasks"][0]["entity_name"] == "沐晨主主体"
    assert len(ws["all_entities"]) >= 1

    # Person options (#58)
    opts = coverage_services.person_options(user, kind="FUND", keyword="王全职")
    assert len(opts["items"]) == 1
    assert opts["items"][0]["employee_no"] == "MCE-FT-02"
    assert p2.pk == opts["items"][0]["person_id"]


def test_66_69_73_payslips_departments_actor_name_and_export_messages(settings):
    from modules.iam.models import LoginGrant

    user, actor_person = create_ready_actor(settings, suffix="slip-op")
    actor_person.name = "赵财务"
    actor_person.save(update_fields=["name"])
    LoginGrant.objects.filter(user=user).update(display_name="赵财务")
    grant_operation(actor_person, "payroll.view_payslips", scope="all")
    grant_operation(actor_person, "payroll.manage_payslips", scope="all")
    Organization.objects.create(
        organization_code="DEPT-SLIP-01",
        organization_name="智能标注一部",
        organization_type="DEPARTMENT",
        status="ACTIVE",
    )
    info = payslip_period(user, "2026-12")
    assert "智能标注一部" in info["departments"]

    entity = m.PayrollEntity.objects.create(code="SLIP-ENT", name="橙晨主体")
    cycle = m.PayrollAttendanceCycle.objects.create(month=date(2026, 12, 1))
    draft = m.MonthlyPayrollDraft.objects.create(
        cycle=cycle, revision=1, state=m.MonthlyPayrollDraft.State.LOCKED
    )
    calc = m.PayrollCalculation.objects.create(
        draft=draft,
        version=1,
        revision=1,
        digest="a" * 64,
        snapshot={},
        actor=user,
    )
    close = m.PayrollCloseVersion.objects.create(
        month=date(2026, 12, 1),
        version=1,
        draft=draft,
        calculation=calc,
        digest="c" * 64,
        approval_ref="FS-SLIP-01",
        approval_evidence={},
        reason="",
        totals={},
        locked_by=user,
    )
    job = PayslipExport.objects.create(
        close=close,
        requested_by=user,
        month="2026-12",
        kind="BANK",
        file_format="XLSX",
        entity_id=entity.pk,
        state=PayslipExport.State.FAILED,
        error_code="MISSING_FROZEN_BANK",
        selection=[],
    )
    dto = status_dict(job, available=True)
    assert dto["entity_name"] == "橙晨主体"
    assert dto["error_message"] == "缺少已核对的员工银行卡信息"

    p = Person.objects.create(
        name="孙员工", employee_no="MCE-SLIP-01", employment_status="EMPLOYED"
    )
    slip = PayslipVersion.objects.create(
        close=close,
        person_id=p.pk,
        month="2026-12",
        version=1,
        employee_groups=[],
        as_difference="0.00",
        generated_by=user,
    )
    elig = PayslipEligibility.objects.create(
        close=close,
        month="2026-12",
        close_version=1,
        person_id=p.pk,
        employee_no=p.employee_no,
        name=p.name,
        department="智能标注一部",
        employment_status="EMPLOYED",
        fingerprint="f" * 64,
        slip=slip,
        state=PayslipEligibility.State.EXPORTED,
    )
    PayslipDeliveryLog.objects.create(
        eligibility=elig,
        slip=slip,
        actor=user,
        action="EXPORTED",
        note="",
    )
    rec = payslip_reconcile(user, elig.pk)
    assert len(rec["events"]) == 1
    assert rec["events"][0]["actor_name"] == "赵财务"


def test_review_fixes_cli_scope_isolation_plaintext_reference_excel_security_and_coverage_search(
    settings, monkeypatch
):
    import zipfile

    from erp_server.command_contracts import SCOPE_LABELS
    from modules.assistant.registry import RESTRICTED_READ_SCOPES
    from modules.assistant.services import command_manifest
    from modules.payroll import cli_commissions
    from modules.payroll.use_cases import commission_excel

    # 1. payroll:profit-commissions:template must stay restricted & labeled
    assert "payroll:profit-commissions:template" in RESTRICTED_READ_SCOPES
    assert "payroll:profit-commissions:template" in SCOPE_LABELS
    manifest = command_manifest()
    for preset in manifest["scope_presets"]:
        if preset["name"] in ("all:read", "payroll:read-all"):
            assert "payroll:profit-commissions:template" not in preset["scopes"]

    # 2. assessments.parse CLI reference must NOT store plaintext employee rows
    user, actor_person = create_ready_actor(settings, suffix="rev-sec")
    grant_operation(actor_person, "payroll.view_profit_commissions", scope="all")
    grant_operation(actor_person, "payroll.manage_profit_commissions", scope="all")
    grant_operation(actor_person, "payroll.view_intern_liability", scope="all")
    csv_body = (
        "员工编号,人员类别,绩效基数,考核系数,绩效金额,核定依据\n"
        "MCE-SEC-01,专员/主管,3000,1.0,3000,2026年12月绩效核定\n"
    ).encode()
    csv_upload = SimpleUploadedFile("perf.csv", csv_body, content_type="text/csv")
    ref, out = cli_commissions.cli_upload_command_with_reference(
        user,
        cli_commissions.ASSESSMENTS_PARSE,
        {"month": "2026-12", "file": "perf.csv"},
        idempotency_key="parse-idem-1",
        operation_revision=1,
        upload=csv_upload,
        grant_id=1,
        request_id="req-1",
    )
    assert len(out["rows"]) == 1
    assert ref == {"parsed": True, "month": "2026-12", "row_count": 1}
    assert "MCE-SEC-01" not in str(ref)
    assert "3000" not in str(ref)
    with pytest.raises(HttpError) as replay_err:
        cli_commissions.cli_upload_result_from_reference(
            user, cli_commissions.ASSESSMENTS_PARSE, ref
        )
    assert replay_err.value.status_code == 409

    # 3. Excel formula injection neutralization + numeric/zip-bomb guards
    monkeypatch.setattr(
        "modules.annotation.services.profit_commission_sources",
        lambda **kw: {
            "lines": [
                {
                    "project_id": 88,
                    "project_name": "=CMD|' /C calc'!A0\x00测试",
                    "subject": "accept:88",
                    "period_start": "2026-12-01",
                    "period_end": "2026-12-31",
                    "costs": {"employee_theory": None, "part_time": "0.00"},
                }
            ]
        },
    )
    resp = commission_excel.build_cost_evidence_template(user, "2026-12")
    wb_out = openpyxl.load_workbook(io.BytesIO(resp.content), data_only=False)
    try:
        cell = wb_out.active["A2"]
        assert cell.data_type == "s"
        assert str(cell.value).startswith("'=CMD")
        assert "\x00" not in str(cell.value)
    finally:
        wb_out.close()

    for bad_num in ("NaN", "Infinity", "-Infinity", "1e500000"):
        with pytest.raises(HttpError) as num_err:
            commission_excel._normalize_number(bad_num, 2, "绩效金额")
        assert num_err.value.status_code == 422

    # Fractional project_id ("10.9") must fail with 422 instead of truncating to 10
    bad_wb = openpyxl.Workbook()
    bad_ws = bad_wb.active
    bad_ws.append(
        ["验收/试标标识", "项目编号", "交付开始日", "交付结束日", "员工理论成本", "核定依据"]
    )
    bad_ws.append(["accept:10", "10.9", "2026-12-01", "2026-12-31", "100", "依据"])
    buf = io.BytesIO()
    bad_wb.save(buf)
    with pytest.raises(HttpError) as pid_err:
        commission_excel.upload_cost_evidence_excel(
            user,
            "2026-12",
            uploaded_file=SimpleUploadedFile("bad-pid.xlsx", buf.getvalue()),
            idempotency_key=uuid4(),
        )
    assert pid_err.value.status_code == 422

    # Zip bomb (uncompressed > 16 MiB) must be rejected with 422 before openpyxl parses
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/sheet1.xml", b"0" * (17 * 1024 * 1024))
    with pytest.raises(HttpError) as bomb_err:
        commission_excel.upload_cost_evidence_excel(
            user,
            "2026-12",
            uploaded_file=SimpleUploadedFile("bomb.xlsx", bomb_buf.getvalue()),
            idempotency_key=uuid4(),
        )
    assert bomb_err.value.status_code == 422

    # 4. coverage_read.workspace search must not crash on Unicode digits or >int64 strings
    for tricky in ("²", "62220212345678901234"):
        ws = coverage_read.workspace(user, kind="LIABILITY", month="2026-12", search=tricky)
        assert ws["profiles"] == []
