"""§4 分段、特批与特殊工资行。全部是本地合成人员、核准件和入账事实。"""

from datetime import UTC, date, datetime
from decimal import Decimal as D
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.utils import timezone
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START, _source_fixture, payload
from tests.test_monthly_salary_trial import URL, _cycle, _employee, _grant
from tests.test_salary_closing import release

from modules.hr import services as hr
from modules.hr.models import Person, PersonnelChange
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset, Position
from modules.organization.services import payroll_calendar_evidence
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.use_cases import rate_evidence as rates
from modules.payroll.use_cases.monthly_salary_trial import (
    _build_trial_rows,
    taxable_wages_for_people,
)
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db
END = date(2026, 12, 31)


@pytest.fixture
def sealed(identity, settings):
    user, _, company = identity
    _grant(identity)
    settings.PAYROLL_CLOSE_CONFIG = {
        "periods": {MONTH: {"source_ref": "month-policy", "rate_approvals": {}}}
    }
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {}
    ds = HolidayCalendarDataset.objects.create(
        year=2026, digest="a" * 64, source_url="https://example.invalid/notice", papers=[], days=[]
    )
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company,
                day=START.replace(day=d),
                is_working_day=d <= 21,
                category="WEEKDAY" if d <= 21 else "WEEKEND",
                source="HOLIDAY_CN",
                dataset=ds,
                updated_by=user,
            )
            for d in range(1, 32)
        ]
    )
    return _cycle()


def terms(v, **changes):
    for k, value in changes.items():
        setattr(v, k, value)
    v.save(update_fields=list(changes))


def next_version(old, day, **terms):
    return m.PayrollProfileVersion.objects.create(
        profile=old.profile,
        version_no=old.version_no + 1,
        effective_from=START.replace(day=day),
        payroll_entity=old.payroll_entity,
        payroll_entity_name_snapshot="合成主体",
        salary_line="PROJECT",
        change_type="MANUAL_ADJUSTMENT",
        **terms,
    )


def known_row(person, cycle, attendance=21, **kw):
    return m.PayrollAttendanceFusionRow.objects.create(
        person=person,
        cycle=cycle,
        employee_no=person.employee_no,
        person_name=person.name,
        required_work_days=21,
        total_attendance_days=attendance,
        **{
            "functional_source": "RESIGNED_EXCEL_IMPORT",
            "feishu_details_json": {"annual_leave_observed": True},
            "project_performance_amount": 0,
            "project_extra_amount": 0,
            **kw,
        },
    )


def approve(settings, cycle, person, *, mode="REGULAR", **terms):
    # 签发端只读取数据库和已应用的企业日历；不复用试算的分段或金额作为预期。
    cycle.refresh_from_db()
    person.refresh_from_db()
    versions = list(
        rates.month_versions(START, END)
        .filter(profile__person=person)
        .order_by("effective_from", "sort_order", "pk")
    )
    row = cycle.fusion_rows.filter(person=person).first()
    digest = rates.rate_basis_digest(
        cycle, person, versions, row, *payroll_calendar_evidence(START, END)
    )
    entry = {
        "mode": mode,
        "source_ref": "rate-ruling",
        "version": 3,
        "basis_digest": digest,
        **terms,
    }
    settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]["rate_approvals"][str(person.pk)] = entry
    return entry


def preview(client, p):
    r = client.get(URL, {"month": MONTH, "employee_no": p.employee_no})
    assert r.status_code == 200
    (item,) = r.json()["items"]
    return item


