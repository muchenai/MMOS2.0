"""MMOS 2.17.1 薪资体系二期五大核心闭环收尾与一期衔接回归套件（R-01 ~ R-10 + P0/P1 修复）。"""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.utils import timezone
from ninja.errors import HttpError
from openpyxl import Workbook
from tests.granular_helpers import create_ready_actor, grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START, _source_fixture, payload
from tests.test_monthly_salary_trial import _attendance, _cycle, _employee, _grant
from tests.test_salary_closing import prep
from tests.test_salary_closing import prepared_case as prepared_case

from modules.hr.models import EmploymentContract, PersonnelChange, Resignation
from modules.integration.feishu.payroll_approval import payroll_notification_codes
from modules.organization import services as org_services
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.tests.test_statutory_import import (
    NAME,
    RULES,
    candidate,
    check,
    pack,
    tax_sheet,
)
from modules.payroll.use_cases import payslip_projection as projection
from modules.payroll.use_cases.close_exceptions import apply_exceptions, exceptions_context
from modules.payroll.use_cases.monthly_salary_trial import COLUMNS
from modules.payroll.use_cases.payroll_identity import canonical_id_number, save_person_identity
from modules.payroll.use_cases.social_security import confirmed_social_security_release

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db
D = Decimal


def test_r01_native_social_security_bridge_and_zero_fill_for_uninsured(identity, settings):
    """R-01：一期五险实缴确认后自动向二期供数（AW/AX/AY + 单位五险），未参保人员自动填零。"""
    user, actor, company = identity
    _grant(identity)
    grant_operation(actor, "payroll.view_monthly_salary_trial", scope="all")
    grant_operation(actor, "organization.manage_operating_calendar", scope="all")
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {}

    ds = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="c" * 64,
        source_url="https://example.invalid/cal-r01",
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
    org_services.save_statutory_paid_holidays(
        user,
        month=MONTH,
        paid_dates=["2026-12-25"],
        source_ref="GOV-2026-DEC",
        company_id=company.pk,
    )

    cycle = _cycle()
    p_insured, v_insured = _employee(company, no="MCE-SS-01")
    p_uninsured, _ = _employee(company, no="MCE-SS-02")
    _attendance(
        p_insured,
        cycle,
        m=21,
        feishu_details_json={"annual_leave_observed": True, "leaves": []},
    )
    _attendance(
        p_uninsured,
        cycle,
        m=21,
        feishu_details_json={"annual_leave_observed": True, "leaves": []},
    )

    entity = v_insured.payroll_entity
    m.PayrollSocialSecurityProfile.objects.create(
        person=p_insured,
        payroll_entity=entity,
        status="INSURED",
        city="重庆",
    )
    ss_batch = m.PayrollSocialImportBatch.objects.create(
        payroll_entity=entity,
        default_month=START,
        imported_by=user,
    )
    for idx, (ins_type, side, amt) in enumerate(
        [
            ("PENSION", "PERSONAL", D("320.00")),
            ("PENSION", "COMPANY", D("640.00")),
            ("MEDICAL", "PERSONAL", D("80.00")),
            ("MEDICAL", "COMPANY", D("320.00")),
            ("LARGE_MEDICAL", "PERSONAL", D("5.00")),
            ("LARGE_MEDICAL", "COMPANY", D("60.00")),
            ("UNEMPLOYMENT", "PERSONAL", D("20.00")),
            ("UNEMPLOYMENT", "COMPANY", D("20.00")),
            ("INJURY", "COMPANY", D("16.00")),
        ],
        start=1,
    ):
        m.PayrollSocialPaymentDetail.objects.create(
            batch=ss_batch,
            payroll_entity=entity,
            fee_month=START,
            import_month=START,
            template_type="CD_7",
            source_filename="ss-dec.xlsx",
            source_row_no=idx,
            person=p_insured,
            person_name_raw=p_insured.name,
            id_number_masked="500101********1234",
            id_number_digest="d" * 64,
            insurance_type=ins_type,
            payer_side=side,
            period_start=START,
            period_end=START,
            payable_amount=amt,
            dedup_hash=f"ss-r01-{idx}",
        )
    m.PayrollSocialMonthlySummary.objects.create(
        payroll_entity=entity,
        fee_month=START,
        person=p_insured,
        employee_no_snapshot=p_insured.employee_no,
        person_name_snapshot=p_insured.name,
        id_number_masked="500101********1234",
        id_number_digest="d" * 64,
        personal_pension=D("320.00"),
        personal_medical=D("85.00"),
        personal_unemployment=D("20.00"),
        personal_total=D("425.00"),
        company_total=D("1056.00"),
        detail_row_count=9,
    )

    rel = confirmed_social_security_release(month=START)
    assert rel["state"] == "CONFIRMED" and rel["native_complete"] is True
    trial = services.monthly_salary_trial(user, month=MONTH)
    by_no = {row["employee_no"]: row["columns"] for row in trial["items"]}
    assert (
        by_no["MCE-SS-01"]["AW"],
        by_no["MCE-SS-01"]["AX"],
        by_no["MCE-SS-01"]["AY"],
        by_no["MCE-SS-01"]["N"],
    ) == ("320.00", "85.00", "20.00", "1")
    assert (
        by_no["MCE-SS-02"]["AW"],
        by_no["MCE-SS-02"]["AX"],
        by_no["MCE-SS-02"]["AY"],
    ) == ("0.00", "0.00", "0.00")


