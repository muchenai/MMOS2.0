"""从融合封口、历史任职和职能补导读取工资期事实。全部为合成数据。"""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_trial import URL, _employee, _grant
from tests.test_payroll_phase1_loop3 import _add_pm_attendance_row, _make_project
from tests.test_payroll_rate_edges import approve, next_version, terms

from modules.hr.models import EmploymentAssignment, PersonnelChange, Resignation
from modules.integration.models import (
    ApprovalDisplayMetadata,
    FeishuPersonalAttendanceRead,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationInboxEvent,
)
from modules.integration.services import hr_approval_codes_snapshot
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset
from modules.payroll import models as m
from modules.payroll.use_cases import attendance_fusion as fusion
from modules.payroll.use_cases.funding_sources import collect

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db
MONTH = date(2026, 12, 1)
END = date(2026, 12, 31)


@pytest.fixture
def payroll_month(identity, settings):
    user, actor, company = identity
    _grant(identity)
    grant_operation(actor, "payroll.view_attendance_fusion", scope="all")
    grant_operation(actor, "payroll.manage_attendance_fusion", scope="all")
    settings.PAYROLL_CLOSE_CONFIG = {"periods": {"2026-12": {"rate_approvals": {}}}}
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {}
    ds = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="b" * 64,
        source_url="https://example.invalid/calendar",
        papers=[],
        days=[],
    )
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company,
                day=MONTH.replace(day=i),
                is_working_day=i <= 21,
                source="HOLIDAY_CN",
                category="WEEKDAY" if i <= 21 else "WEEKEND",
                dataset=ds,
                updated_by=user,
            )
            for i in range(1, 32)
        ]
    )
    return user, company


def coverage(settings, person):
    code = hr_approval_codes_snapshot()["LEAVE"]
    proof = {
        "state": "CONFIRMED",
        "salary_month": "2026-12",
        "version": 1,
        "approval_code": code,
        "source_ref": "synthetic-complete-leave",
        "people": {str(person.pk): fusion.leave_coverage_digest(MONTH, code, person.pk, [])},
    }
    settings.PAYROLL_CLOSE_CONFIG.setdefault("periods", {}).setdefault("2026-12", {})[
        "feishu_leave_coverage"
    ] = proof
    return proof


def preview(client, p):
    res = client.get(URL, {"month": "2026-12", "employee_no": p.employee_no})
    assert res.status_code == 200
    return res.json()["items"]


def fund_row(p):
    return next(r for r in collect(MONTH, None, [])[0] if r["person_id"] == p.pk)


def project_attendance(user, company, p, days):
    project = _make_project(company, p, f"PERIOD-{p.pk}", f"工资期测试项目-{p.pk}")
    _add_pm_attendance_row(
        actor_user=user,
        owner_pm=p,
        month_start=MONTH,
        ordinal=1,
        project=project,
        person=p,
        raw_values={"employee_no": p.employee_no, "name": p.name},
        values={"attendance_days": str(days)},
    )


