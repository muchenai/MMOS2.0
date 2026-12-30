from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange, Resignation
from modules.hr.schemas import PeopleDashboardDetailsQuery, PeopleDashboardQuery
from modules.hr.use_cases import people_dashboard as dashboard
from modules.hr.use_cases.people_dashboard import (
    DashboardFact,
    FieldSource,
    _cycle_start,
    _facts,
    _overlapping_assignment_ids,
    _trend,
    _visible_people,
    dashboard_field_sources,
    dashboard_source_status,
    facts_for_dashboard,
    normalize_period,
    summarize_facts,
)
from modules.iam.models import IntegrationAuthorityGrant, User
from modules.integration.models import (
    ApprovalEvidence,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationInboxEvent,
)

from . import test_company_assignment as assignment_tests

pytestmark = pytest.mark.django_db

BJ = ZoneInfo("Asia/Shanghai")


roster = pytest.fixture(name="roster")(assignment_tests.roster.__wrapped__)


def _today():
    return timezone.localdate()


def _employ(r, person, department, *, start, end=None, status="ACTIVE"):
    return EmploymentAssignment.objects.create(
        person=person,
        company=r.company,
        organization=department,
        position=r.position,
        department_name_snapshot=department.organization_name,
        position_name_snapshot=r.position.position_name,
        employment_type="FULL_TIME",
        effective_from=start,
        effective_to=end,
        is_primary=True,
        status=status,
    )


def _set_status(person, status, **fields):
    person.employment_status = status
    for key, value in fields.items():
        setattr(person, key, value)
    person.save(update_fields=["employment_status", *fields])


def _start_of(day):
    """Resignations take effect at 00:00 Beijing time on the day after the last working day."""
    return datetime.combine(day, time.min, tzinfo=BJ)


def _evidence(r, person, key, *, effective_at):
    tenant = FeishuTenant.objects.create(tenant_key=f"t-{key}", name=key)
    config = FeishuSyncConfig.objects.create(
        app_id=f"cli-{key}", tenant=tenant, company=r.company, authority_mode="ERP", version=1
    )
    mapping = FeishuPersonMapping.objects.create(
        app_id=f"cli-{key}",
        tenant=tenant,
        person=person,
        open_id=f"ou-{key}",
        employee_no_snapshot=person.employee_no,
        version=1,
    )
    # The approval arrives through its own integration principal; a user holding an
    # integration authority is refused business permissions, so it is never the viewer.
    principal = User.objects.create(
        username=f"feishu-{key}", is_integration_principal=True, password="!unusable"
    )
    grant = IntegrationAuthorityGrant.objects.create(
        principal=principal,
        app_id=f"cli-{key}",
        tenant_key=f"t-{key}",
        company=r.company,
        operation="RESIGNATION",
        valid_until=timezone.now() + timedelta(days=30),
        version=1,
    )
    event = IntegrationInboxEvent.objects.create(
        config=config,
        config_version=1,
        app_id=f"cli-{key}",
        tenant=tenant,
        provider="FEISHU_APPROVAL_V1",
        external_event_id=f"ext-{key}",
        event_id=f"event-{key}",
        instance_code=f"inst-{key}",
        approval_code=f"code-{key}",
        approval_status="APPROVED",
        payload_hash="h" * 64,
        verified_at=timezone.now(),
        status="PROCESSING",
        correlation_key=f"corr-{key}",
    )
    return ApprovalEvidence.objects.create(
        event=event,
        person_mapping=mapping,
        mapping_version=1,
        authority=grant,
        authority_version=1,
        person=person,
        assignment_version=person.assignment_version,
        change_type="RESIGNATION",
        subject_source="FORM_CONTACT",
        effective_at=effective_at,
        detail_digest="d" * 64,
    )


def _change(r, person, evidence, *, key, status, result_version=None, effective_at=None):
    return PersonnelChange.objects.create(
        person=person,
        company=r.company,
        source_event=evidence.event,
        approval_evidence=evidence,
        source_key=key,
        request_digest=evidence.detail_digest,
        expected_version=0,
        change_type="RESIGNATION",
        effective_at=effective_at or evidence.effective_at,
        status=status,
        result_version=result_version,
    )


def _applied_resignation(r, person, key, last_working_date, *, resignation_person="same"):
    evidence = _evidence(
        r, person, key, effective_at=_start_of(last_working_date + timedelta(days=1))
    )
    change = _change(r, person, evidence, key=key, status="APPLIED", result_version=1)
    Resignation.objects.create(
        person=person if resignation_person == "same" else resignation_person,
        change=change,
        status="APPLIED",
        last_working_date=last_working_date,
    )
    return change


def _issue(result, code):
    return next(issue for issue in result.issues if issue.code == code)


def _details(actor, **query):
    return services.people_dashboard_details(actor, PeopleDashboardDetailsQuery(**query))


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
    assert sources["hire_date"].status == "VERIFIED"
    assert sources["training_day_one"].status == "VERIFIED"
    assert sources["training_day_one"].source == "hr.ProjectTrainingEnrollment.started_on"
    assert sources["employment_type"].status == "NEEDS_CONFIRMATION"
    assert dashboard_source_status() == "NEEDS_CONFIRMATION"