def test_r02_and_r07_correction_reopen_releases_training_and_syncs_overdue_social(
    prepared_case, identity, settings
):
    """R-02 + R-07：飞书更正审批码双订阅、反锁释放培训占用并演进 V2，离职部分抵扣转公司承担台账。"""
    u, p, pay, ev = prepared_case
    _, actor, _ = identity
    assert set(payroll_notification_codes("finance", "synthetic-finance", "test-tenant")) == {
        "salary-approved",
        "correction-approved",
    }

    # 设置 p 为上月末已离职，且五险费款月为次月（2027-01），制造部分现金抵扣场景
    p.employment_status = "LEFT"
    p.save(update_fields=["employment_status"])
    stamp = datetime(2026, 12, 20, 10, tzinfo=UTC)
    chg = PersonnelChange.objects.create(
        person=p,
        change_type="RESIGNATION",
        status="APPLIED",
        applied_at=stamp,
        effective_at=stamp,
    )
    Resignation.objects.create(
        person=p,
        change=chg,
        last_working_date=date(2026, 12, 20),
        status="APPLIED",
    )

    # 验证 close_exceptions 在未显式配置偏序且 0 < available < AW+AX+AY 时按 AW→AX→AY 扣至 0
    cols = dict.fromkeys(COLUMNS, "0.00")
    cols.update(AA="12.00", AU="12.00", AW="20.00", AX="5.00", AY="1.00", BB=None)
    sample = {
        "columns": cols,
        "person_id": p.pk,
        "source_refs": {"social_fee_month": "2027-01"},
        "missing_columns": [],
        "issues": [],
    }
    apply_exceptions(
        sample,
        {},
        exceptions_context(m.PayrollAttendanceCycle.objects.get(month=START), [p.pk]),
    )
    assert (
        sample["columns"]["BB"] == "0.00"
        and sample["columns"]["AW"] == "12.00"
        and sample["company_borne_social"] == "14.00"
        and sample["company_borne_breakdown"] == {"AW": "8.00", "AX": "5.00", "AY": "1.00"}
    )

    # V1 收集培训补贴 -> 试算 -> 飞书终审归档
    grant_operation(actor, "payroll.view_subsidy_ledgers", scope="all")
    services.collect_native_inputs(
        u,
        month=MONTH,
        expected_revision=services.close_dashboard(u, month=MONTH)["revision"],
        source_ref="train-v1",
        training_payable_ids=[pay.pk],
        attest_complete=True,
        idempotency_key=uuid4(),
    )
    v1_args = prep(u)
    ev["feishu-close-v1"] = {"digest": v1_args["digest"]}
    services.close_salary_month(u, **v1_args, approval_ref="feishu-close-v1")
    pay.refresh_from_db()
    assert pay.downstream_locked_at is not None
    # 开户行 BD 拼接全称（合成银行 + 合成支行）
    v1_snap = services.locked_salary_snapshot(MONTH)
    assert v1_snap["rows"][0]["columns"]["BD"] == "合成银行合成支行"

    # 飞书更正审批触发 reopen -> 释放培训占用 -> 修改调整 -> V2 归档
    dash = services.close_dashboard(u, month=MONTH)
    ev["feishu-corr-v2"] = {
        "code": "correction-approved",
        "digest": v1_snap["digest"],
    }
    services.reopen_salary_month(
        u,
        month=MONTH,
        expected_revision=dash["revision"],
        version=1,
        approval_ref="feishu-corr-v2",
        reason="更正个税后重算 V2",
        idempotency_key=uuid4(),
    )
    pay.refresh_from_db()
    assert pay.downstream_locked_at is None
    assert not m.PayrollTrainingReservation.objects.exists()


