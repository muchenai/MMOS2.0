"""Personnel detail must distinguish actual management from project staffing."""

from datetime import timedelta

import pytest
from django.utils import timezone
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    PersonnelArrangement,
    PersonnelManagementPeriod,
)
from modules.hr.models import Person

from .test_personnel_transfers import TODAY, TOMORROW, decide, release, request, set_date
from .test_personnel_transfers import roster as roster
from .test_scheduling_workspace import authenticated_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def reader(roster, settings):
    actor, person = create_ready_actor(settings, suffix="manager-history")
    grant_operation(person, "hr.view_people")
    grant_operation(person, "annotation.read_personnel_schedule")
    roster.original_person.name = "原经理"
    roster.original_person.save(update_fields=["name"])
    roster.receiver_person.name = "接任经理"
    roster.receiver_person.save(update_fields=["name"])
    return actor


def detail(client, worker):
    return client.get(f"/api/v1/hr/people/{worker.pk}")


def history(actor, worker):
    response = detail(authenticated_client(actor), worker)
    assert response.status_code == 200
    return response.json()["project_manager_history"]


@pytest.mark.parametrize("has_period", [True, False])
def test_only_effective_transfer_changes_manager_and_preserves_origin(
    roster, reader, monkeypatch, has_period
):
    f = roster
    if not has_period:
        f.period.delete()
    confirmed = decide(f, request(f, release(f)), decision="APPROVE")
    assert confirmed["status"] == "SUCCEEDED"
    (before,) = history(reader, f.worker)
    assert before["manager_name"] == "原经理"
    assert before["status"] == "CURRENT"
    assert set(before["project_names"]) == {f.source.project_name, f.extra.project_name}
    assert before["starts_on"] == (f.period.starts_on.isoformat() if has_period else None)

    set_date(monkeypatch, TOMORROW)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "ACTIVE"
    # Reassignment of the original project cannot rewrite this employee's history.
    f.source.pm = f.receiver_person
    f.source.save(update_fields=["pm"])
    current, previous = history(reader, f.worker)
    assert current["status"] == "CURRENT"
    assert current["manager_name"] == "接任经理"
    assert current["project_names"] == [f.target.project_name]
    assert current["starts_on"] == TOMORROW.isoformat()
    assert current["ends_on"] is None
    assert previous["status"] == "HISTORICAL"
    assert previous["manager_name"] == "原经理"
    assert f.source.project_name in previous["project_names"]
    assert previous["starts_on"] == before["starts_on"]
    assert previous["ends_on"] == TODAY.isoformat()


def test_rerouted_transfer_uses_effective_manager_and_project(
    roster, reader, settings, monkeypatch
):
    f = roster
    f.period.delete()
    pending = request(f, release(f))
    actor, manager = create_ready_actor(settings, suffix="before-activation")
    grant_operation(manager, "annotation.confirm_personnel_schedule", "self")
    f.worker.manager = manager
    f.worker.save(update_fields=["manager"])
    f.extra.pm = manager
    f.extra.save(update_fields=["pm"])
    confirmed = decide(f, pending, actor=actor, project_id=f.extra.pk, represented_pm_id=manager.pk)
    assert confirmed["status"] == "SUCCEEDED"
    set_date(monkeypatch, TOMORROW)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "ACTIVE"
    current, previous = history(reader, f.worker)
    assert current["manager_name"] == "接任经理"
    assert previous["manager_name"] == manager.name
    assert previous["project_names"] == [f.extra.project_name]


def test_only_visible_scheduling_projects_are_included(roster, reader, monkeypatch):
    f = roster
    # A confirmed transfer can rely on active membership alone, without a WORK row.
    PersonnelArrangement.objects.filter(person=f.worker, kind="WORK").delete()
    confirmed = decide(f, request(f, release(f)), decision="APPROVE")
    set_date(monkeypatch, TOMORROW)
    result = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert result["status"] == "ACTIVE"
    _, previous = history(reader, f.worker)
    assert previous["project_names"] == [f.source.project_name]
    grant_operation(f.receiver_person, "hr.view_people")
    (current,) = history(f.receiver, f.worker)
    assert current["project_names"] == [f.target.project_name]
    assert current["manager_name"] == "接任经理"