@pytest.mark.parametrize("unverified_field", ["hire_date", "training_day_one"])
def test_hire_requires_both_verified_date_sources(monkeypatch, unverified_field):
    sources = dashboard_field_sources()
    sources["employment_type"] = FieldSource(sources["employment_type"].source)
    sources[unverified_field] = FieldSource(sources[unverified_field].source, "NEEDS_CONFIRMATION")
    monkeypatch.setattr(dashboard, "dashboard_field_sources", lambda: sources)
    day = date(2026, 11, 10)
    active = fact(person_id=1, event_type="ACTIVE", business_date=day)
    hire = fact(person_id=1, event_type="HIRE", business_date=day)

    assert facts_for_dashboard([active, hire]) == [active]


@pytest.mark.parametrize(
    ("manager_status", "expected_status"),
    [("PENDING_ONBOARDING", "NEEDS_CONFIRMATION"), (None, "PARTIAL")],
)
def test_verified_hire_survives_unrelated_source_and_person_issues(
    roster, monkeypatch, manager_status, expected_status
):
    if manager_status is None:
        # 单独覆盖缺状态员工，不叠加员工类型待核实条件。
        sources = dashboard_field_sources()
        sources["employment_type"] = FieldSource(sources["employment_type"].source)
        monkeypatch.setattr(dashboard, "dashboard_field_sources", lambda: sources)
    today = _today()
    _set_status(roster.person, "EMPLOYED", hire_date=today)
    _employ(roster, roster.person, roster.first, start=today)
    _set_status(roster.manager, manager_status)

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))
    details = _details(roster.actor, preset="today", event_type="hire")

    assert result.source_status == expected_status
    assert result.source_field_status["hire_date"] == "VERIFIED"
    assert result.source_field_status["training_day_one"] == "VERIFIED"
    if manager_status is None:
        assert _issue(result, "employment_status_missing").objects[0].person_id == roster.manager.pk
    else:
        assert result.source_field_status["employment_type"] == "NEEDS_CONFIRMATION"
    assert (result.cards["hire"].people_count, result.cards["hire"].event_count) == (1, 1)
    assert [point.hire_people for point in result.trend] == [1]
    assert [(row.person_id, row.business_date, row.on_duty_days) for row in details.items] == [
        (roster.person.pk, today, 1)
    ]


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


def test_unverified_hire_date_does_not_create_on_duty_days(monkeypatch):
    sources = dashboard_field_sources()
    sources["hire_date"] = FieldSource(sources["hire_date"].source, "NEEDS_CONFIRMATION")
    monkeypatch.setattr(dashboard, "dashboard_field_sources", lambda: sources)
    person = type("Person", (), {"hire_date": date(2026, 11, 1)})()

    assert _cycle_start(person, None, date(2026, 11, 10)) is None


def test_verified_hire_date_sets_on_duty_days_and_excludes_pre_hire_active(roster):
    today = _today()
    hired_on = today - timedelta(days=4)
    _set_status(roster.person, "EMPLOYED", hire_date=hired_on)
    _employ(roster, roster.person, roster.first, start=hired_on)
    # 待入职人员即使已建档写入 hire_date，在签署转在职前也不计入看板在职或入职。
    _set_status(roster.manager, "PENDING_ONBOARDING", hire_date=hired_on)

    current = services.people_dashboard(
        roster.actor,
        PeopleDashboardQuery(preset="custom", date_from=hired_on, date_to=today),
    )
    active_details = _details(
        roster.actor, preset="custom", date_from=hired_on, date_to=today, event_type="active"
    )
    before_hire = services.people_dashboard(
        roster.actor,
        PeopleDashboardQuery(
            preset="custom",
            date_from=hired_on - timedelta(days=5),
            date_to=hired_on - timedelta(days=1),
        ),
    )

    assert (current.cards["active"].people_count, current.cards["hire"].people_count) == (1, 1)
    assert [(row.person_id, row.on_duty_days) for row in active_details.items] == [
        (roster.person.pk, 5)
    ]
    assert (before_hire.cards["active"].people_count, before_hire.cards["hire"].people_count) == (
        0,
        0,
    )
    assert not any(issue.code == "assignment_history_missing" for issue in before_hire.issues)


def test_missing_assignment_today_uses_current_person_department(roster):
    """HD-011: with no assignment, today's view uses the person's current department/position."""
    _set_status(roster.person, "EMPLOYED", organization=roster.first, position=roster.position)

    result = services.people_dashboard(
        roster.actor,
        PeopleDashboardQuery(preset="today", dimension="department"),
    )

    assert result.cards["active"].people_count == 1
    issue = _issue(result, "assignment_history_missing")
    assert issue.objects[0].employee_no == "E-1"
    assert issue.objects[0].detail == "已按人员当前部门和职位统计"
    assert [(row.label, row.state) for row in result.structure] == [("数据部", "VALID")]
    details = _details(roster.actor, preset="today", event_type="active")
    assert details.items[0].attribution == "PERSON_CURRENT"
    assert details.items[0].department_name == "数据部"
    assert details.items[0].position_name == "标注专员"