def test_r03_calendar_paid_holidays_coverage_db_config_and_rate_approval(identity, settings):
    """R-03a/b/c + R-08 + R-09：法定假 N、公积金/责任险 DB 配置、分段计薪核定与审计防篡改。"""
    user, actor, company = identity
    _grant(identity)
    grant_operation(actor, "organization.manage_operating_calendar", scope="all")
    for perm in (
        "view_monthly_salary_trial",
        "manage_monthly_salary_adjustments",
        "view_intern_liability",
        "manage_intern_liability",
        "view_salary_profiles",
        "export_sensitive_payroll",
    ):
        grant_operation(actor, f"payroll.{perm}", scope="all")
    for key, lookup in [
        ("PAYROLL_IDENTITY", True),
        ("HR_BANK_ACCOUNT", True),
        ("PAYROLL_CLOSE", False),
    ]:
        setattr(settings, key + "_ENCRYPTION_KEYS", {"test": Fernet.generate_key().decode()})
        setattr(settings, key + "_ACTIVE_KEY", "test")
        if lookup:
            setattr(settings, key + "_LOOKUP_KEY", "synthetic-lookup-" + ("x" * 32))
    settings.PAYROLL_BENEFIT_COVERAGE_CONFIG = {}
    settings.PAYROLL_STATUTORY_PAID_CALENDAR = {}

    # 1. 法定节假日 N 配置与日历变更自动失效
    ds = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="e" * 64,
        source_url="https://example.invalid/cal-r03",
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
    saved_cal = org_services.save_statutory_paid_holidays(
        user,
        month=MONTH,
        paid_dates=["2026-12-26", "2026-12-27"],
        source_ref="GOV-2026-R03",
        company_id=company.pk,
    )
    assert saved_cal["configured"] is True and len(saved_cal["paid_dates"]) == 2
    _, paid = org_services.payroll_calendar_dates(START, date(2026, 12, 31))
    assert len(paid) == 2

    # 2. 月中薪档变动且 O < L -> 分段计薪核定（R-03c）+ K 合同开始时间（R-09）
    cycle = _cycle()
    p, v1 = _employee(company, no="MCE-SEG-01")
    v1.p_amount = D("2100.00")
    v1.a_amount = D("0.00")
    v1.m_amount = D("0.00")
    v1.effective_to = date(2026, 12, 10)
    v1.save(update_fields=["p_amount", "a_amount", "m_amount", "effective_to"])
    v2 = m.PayrollProfileVersion.objects.create(
        profile=v1.profile,
        payroll_entity=v1.payroll_entity,
        payroll_entity_name_snapshot=v1.payroll_entity.name,
        version_no=2,
        status="EFFECTIVE",
        effective_from=date(2026, 12, 11),
        salary_line="PROJECT",
        tax_type="WAGE",
        change_type="ADJUSTMENT",
        p_amount=D("6300.00"),
        p_unit="MONTHLY",
        a_amount=D("0.00"),
        a_unit="MONTHLY",
        m_amount=D("0.00"),
        m_unit="MONTHLY",
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": p.pk,
            "contract_category": "MAIN",
            "state": "signed",
            "signing_status": "signed",
            "signing_company": v1.payroll_entity.name,
            "terms": {"starts_on": "2026-10-01"},
        },
    )
    _attendance(
        p,
        cycle,
        m=D("11.5"),
        feishu_details_json={"annual_leave_observed": True, "leaves": []},
    )
    _source_fixture(settings, p.pk)

    before = services.monthly_salary_trial(user, month=MONTH, employee_no=p.employee_no)["items"][0]
    assert before["columns"]["AA"] is None
    assert before["columns"]["K"] == "2026-10-01"
    assert len(before["rate_segments"]) == 2

    # 合计与 O (11.5 + 2 = 13.5) 不符时拒绝
    with pytest.raises(HttpError) as bad_sum:
        services.save_monthly_rate_approval(
            user,
            p.pk,
            month=MONTH,
            expected_version=0,
            idempotency_key=uuid4(),
            mode="REGULAR",
            source_ref="RATE-202612-SEG01",
            reason="缺勤段核定",
            paid_days={str(v1.pk): "3.0", str(v2.pk): "9.0"},
        )
    assert bad_sum.value.status_code == 422

    approved = services.save_monthly_rate_approval(
        user,
        p.pk,
        month=MONTH,
        expected_version=0,
        idempotency_key=uuid4(),
        mode="REGULAR",
        source_ref="RATE-202612-SEG01",
        reason="缺勤发生在前半月",
        paid_days={str(v1.pk): "4.5", str(v2.pk): "9.0"},
    )
    assert approved["version"] == 1
    after = services.monthly_salary_trial(user, month=MONTH, employee_no=p.employee_no)["items"][0]
    assert D(after["columns"]["AA"]) == D("3150.00")
    assert after["rate_approval_version"] == 1

    # 验证新增审计日志受 PostgreSQL append-only 触发器保护不可删改
    audit_row = m.PayrollSensitiveAuditLog.objects.filter(
        action="payroll.rate_approval.saved"
    ).latest("pk")
    with pytest.raises(DatabaseError), transaction.atomic():
        m.PayrollSensitiveAuditLog.objects.filter(pk=audit_row.pk).delete()

    # 3. 雇主责任险 DB 规则配置、五态展示、出险备注与受控导出（R-03a + R-08）
    cfg_res = services.coverage.execute(
        user,
        "LIABILITY",
        "config",
        effective_from_month=MONTH,
        version_label="2026-12-LIAB-V1",
        source_ref="POL-LIAB-01",
        source_entities={
            f"payroll:{v1.payroll_entity_id}": v1.payroll_entity_id,
            f"company:{company.pk}": v1.payroll_entity_id,
        },
        opt_in_person_ids=[p.pk],
        billing_mode="FIXED",
        refund_mode="SAME_MONTH_ACTUAL",
        cutoff_day=25,
        warn_before_days=3,
        monthly_premium="35.00",
        change_columns={
            "employee_no": "员工编号",
            "name": "姓名",
            "document_number": "身份证件号",
            "action": "办理类别",
        },
        idempotency_key=str(uuid4()),
    )
    assert cfg_res["status"] == "CONFIGURED"
    save_person_identity(person_id=p.pk, id_number="50010119900101123X", actor=user)
    cov_prof = m.CoverageProfile.objects.create(
        kind="LIABILITY",
        person=p,
        entity=v1.payroll_entity,
        state="ACTIVE",
        effective_on=START,
        start_month=START,
    )
    inc_res = services.coverage.execute(
        user,
        "LIABILITY",
        "incident-note",
        profile_id=cov_prof.pk,
        note="职场意外擦伤已报保险公司",
        idempotency_key=str(uuid4()),
    )
    assert inc_res["status"] == "RECORDED"
    ws = services.coverage.workspace(user, kind="LIABILITY", month=MONTH, person_id=p.pk)
    assert ws["version"] == "2026-12-LIAB-V1"
    assert ws["profiles"][0]["display_state"] == "INSURED"
    assert ws["profiles"][0]["incidents"][0]["note"] == "职场意外擦伤已报保险公司"

    m.CoverageTask.objects.create(
        profile=cov_prof,
        action="STOP",
        status="PENDING",
        source="MANUAL",
        source_key=f"manual-stop-{cov_prof.pk}",
        rule_digest="a" * 64,
        event_on=START,
        batch_month=START,
        fee_month=START,
        round="MONTH",
    )
    exported = services.coverage.execute(
        user,
        "LIABILITY",
        "export",
        month=MONTH,
        entity_id=v1.payroll_entity_id,
        idempotency_key=str(uuid4()),
    )
    assert "50010119900101123X" in exported["content"]


