from datetime import date
from decimal import Decimal as D

import pytest
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.assistant.registry import RESTRICTED_READ_SCOPES
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity
from modules.organization.models import CompanyCalendarDay
from modules.payroll.models import (
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollBatch,
    PayrollEntity,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollStatement,
)

pytestmark = pytest.mark.django_db
URL = "/api/v1/payroll/monthly-trial"
MONTH = {"month": "2026-12"}


@pytest.fixture
def identity(settings, client):
    activate_granular_permissions()
    user, actor = create_ready_actor(settings, suffix="monthly-trial")
    company = attach_company_fixture(actor)
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return user, actor, company


def _grant(identity):
    grant_operation(identity[1], "payroll.view_monthly_salary_trial", scope="all")


def _cycle():
    return PayrollAttendanceCycle.objects.create(
        month=date(2026, 12, 1), status="SEALED", sealed_at=timezone.now(), version=4
    )


def _employee(company, *, no="MCE_TEST_1", employment="FULL_TIME", unit="MONTHLY"):
    p = Person.objects.create(
        name="合成试算人员", employee_no=no, employment_type=employment, company=company
    )
    EmploymentAssignment.objects.create(
        person=p,
        organization=company,
        company=company,
        employment_type=employment,
        effective_from=date(2026, 9, 1),
    )
    entity, _ = PayrollEntity.objects.get_or_create(
        code="TEST_TRIAL", defaults={"name": "合成试算主体"}
    )
    profile = PayrollPersonProfile.objects.create(
        person=p, payroll_entity=entity, salary_line="PROJECT"
    )
    ver = PayrollProfileVersion.objects.create(
        profile=profile,
        version_no=1,
        effective_from=date(2026, 9, 1),
        payroll_entity=entity,
        payroll_entity_name_snapshot=entity.name,
        salary_line="PROJECT",
        change_type="INITIAL",
        p_amount="6000" if unit == "MONTHLY" else "100",
        p_unit=unit,
        a_amount="1000" if unit == "MONTHLY" else "0",
        m_amount="500",
    )
    return p, ver


def _attendance(p, cycle, **kw):
    return PayrollAttendanceFusionRow.objects.create(
        cycle=cycle,
        person=p,
        employee_no=p.employee_no,
        person_name=p.name,
        required_work_days=21,
        total_attendance_days=kw.pop("m", 23),
        effective_overtime_days=0,
        project_performance_amount="102.35",
        project_extra_amount="7.10",
        **kw,
    )


def test_grants_not_inherited_and_unsealed_read_has_no_side_effects(identity, client):
    grant_operation(identity[1], "payroll.view_attendance_fusion", scope="all")
    grant_operation(identity[1], "payroll.view_salary_profiles", scope="all")
    assert client.get(URL, MONTH).status_code == 403
    _grant(identity)
    response = client.get(URL, MONTH)
    assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
    assert response.json()["state"] == "NOT_SEALED" and response.json()["items"] == []
    assert not PayrollAttendanceCycle.objects.exists()
    assert "payroll:monthly-trial:read" in RESTRICTED_READ_SCOPES
    assert client.get(URL, {"month": "2026-13"}).status_code == 422
    assert client.get(URL, {**MONTH, "limit": 101}).status_code == 422
    cycle = _cycle()
    assert client.get(URL, MONTH).json()["state"] == "EMPTY"
    p, _ = _employee(identity[2])
    _attendance(p, cycle)
    cycle.status = "CONFIRMING"
    cycle.save(update_fields=["status"])
    assert client.get(URL, MONTH).json()["items"] == []


def test_project_payroll_uses_sealed_total_not_zero_overtime_and_keeps_unavailable_null(
    identity, client
):
    _grant(identity)
    cycle = _cycle()
    p, _ = _employee(identity[2])
    _attendance(
        p,
        cycle,
        leave_annual_days=2,
        feishu_details_json={
            "leaves": [
                {
                    "category": "annual",
                    "start_date": "2026-12-03",
                    "end_date": "2026-12-04",
                    "days": "2",
                }
            ]
        },
    )
    reply = client.get(URL, MONTH).json()
    assert reply["state"] == "PREVIEW" and not reply["can_lock"]
    assert reply["cycle_version"] == 4 and reply["total"] == 1
    item = reply["items"][0]
    v = item["columns"]
    assert item["employee_no"] == p.employee_no and item["profile_versions"] == [1] and len(v) == 58
    assert [D(v[k]) for k in ("L", "M", "O", "P", "Q", "AA", "AB", "AC", "AF", "AG")] == list(
        map(D, ("21", "23", "21", "2", "2", "6000", "1000", "500", "102.35", "7.10"))
    )
    assert abs(D(v["AD"]) - D(7500) * 2 / D("21.75")) < D("0.00000000000000000001")
    assert abs(D(v["AE"]) - D(7500) * 2 / 21) < D("0.00000000000000000001")
    assert all(v[k] is None for k in ("N", "AU", "AV", "BA", "BB", "BC", "BE", "BF"))
    assert not PayrollBatch.objects.exists() and not PayrollStatement.objects.exists()