def test_missing_assignment_on_past_day_is_history_unverified_not_unfilled(roster):
    """HD-010: current values are never back-filled into history; the gap is 历史待核实."""
    today = _today()
    _set_status(roster.person, "EMPLOYED", organization=roster.first, position=roster.position)
    query = dict(
        preset="custom", date_from=today - timedelta(days=10), date_to=today - timedelta(days=1)
    )

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(**query))

    assert [(row.key, row.label, row.state) for row in result.structure] == [
        ("department:history_unverified", "历史待核实", "HISTORY_UNVERIFIED")
    ]
    row = _details(roster.actor, event_type="active", **query).items[0]
    assert row.attribution == "MISSING"
    assert row.validity == "HISTORY_UNVERIFIED"
    assert row.department_name is None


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

    today = _today()
    result = services.people_dashboard(
        roster.actor,
        PeopleDashboardQuery(
            preset="custom",
            date_from=today.replace(day=1),
            date_to=today,
            dimension="department",
        ),
    )

    assert result.cards["active"].people_count == 1
    assert result.cards["hire"].people_count == 0
    assert result.source_status == "PARTIAL"
    assert any(issue.code == "hire_date_missing" for issue in result.issues)
    assert result.structure[0].label == "数据部"
    facts, _, _, _ = _facts(roster.actor, today.replace(day=1), today)
    active = next(row for row in facts if row.event_type == "ACTIVE")
    assert active.source_version == 1
    assert active.attribution == "ASSIGNMENT"


@pytest.mark.parametrize("receipt_versions", [[1, 2, None], [2, 1, None]])
def test_active_detail_uses_highest_version_per_assignment(roster, receipt_versions):
    today = _today()
    for person, department, versions in (
        (roster.person, roster.first, receipt_versions),
        (roster.manager, roster.second, [None]),
    ):
        _set_status(person, "EMPLOYED")
        assignment = _employ(roster, person, department, start=today)
        for version in versions:
            PersonnelChange.objects.create(
                person=person, assignment=assignment, result_version=version
            )

    rows = _details(roster.actor, preset="today", event_type="active").items

    assert {row.person_id: row.source_version for row in rows} == {
        roster.person.pk: 2,
        roster.manager.pk: None,
    }


def test_dashboard_requires_its_explicit_read_operation(roster, settings):
    actor, person = create_ready_actor(settings, suffix="dashboard-owner")
    grant_operation(person, "hr.view_people", scope="all")
    grant_operation(person, "hr.view_assignment_history", scope="all")

    with pytest.raises(PermissionDenied):
        services.people_dashboard(
            actor,
            PeopleDashboardQuery(preset="month"),
        )


def test_granted_dashboard_operation_opens_the_dashboard(roster, settings):
    """HD-001: the catalog code is a real Permission, so granting it works end to end."""
    actor, person = create_ready_actor(settings, suffix="dashboard-viewer")
    grant_operation(person, "hr.view_people_dashboard", scope="all")
    grant_operation(person, "hr.view_people", scope="all")
    grant_operation(person, "hr.view_assignment_history", scope="all")
    _set_status(person, "EMPLOYED")

    result = services.people_dashboard(actor, PeopleDashboardQuery(preset="today"))

    assert result.cards["active"].people_count >= 1


def test_waiting_approved_resignation_counts_on_last_working_day(roster):
    """HD-003: an approved resignation that takes effect tomorrow is a leave today, still active."""
    today = _today()
    _employ(roster, roster.person, roster.first, start=today - timedelta(days=30))
    _set_status(roster.person, "LEAVING")
    evidence = _evidence(
        roster, roster.person, "waiting", effective_at=_start_of(today + timedelta(days=1))
    )
    change = _change(roster, roster.person, evidence, key="waiting", status="WAITING")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    assert result.cards["active"].people_count == 1
    assert result.cards["leave"].people_count == 1
    leave = _details(roster.actor, preset="today", event_type="leave").items
    assert [(row.business_date, row.source_type, row.source_id) for row in leave] == [
        (today, "RESIGNATION_SCHEDULED", change.pk)
    ]


def test_held_resignation_is_not_counted(roster):
    today = _today()
    _employ(roster, roster.person, roster.first, start=today - timedelta(days=30))
    _set_status(roster.person, "EMPLOYED")
    evidence = _evidence(
        roster, roster.person, "held", effective_at=_start_of(today + timedelta(days=1))
    )
    _change(roster, roster.person, evidence, key="held", status="REVIEW_REQUIRED")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    assert result.cards["leave"].people_count == 0


def test_resignation_for_another_person_is_flagged_and_excluded(roster):
    """HD-004: the resignation row names E-2 but the approval and change name E-1."""
    today = _today()
    last_day = today - timedelta(days=3)
    for person, department in ((roster.person, roster.first), (roster.manager, roster.second)):
        _employ(roster, person, department, start=today - timedelta(days=60))
        _set_status(person, "EMPLOYED")
    change = _applied_resignation(
        roster, roster.person, "conflict", last_day, resignation_person=roster.manager
    )

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="month"))

    assert result.cards["leave"].people_count == 0
    assert result.cards["active"].people_count == 2
    issue = _issue(result, "resignation_person_conflict")
    assert issue.count == 1
    assert issue.objects[0].source_id == change.pk
    assert issue.objects[0].detail == "离职记录：E-2；人事变动：E-1；审批证据：E-1"
    assert result.data_state == "INCOMPLETE"