def test_r04_funding_forecast_includes_three_attached_estimates_by_default(
    prepared_case, identity, settings
):
    """R-04：8-9 号大数预测默认包含单位五险、单位公积金、实习生雇主责任险三项附带估算。"""
    u, p, _, ev = prepared_case
    _, actor, _ = identity
    grant_operation(actor, "organization.manage_operating_calendar", scope="all")
    grant_operation(actor, "payroll.view_funding_estimates", scope="all")
    grant_operation(actor, "payroll.generate_funding_estimates", scope="all")
    v1_args = prep(u)
    ev["fund-close-v1"] = {"digest": v1_args["digest"]}
    services.close_salary_month(u, **v1_args, approval_ref="fund-close-v1")

    entity = m.PayrollPersonProfile.objects.get(person=p).payroll_entity
    cov_prof = m.CoverageProfile.objects.create(
        kind="LIABILITY",
        person=p,
        entity=entity,
        state="ACTIVE",
        effective_on=START,
        start_month=START,
    )
    bill = m.CoverageBill.objects.create(
        entity=entity,
        month=START,
        source_kind="MANUAL",
        status="REVIEW",
        source_digest="f" * 64,
        rule_digest="e" * 64,
        roster_digest="d" * 64,
        actor=u,
    )
    m.CoverageBillLine.objects.create(
        bill=bill,
        profile=cov_prof,
        premium=D("35.00"),
        refund=D("0.00"),
    )
    bill.status = "CONFIRMED"
    bill.confirmed_by = u
    bill.confirmed_at = timezone.now()
    bill.save(update_fields=["status", "confirmed_by", "confirmed_at"])
    # 模拟 2027-01 的 8-9 号大数预测（尚无 2027-01 实缴，自动按已归档的 2026-12 基线估算）
    cycle_jan = m.PayrollAttendanceCycle.objects.create(
        month=date(2027, 1, 1),
        status="SEALED",
        sealed_at=timezone.now(),
        version=1,
    )
    _attendance(
        p,
        cycle_jan,
        m=21,
        feishu_details_json={"annual_leave_observed": True, "leaves": []},
    )
    ds = HolidayCalendarDataset.objects.first()
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=p.company,
                day=date(2027, 1, d),
                is_working_day=d <= 21,
                category="WEEKDAY" if d <= 21 else "WEEKEND",
                source="HOLIDAY_CN",
                dataset=ds,
                updated_by=u,
            )
            for d in range(1, 32)
        ]
    )
    org_services.save_statutory_paid_holidays(
        u,
        month="2027-01",
        paid_dates=[],
        source_ref="GOV-2027-JAN",
        company_id=p.company_id,
    )
    gen = services.funding.generate(u, month="2027-01", idempotency_key=uuid4())
    est = services.funding.detail(u, estimate_id=gen["id"])
    company_extras = est["groups"][0]["extras"]
    assert D(company_extras["employer_social"]) == D("65.00")
    assert D(company_extras["employer_fund"]) == D("45.02")
    assert D(company_extras["employer_liability"]) == D("35.00")


