from datetime import date

import pytest
from django.core.exceptions import PermissionDenied
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.hr import services
from modules.hr.schemas import PeopleDashboardQuery
from modules.hr.use_cases.people_dashboard import (
    DashboardFact,
    _cycle_start,
    _facts,
    _trend,
    _visible_people,
    dashboard_field_sources,
    dashboard_source_status,
    facts_for_dashboard,
    normalize_period,
    summarize_facts,
)

from . import test_company_assignment as assignment_tests

pytestmark = pytest.mark.django_db


roster = pytest.fixture(name="roster")(assignment_tests.roster.__wrapped__)


def fact(
    *,
    person_id: int,
    event_type: str,
    business_date: date,
    cycle_start: date | None = None,
    cycle_end: date | None = None,
    department_id: int | None = 1,
    department_name: str | None = "研发",
    position_id: int | None = 2,
    position_name: str | None = "工程师",
    employment_type: str | None = "FULL_TIME",
    source_id: int | None = 1,
):
    return DashboardFact(
        person_id=person_id,
        employee_no=f"E{person_id}",
        name=f"人员{person_id}",
        event_type=event_type,
        business_date=business_date,
        cycle_start=cycle_start,
        cycle_end=cycle_end,
        department_id=department_id,
        department_name=department_name,
        position_id=position_id,
        position_name=position_name,
        employment_type=employment_type,
        source_id=source_id,
    )


def test_field_sources_keep_business_mapping_explicit():
    sources = dashboard_field_sources()

    assert sources["employee_no"] == "hr.Person.employee_no"
    assert sources["department_history"] == "hr.EmploymentAssignment.department_name_snapshot"
    assert sources["last_working_date"] == "hr.Resignation.last_working_date"
    assert sources["hire_date"].status == "NEEDS_CONFIRMATION"
    assert sources["employment_type"].status == "NEEDS_CONFIRMATION"
    assert sources["training_day_one"].source == "hr.candidate_samples.training_schedule.day_one"
    assert dashboard_source_status() == "NEEDS_CONFIRMATION"


def test_unverified_hire_facts_are_not_counted_as_dashboard_hires():
    rows = [fact(person_id=1, event_type="HIRE", business_date=date(2026, 11, 10))]

    assert facts_for_dashboard(rows, source_status="NEEDS_CONFIRMATION") == []
    assert facts_for_dashboard(rows, source_status="AVAILABLE") == rows


def test_normalize_period_uses_beijing_business_day_boundaries():
    assert normalize_period("today", today=date(2026, 11, 25)) == (
        date(2026, 11, 25),
        date(2026, 11, 25),
    )
    assert normalize_period("week", today=date(2026, 11, 25)) == (
        date(2026, 11, 23),
        date(2026, 11, 25),
    )
    assert normalize_period(
        "custom", today=date(2026, 11, 25), date_from=date(2026, 11, 1), date_to=date(2026, 11, 12)
    ) == (date(2026, 11, 1), date(2026, 11, 12))


def test_normalize_period_rejects_reversed_custom_range():
    with pytest.raises(ValueError, match="日期起点不能晚于终点"):
        normalize_period(
            "custom",
            today=date(2026, 11, 25),
            date_from=date(2026, 11, 12),
            date_to=date(2026, 11, 1),
        )


def test_trend_does_not_count_events_before_custom_period_start():
    facts = [
        fact(person_id=1, event_type="HIRE", business_date=date(2026, 11, 1)),
        fact(person_id=2, event_type="HIRE", business_date=date(2026, 11, 10)),
    ]

    trend = _trend(facts, date(2026, 11, 5), date(2026, 11, 12), "month")

    assert [(row.period_start, row.period_end, row.hire_people) for row in trend] == [
        (date(2026, 11, 5), date(2026, 11, 12), 1)
    ]


def test_unverified_hire_date_does_not_create_on_duty_days():
    person = type("Person", (), {"hire_date": date(2026, 11, 1)})()

    assert _cycle_start(person, None, date(2026, 11, 10)) is None


def test_missing_assignment_keeps_active_fact_and_marks_issue(roster):
    roster.person.organization = roster.first
    roster.person.position = roster.position
    roster.person.employment_status = "EMPLOYED"
    roster.person.save(update_fields=["organization", "position", "employment_status"])

    result = services.people_dashboard(
        roster.actor,
        PeopleDashboardQuery(
            preset="custom",
            date_from=date(2026, 11, 1),
            date_to=date.today(),
            dimension="department",
        ),
    )

    assert result.cards["active"].people_count == 1
    assert any(issue.code == "assignment_history_missing" for issue in result.issues)
    assert result.structure[0].label == "未填写"