def test_exact_half_cent_survives_real_monthly_projection_and_waiver(
    identity, sealed, settings, client
):
    user, actor, company = identity
    grant_operation(actor, "payroll.manage_monthly_salary_adjustments", scope="all")
    grant_operation(actor, "payroll.waive_monthly_income_tax", scope="all")
    p, v = _employee(company)
    terms(v, p_amount=D("4975.73"), a_amount=D("17.90"), m_amount=D("0.82"))
    CompanyCalendarDay.objects.filter(
        company=company, day__in=[START.replace(day=22), START.replace(day=23)]
    ).update(is_working_day=True, category="WEEKDAY")
    row = known_row(p, sealed, attendance=D("17.5"))
    row.required_work_days = 23
    row.save(update_fields=["required_work_days"])
    _source_fixture(settings, p.pk)
    services.save_monthly_adjustment(
        user,
        p.pk,
        **payload(
            amounts={"AM": None, "AQ": "0", "AR": "0", "AS": "0", "AT": "0"},
            arrears_formula="",
            taxable_arrears_formula="",
        ),
    )
    settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]["fund_not_applicable"] = {
        "source_ref": "verified-no-fund",
        "fee_month": MONTH,
        "person_ids": [p.pk],
    }
    assert preview(client, p)["columns"]["AU"] == "3800.13"
    services.set_tax_waiver(
        user,
        month=MONTH,
        person_id=p.pk,
        expected_revision=services.close_dashboard(user, month=MONTH)["revision"],
        reason="合成核准",
        authority_ref="syn-ref",
        active=True,
        idempotency_key=uuid4(),
    )
    columns = preview(client, p)["columns"]
    assert (columns["AU"], columns["BA"], columns["BB"]) == ("3800.13", "26.00", "3774.13")


@pytest.fixture
def absence(identity, sealed):
    p, old = _employee(identity[2])
    terms(old, p_amount=2100, a_amount=0, m_amount=0, effective_to=START.replace(day=10))
    new = next_version(old, 11, p_amount=6300)
    known_row(p, sealed, "13.5", department_name="封口旧部门", position_name="封口旧岗位")
    return p, old, new


def test_absent_split_uses_proved_days_not_cutpoint_as_attendance(
    identity, sealed, absence, client, settings
):
    p, old, new = absence
    p.organization = identity[2]
    p.position = Position.objects.create(position_code="SYN-RATE", position_name="主库核准岗位")
    p.save(update_fields=["organization", "position"])
    assert preview(client, p)["columns"]["AA"] is None
    untrusted = client.get(
        URL,
        {
            "month": MONTH,
            "employee_no": p.employee_no,
            "paid_days": "4.5,9",
            "AA": "9999.99",
        },
    )
    assert untrusted.status_code == 422 or (
        untrusted.status_code == 200 and untrusted.json()["items"][0]["columns"]["AA"] is None
    )
    approve(settings, sealed, p, paid_days={str(old.pk): "4.5", str(new.pk): "9"})
    item = preview(client, p)
    c = item["columns"]
    assert (D(c["T"]), D(c["O"]), D(c["AA"]), D(c["AB"]), D(c["AC"])) == (10, D("13.5"), 3150, 0, 0)
    assert (c["H"], c["I"]) == (identity[2].organization_name, "主库核准岗位")
    assert item["source_refs"]["rate_approval"].startswith("rate-ruling@3:")
    assert "approved_rate_days" not in item  # BANK/TAX 内部依据，不是客户端可填项。
    from modules.payroll.cli import cli_read
    from modules.payroll.schemas_monthly_trial import MonthlySalaryTrialRow

    (cli_item,) = cli_read(
        identity[0], "payroll.monthly-trial.list", {"month": MONTH, "employee_no": p.employee_no}
    )["items"]
    assert cli_item == item and cli_item.keys() == MonthlySalaryTrialRow.model_fields.keys()
    (built,) = _build_trial_rows(
        sealed, rates.month_versions(START, END), [p], START, END, with_deductions=False
    )
    assert built["approved_rate_days"] == {old.pk: D("4.5"), new.pk: D(9)}


