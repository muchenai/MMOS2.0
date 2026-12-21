from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

import pytest
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START
from tests.test_monthly_salary_trial import _attendance, _employee
from tests.test_monthly_salary_trial import identity as identity
from tests.test_payroll_217_gaps_2_3_5 import _setup_month_env

from modules.hr import services as hr
from modules.hr.models import EmploymentAssignment, PersonnelChange, Resignation
from modules.payroll import models as m
from modules.payroll import services

pytestmark = pytest.mark.django_db


def case(identity, settings, kind):
    user, actor, company, dec = _setup_month_env(identity, settings)
    for code in (
        "view_salary_profiles",
        "manage_salary_profiles",
        "view_subsidy_ledgers",
        "manage_subsidy_ledgers",
    ):
        grant_operation(actor, "payroll." + code, scope="all")
    p, v = _employee(company, no="MCE-SYN-RET", employment=kind, unit="DAILY")
    p.hire_date = date(2026, 9, 1)
    p.employment_status = "EMPLOYED"
    p.save(update_fields=["hire_date", "employment_status"])
    for month, days in [(9, 15), (10, 18), (11, 17), (12, 21)]:
        cycle = (
            dec
            if month == 12
            else m.PayrollAttendanceCycle.objects.create(
                month=date(2026, month, 1), status="SEALED", sealed_at=dec.sealed_at
            )
        )
        _attendance(
            p,
            cycle,
            m=days,
            leave_annual_days=0,
            functional_source="RESIGNED_EXCEL_IMPORT",
            feishu_details_json={"annual_leave_observed": True},
        )
    return user, p, v


def sync_early_months(user):
    for month in ("2026-09", "2026-10", "2026-11"):
        services.sync_retention_month(user, month=month)


@pytest.mark.parametrize("kind", ["STUDENT_INTERN", "FORMER_INTERN"])
def test_canonical_daily_intern_counts_without_title(identity, settings, kind):
    user, p, v = case(identity, settings, kind)
    assert hr.scheduling_employment_category(kind) == "INTERN"
    sync_early_months(user)
    v.profile.refresh_from_db()
    row = services.monthly_salary_trial(user, month=MONTH)["items"][0]
    assert v.profile.retention_subsidy_effective_month == START and D(row["columns"]["AN"]) == 500


@pytest.mark.parametrize("late_november", [False, True])
def test_replaying_december_after_january_exit_does_not_cancel_december(
    identity, settings, late_november
):
    user, p, v = case(identity, settings, "INTERN")
    if late_november:
        for month in ("2026-09", "2026-10"):
            services.sync_retention_month(user, month=month)
    else:
        sync_early_months(user)
        v.profile.refresh_from_db()
        assert v.profile.retention_subsidy_effective_month == START
    p.employment_status = "LEFT"
    p.save(update_fields=["employment_status"])
    exit_time = datetime(2027, 1, 12, tzinfo=timezone(timedelta(hours=8)))
    pc = PersonnelChange.objects.create(
        person=p,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=exit_time,
        applied_at=exit_time,
    )
    Resignation.objects.create(
        person=p, change=pc, last_working_date=date(2027, 1, 11), status="APPLIED"
    )
    EmploymentAssignment.objects.filter(person=p).update(
        status="CLOSED", effective_to=exit_time.date()
    )
    assert hr.payroll_confirmed_exits([p.pk])[p.pk] == date(2027, 1, 11)
    if late_november:
        services.sync_retention_month(user, month="2026-11")
        v.profile.refresh_from_db()
        assert not v.profile.retention_subsidy_active
        assert v.profile.retention_subsidy_effective_month == START
        assert m.PayrollRetentionTenure.objects.get(person=p).cumulative_days == 50
    before = services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AN"]
    assert D(before) == 500
    services.sync_retention_month(user, month=MONTH)
    after = services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AN"]
    v.profile.refresh_from_db()
    assert D(after) == 500
    if late_november:
        assert v.profile.retention_subsidy_cancelled_month == date(2027, 1, 1)
    else:
        assert v.profile.retention_subsidy_cancelled_month is None
    m.PayrollAttendanceCycle.objects.create(
        month=date(2027, 2, 1), status="SEALED", sealed_at=exit_time
    )
    services.sync_retention_month(user, month="2027-02")
    v.profile.refresh_from_db()
    assert v.profile.retention_subsidy_cancelled_month == date(2027, 1, 1)
    assert m.PayrollRetentionTenure.objects.get(person=p).terminated_month == date(2027, 1, 1)
    assert D(services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AN"]) == 500


def test_future_conversion_should_not_remove_earlier_daily_months(identity, settings):
    user, p, v = case(identity, settings, "INTERN")
    services.create_payroll_profile_version(
        user,
        p.pk,
        effective_from=date(2027, 1, 1),
        change_type="INTERN_RETENTION",
        expected_version=v.profile.version,
        p_amount=D("6000"),
        p_unit="MONTHLY",
        reason="下月转全职",
    )
    assert m.PayrollProfileVersion.objects.get(
        profile=v.profile, effective_from__lte=START
    ).effective_to == date(2026, 12, 31)
    sync_early_months(user)
    v.profile.refresh_from_db()
    assert v.profile.retention_subsidy_effective_month == START


@pytest.mark.parametrize(("cutoff", "days"), [("2026-08", "50"), ("2026-11", "5,0")])
def test_opening_requires_current_employment_and_valid_days(identity, settings, cutoff, days):
    from tests.test_payroll_phase1_loop4 import _build_xlsx

    user, person, _ = case(identity, settings, "INTERN")
    content = _build_xlsx(
        [
            ["员工编号", "姓名", "期初累计出勤天数"],
            [person.employee_no, person.name, days],
        ]
    )
    batch = services.import_retention_opening_days(
        user, cutoff_month=cutoff, filename="opening.xlsx", raw_bytes=content
    )
    assert batch["error_count"] == 1
    assert not m.PayrollRetentionTenure.objects.filter(person=person).exists()


def test_conversion_in_previous_employment_cannot_cancel_new_tenure(identity, settings):
    user, person, version = case(identity, settings, "INTERN")
    m.PayrollProfileVersion.objects.create(
        profile=version.profile,
        version_no=2,
        effective_from=date(2026, 6, 1),
        effective_to=date(2026, 8, 10),
        payroll_entity=version.payroll_entity,
        salary_line="PROJECT",
        change_type="INTERN_RETENTION",
        p_amount="6000",
        p_unit="MONTHLY",
    )
    sync_early_months(user)
    tenure = m.PayrollRetentionTenure.objects.get(person=person)
    assert tenure.cumulative_days == 50 and tenure.effective_month == START