def test_resignation_without_person_is_reported_not_dropped(roster):
    """HD-005: a null resignation person is surfaced against the approval's person."""
    today = _today()
    _employ(roster, roster.person, roster.first, start=today - timedelta(days=60))
    _set_status(roster.person, "EMPLOYED")
    change = _applied_resignation(
        roster, roster.person, "nobody", today - timedelta(days=2), resignation_person=None
    )

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="month"))

    assert result.cards["leave"].people_count == 0
    issue = _issue(result, "resignation_person_missing")
    assert (issue.objects[0].employee_no, issue.objects[0].source_id) == ("E-1", change.pk)


def test_only_latest_result_of_one_approval_is_counted(roster):
    """HD-006: v1 (last day D) and v2 (last day D+1) of the same approval count once, as v2."""
    today = _today()
    first_day, second_day = today - timedelta(days=10), today - timedelta(days=9)
    _employ(roster, roster.person, roster.first, start=today - timedelta(days=60))
    _set_status(roster.person, "LEFT")
    evidence = _evidence(
        roster, roster.person, "versions", effective_at=_start_of(first_day + timedelta(days=1))
    )
    old = _change(
        roster, roster.person, evidence, key="versions-1", status="APPLIED", result_version=1
    )
    new = _change(
        roster, roster.person, evidence, key="versions-2", status="APPLIED", result_version=2
    )
    Resignation.objects.create(
        person=roster.person, change=old, status="APPLIED", last_working_date=first_day
    )
    Resignation.objects.create(
        person=roster.person, change=new, status="APPLIED", last_working_date=second_day
    )
    query = dict(preset="custom", date_from=today - timedelta(days=20), date_to=today)

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(**query))

    assert (result.cards["leave"].people_count, result.cards["leave"].event_count) == (1, 1)
    leave = _details(roster.actor, event_type="leave", **query).items
    assert [(row.business_date, row.source_id, row.source_version) for row in leave] == [
        (second_day, new.pk, 2)
    ]
    superseded = _issue(result, "resignation_superseded")
    assert superseded.objects[0].source_id == old.pk


def test_all_period_starts_at_earliest_resignation(roster):
    """HD-007: a person who only left a resignation result still sets the 'all' start."""
    today = _today()
    long_ago = today - timedelta(days=400)
    _employ(roster, roster.manager, roster.second, start=today - timedelta(days=30))
    _set_status(roster.manager, "EMPLOYED")
    _set_status(roster.person, "LEFT")
    _applied_resignation(roster, roster.person, "old-leave", long_ago)

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="all"))

    assert (result.period.date_from, result.period.date_to) == (long_ago, today)
    assert result.cards["leave"].people_count == 1


def test_overlapping_primary_assignments_are_flagged(roster):
    """HD-012: two primary assignments sharing days are reported; the newest one is used."""
    today = _today()
    old = _employ(
        roster,
        roster.person,
        roster.first,
        start=today - timedelta(days=20),
        end=today + timedelta(days=5),
        status="CLOSED",
    )
    new = _employ(roster, roster.person, roster.second, start=today - timedelta(days=10))
    _set_status(roster.person, "EMPLOYED")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    issue = _issue(result, "assignment_overlap")
    assert issue.count == 1
    assert issue.objects[0].employee_no == "E-1"
    assert f"#{old.pk}" in issue.objects[0].detail and f"#{new.pk}" in issue.objects[0].detail
    assert [row.label for row in result.structure] == ["质量部"]


def test_handoff_and_zero_length_segments_are_not_overlaps():
    day = date(2026, 11, 10)

    def segment(pk, start, end):
        return SimpleNamespace(assignment_id=pk, effective_from=start, effective_to=end)

    handoff = [segment(1, date(2026, 11, 1), day), segment(2, day, None)]
    same_day = [segment(3, day, day), segment(4, day, None)]
    overlap = [segment(5, date(2026, 11, 1), date(2026, 11, 20)), segment(6, day, None)]

    assert _overlapping_assignment_ids(handoff) == []
    assert _overlapping_assignment_ids(same_day) == []
    assert _overlapping_assignment_ids(overlap) == [5, 6]


def test_employment_type_groups_match_their_active_details(roster):
    expected = {"全职": set(), "未填写": set(), "实习-弃用": set()}
    for index, (raw, label) in enumerate(
        [
            ("FULL_TIME", "全职"),
            (" 全职 ", "全职"),
            ("", "未填写"),
            ("职位未填写", "未填写"),
            ("实习-弃用", "实习-弃用"),
        ]
    ):
        person = Person.objects.create(
            employee_no=f"T-{index}", name=f"测试{index}", company=roster.company
        )
        _set_status(person, "EMPLOYED", employment_type=raw)
        assignment = _employ(roster, person, roster.first, start=_today())
        assignment.employment_type = raw
        assignment.save(update_fields=["employment_type"])
        expected[label].add(person.pk)

    query = dict(preset="today", dimension="employment_type")
    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(**query))
    assert result.source_field_status["employment_type"] == "NEEDS_CONFIRMATION"
    assert {group.label for group in result.structure} == set(expected)
    for group in result.structure:
        assert group.state == ("UNFILLED" if group.label == "未填写" else "HISTORY_UNVERIFIED")
        page = _details(roster.actor, event_type="active", group_key=group.key, **query)
        assert group.people_count == page.people_count == len(expected[group.label])
        assert {item.person_id for item in page.items} == expected[group.label]