@pytest.mark.parametrize(
    "mode", ["single", "mixed", "no_release", "wrong_person", "wrong_month", "stale", "no_code"]
)
def test_feishu_punch_and_actual_fusion_seal_require_person_month_leave_coverage(
    payroll_month, settings, client, monkeypatch, mode
):
    user, company = payroll_month
    p, version = _employee(company)
    terms(version.profile, salary_line="FUNCTIONAL")
    if mode == "mixed":
        m.PayrollLineSegment.objects.create(
            profile=version.profile,
            salary_line="PROJECT",
            effective_from=MONTH,
            effective_to=MONTH.replace(day=10),
        )
        m.PayrollLineSegment.objects.create(
            profile=version.profile, salary_line="FUNCTIONAL", effective_from=MONTH.replace(day=11)
        )
    now = timezone.now()
    FeishuPersonalAttendanceRead.objects.create(
        person=p,
        state="SUCCESS",
        month=MONTH,
        total_days="20",
        daily=[{"date": "2026-12-16", "status": "Normal"}],
        attempted_at=now,
        read_at=now,
    )
    proof = coverage(settings, p)
    if mode == "no_release":
        settings.PAYROLL_CLOSE_CONFIG = {}
    elif mode == "wrong_person":
        proof["people"] = {str(p.pk + 1): proof["people"][str(p.pk)]}
    elif mode == "wrong_month":
        proof["salary_month"] = "2027-01"
    elif mode == "stale":
        proof["people"][str(p.pk)] = "0" * 64
    elif mode == "no_code":
        monkeypatch.setattr(fusion, "hr_approval_codes_snapshot", lambda: {})
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    sealed = m.PayrollAttendanceFusionRow.objects.get(cycle__month=MONTH, person=p)
    (item,) = preview(client, p)
    if mode in {"single", "mixed"}:
        assert sealed.feishu_details_json["leave_coverage"]["source_ref"] == proof["source_ref"]
        assert D(item["columns"]["Q"]) == 0 and D(item["columns"]["AE"]) == 0
        assert "leave_coverage" in item["source_refs"]
    else:
        assert sealed.feishu_details_json["annual_leave_observed"] is False
        assert item["columns"]["Q"] is None and item["columns"]["AE"] is None
        if mode == "no_release":
            coverage(settings, p)
            (corrected,) = preview(client, p)
            assert (
                D(corrected["columns"]["Q"]) == 0 and "leave_coverage" in corrected["source_refs"]
            )
            sealed.refresh_from_db()
            assert sealed.feishu_details_json["annual_leave_observed"] is False