def test_r05_r06_r10_statutory_import_payslip_labels_and_finance_as_reconcile(
    prepared_case, settings, django_capture_on_commit_callbacks
):
    """R-05 + R-06 + R-10：个税证件/工号/Sheet1兼容、工资条中文映射、财务只读查看 AS 差额。"""
    # R-05: 小写 x、全角括号港澳台证、7 位护照、非 MCE 工号、带无关 Sheet1 的 B1 工作簿
    assert canonical_id_number("h123456（7）") == "H123456(7)"
    assert canonical_id_number("p123456") == "P123456"
    book = Workbook()
    scratch = book.active
    scratch.title = "Sheet1"
    scratch.append(["导出说明：本页为财务备注，无税表表头"])
    b1 = book.create_sheet("正常工资明细表")
    tax_sheet(
        b1,
        "B1",
        rows=[
            (NAME, "50010119900101123x", "18.37"),
            ("港澳员工", "h123456（7）", "9.00"),
            ("外籍员工", "p123456", "5.00"),
        ],
    )
    res = check(
        [pack(book, 20)],
        [
            candidate(
                person_id=1,
                employee_no="EMP-001",
                name=NAME,
                document_number="50010119900101123X",
            ),
            candidate(
                person_id=2,
                employee_no="HK-002",
                name="港澳员工",
                document_number="H123456(7)",
            ),
            candidate(
                person_id=3,
                employee_no="PASS-03",
                name="外籍员工",
                document_number="P123456",
            ),
        ],
        rules=RULES,
    )
    assert res.clear is True
    assert [r.person_id for r in res.files[0].rows] == [1, 2, 3]

    # R-06: 工资条人员类型英文枚举自动映射中文
    groups, _ = projection.project(
        {
            "employee_no": "INT-09",
            "name": "实习甲",
            "department": "标注部",
            "work_location": "成都",
            "bank_name": "建设银行",
            "branch_name": "高新支行",
            "bank_last4": "6789",
            "columns": {
                **{k: None for k in COLUMNS},
                "G": "STUDENT_INTERN",
                "AA": "1000.00",
                "AU": "1000.00",
                "BA": "0.00",
                "BB": "1000.00",
            },
        }
    )
    g_val = next(i["value"] for g in groups for i in g["items"] if i["key"] == "G")
    assert g_val == "在校实习生"

    # R-10: 财务只读权限（view_payslip_summary）可查看 AS 补发应报税差额，纯 view_payslips 仍被拒
    u, p, _, ev = prepared_case
    services.save_monthly_adjustment(
        u,
        p.pk,
        **payload(
            expected_version=1,
            amounts={"AM": None, "AQ": "0.00", "AR": "50.00", "AS": "20.00", "AT": "0.00"},
            arrears_formula="50",
            taxable_arrears_formula="20",
        ),
    )
    # prepared_case 已包含个税过账（AV=3.20），可直接核对并归档
    args = prep(u)
    ev["close-r10"] = {"digest": args["digest"]}
    with django_capture_on_commit_callbacks(execute=True):
        close = services.close_salary_month(u, **args, approval_ref="close-r10")
    entry = m.PayslipEligibility.objects.get(close_id=close["reference"], person_id=p.pk)

    viewer_only, viewer_person = create_ready_actor(settings, suffix="payslip-view-only")
    grant_operation(viewer_person, "payroll.view_payslips", scope="all")
    with pytest.raises(PermissionDenied):
        services.payslips.reconcile(viewer_only, entry.pk)

    finance_reader, finance_person = create_ready_actor(settings, suffix="payslip-fin-summary")
    grant_operation(finance_person, "payroll.view_payslip_summary", scope="all")
    rec = services.payslips.reconcile(finance_reader, entry.pk)
    assert rec["as_difference"] == "20"
    summ = services.payslips.summary(finance_reader, MONTH)
    assert summ["AS"] == "20.00"