@pytest.mark.parametrize(
    "fault",
    [
        "sum",
        "cap",
        "last_missing",
        "foreign",
        "bool",
        "fraction",
        "calendar",
        "profile",
        "seal",
        "person",
        "month",
        "client_amount",
    ],
)
def test_split_refuses_stale_mismatched_or_unbounded_approval(
    identity, sealed, absence, client, settings, fault
):
    p, old, new = absence
    entry = approve(settings, sealed, p, paid_days={str(old.pk): "4.5", str(new.pk): "9"})
    days = entry["paid_days"]
    if fault == "sum":
        days[str(new.pk)] = "8.5"
    elif fault == "cap":
        days.update({str(old.pk): "11", str(new.pk): "2.5"})
    elif fault == "last_missing":
        del days[str(new.pk)]
    elif fault == "foreign":
        days[str(new.pk + 8888)] = days.pop(str(new.pk))
    elif fault == "bool":
        days[str(old.pk)] = True
    elif fault == "fraction":
        days[str(old.pk)] = "4.50001"
    elif fault == "calendar":
        for d, works in ((10, False), (25, True)):
            CompanyCalendarDay.objects.filter(company=identity[2], day=START.replace(day=d)).update(
                is_working_day=works
            )
    elif fault == "profile":
        terms(old, p_amount=4200)
    elif fault == "seal":
        sealed.version += 1
        sealed.save(update_fields=["version"])
    elif fault == "person":
        other, _ = _employee(identity[2], no="MCE-OTHER")
        entry["basis_digest"] = approve(settings, sealed, other)["basis_digest"]
    elif fault == "month":
        settings.PAYROLL_CLOSE_CONFIG["periods"]["2027-01"] = settings.PAYROLL_CLOSE_CONFIG[
            "periods"
        ].pop(MONTH)
    else:
        entry["AA"] = "123.45"
    item = preview(client, p)
    assert item["columns"]["AA"] is None and "rate_approval" not in item["source_refs"]


def test_part_time_monthly_daily_mixed_three_versions_including_verified_zero(
    identity, sealed, client, settings
):
    p, first = _employee(identity[2], employment="PART_TIME_LABOR")
    terms(
        first,
        p_amount=2100,
        a_amount=10,
        a_unit="DAILY",
        m_amount=0,
        effective_to=START.replace(day=5),
    )
    mid = next_version(
        first, 6, p_amount=120, p_unit="DAILY", a_amount=210, effective_to=START.replace(day=11)
    )
    last = next_version(mid, 12, p_amount=4200)
    known_row(p, sealed, "8.5")
    approve(
        settings, sealed, p, paid_days={str(first.pk): "4", str(mid.pk): "0", str(last.pk): "4.5"}
    )
    c = preview(client, p)["columns"]
    assert (D(c["AA"]), D(c["AB"]), D(c["AC"]), D(c["AD"]), c["T"]) == (1300, 40, 0, 0, None)
    approve(
        settings,
        sealed,
        p,
        paid_days={str(first.pk): "3.5", str(mid.pk): "0.5", str(last.pk): "4.5"},
    )
    c = preview(client, p)["columns"]
    assert (D(c["AA"]), D(c["AB"])) == (1310, 40)


def test_intern_special_annual_requires_approved_monthly_basis_does_not_drop_other_pay(
    identity, sealed, client, settings
):
    p, v = _employee(identity[2], employment="STUDENT_INTERN", unit="DAILY")
    known_row(p, sealed, 22, leave_annual_days=1)
    c = preview(client, p)["columns"]
    assert (D(c["AA"]), D(c["AC"]), D(c["AD"]), c["AE"]) == (2100, 500, 100, None)
    proof = approve(
        settings,
        sealed,
        p,
        annual_policy="PRE_CHANGE",
        monthly_equivalents={str(v.pk): {"p": "2650.00"}},
    )
    c = preview(client, p)["columns"]
    assert (D(c["Q"]), D(c["AD"]), D(c["AE"])) == (1, 100, 150)
    del proof["monthly_equivalents"]
    assert preview(client, p)["columns"]["AE"] is None