def test_structure_group_key_filters_details(roster):
    """HD-014: clicking a chart group opens only that group's people."""
    today = _today()
    _employ(roster, roster.person, roster.first, start=today - timedelta(days=30))
    _employ(roster, roster.manager, roster.second, start=today - timedelta(days=30))
    _set_status(roster.person, "EMPLOYED")
    _set_status(roster.manager, "EMPLOYED")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))
    group = next(row for row in result.structure if row.label == "数据部")
    page = _details(roster.actor, preset="today", event_type="active", group_key=group.key)

    assert group.key == f"department:{roster.first.pk}"
    assert [row.employee_no for row in page.items] == ["E-1"]
    assert page.people_count == group.people_count == 1
    with pytest.raises(HttpError) as mismatch:
        _details(
            roster.actor,
            preset="today",
            event_type="active",
            group_key=f"position:{roster.position.pk}",
        )
    assert mismatch.value.status_code == 422


@pytest.mark.parametrize("dimension", ["department", "position"])
def test_renamed_structure_group_uses_latest_assignment_and_matches_details(roster, dimension):
    today = _today()
    third = Person.objects.create(employee_no="E-3", name="成员三", company=roster.company)
    fourth = Person.objects.create(employee_no="E-4", name="成员四", company=roster.company)
    snapshot = f"{dimension}_name_snapshot"
    # 最新快照无名称，最大任职 ID 又是旧称；同日有效名称才按任职 ID 排序。
    for person, days_ago, name in (
        (fourth, 0, None),
        (roster.person, 2, "更名前"),
        (roster.manager, 2, "更名后"),
        (third, 10, "旧称"),
    ):
        _set_status(person, "EMPLOYED")
        assignment = _employ(roster, person, roster.first, start=today - timedelta(days=days_ago))
        setattr(assignment, snapshot, name)
        assignment.save(update_fields=[snapshot])

    query = dict(preset="today", dimension=dimension)
    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(**query))

    (group,) = result.structure
    group_id = roster.first.pk if dimension == "department" else roster.position.pk
    assert (group.key, group.label, group.state) == (f"{dimension}:{group_id}", "更名后", "VALID")
    details = _details(roster.actor, event_type="active", group_key=group.key, **query)
    assert group.people_count == details.people_count == 4
    assert group.ratio == 1
    assert {row.person_id: getattr(row, f"{dimension}_name") for row in details.items} == {
        roster.person.pk: "更名前",
        roster.manager.pk: "更名后",
        third.pk: "旧称",
        fourth.pk: None,
    }


def test_missing_department_label_and_unfilled_department_keep_distinct_groups(roster):
    _set_status(roster.person, "EMPLOYED")
    _set_status(roster.manager, "EMPLOYED", organization=None)
    assignment = _employ(roster, roster.person, roster.first, start=_today())
    assignment.department_name_snapshot = None
    assignment.save(update_fields=["department_name_snapshot"])

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    assert {(group.key, group.label, group.state) for group in result.structure} == {
        (f"department:{roster.first.pk}", "历史待核实", "HISTORY_UNVERIFIED"),
        ("department:unfilled", "未填写", "UNFILLED"),
    }


def test_details_show_person_master_creation_date(roster):
    """HD-015: 人员主库新增日期 is Person.created_at as a Beijing date, not the hire date."""
    today = _today()
    _employ(roster, roster.person, roster.first, start=today - timedelta(days=30))
    _set_status(roster.person, "EMPLOYED")
    created = datetime(2026, 3, 1, 16, 30, tzinfo=ZoneInfo("UTC"))
    Person.objects.filter(pk=roster.person.pk).update(created_at=created)

    row = _details(roster.actor, preset="today", event_type="active").items[0]

    assert row.person_created_on == date(2026, 3, 2)
    assert row.period == today.strftime("%Y-%m")


def test_missing_status_issue_names_the_people(roster):
    """HD-019: the issue lists which employees need checking, not only a count."""
    _set_status(roster.person, None)
    _set_status(roster.manager, None)

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    issue = _issue(result, "employment_status_missing")
    assert issue.count == 2
    assert sorted((item.employee_no, item.name) for item in issue.objects) == [
        ("E-1", "成员"),
        ("E-2", "主管"),
    ]