def test_missing_inputs_employee_filter_and_month_boundary(identity, client):
    _grant(identity)
    cycle = _cycle()
    p, _ = _employee(identity[2])
    other, _ = _employee(identity[2], no="MCE_TEST_2")
    _attendance(
        p,
        cycle,
        m=18,
        leave_annual_days=4,
        feishu_details_json={
            "leaves": [
                {
                    "category": "annual",
                    "start_date": "2026-11-29",
                    "end_date": "2026-12-03",
                    "days": "4",
                }
            ]
        },
    )
    all_rows = client.get(URL, {**MONTH, "limit": 1}).json()
    assert all_rows["total"] == 2
    v = all_rows["items"][0]["columns"]
    assert v["Q"] is None and v["N"] is None and v["O"] is None and v["AA"] is None
    assert D(v["P"]) == 0
    r = client.get(URL, {**MONTH, "employee_no": other.employee_no}).json()
    assert r["total"] == 1 and r["items"][0]["person_id"] == other.pk
    assert r["items"][0]["columns"]["M"] is None and any(
        "缺少该员工的考勤记录" in reason for reason in r["items"][0]["issues"]
    )
    assert client.get(URL, {**MONTH, "employee_no": "MCE_UNKNOWN"}).json()["items"] == []


def test_mixed_intern_and_missing_versus_known_zero_in_resigned_import(identity, client):
    _grant(identity)
    cycle = _cycle()
    p, _ = _employee(identity[2], employment="STUDENT_INTERN", unit="DAILY")
    att = _attendance(
        p,
        cycle,
        m=22,
        functional_source="RESIGNED_EXCEL_IMPORT",
        feishu_details_json={"source": "RESIGNED_EXCEL_IMPORT"},
    )
    v = client.get(URL, MONTH).json()["items"][0]["columns"]
    assert [D(v[k]) for k in ("O", "P", "AA", "AC", "AD")] == list(
        map(D, ("21", "1", "2100", "500", "100"))
    )
    assert v["AE"] is None and v["Q"] is None
    att.feishu_details_json["annual_leave_observed"] = True
    att.save(update_fields=["feishu_details_json"])
    v = client.get(URL, MONTH).json()["items"][0]["columns"]
    assert D(v["Q"]) == 0 and D(v["AE"]) == 0


def test_effective_versions_use_corporate_workdays_and_pending_conflict_blocks(identity, client):
    user, _, company = identity
    _grant(identity)
    cycle = _cycle()
    p, old = _employee(company)
    _attendance(p, cycle, m=22)
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company, day=date(2026, 12, d), is_working_day=d <= 21, updated_by=user
            )
            for d in range(1, 32)
        ]
    )
    old.is_probation = True
    old.effective_to = date(2026, 12, 10)
    old.save(update_fields=["is_probation", "effective_to"])
    new = PayrollProfileVersion.objects.create(
        profile=old.profile,
        version_no=2,
        effective_from=date(2026, 12, 11),
        payroll_entity=old.payroll_entity,
        payroll_entity_name_snapshot=old.payroll_entity.name,
        salary_line="PROJECT",
        change_type="CONVERSION",
        p_amount=6000,
        a_amount=1000,
        m_amount=500,
    )
    item = client.get(URL, MONTH).json()["items"][0]
    v = item["columns"]
    assert item["profile_versions"] == [1, 2]
    assert D(v["T"]) == 10 and D(v["X"]) == 4800 and D(v["U"]) == 6000
    assert abs(D(v["AA"]) - (D(4800) * 10 + D(6000) * 11) / 21) < D("0.00000000000000000001")
    assert abs(D(v["AD"]) - D(7500) / D("21.75")) < D("0.00000000000000000001")
    new.status = "CONFLICT_PENDING"
    new.save(update_fields=["status"])
    item = client.get(URL, MONTH).json()["items"][0]
    assert item["columns"]["AA"] is None and any("冲突" in x for x in item["issues"])


def test_dated_retention_only_and_statutory_zero_requires_complete_official_calendar(
    identity, client
):
    from modules.organization.models import HolidayCalendarDataset

    user, _, company = identity
    _grant(identity)
    cycle = _cycle()
    person, version = _employee(company, employment="STUDENT_INTERN", unit="DAILY")
    _attendance(person, cycle, m=18, employment_status="EMPLOYED")
    address = {**MONTH, "employee_no": person.employee_no}
    assert client.get(URL, address).json()["items"][0]["columns"]["AN"] is None
    profile = version.profile
    profile.retention_subsidy_active = True
    profile.retention_subsidy_effective_month = date(2026, 12, 1)
    profile.save(update_fields=["retention_subsidy_active", "retention_subsidy_effective_month"])
    dataset = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="a" * 64,
        source_url="https://example.invalid/calendar",
        papers=[],
        days=[],
    )
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company,
                day=date(2026, 12, d),
                is_working_day=d <= 21,
                source="HOLIDAY_CN",
                category="WEEKDAY" if d <= 21 else "WEEKEND",
                dataset=dataset,
                updated_by=user,
            )
            for d in range(1, 32)
        ]
    )
    v = client.get(URL, address).json()["items"][0]["columns"]
    assert D(v["N"]) == 0 and abs(D(v["AN"]) - D(500) * 18 / 21) < D("1e-22")
    CompanyCalendarDay.objects.filter(company=company, day=date(2026, 12, 25)).update(
        category="HOLIDAY"
    )
    v = client.get(URL, address).json()["items"][0]["columns"]
    assert v["N"] is None and D(v["O"]) == 18
    profile.retention_subsidy_active = False
    profile.retention_subsidy_cancelled_month = date(2026, 12, 1)
    profile.save(update_fields=["retention_subsidy_active", "retention_subsidy_cancelled_month"])
    assert D(client.get(URL, address).json()["items"][0]["columns"]["AN"]) == 0