def test_mixed_overtime_and_annual_follow_the_approved_actual_leave_date(
    identity, sealed, client, settings
):
    p, old = _employee(identity[2])
    terms(old, p_amount=2100, a_amount=2100, m_amount=0, effective_to=START.replace(day=10))
    new = next_version(old, 11, p_amount=4200, a_amount=20, a_unit="DAILY")
    known_row(
        p,
        sealed,
        22,
        functional_source="FEISHU_API",
        leave_annual_days=1,
        feishu_details_json={
            "leaves": [
                {
                    "category": "annual",
                    "instance_code": "syn-leave",
                    "days": "1",
                    "start_date": "2026-12-16",
                    "end_date": "2026-12-16",
                }
            ]
        },
    )
    cfg = approve(
        settings,
        sealed,
        p,
        annual_policy="LEAVE_SEGMENTS",
        annual_dates={"2026-12-16": "1"},
        monthly_equivalents={str(new.pk): {"a": "630.00"}},
    )
    c = preview(client, p)["columns"]
    assert (D(c["T"]), D(c["AA"]), D(c["AB"]), D(c["AE"])) == (10, 3200, 1220, 230)
    assert D(c["AD"]).quantize(D(".000001")) == (D(4830) / D("21.75")).quantize(D(".000001"))
    cfg["annual_dates"] = {"2026-12-06": "1"}  # 总量虽等于 Q，却与有日期的封口审批相矛盾。
    bad = preview(client, p)
    assert bad["columns"]["AE"] is None and any("实际日期" in reason for reason in bad["issues"])


def statutory_post(user, p, v, kind, amount, *, confirmed=True, employer=None):
    batch = m.PayrollStatutoryBatch.objects.create(
        salary_month=START,
        fee_month=START,
        entity=v.payroll_entity,
        staged_by=user,
        config_digest="c" * 64,
        roster_digest="d" * 64,
    )
    posting = m.PayrollStatutoryPosting.objects.create(
        batch=batch,
        person=p,
        kind=kind,
        salary_month=START,
        fee_month=START,
        personal=amount,
        employer=employer,
    )
    if confirmed:
        batch.status = "CONFIRMED"
        batch.confirmed_by = user
        batch.confirmed_at = timezone.now()
        batch.save()
    return posting


def test_only_arrears_without_attendance_and_stale_adjustment(identity, sealed, client, settings):
    user, actor, company = identity
    grant_operation(actor, "payroll.manage_monthly_salary_adjustments")
    p, v = _employee(company, employment="PART_TIME_LABOR", unit="DAILY")
    p.employment_status = "EMPLOYED"
    p.save(update_fields=["employment_status"])
    _source_fixture(settings, p.pk)
    data = payload(
        amounts={"AM": None, "AQ": "0", "AR": "300", "AS": "12.50", "AT": "0"},
        arrears_formula="150*2",
    )
    adj = services.save_monthly_adjustment(user, p.pk, **data)
    approve(settings, sealed, p, mode="ARREARS_ONLY", fact_ref=f"adjustment:{adj['id']}@1")
    from modules.payroll.tests.test_statutory_batches import post_synthetic_b1

    post_synthetic_b1(settings, p, v.payroll_entity, 0)
    statutory_post(user, p, v, "FUND", 0, employer=0)
    c = preview(client, p)["columns"]
    assert (c["A"], c["M"], c["AM"], D(c["AA"]), c["AU"], c["BA"], c["BB"]) == (
        "仅补发",
        None,
        None,
        0,
        "312.50",
        "26.00",
        "274.00",
    )
    assert rates.approved_exception_people(sealed) == {p.pk}
    assert taxable_wages_for_people(START, [p.pk]) == {p.pk: D("312.50")}
    assert (
        client.get(URL, {"month": MONTH, "employee_no": "MCE-NOT-IN-ROSTER"}).json()["state"]
        == "PREVIEW"
    )
    services.save_monthly_adjustment(
        user, p.pk, **{**data, "expected_version": 1, "idempotency_key": str(uuid4())}
    )
    assert preview(client, p)["columns"]["AU"] is None and not rates.approved_exception_people(
        sealed
    )


def insurance_fact(settings):
    info = settings.PAYROLL_MONTHLY_SOURCE_RELEASES[MONTH]["insurance"]
    return f"insurance:{info['source_ref']}@{info['version']}:{MONTH}:{info['sha256']}"


