"""E1：花名册回填不能破坏任职投影，否则此人之后的人事变更和审批都会被 409 挡住。"""

from datetime import date

import pytest
from django.utils import timezone

from modules.hr.models import EmploymentAssignment
from modules.hr.use_cases.assignment_preview import current_for_change
from modules.hr.use_cases.assignment_write import replace_assignment
from modules.hr.use_cases.personnel_source_sync import sync_person_fields_from_verified_facts

from . import test_company_assignment as assignment_tests

pytestmark = pytest.mark.django_db

roster = pytest.fixture(name="roster")(assignment_tests.roster.__wrapped__)


def _facts(**values):
    return {
        "hire_date": None,
        "probation_start_date": None,
        "employment_type": None,
        "probation_status": None,
        **values,
    }


def test_roster_type_is_not_written_for_person_with_current_assignment(roster):
    person = roster.person
    replace_assignment(
        actor=None,
        person=person,
        current=None,
        company=roster.company,
        department=roster.first,
        position=None,
        manager=None,
        date=date(2026, 1, 1),
        reason="初次任职",
    )
    person.refresh_from_db()

    changed = sync_person_fields_from_verified_facts(
        {person.pk: _facts(hire_date=date(2025, 7, 1), employment_type="STUDENT_INTERN")},
        now=timezone.now(),
    )

    person.refresh_from_db()
    # 入职日期照常补齐；员工类型留给 HR 核对，不改投影。
    assert changed == 1
    assert (person.hire_date, person.employment_type) == (date(2025, 7, 1), "FULL_TIME")
    assert current_for_change(person, timezone.localdate()).employment_type == "FULL_TIME"


def test_roster_type_still_fills_person_without_assignment(roster):
    person = roster.manager

    sync_person_fields_from_verified_facts(
        {person.pk: _facts(employment_type="STUDENT_INTERN")}, now=timezone.now()
    )

    person.refresh_from_db()
    assert person.employment_type == "STUDENT_INTERN"


def test_roster_type_still_fills_person_whose_assignment_has_ended(roster):
    # 只有未结束的主任职算当前任职，与 current_for_change 同一口径。
    person = roster.manager
    EmploymentAssignment.objects.create(
        person=person,
        company=roster.company,
        organization=roster.first,
        employment_type="FULL_TIME",
        effective_from=date(2025, 1, 1),
        effective_to=date(2025, 12, 31),
        is_primary=True,
        status="CLOSED",
    )

    sync_person_fields_from_verified_facts(
        {person.pk: _facts(employment_type="STUDENT_INTERN")}, now=timezone.now()
    )

    person.refresh_from_db()
    assert person.employment_type == "STUDENT_INTERN"
    assert current_for_change(person, timezone.localdate()) is None


def test_roster_type_does_not_fill_empty_type_on_active_assignment_but_keeps_probation(roster):
    person = roster.person
    assignment = replace_assignment(
        actor=None,
        person=person,
        current=None,
        company=roster.company,
        department=roster.first,
        position=None,
        manager=None,
        date=date(2026, 1, 1),
        reason="初次任职",
    )
    assignment.employment_type = ""
    assignment.save(update_fields=["employment_type"])
    person.employment_type = ""
    person.save(update_fields=["employment_type"])

    changed = sync_person_fields_from_verified_facts(
        {
            person.pk: _facts(
                employment_type="FULL_TIME",
                probation_start_date=date(2026, 1, 1),
                probation_status="PROBATION",
            )
        },
        now=timezone.now(),
    )

    person.refresh_from_db()
    assert changed == 1
    assert person.employment_type == ""
    assert person.probation_start_date == date(2026, 1, 1)
    assert person.probation_status == "PROBATION"
