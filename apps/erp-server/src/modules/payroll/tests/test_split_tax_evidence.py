"""税单名单只承认已核准的实际计薪天数与真实离职补扣事实。"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from tests.test_monthly_salary_batch2 import _source_fixture, payload

from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset
from modules.organization.services import payroll_calendar_evidence
from modules.payroll import models as m
from modules.payroll.tests.test_split_tax import MONTH, confirm, publish_file, stage
from modules.payroll.tests.test_split_tax import case as case
from modules.payroll.tests.test_statutory_batches import person
from modules.payroll.tests.test_statutory_batches import setup_data as setup_data
from modules.payroll.use_cases.monthly_adjustments import save_monthly_adjustment
from modules.payroll.use_cases.rate_evidence import approved_exception_people, rate_basis_digest
from modules.payroll.use_cases.split_tax import confirmed_tax_parts

pytestmark = pytest.mark.django_db


def approval(case, settings, p, **terms):
    end = MONTH.replace(day=31)
    working, statutory = payroll_calendar_evidence(MONTH, end)
    versions = list(
        m.PayrollProfileVersion.objects.filter(profile__person=p).order_by("effective_from", "pk")
    )
    row = case.cycle.fusion_rows.filter(person=p).first()
    record = {
        "source_ref": "synthetic-rate-proof",
        "version": 1,
        "basis_digest": rate_basis_digest(case.cycle, p, versions, row, working, statutory),
        **terms,
    }
    settings.PAYROLL_CLOSE_CONFIG["periods"]["2026-12"]["rate_approvals"] = {str(p.pk): record}
    return record


def test_real_approved_paid_days_not_nominal_calendar_drive_the_reported_wage(case, settings):
    c = case
    ds = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="b" * 64,
        source_url="https://example.invalid/synthetic",
        papers=[],
        days=[],
    )
    CompanyCalendarDay.objects.update(dataset=ds, source="HOLIDAY_CN", category="WEEKDAY")
    CompanyCalendarDay.objects.filter(is_working_day=False).update(category="WEEKEND")
    c.cycle.fusion_rows.filter(person=c.p).update(total_attendance_days=17)
    rec = approval(
        c, settings, c.p, mode="REGULAR", paid_days={str(c.first.pk): "9", str(c.last.pk): "8"}
    )
    wrong, good = stage(c), stage(c, file=publish_file(c, "B2", [(c.p.name, "800.00", "19.73")]))
    assert wrong["issues"] == ["taxable_wage_mismatch"]
    assert good["can_confirm"] and good["rows"][0]["candidates"][0]["taxable_wage"] == "800.00"
    confirm(c, good)
    confirm(c, stage(c, side="a"))
    result = confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]
    assert result["expected_au"] == Decimal("1700.01") and result["av"] == Decimal("7.38")
    rec["version"] += 1  # 同额而核准件换版，也要隔离此前的税单。
    assert confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]["av"] is None


@pytest.mark.parametrize(
    ("part_time", "has_actual_exit"), [(False, False), (False, True), (True, False)]
)
def test_missing_attendance_requires_authorised_arrears_and_exit_or_effective_agreement(
    case, settings, part_time, has_actual_exit
):
    c = case
    p = person(
        (c.actor, c.cycle, c.b),
        name="合成补发候选人",
        ident="TESTEXIT009",
        tax_type="NON_CONTINUOUS_LABOR",
        sealed=False,
    )
    Person.objects.filter(pk=p.pk).update(
        employment_status="EMPLOYED" if part_time else "LEFT",
        employment_type="PART_TIME_LABOR" if part_time else "FULL_TIME",
    )
    p.refresh_from_db()
    if part_time:
        EmploymentAssignment.objects.create(
            person=p,
            organization=c.p.assignments.get().organization,
            effective_from=MONTH,
            employment_type="PART_TIME_LABOR",
        )
    stamp = datetime(2026, 11, 15, tzinfo=UTC)
    if has_actual_exit:
        PersonnelChange.objects.create(
            person=p,
            status="APPLIED",
            change_type="RESIGNATION",
            effective_at=stamp,
            applied_at=stamp,
        )
    _source_fixture(settings, p.pk)
    adjustment = save_monthly_adjustment(
        c.actor,
        p.pk,
        **payload(
            amounts={**c.amounts, "AR": "75.00"}, arrears_formula="75", taxable_arrears_formula=""
        ),
    )
    approval(
        c,
        settings,
        p,
        mode="ARREARS_ONLY",
        fact_ref=f"adjustment:{adjustment['id']}@{adjustment['version']}",
        **({} if part_time else {"exit_date": "2026-11-15"}),
    )
    accepted = part_time or has_actual_exit
    assert (p.pk in approved_exception_people(c.cycle)) is accepted
    f = publish_file(c, "B2", [(p.name, "75.00", "3.25")])
    b = stage(c, file=f)
    assert b["can_confirm"] is accepted
    if accepted:
        confirm(c, b)
        assert (
            m.PayrollStatutoryPosting.objects.filter(
                person=p, kind="TAX", personal=Decimal("3.25")
            ).count()
            == 1
        )
    else:
        assert b["issues"] == ["person_not_found"]