def exit_event(p, *, effective_day=24, status="APPLIED"):
    dt = datetime(2026, 11, effective_day, 8, tzinfo=UTC)
    return PersonnelChange.objects.create(
        person=p, change_type="RESIGNATION", status=status, applied_at=dt, effective_at=dt
    )


def test_late_social_only_reaches_frozen_calculation_with_real_exit_not_a_negative_net(
    identity, sealed, client, settings
):
    user, actor, company = identity
    grant_operation(actor, "payroll.prepare_monthly_salary")
    p, v = _employee(company)
    p.employment_status = "LEFT"
    p.save(update_fields=["employment_status"])
    exit_event(p)
    _source_fixture(settings, p.pk)
    release(
        settings,
        "insurance",
        {
            "rows": {str(p.pk): {"AW": "20", "AX": "5", "AY": "1", "employer_social": "0"}},
            "fee_month": MONTH,
            "mapping_ref": "synthetic-fee",
        },
    )
    for name in ("PAYROLL_IDENTITY", "HR_BANK_ACCOUNT"):
        setattr(settings, name + "_ENCRYPTION_KEYS", {"test": Fernet.generate_key().decode()})
        setattr(settings, name + "_ACTIVE_KEY", "test")
        setattr(settings, name + "_LOOKUP_KEY", "isolated-test-" + "x" * 32)
    save_person_identity(person_id=p.pk, id_number="PASS001234", actor=user)
    hr.switch_person_payroll_bank_card(
        p.pk, bank_name="合成银行", branch_name="合成支行", account_number="6222000000000016"
    )
    statutory_post(user, p, v, "FUND", 0, employer=0)
    period = settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]
    period.update(
        bank={"basis": "PAYROLL_PROFILE", "switch": "MONTH_END"},
        tax={"basis": "PAYROLL_PROFILE", "switch": "MONTH_END"},
        cost_basis="TAXABLE_PLUS_EMPLOYER",
        late_social_collection_order=["AW", "AX", "AY"],
    )
    approve(
        settings,
        sealed,
        p,
        mode="FEES_ONLY",
        fact_ref=insurance_fact(settings),
        exit_date="2026-11-24",
    )
    from modules.payroll.tests.test_statutory_batches import post_synthetic_b1

    post_synthetic_b1(settings, p, v.payroll_entity, 0)
    item = preview(client, p)
    c = item["columns"]
    assert not item["missing_columns"]
    assert (c["A"], c["M"], c["AU"], c["BA"], c["BB"]) == ("仅扣费", None, "0.00", "0.00", "0.00")
    assert rates.approved_exception_people(sealed) == {p.pk}
    services.prepare_salary(
        user,
        month=MONTH,
        expected_revision=m.MonthlyPayrollDraft.objects.get(cycle=sealed).revision,
        idempotency_key=uuid4(),
    )
    snap = services.calculated_salary_snapshot(MONTH)
    (frozen,) = snap["rows"]
    assert D(frozen["company_borne_social"]) == 26
    assert {k: D(x) for k, x in frozen["company_borne_breakdown"].items()} == {
        "AW": 20,
        "AX": 5,
        "AY": 1,
    }
    assert frozen["source_refs"]["rate_approval"] == item["source_refs"]["rate_approval"]


@pytest.mark.parametrize(
    "fault",
    [
        "ordinary",
        "left_without_exit",
        "pending_exit",
        "stale_fee",
        "nonzero_attendance",
        "no_approval",
    ],
)
def test_fee_or_approval_alone_never_zeros_ordinary_missing_attendance(
    identity, sealed, client, settings, fault
):
    p, _ = _employee(identity[2])
    p.employment_status = "EMPLOYED" if fault == "ordinary" else "LEFT"
    p.save(update_fields=["employment_status"])
    if fault not in ("ordinary", "left_without_exit"):
        exit_event(p, status="WAITING" if fault == "pending_exit" else "APPLIED")
    if fault == "nonzero_attendance":
        known_row(p, sealed, "0.5")
    _source_fixture(settings, p.pk)
    if fault != "no_approval":
        approve(
            settings,
            sealed,
            p,
            mode="FEES_ONLY",
            exit_date="2026-11-24",
            fact_ref="insurance:not-this-release"
            if fault == "stale_fee"
            else insurance_fact(settings),
        )
    item = preview(client, p)
    assert item["columns"]["AU"] is None and item["columns"]["AA"] is None
    assert not rates.approved_exception_people(sealed)