def test_historical_left_person_uses_verified_feishu_snapshot_resignation_date_in_dashboard(roster):
    from modules.integration.models import FeishuPersonnelSourceSnapshot

    today = _today()
    hire_day = today - timedelta(days=20)
    leave_day = today - timedelta(days=2)
    _set_status(roster.person, "LEFT", hire_date=hire_day)
    _set_status(roster.manager, "LEFT", hire_date=hire_day)
    FeishuPersonnelSourceSnapshot.objects.create(
        person=roster.person,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot=roster.person.employee_no,
        state="AVAILABLE",
        last_success_at=timezone.now(),
        snapshot={"最后工作日": leave_day.isoformat()},
    )
    query = dict(preset="custom", date_from=hire_day, date_to=today)
    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(**query))

    assert result.cards["hire"].people_count == 2
    assert result.cards["leave"].people_count == 1
    leave_items = _details(roster.actor, event_type="leave", **query).items
    assert [(row.person_id, row.business_date, row.source_type) for row in leave_items] == [
        (roster.person.pk, leave_day, "FEISHU_PERSONNEL_SOURCE")
    ]
    missing_issue = _issue(result, "last_working_date_missing")
    assert missing_issue.count == 1
    assert [obj.person_id for obj in missing_issue.objects] == [roster.manager.pk]


def _roster_snapshot(person, employment_type, *, key="员工类型", state="AVAILABLE"):
    from modules.integration.models import FeishuPersonnelSourceSnapshot

    return FeishuPersonnelSourceSnapshot.objects.create(
        person=person,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot=person.employee_no,
        state=state,
        last_success_at=timezone.now(),
        snapshot={key: employment_type},
    )


def _employed_with_assignment(r, person, *, employment_type="FULL_TIME"):
    start = _today() - timedelta(days=30)
    _set_status(person, "EMPLOYED", hire_date=start)
    assignment = _employ(r, person, r.first, start=start)
    if employment_type != "FULL_TIME":
        assignment.employment_type = employment_type
        assignment.save(update_fields=["employment_type"])
    return assignment


def test_roster_employment_type_conflict_is_listed_for_hr_review(roster):
    """E1：回填不再改写已有任职的员工类型，改为在人员看板列出待 HR 核对。"""
    assignment = _employed_with_assignment(roster, roster.person)
    _employed_with_assignment(roster, roster.manager)
    _roster_snapshot(roster.person, "在校实习生")
    _roster_snapshot(roster.manager, "全职")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    issue = _issue(result, "roster_employment_type_review")
    assert issue.count == 1
    assert [
        (item.person_id, item.source_type, item.source_id, item.detail) for item in issue.objects
    ] == [
        (
            roster.person.pk,
            "ASSIGNMENT",
            assignment.assignment_id,
            "飞书人员主库：在校实习生；当前任职：全职",
        )
    ]


def test_roster_employment_type_review_covers_unfilled_but_not_confirmed_types(roster):
    _employed_with_assignment(roster, roster.person, employment_type="")
    _employed_with_assignment(roster, roster.manager, employment_type="STUDENT_INTERN")
    _roster_snapshot(roster.person, "全职")
    _roster_snapshot(roster.manager, "全职")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    issue = _issue(result, "roster_employment_type_review")
    assert [(item.person_id, item.detail) for item in issue.objects] == [
        (roster.person.pk, "飞书人员主库：全职；当前任职：未填写")
    ]


def test_roster_employment_type_review_skips_onboarded_and_left_people(roster):
    from modules.hr.models import PendingOnboarding

    _employed_with_assignment(roster, roster.person)
    _employed_with_assignment(roster, roster.manager)
    _set_status(roster.manager, "LEFT")
    PendingOnboarding.objects.create(person=roster.person, details={})
    _roster_snapshot(roster.person, "在校实习生")
    _roster_snapshot(roster.manager, "在校实习生")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    assert not any(issue.code == "roster_employment_type_review" for issue in result.issues)


def test_roster_employment_type_review_keeps_onboarded_people_with_unfilled_type(roster):
    """回填对未填写类型从不看是否经入职办理；改为提示后也一样，不能两头都落空。"""
    from modules.hr.models import PendingOnboarding

    _employed_with_assignment(roster, roster.person, employment_type="")
    PendingOnboarding.objects.create(person=roster.person, details={})
    _roster_snapshot(roster.person, "在校实习生")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    issue = _issue(result, "roster_employment_type_review")
    assert [(item.person_id, item.detail) for item in issue.objects] == [
        (roster.person.pk, "飞书人员主库：在校实习生；当前任职：未填写")
    ]


def test_roster_employment_type_review_reads_variant_columns_and_ignores_failed_snapshots(
    roster,
):
    _employed_with_assignment(roster, roster.person)
    _employed_with_assignment(roster, roster.manager)
    # 列名与“员工类型”只差空白：按回填同样的同义列名匹配读出类型。
    _roster_snapshot(roster.person, "往届实习生", key="员工 类型")
    _roster_snapshot(roster.manager, "在校实习生", state="FAILED")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    issue = _issue(result, "roster_employment_type_review")
    assert [(item.person_id, item.detail) for item in issue.objects] == [
        (roster.person.pk, "飞书人员主库：往届实习生；当前任职：全职")
    ]