def test_dashboard_scope_limits_people_query(roster, monkeypatch):
    import modules.iam.services as iam_services

    class Scope:
        def __init__(self, person_id):
            self.person_id = person_id

        def people_filter(self):
            from django.db.models import Q

            return Q(pk=self.person_id)

    monkeypatch.setattr(iam_services, "business_permissions_enabled", lambda: True)
    monkeypatch.setattr(iam_services, "require_business_permission", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        iam_services,
        "business_read_scope",
        lambda actor, permission: (
            Scope(roster.person.pk)
            if permission == "hr.view_people_dashboard"
            else Scope(roster.manager.pk)
        ),
    )

    assert list(_visible_people(roster.actor).values_list("pk", flat=True)) == []


def test_details_remain_incomplete_when_sources_need_confirmation(monkeypatch):
    from modules.hr.schemas import PeopleDashboardDetailsQuery
    from modules.hr.use_cases import people_dashboard as dashboard

    row = fact(person_id=1, event_type="LEAVE", business_date=date(2026, 11, 10))
    monkeypatch.setattr(
        dashboard,
        "_query_result",
        lambda actor, query: (
            date(2026, 11, 1),
            date(2026, 11, 30),
            [row],
            {},
            {},
            [],
            "NEEDS_CONFIRMATION",
        ),
    )

    result = dashboard.people_dashboard_details(
        object(), PeopleDashboardDetailsQuery(preset="month", event_type="leave")
    )

    assert result.data_state == "INCOMPLETE"


def test_summarize_facts_keeps_last_working_day_in_active_set_and_deduplicates_people():
    facts = [
        fact(
            person_id=1,
            event_type="ACTIVE",
            business_date=date(2026, 11, 30),
            cycle_start=date(2026, 1, 1),
            cycle_end=date(2026, 11, 30),
        ),
        fact(
            person_id=2,
            event_type="ACTIVE",
            business_date=date(2026, 11, 30),
            cycle_start=date(2026, 1, 1),
            cycle_end=date(2026, 11, 30),
        ),
        fact(
            person_id=2,
            event_type="LEAVE",
            business_date=date(2026, 11, 30),
            cycle_start=date(2026, 1, 1),
            cycle_end=date(2026, 11, 30),
        ),
        fact(
            person_id=3,
            event_type="ACTIVE",
            business_date=date(2026, 11, 30),
            cycle_start=date(2026, 1, 1),
            cycle_end=date(2026, 11, 29),
        ),
        fact(
            person_id=4,
            event_type="HIRE",
            business_date=date(2026, 11, 10),
            cycle_start=date(2026, 11, 10),
        ),
        fact(
            person_id=4,
            event_type="HIRE",
            business_date=date(2026, 11, 18),
            cycle_start=date(2026, 11, 18),
        ),
    ]

    result = summarize_facts(facts, date(2026, 11, 1), date(2026, 11, 30))

    assert result["active_people"] == 2
    assert result["hire_people"] == 1
    assert result["hire_events"] == 2
    assert result["leave_people"] == 1
    assert result["active_ids"] == {1, 2}


def test_dashboard_reads_assignment_snapshot_and_keeps_unverified_hire_out(roster):
    assignment_tests.change(roster)
    roster.person.employment_status = "EMPLOYED"
    roster.person.save(update_fields=["employment_status"])

    result = services.people_dashboard(
        roster.actor,
        PeopleDashboardQuery(
            preset="custom",
            date_from=date(2026, 11, 1),
            date_to=date.today(),
            dimension="department",
        ),
    )

    assert result.cards["active"].people_count == 1
    assert result.cards["hire"].people_count == 0
    assert result.source_status == "PARTIAL"
    assert any(issue.code == "hire_date_missing" for issue in result.issues)
    assert result.structure[0].label == "数据部"
    facts, _, _, _ = _facts(roster.actor, date(2026, 11, 1), date.today())
    assert next(row for row in facts if row.event_type == "ACTIVE").source_version == 1


def test_dashboard_requires_its_explicit_read_operation(roster, settings):
    actor, person = create_ready_actor(settings, suffix="dashboard-owner")
    grant_operation(person, "hr.view_people", scope="all")
    grant_operation(person, "hr.view_assignment_history", scope="all")

    with pytest.raises(PermissionDenied):
        services.people_dashboard(
            actor,
            PeopleDashboardQuery(preset="month"),
        )
