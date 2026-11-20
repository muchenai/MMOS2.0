from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob, ReminderIncident
from modules.organization.models import Organization, Position
from modules.payroll.models import PositionCostVersion

NOW = datetime(2026, 11, 4, tzinfo=UTC)


def run_sweep(cursor=0, incident_cursor=0, limit=200):
    from modules.annotation.use_cases.reminder_costs import reconcile_cost_reminders
    from modules.annotation.use_cases.reminders import _observe

    return reconcile_cost_reminders(
        cursor=cursor, incident_cursor=incident_cursor, limit=limit, now=NOW, observe=_observe
    )


@pytest.fixture
def cost_facts(sync_fixture):
    f = sync_fixture
    company = Organization.objects.create(
        organization_code="reminder-cost", organization_name="Cost", organization_type="COMPANY"
    )
    position = Position.objects.create(
        position_code="reminder-cost", position_name="Annotator", company=company
    )
    f.person.position = position
    f.person.company = company
    f.person.person_type = "INTERNAL"
    f.person.save()
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(status="SUCCEEDED", finished_at=NOW)

    def fact(key, **changes):
        values = dict(
            project=f.project,
            logical_source_id=f.config.logical_source_id,
            source_record_key=key,
            business_key=key,
            source_version=f.config.version,
            last_job=job,
            person=f.person,
            person_key=str(f.person.pk),
            person_type="内部",
            person_type_snapshot={"source_kind": "internal"},
            work_date=date(2026, 10, 10),
            attendance_hours=Decimal("8"),
        )
        return ProjectOutputFact.objects.create(**(values | changes))

    f.fact, f.position, f.company = fact, position, company
    return f


def test_missing_cost_without_report_deduplicates_and_resolves(cost_facts):
    f = cost_facts
    f.fact("one")
    f.fact("two")
    run_sweep()
    assert ReminderIncident.objects.filter(kind="position_cost", resolved_at=None).count() == 1
    row = ReminderIncident.objects.get(kind="position_cost")
    assert row.evidence["month"] == "2026-10-01"
    assert "Annotator" in row.reason
    assert "尚无当月可用成本标准" in row.reason
    # A future standard cannot resolve October; an explicit zero October cost can.
    PositionCostVersion.objects.create(
        position=f.position,
        position_name="Annotator",
        effective_month=date(2026, 11, 1),
        daily_cost=Decimal("80"),
    )
    run_sweep()
    row.refresh_from_db()
    assert row.resolved_at is None
    PositionCostVersion.objects.create(
        position=f.position,
        position_name="Annotator",
        effective_month=date(2026, 10, 1),
        daily_cost=Decimal("0"),
    )
    run_sweep()
    row.refresh_from_db()
    assert row.resolved_at is not None


@pytest.mark.parametrize(
    "changes",
    [
        {"attendance_hours": Decimal("0")},
        {"attendance_hours": None},
        {"work_type": "培训"},
        {"person_type": "外部", "person_type_snapshot": {"source_kind": "external"}},
        {"source_version": 999},
        {"work_date": date(2026, 1, 1)},
    ],
)
def test_no_cost_alarm_for_zero_blank_external_or_stale_facts(cost_facts, changes):
    cost_facts.fact("ignored", **changes)
    run_sweep()
    assert not ReminderIncident.objects.filter(kind="position_cost").exists()


def test_bounded_scan_advances_and_removal_resolves(cost_facts):
    f = cost_facts
    f.fact("zero", attendance_hours=0)
    fact = f.fact("needed")
    cursor, incident_cursor = run_sweep(limit=1)
    run_sweep(cursor, incident_cursor, limit=1)
    assert ReminderIncident.objects.filter(kind="position_cost", resolved_at=None).count() == 1
    fact.delete()
    run_sweep()
    assert not ReminderIncident.objects.filter(kind="position_cost", resolved_at=None).exists()


def test_later_failed_attempt_does_not_use_retained_old_fact(cost_facts):
    f = cost_facts
    f.fact("retained")
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(status="FAILED", finished_at=NOW)
    run_sweep()
    assert not ReminderIncident.objects.filter(kind="position_cost").exists()


def test_legacy_hr_classification_does_not_immediately_resolve_discovered_issue(cost_facts):
    f = cost_facts
    # An unrecognized source label defers to the verified internal HR identity.
    f.fact("legacy", person_type="员工", person_type_snapshot={})
    run_sweep()
    row = ReminderIncident.objects.get(kind="position_cost")
    assert row.resolved_at is None
    run_sweep()
    row.refresh_from_db()
    assert row.resolved_at is None
    assert row.generation == 1


def test_missing_position_mapping_resolves_after_identity_and_cost_are_supplied(cost_facts):
    f = cost_facts
    f.person.position = None
    f.person.save()
    f.fact("unmapped")
    run_sweep()
    row = ReminderIncident.objects.get(kind="position_cost")
    assert row.evidence["unmapped_person_id"] == f.person.pk
    f.person.position = f.position
    f.person.save()
    PositionCostVersion.objects.create(
        position=f.position,
        position_name="Annotator",
        effective_month=date(2026, 10, 1),
        daily_cost=Decimal("80"),
    )
    run_sweep()
    row.refresh_from_db()
    assert row.resolved_at is not None
    assert not ReminderIncident.objects.filter(kind="position_cost", resolved_at=None).exists()


def test_large_legacy_conflict_group_eventually_resolves(cost_facts):
    f = cost_facts
    for index in range(102):
        f.fact(f"legacy-{index}", person_type_snapshot={})
    run_sweep()
    row = ReminderIncident.objects.get(kind="position_cost")
    # Conflicting source category makes every formerly internal legacy fact unknown.
    ProjectOutputFact.objects.filter(project=f.project).update(
        normalized_fields={"外部人员类型": "外包"}
    )
    run_sweep()
    row.refresh_from_db()
    assert row.resolved_at is None
    assert row.evidence["verification_cursor"] > 0
    run_sweep()
    row.refresh_from_db()
    assert row.resolved_at is not None