def test_roster_employment_type_review_skips_pending_inactive_and_external_people(roster):
    """E1：沿用 valid_employee(allow_leaving=True)，排除待入职、停用与外部人员，保留离职中。"""
    from modules.hr.models import Person

    _employed_with_assignment(roster, roster.person)
    _set_status(roster.person, "LEAVING")
    _roster_snapshot(roster.person, "在校实习生")

    _employed_with_assignment(roster, roster.manager)
    _set_status(roster.manager, "PENDING_ONBOARDING")
    _roster_snapshot(roster.manager, "在校实习生")

    inactive = Person.objects.create(
        company=roster.company,
        employee_no="E-INACTIVE",
        name="已停用人员",
        status="INACTIVE",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
    )
    _employ(roster, inactive, roster.first, start=_today() - timedelta(days=30))
    _roster_snapshot(inactive, "在校实习生")

    external = Person.objects.create(
        company=roster.company,
        employee_no="E-EXT",
        name="外部人员",
        status="ACTIVE",
        person_type="EXTERNAL",
        employment_status="EMPLOYED",
    )
    _employ(roster, external, roster.first, start=_today() - timedelta(days=30))
    _roster_snapshot(external, "在校实习生")

    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(preset="today"))

    issue = _issue(result, "roster_employment_type_review")
    assert [item.person_id for item in issue.objects] == [roster.person.pk]


def test_historical_left_person_uses_last_working_date_column_and_estimated_fallback(roster):
    """a/b) 飞书主库「最后工作日期」正确计入离职；正式列缺失才降级预计列且正式列不被覆盖。"""
    from modules.integration.models import FeishuPersonnelSourceSnapshot

    today = _today()
    hire_day = today - timedelta(days=30)
    official_day = today - timedelta(days=5)
    estimated_day = today - timedelta(days=3)
    ignored_estimated_day = today - timedelta(days=1)

    extra_person = Person.objects.create(
        company=roster.company,
        organization=roster.first,
        position=roster.position,
        employee_no="E-EST-BOTH",
        name="双列员工",
        status="ACTIVE",
        person_type="INTERNAL",
        employment_status="LEFT",
        hire_date=hire_day,
    )
    _set_status(roster.person, "LEFT", hire_date=hire_day)
    _set_status(roster.manager, "LEFT", hire_date=hire_day)

    now = timezone.now()
    # a) 飞书 1.0 真实列名「最后工作日期」
    FeishuPersonnelSourceSnapshot.objects.create(
        person=roster.person,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot=roster.person.employee_no,
        state="AVAILABLE",
        last_success_at=now,
        snapshot={"最后工作日期": official_day.isoformat()},
    )
    # b1) 所有正式列缺失 -> 降级读取「预计最后工作日期（来自审批同步数据）」
    FeishuPersonnelSourceSnapshot.objects.create(
        person=roster.manager,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot=roster.manager.employee_no,
        state="AVAILABLE",
        last_success_at=now,
        snapshot={"预计最后工作日期（来自审批同步数据）": estimated_day.isoformat()},
    )
    # b2) 正式列与预计列同时存在 -> 严格取正式列，绝不覆盖
    FeishuPersonnelSourceSnapshot.objects.create(
        person=extra_person,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot=extra_person.employee_no,
        state="AVAILABLE",
        last_success_at=now,
        snapshot={
            "预计最后工作日期（来自审批同步数据）": ignored_estimated_day.isoformat(),
            "最后工作日期": official_day.isoformat(),
        },
    )

    query = dict(preset="custom", date_from=hire_day, date_to=today)
    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(**query))

    assert result.cards["leave"].people_count == 3
    leave_items = _details(roster.actor, event_type="leave", **query).items
    assert sorted((row.person_id, row.business_date, row.source_type) for row in leave_items) == (
        sorted(
            [
                (roster.person.pk, official_day, "FEISHU_PERSONNEL_SOURCE"),
                (roster.manager.pk, estimated_day, "FEISHU_PERSONNEL_SOURCE"),
                (extra_person.pk, official_day, "FEISHU_PERSONNEL_SOURCE"),
            ]
        )
    )