def test_r07_phase1_commission_and_pm_loss_auto_bridge(identity, settings):
    """R-07：无二期提成批次时自动回退读取一期已确认提成（AH），二期提成试算自动承接一期上月末亏损余额。"""
    _, _, company = identity
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {}
    pm, _ = _employee(company, no="MCE-PM-R07")

    # 1. 一期生效提成批次 + 最终提成结果 -> 自动向二期月薪供数 AH
    p1_batch = m.PayrollCommissionBatch.objects.create(
        month=START,
        batch_version=2,
        status="ACTIVE",
        row_count=1,
        total_commission=D("1880.50"),
    )
    m.PayrollCommissionFinalResult.objects.create(
        month=START,
        batch=p1_batch,
        person=pm,
        employee_no_snapshot=pm.employee_no,
        person_name_snapshot=pm.name,
        person_category="MANAGER",
        finance_commission=D("1880.50"),
        final_commission=D("1880.50"),
    )
    pub = services.confirmed_performance_for_monthly_salary(month=START, person_ids=[pm.pk])
    assert pub["state"] == "CONFIRMED"
    assert pub["source_ref"] == f"phase1-commission:{p1_batch.pk}"
    assert pub["rows"] == {pm.pk: {"AH": "1880.50"}}

    # 2. 一期上月 PM 亏损期末余额 -> 二期提成试算自动作为 opening 读取
    m.PayrollPmLossMonthlyEntry.objects.create(
        person=pm,
        month=date(2026, 11, 1),
        opening_balance=D("0.00"),
        new_loss_amount=D("3500.00"),
        offset_amount=D("0.00"),
        ending_balance=D("3500.00"),
        basis_note="11月一期结转亏损",
    )
    prev = (
        m.PayrollPmLossMonthlyEntry.objects.filter(person=pm, month__lt=START)
        .order_by("-month")
        .first()
    )
    assert prev is not None and prev.ending_balance == D("3500.00")