def test_latest_bank_entity_and_independent_actual_tax_split(identity, sealed, absence, settings):
    from modules.payroll.use_cases.close_attribution import allocations, prepare_entity_context

    user, actor, _ = identity
    p, old, new = absence
    second = m.PayrollEntity.objects.create(code="SYN-RATE-2", name="合成发薪二主体")
    terms(new, payroll_entity=second, payroll_entity_name_snapshot=second.name)
    for code in ("payroll.manage_monthly_salary_adjustments", "payroll.waive_monthly_income_tax"):
        grant_operation(actor, code)
    _source_fixture(settings, p.pk)
    services.save_monthly_adjustment(
        user,
        p.pk,
        **payload(
            amounts={"AM": None, "AQ": "0", "AR": "0", "AS": "0", "AT": "0"},
            arrears_formula="",
            taxable_arrears_formula="",
        ),
    )
    split = {
        "basis": "PAYROLL_PROFILE",
        "switch": "EFFECTIVE_DATE_SPLIT",
        "allocation": "CONFIRMED_WORKDAY_WEIGHTS",
    }
    settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH].update(
        bank=split, tax=split, cost_basis="TAXABLE_PLUS_EMPLOYER"
    )
    approve(settings, sealed, p, paid_days={str(old.pk): "4.5", str(new.pk): "9"})
    services.set_tax_waiver(
        user,
        month=MONTH,
        person_id=p.pk,
        expected_revision=1,
        reason="合成免税样例",
        authority_ref="SYN-ZERO",
        active=True,
        idempotency_key=uuid4(),
    )
    statutory_post(user, p, old, "FUND", 0, employer=0)
    (item,) = _build_trial_rows(sealed, rates.month_versions(START, END), [p], START, END)
    result = allocations(item, p, START, prepare_entity_context(START, [p.pk]))
    assert item["columns"]["F"] == second.name
    (payment,) = result["BANK"]
    assert payment["entity_id"] == second.pk and D(payment["columns"]["AU"]) == 3150
    assert {row["entity_id"]: D(row["columns"]["AU"]) for row in result["TAX"]} == {
        old.payroll_entity_id: 1050,
        second.pk: 2100,
    }


def test_part_time_default_zero_needs_agreement_not_assumed_from_unpaid_leave(
    identity, sealed, client, settings
):
    p, _ = _employee(identity[2], employment="REEMPLOYED", unit="DAILY")
    known_row(p, sealed, 22, leave_annual_days=1)
    c = preview(client, p)["columns"]
    assert D(c["AA"]) == 2100 and c["AD"] is None and c["AE"] is None
    approve(settings, sealed, p, part_time_default_zero=True)
    c = preview(client, p)["columns"]
    assert (D(c["P"]), D(c["Q"]), D(c["AD"]), D(c["AE"])) == (1, 1, 0, 0)


def test_fee_posting_is_on_roster_only_after_confirmation_but_not_a_zero_salary_warrant(
    identity, sealed, client
):
    user, _, company = identity
    _, v = _employee(company)
    p = Person.objects.create(
        name="仅有合成费用", employee_no="MCE-FEE-NO-PROFILE", company=company
    )
    posting = statutory_post(user, p, v, "FUND", 4, confirmed=False, employer=5)
    query = {"month": MONTH, "employee_no": p.employee_no}
    assert client.get(URL, query).json()["items"] == []
    batch = posting.batch
    batch.status, batch.confirmed_by, batch.confirmed_at = "CONFIRMED", user, timezone.now()
    batch.save()
    item = preview(client, p)
    assert (
        item["columns"]["AZ"] == "4.00"
        and item["columns"]["AA"] is None
        and item["columns"]["BB"] is None
    )