def test_historical_left_person_uses_approved_resignation_approval_fallback_and_excludes_invalid(
    roster, settings
):
    """c) 历史已通过离职审批兜底计入看板并与快照排重；撤销/取消/未通过/绑定失效绝不计入。

    兜底优先级约定：
    MMOS 已生效 Resignation / 待生效 PersonnelChange >
    可追溯的已通过未撤销飞书离职审批 (FEISHU_RESIGNATION_APPROVAL) >
    已核实飞书人员主库快照 (FEISHU_PERSONNEL_SOURCE)。
    同一人员同时命中审批与主库快照时，仅按审批兜底计入 1 次，避免重复统计。
    """
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.models import (
        ApprovalDisplayMetadata,
        FeishuPersonnelSourceSnapshot,
    )

    today = _today()
    hire_day = today - timedelta(days=30)
    approval_leave_day = today - timedelta(days=6)
    both_approval_day = today - timedelta(days=5)
    both_snapshot_day = today - timedelta(days=4)

    tenant = FeishuTenant.objects.create(tenant_key="t-resign-fallback", name="Resign Fallback")
    config = FeishuSyncConfig.objects.create(
        app_id="cli_hr_resign_fallback",
        tenant=tenant,
        company=roster.company,
        authority_mode="ERP",
        read_enabled=True,
        version=1,
    )
    settings.FEISHU_ALLOWED_TENANT_KEYS = [tenant.tenant_key]
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = config.app_id
    settings.FEISHU_HR_APP_SECRET = "secret-resign-fallback"

    resignation_code = DISPLAY_MAPPINGS["RESIGNATION"].approval_code
    now = timezone.now()

    def make_left_person(code, name):
        return Person.objects.create(
            company=roster.company,
            organization=roster.first,
            position=roster.position,
            employee_no=code,
            name=name,
            status="ACTIVE",
            person_type="INTERNAL",
            employment_status="LEFT",
            hire_date=hire_day,
        )

    def add_approval(
        person,
        instance_code,
        *,
        statuses,
        leave_day,
        mapping_version=1,
        meta_mapping_version=1,
        emp_snapshot=None,
    ):
        mapping = FeishuPersonMapping.objects.create(
            app_id=config.app_id,
            tenant=tenant,
            person=person,
            open_id=f"ou-{instance_code}",
            employee_no_snapshot=emp_snapshot or person.employee_no,
            version=mapping_version,
        )
        events = []
        for idx, st in enumerate(statuses, start=1):
            events.append(
                IntegrationInboxEvent.objects.create(
                    config=config,
                    config_version=config.version,
                    app_id=config.app_id,
                    tenant=tenant,
                    provider="FEISHU_APPROVAL_V1",
                    transport="API_POLL",
                    status="OBSERVED",
                    approval_code=resignation_code,
                    instance_code=instance_code,
                    approval_status=st,
                    event_version=idx * 100,
                    external_event_id=f"ext-{instance_code}-{idx}",
                    event_id=f"ev-{instance_code}-{idx}",
                    event_key=f"key-{instance_code}-{idx}",
                    payload_hash="a" * 64,
                    verified_at=now,
                    occurred_at=now,
                )
            )
        # 故意将元数据绑在首个事件，验证存在后续 REVERTED 事件时仍会被拦截
        first_event = events[0]
        ApprovalDisplayMetadata.objects.create(
            config=config,
            config_version=config.version,
            instance_code=instance_code,
            approval_code=resignation_code,
            source_event=first_event,
            source_event_version=first_event.event_version,
            person_mapping=mapping,
            mapping_version=meta_mapping_version,
            effective_at=_start_of(leave_day + timedelta(days=1)),
            outing_fields={"last_workday": leave_day.isoformat(), "feishu_status": statuses[0]},
            status="READ",
            read_at=now,
        )

    # 1. 已离职、无 MMOS 记录、无快照日期、仅有已通过未撤销历史离职审批 -> 计入看板
    _set_status(roster.person, "LEFT", hire_date=hire_day)
    add_approval(
        roster.person, "inst-approved-only", statuses=["APPROVED"], leave_day=approval_leave_day
    )

    # 2. 同时存在已通过离职审批与飞书主库快照 -> 审批优先且仅计入 1 次（不重复）
    _set_status(roster.manager, "LEFT", hire_date=hire_day)
    add_approval(
        roster.manager, "inst-approved-both", statuses=["APPROVED"], leave_day=both_approval_day
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=roster.manager,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot=roster.manager.employee_no,
        state="AVAILABLE",
        last_success_at=now,
        snapshot={"最后工作日期": both_snapshot_day.isoformat()},
    )

    # 3. 已撤销/已取消/审批中/已拒绝/绑定失效 -> 绝不计入
    p_reverted = make_left_person("E-REV", "撤销审批员工")
    add_approval(
        p_reverted,
        "inst-reverted",
        statuses=["APPROVED", "REVERTED"],
        leave_day=approval_leave_day,
    )

    p_canceled = make_left_person("E-CAN", "取消审批员工")
    add_approval(p_canceled, "inst-canceled", statuses=["CANCELED"], leave_day=approval_leave_day)

    p_pending = make_left_person("E-PEN", "待审员工")
    add_approval(p_pending, "inst-pending", statuses=["PENDING"], leave_day=approval_leave_day)

    p_rejected = make_left_person("E-REJ", "驳回审批员工")
    add_approval(p_rejected, "inst-rejected", statuses=["REJECTED"], leave_day=approval_leave_day)

    p_unbound = make_left_person("E-UNB", "绑定失效员工")
    add_approval(
        p_unbound,
        "inst-unbound",
        statuses=["APPROVED"],
        leave_day=approval_leave_day,
        mapping_version=2,
        meta_mapping_version=1,
    )

    query = dict(preset="custom", date_from=hire_day, date_to=today)
    result = services.people_dashboard(roster.actor, PeopleDashboardQuery(**query))

    assert result.cards["leave"].people_count == 2
    assert result.cards["leave"].event_count == 2
    leave_items = _details(roster.actor, event_type="leave", **query).items
    assert sorted((row.person_id, row.business_date, row.source_type) for row in leave_items) == (
        sorted(
            [
                (roster.person.pk, approval_leave_day, "FEISHU_RESIGNATION_APPROVAL"),
                (roster.manager.pk, both_approval_day, "FEISHU_RESIGNATION_APPROVAL"),
            ]
        )
    )
    missing_issue = _issue(result, "last_working_date_missing")
    assert missing_issue.count == 5
    assert {obj.person_id for obj in missing_issue.objects} == {
        p_reverted.pk,
        p_canceled.pk,
        p_pending.pk,
        p_rejected.pk,
        p_unbound.pk,
    }