def test_person_and_schedule_permissions_are_independent(roster):
    client = authenticated_client(roster.pa)
    assert detail(client, roster.worker).status_code == 403
    grant = grant_operation(roster.pa_role.person, "hr.view_people", scope="self")
    assert detail(client, roster.worker).status_code == 404
    grant.scope = "all"
    grant.save(update_fields=["scope"])
    assert history(roster.pa, roster.worker) is None


def test_borrowing_and_invalid_periods_do_not_create_history(roster, reader):
    f = roster
    PersonnelArrangement.objects.create(
        project=f.target,
        person=f.worker,
        manager=f.receiver_person,
        actor=f.receiver,
        kind="SECONDMENT",
        status="ACTIVE",
        starts_on=TODAY,
        ends_on=TOMORROW,
    )
    f.period.superseded_at = timezone.now()
    f.period.save(update_fields=["superseded_at"])
    PersonnelManagementPeriod.objects.create(
        person=f.worker,
        manager=f.receiver_person,
        starts_on=TOMORROW,
        evidence=f.evidence,
        confirmed_by=f.original,
    )
    (current,) = history(reader, f.worker)
    assert current["manager_name"] == "原经理"
    assert current["starts_on"] is None
    assert f.target.project_name not in current["project_names"]
    f.period.superseded_at = None
    f.period.ends_on = TODAY - timedelta(days=1)
    f.period.save(update_fields=["superseded_at", "ends_on"])
    f.evidence.verified = False
    f.evidence.save(update_fields=["verified"])
    Person.objects.filter(pk=f.worker.pk).update(manager=None)
    assert history(reader, f.worker) == []


def test_hr_override_and_resignation_never_expose_two_current_managers(roster, reader):
    f = roster
    Person.objects.filter(pk=f.worker.pk).update(manager=f.receiver_person)
    current, mismatch = history(reader, f.worker)
    assert current["manager_name"] == "接任经理"
    assert current["starts_on"] is None
    assert current["project_names"] == []
    assert mismatch["status"] == "UNCONFIRMED"
    assert mismatch["ends_on"] is None
    Person.objects.filter(pk=f.worker.pk).update(employment_status="LEFT")
    assert all(row["status"] != "CURRENT" for row in history(reader, f.worker))


def test_conflicting_periods_do_not_supply_a_current_start_date(roster, reader):
    f = roster
    PersonnelManagementPeriod.objects.create(
        person=f.worker,
        manager=f.receiver_person,
        starts_on=TODAY,
        evidence=f.evidence,
        confirmed_by=f.receiver,
    )
    current, *conflicts = history(reader, f.worker)
    assert current["status"] == "CURRENT"
    assert current["manager_name"] == "原经理"
    assert current["starts_on"] is None
    assert [row["status"] for row in conflicts] == ["UNCONFIRMED", "UNCONFIRMED"]


def test_manager_returning_after_another_manager_keeps_both_intervals(roster, reader):
    f = roster
    for manager, days_back in [(f.original_person, 90), (f.receiver_person, 60)]:
        start = TODAY - timedelta(days=days_back)
        PersonnelManagementPeriod.objects.create(
            person=f.worker,
            manager=manager,
            starts_on=start,
            ends_on=start + timedelta(days=29),
            evidence=f.evidence,
            confirmed_by=f.original,
        )
    rows = history(reader, f.worker)
    assert [row["manager_name"] for row in rows] == ["原经理", "接任经理", "原经理"]
    assert [row["status"] for row in rows] == ["CURRENT", "HISTORICAL", "HISTORICAL"]
    assert len({row["key"] for row in rows}) == 3
    assert rows[1]["project_names"] == rows[2]["project_names"] == []


def test_final_acceptance_ends_current_project_even_if_membership_remains(roster, reader):
    f = roster
    AcceptanceBatch.objects.create(
        project=f.extra,
        sequence=1,
        title="最终验收",
        delivery_scope="最终",
        amount=1,
        recorded_by=f.original,
        is_final=True,
        status="ACCEPTED",
        workflow_version=2,
        effective_at=timezone.now(),
    )
    (current,) = history(reader, f.worker)
    assert current["project_names"] == [f.source.project_name]