@pytest.mark.parametrize(
    "category,complete,expected", [("annual", True, 1), ("sick", True, 0), ("annual", False, None)]
)
def test_approved_leave_materialization_matches_independent_roster(
    payroll_month, client, settings, category, complete, expected
):
    user, company = payroll_month
    p, _ = _employee(company)
    proof = coverage(settings, p)
    tenant = FeishuTenant.objects.create(tenant_key="period-test", name="合成考勤租户")
    cfg = FeishuSyncConfig.objects.create(company=company, tenant=tenant, app_id="period-test")
    mapping = FeishuPersonMapping.objects.create(
        tenant=tenant,
        app_id=cfg.app_id,
        person=p,
        open_id="period-user",
        employee_no_snapshot=p.employee_no,
    )
    code = proof["approval_code"]
    ev = IntegrationInboxEvent.objects.create(
        config=cfg,
        tenant=tenant,
        app_id=cfg.app_id,
        instance_code="SYN-L1",
        approval_code=code,
        approval_status="APPROVED",
        occurred_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    ApprovalDisplayMetadata.objects.create(
        config=cfg,
        config_version=1,
        instance_code="SYN-L1",
        approval_code=code,
        source_event=ev,
        person_mapping=mapping,
        status="READ",
        outing_fields={
            "leave_type": "年假" if category == "annual" else "病假",
            "start_at": "2026-12-03",
            "end_at": "2026-12-03",
            "duration": "8",
            "duration_unit": "HOUR",
        },
    )
    if complete:
        approved = [
            {
                "instance_code": "SYN-L1",
                "category": category,
                "start_date": "2026-12-03",
                "end_date": "2026-12-03",
                "days": "1.000",
            }
        ]
        proof["people"][str(p.pk)] = fusion.leave_coverage_digest(MONTH, code, p.pk, approved)
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    (item,) = preview(client, p)
    q = item["columns"]["Q"]
    assert (None if q is None else D(q)) == expected


@pytest.mark.parametrize("cut,expected", [(date(2027, 1, 1), 2100), (date(2026, 12, 11), 2760)])
def test_historical_intern_and_mixed_conversion_reach_salary_and_funding(
    payroll_month, client, settings, cut, expected
):
    user, company = payroll_month
    p, old = _employee(company, employment="STUDENT_INTERN", unit="DAILY")
    early = p.assignments.get()
    from datetime import timedelta

    terms(early, effective_to=cut - timedelta(days=1), status="CLOSED")
    EmploymentAssignment.objects.create(
        person=p,
        organization=company,
        company=company,
        effective_from=cut,
        employment_type="FULL_TIME",
    )
    terms(p, employment_type="FULL_TIME")
    if cut <= END:
        terms(old, effective_to=cut - timedelta(days=1), is_probation=True)
        next_version(old, cut.day, p_amount=4200, is_probation=True)
    project_attendance(user, company, p, 21)
    coverage(settings, p)
    assert D(fund_row(p)["components"]["AA"]) == expected
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    (row,) = preview(client, p)
    assert row["columns"]["G"] == "FULL_TIME" and D(row["columns"]["AA"]) == expected
    assert D(fund_row(p)["components"]["AA"]) == expected


def test_prior_exit_on_official_last_day_omits_empty_row_but_preserves_actual_arrears(
    payroll_month, identity, client, settings
):
    from uuid import uuid4

    from tests.test_monthly_salary_batch2 import payload

    from modules.payroll import services

    user, company = payroll_month
    p, version = _employee(company)
    terms(p, employment_status="LEFT")
    # 正式离职生效点是最后工作日的次日，恰跨工资月。
    dt = datetime(2026, 11, 30, 16, tzinfo=UTC)
    change = PersonnelChange.objects.create(
        person=p, change_type="RESIGNATION", status="APPLIED", applied_at=dt, effective_at=dt
    )
    Resignation.objects.create(
        person=p, change=change, status="APPLIED", last_working_date=date(2026, 11, 30)
    )
    CompanyCalendarDay.objects.filter(company=company, day=END).update(category="HOLIDAY")
    settings.PAYROLL_STATUTORY_PAID_CALENDAR = {
        "2026-12": {
            "calendar_digest": "b" * 64,
            "source_ref": "paid-day",
            "paid_dates": [END.isoformat()],
        }
    }
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    cycle = m.PayrollAttendanceCycle.objects.get(month=MONTH)
    assert cycle.fusion_rows.filter(person=p).exists() and preview(client, p) == []
    assert p.pk not in {r["person_id"] for r in collect(MONTH, None, [])[0]}
    grant_operation(identity[1], "payroll.manage_monthly_salary_adjustments")
    adjustment = services.save_monthly_adjustment(
        user,
        p.pk,
        **payload(
            idempotency_key=str(uuid4()),
            amounts={"AM": None, "AQ": "0", "AR": "300", "AS": "0", "AT": "0"},
            arrears_formula="150*2",
            taxable_arrears_formula="",
        ),
    )
    (pending,) = preview(client, p)
    assert pending["columns"]["AA"] is None
    approve(
        settings,
        cycle,
        p,
        mode="ARREARS_ONLY",
        fact_ref=f"adjustment:{adjustment['id']}@1",
        exit_date="2026-11-30",
    )
    (paid,) = preview(client, p)
    assert (paid["columns"]["A"], D(paid["columns"]["AA"]), D(paid["columns"]["AR"])) == (
        "仅补发",
        0,
        300,
    )


@pytest.mark.parametrize("annual,amount", [("1", 6300), ("0", 6000), ("", 6000)])
def test_imported_functional_annual_keeps_known_base_and_only_verified_leave(
    payroll_month, client, annual, amount
):
    user, company = payroll_month
    p, v = _employee(company)
    terms(p, employment_status="LEAVING")
    terms(v.profile, salary_line="FUNCTIONAL")
    terms(v, salary_line="FUNCTIONAL", p_amount=6300, a_amount=0, m_amount=0)
    content = (
        f"员工编号,姓名,工作日出勤天数,加班时长,年假\n{p.employee_no},{p.name},20,0,{annual}\n"
    )
    report = fusion.import_resigned_functional_attendance(
        user, month=MONTH, filename="synthetic.csv", raw_bytes=content.encode("utf-8-sig")
    )
    assert report["matched_count"] == 1
    before = fund_row(p)
    assert D(before["known_gross"]) == amount
    assert ("带薪年假天数待补" in before["pending"]) == (annual == "")
    if not annual:
        assert "AE" not in before["components"] and before["gross"] is None
    else:
        assert D(before["components"]["AE"]) == D(annual) * 300
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    (item,) = preview(client, p)
    if annual:
        assert D(item["columns"]["Q"]) == D(annual)
    else:
        assert item["columns"]["Q"] is None


def test_next_month_conversion_preserves_prior_month_retention_in_native_collection(
    payroll_month, identity, client, settings
):
    from uuid import uuid4

    from modules.payroll import services

    user, company = payroll_month
    grant_operation(identity[1], "payroll.prepare_monthly_salary", scope="all")
    grant_operation(identity[1], "payroll.view_subsidy_ledgers", scope="all")
    m.PayrollSubsidyPolicyConfig.objects.update_or_create(
        policy_key="RETENTION_SUBSIDY", defaults={"monthly_amount": D("500.00")}
    )
    p, version = _employee(company, employment="STUDENT_INTERN", unit="DAILY")
    terms(
        p.assignments.get(),
        effective_from=date(2026, 10, 1),
        effective_to=END,
        status="CLOSED",
    )
    EmploymentAssignment.objects.create(
        person=p,
        organization=company,
        company=company,
        effective_from=date(2027, 1, 1),
        employment_type="FULL_TIME",
    )
    terms(p, hire_date=date(2026, 10, 1), employment_type="FULL_TIME")
    terms(
        version.profile,
        retention_subsidy_active=False,
        retention_subsidy_effective_month=date(2026, 11, 1),
        retention_subsidy_cancelled_month=date(2027, 1, 1),
    )
    project_attendance(user, company, p, 21)
    coverage(settings, p)
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    rev = services.close_dashboard(user, month="2026-12")["revision"]
    services.collect_native_inputs(
        user,
        month="2026-12",
        expected_revision=rev,
        source_ref="retention-prior-month-check",
        training_payable_ids=[],
        attest_complete=True,
        idempotency_key=uuid4(),
    )
    (row,) = preview(client, p)
    assert D(row["columns"]["AN"]) == D("500.00")


def test_verified_pending_onboarding_gap_and_manual_same_day_replacement(
    payroll_month, client, settings
):
    from modules.hr.models import (
        Candidate,
        CandidateNumberReservation,
        OnboardingMaterialReceipt,
        PendingOnboarding,
        Person,
    )

    user, company = payroll_month
    manager = Person.objects.create(employee_no="SYN-MGR-8", name="合成主管")
    p, version = _employee(company)
    reg_day = date(2026, 12, 4)
    reg_ts = datetime(2026, 12, 4, 2, 0, tzinfo=UTC)
    Person.objects.filter(pk=p.pk).update(hire_date=MONTH, created_at=reg_ts)
    p.refresh_from_db()
    terms(version, effective_from=reg_day)
    first_assign = p.assignments.get()
    terms(
        first_assign,
        company=company,
        effective_from=reg_day,
        effective_to=reg_day,
        status="CLOSED",
        change_reason="正式入职清单建档",
    )
    second_assign = EmploymentAssignment.objects.create(
        person=p,
        organization=company,
        company=company,
        manager=manager,
        position=first_assign.position,
        employment_type=first_assign.employment_type,
        effective_from=reg_day,
        status="ACTIVE",
        change_reason="汇报关系调整",
    )
    keys = ("company_id", "organization_id", "position_id", "manager_id")
    PersonnelChange.objects.create(
        person=p,
        assignment=second_assign,
        change_type="TRANSFER",
        status="APPLIED",
        applied_at=reg_ts,
        effective_at=reg_ts,
        details={
            "source": "MANUAL_ASSIGNMENT",
            "before": {k: getattr(first_assign, k) for k in keys},
            "after": {k: getattr(second_assign, k) for k in keys},
        },
    )
    project_attendance(user, company, p, 18)
    coverage(settings, p)
    # 无正式入职收据时，12-01..12-03 的任职空档仍被拦截。
    assert any("主任职存在空档" in msg for msg in fund_row(p)["pending"])

    cand = Candidate.objects.create(
        source_key="syn-reg-gap-8",
        details={"local_training": {"schedule": {"day_one": "2026-12-01"}}},
    )
    CandidateNumberReservation.objects.create(
        person=p,
        employee_no=p.employee_no,
        source_key=cand.source_key,
        sequence=808,
        ownership_review={},
    )
    case = PendingOnboarding.objects.create(person=p, details={})
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="syn-sub-gap-8",
        recruitment_number="REC-GAP-8",
        candidate=cand,
        onboarding=case,
        bound_person=p,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    case.details = {
        "employee_no": p.employee_no,
        "formal_candidate_source": cand.source_key,
        "recruitment_number": "REC-GAP-8",
        "formal_registration": {
            "state": "registered",
            "person_id": p.pk,
            "receipt_id": receipt.pk,
        },
    }
    case.save(update_fields=["details"])

    assert not any("任职" in msg for msg in fund_row(p)["pending"])
    assert D(fund_row(p)["components"]["AA"]) > 0
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    (row,) = preview(client, p)
    assert D(row["columns"]["O"]) == 18 and D(row["columns"]["AA"]) > 0


def test_post_seal_leave_supplementation_computes_annual_pay_without_mutating_sealed_row(
    payroll_month, client, settings
):
    user, company = payroll_month
    p, v = _employee(company)
    terms(v, p_amount=6300, a_amount=0, m_amount=0)
    project_attendance(user, company, p, 20)
    settings.PAYROLL_CLOSE_CONFIG = {"periods": {"2026-12": {"rate_approvals": {}}}}
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    cycle = m.PayrollAttendanceCycle.objects.get(month=MONTH)
    sealed = m.PayrollAttendanceFusionRow.objects.get(cycle=cycle, person=p)
    assert sealed.feishu_details_json["annual_leave_observed"] is False
    (before,) = preview(client, p)
    assert before["columns"]["Q"] is None and before["columns"]["AE"] is None

    code = hr_approval_codes_snapshot()["LEAVE"]
    supp_records = [
        {
            "instance_code": "SYN-POST-SEAL-L1",
            "category": "annual",
            "start_date": "2026-12-03",
            "end_date": "2026-12-03",
            "days": "1.000",
        }
    ]
    settings.PAYROLL_CLOSE_CONFIG["periods"]["2026-12"]["feishu_leave_coverage"] = {
        "state": "CONFIRMED",
        "salary_month": "2026-12",
        "version": 2,
        "approval_code": code,
        "source_ref": "post-seal-leave-supp",
        "cycle_id": cycle.pk,
        "cycle_version": cycle.version,
        "records": {str(p.pk): supp_records},
        "people": {str(p.pk): fusion.leave_coverage_digest(MONTH, code, p.pk, supp_records)},
    }
    (after,) = preview(client, p)
    assert D(after["columns"]["Q"]) == 1 and D(after["columns"]["AE"]) == 300
    assert D(fund_row(p)["components"]["AE"]) == 300
    sealed.refresh_from_db()
    assert sealed.feishu_details_json["leaves"] == []
    assert sealed.feishu_details_json["annual_leave_observed"] is False


def test_segmented_full_time_paid_holiday_capacity_allows_statutory_day_while_intern_caps(
    payroll_month, client, settings
):
    from modules.payroll.use_cases.close_attribution import allocations, prepare_entity_context
    from modules.payroll.use_cases.monthly_salary_trial import _build_trial_rows, _month_queries

    user, company = payroll_month
    holiday = date(2026, 12, 22)
    CompanyCalendarDay.objects.filter(company=company, day=holiday).update(category="HOLIDAY")
    settings.PAYROLL_STATUTORY_PAID_CALENDAR = {
        "2026-12": {
            "calendar_digest": "b" * 64,
            "source_ref": "paid-holiday-dec22",
            "paid_dates": [holiday.isoformat()],
        }
    }
    p, v1 = _employee(company)
    hire = date(2026, 12, 14)
    cut = date(2026, 12, 18)
    # 12-14..12-17 共 4 个工作日；12-18..12-21 共 4 个工作日 + 12-22 法定节假日 = 全职容量 5 天。
    terms(p, hire_date=hire)
    terms(p.assignments.get(), effective_from=hire)
    other_entity = m.PayrollEntity.objects.create(code="SYN-SEG-HOL", name="分段节假日主体")
    terms(
        v1,
        effective_from=hire,
        effective_to=date(2026, 12, 17),
        p_amount=4200,
        a_amount=0,
        m_amount=0,
    )
    v2 = next_version(v1, cut.day, p_amount=6300, a_amount=0, m_amount=0)
    terms(v2, payroll_entity=other_entity, payroll_entity_name_snapshot=other_entity.name)
    project_attendance(user, company, p, 8)
    coverage(settings, p)
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    cycle = m.PayrollAttendanceCycle.objects.get(month=MONTH)
    approve(
        settings,
        cycle,
        p,
        paid_days={str(v1.pk): "4", str(v2.pk): "5"},
    )
    (row,) = preview(client, p)
    assert D(row["columns"]["O"]) == 9 and D(row["columns"]["AA"]) == D("2300.00")

    settings.PAYROLL_CLOSE_CONFIG["periods"]["2026-12"].update(
        source_ref="seg-hol-policy",
        cost_basis="TAXABLE_PLUS_EMPLOYER",
        bank={
            "basis": "PAYROLL_PROFILE",
            "switch": "EFFECTIVE_DATE_SPLIT",
            "allocation": "CONFIRMED_WORKDAY_WEIGHTS",
        },
        tax={"basis": "PAYROLL_PROFILE", "switch": "MONTH_END"},
    )
    vals = {
        **row["columns"],
        "AU": "2300.00",
        "AS": "0.00",
        "AV": "0.00",
        "AW": "0.00",
        "AX": "0.00",
        "AY": "0.00",
        "AZ": "0.00",
        "BB": "2300.00",
        "J": "工资薪金",
    }
    (internal_row,) = _build_trial_rows(
        cycle, _month_queries(MONTH)[1], [p], MONTH, END, with_deductions=False
    )
    assert internal_row["approved_rate_days"] == {v1.pk: D("4"), v2.pk: D("5")}
    split = allocations(
        {"columns": vals, "approved_rate_days": internal_row["approved_rate_days"]},
        p,
        MONTH,
        prepare_entity_context(MONTH, [p.pk]),
    )
    (payment,) = split["BANK"]
    assert payment["entity_id"] == v2.payroll_entity_id and payment["columns"]["BB"] == "2300.00"

    # 日薪实习生无带薪法定节假日容量，同区间填 5 天仍须拒绝。
    intern, iv1 = _employee(company, no="EMP-INT-CAP", employment="STUDENT_INTERN", unit="DAILY")
    terms(intern, hire_date=hire, name="合成试算实习生")
    terms(intern.assignments.get(), effective_from=hire)
    terms(iv1, effective_from=hire, effective_to=date(2026, 12, 17))
    iv2 = next_version(iv1, cut.day, p_amount=150)
    project_attendance(user, company, intern, 8)
    coverage(settings, intern)
    m.PayrollAttendanceCycle.objects.filter(pk=cycle.pk).update(status="OPEN", sealed_at=None)
    fusion.build_attendance_fusion(user, month=MONTH)
    fusion.seal_attendance_cycle(user, month=MONTH)
    cycle.refresh_from_db()
    approve(
        settings,
        cycle,
        intern,
        paid_days={str(iv1.pk): "4", str(iv2.pk): "5"},
    )
    (intern_row,) = preview(client, intern)
    assert intern_row["columns"]["AA"] is None


def test_unsealed_forecast_honors_line_segment_switch_to_functional_override(payroll_month):
    user, company = payroll_month
    p, v = _employee(company)
    terms(p, employment_status="LEAVING")
    # 薪资档案版本仍保留历史 PROJECT，当月由 PayrollLineSegment 切到 FUNCTIONAL。
    terms(v.profile, salary_line="PROJECT")
    terms(v, salary_line="PROJECT", p_amount=6300, a_amount=0, m_amount=0)
    m.PayrollLineSegment.objects.create(
        profile=v.profile,
        salary_line="FUNCTIONAL",
        effective_from=MONTH,
    )
    project_attendance(user, company, p, 3)
    content = f"员工编号,姓名,工作日出勤天数,加班时长,年假\n{p.employee_no},{p.name},20,0,1\n"
    report = fusion.import_resigned_functional_attendance(
        user, month=MONTH, filename="line-seg.csv", raw_bytes=content.encode("utf-8-sig")
    )
    assert report["matched_count"] == 1
    row = fund_row(p)
    assert "本期职能补导" in row["sources"]
    assert D(row["components"]["AA"]) == D("6000.00") and D(row["components"]["AE"]) == D("300.00")
