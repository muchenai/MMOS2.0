from datetime import date

import pytest
from django.db import IntegrityError, transaction
from tests.granular_helpers import activate_granular_permissions, grant_operation

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelScheduleItem,
    PersonnelScheduleRequest,
)
from modules.annotation.use_cases.personnel_scheduling import (
    confirm_personnel_arrangement,
    execute_personnel_batch,
)
from modules.hr.models import Person


@pytest.mark.django_db
def test_batch_retry_and_individual_rollback(output_fixture):
    f = output_fixture

    def save(item):
        item.result = {"saved": True}
        item.save()
        if item.person_id == f.person.pk:
            raise ValueError("invalid person")
        return {"saved": True}

    other = Person.objects.create(name="other")
    rows = [{"person_id": f.person.pk, "version": 0}, {"person_id": other.pk, "version": 0}]
    first = execute_personnel_batch(f.actor, "retry", "test", rows, save)
    assert [row["status"] for row in first] == ["FAILED", "SUCCEEDED"]
    assert PersonnelScheduleItem.objects.get(person=f.person).result == {}
    assert execute_personnel_batch(f.actor, "retry", "test", rows, save) == first
    assert PersonnelScheduleRequest.objects.count() == 1
    with pytest.raises(ValueError, match="request key"):
        execute_personnel_batch(f.actor, "retry", "changed", rows, save)


@pytest.mark.django_db
def test_request_key_unique(output_fixture):
    f = output_fixture
    values = dict(actor=f.actor, request_key="key", action="test", fingerprint="x")
    PersonnelScheduleRequest.objects.create(**values)
    with pytest.raises(IntegrityError), transaction.atomic():
        PersonnelScheduleRequest.objects.create(**values)


@pytest.mark.django_db
def test_secondment_overlap_and_pending_nonoccupancy(output_fixture):
    f = output_fixture
    values = dict(
        person=f.person,
        project=f.project,
        manager=f.person,
        kind="SECONDMENT",
        starts_on=date(2026, 11, 18),
        ends_on=date(2026, 11, 18),
        actor=f.actor,
    )
    first = PersonnelArrangement.objects.create(**values)
    second = PersonnelArrangement.objects.create(**values)
    confirm_personnel_arrangement(first.pk, 0)
    with pytest.raises(ValueError, match="overlap"):
        confirm_personnel_arrangement(second.pk, 0)
    second.refresh_from_db()
    assert second.status == "PENDING"
    with pytest.raises(ValueError, match="version"):
        confirm_personnel_arrangement(first.pk, 0)


@pytest.mark.django_db
def test_fact_version_and_leave_claim_uniqueness(output_fixture):
    from modules.annotation.models import PersonnelScheduleEvidence

    f = output_fixture
    values = dict(source_system="test", source_key="row", source_version="1", snapshot={})
    PersonnelScheduleEvidence.objects.create(**values)
    with pytest.raises(IntegrityError), transaction.atomic():
        PersonnelScheduleEvidence.objects.create(**values)
    leave = PersonnelArrangement.objects.create(
        person=f.person,
        project=f.project,
        manager=f.person,
        actor=f.actor,
        kind="LEAVE",
        starts_on=date(2026, 11, 18),
    )
    values = dict(
        person=f.person,
        project=f.project,
        manager=f.person,
        actor=f.actor,
        kind="EXTRACT",
        starts_on=date(2026, 11, 18),
        leave_record=leave,
        occupies_leave=True,
    )
    PersonnelArrangement.objects.create(**values)
    with pytest.raises(IntegrityError), transaction.atomic():
        PersonnelArrangement.objects.create(**values)


@pytest.mark.django_db(transaction=True)
def test_concurrent_secondments_only_one_confirms(output_fixture):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    f = output_fixture
    values = dict(
        person=f.person,
        project=f.project,
        manager=f.person,
        actor=f.actor,
        kind="SECONDMENT",
        starts_on=date(2026, 11, 18),
        ends_on=date(2026, 11, 18),
    )
    ids = [PersonnelArrangement.objects.create(**values).pk for _ in range(2)]
    barrier = Barrier(2)

    def run(pk):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            confirm_personnel_arrangement(pk, 0)
            return "confirmed"
        except ValueError:
            return "conflict"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, ids)) == ["confirmed", "conflict"]


@pytest.mark.django_db
def test_batch_preserves_verification_and_current_version(output_fixture):
    from modules.annotation.use_cases.personnel_scheduling import SchedulingVerificationRequired

    f = output_fixture

    def save(item):
        raise SchedulingVerificationRequired("source_unverified", current_version=3)

    result = execute_personnel_batch(
        f.actor, "verify", "request", [{"person_id": f.person.pk}], save
    )
    assert result[0]["status"] == "NEEDS_VERIFICATION"
    assert result[0]["version"] == 3
    assert result[0]["error_code"] == "source_unverified"


@pytest.mark.django_db
def test_missing_person_does_not_abort_batch(output_fixture):
    f = output_fixture
    rows = [{"person_id": 9223372036854770000}, {"person_id": f.person.pk}]
    result = execute_personnel_batch(f.actor, "missing", "request", rows, lambda item: {})
    assert result[0]["status"] == "FAILED"
    assert result[0]["error_code"] == "PERSON_NOT_FOUND"
    assert result[1]["status"] == "SUCCEEDED"
    assert execute_personnel_batch(f.actor, "missing", "request", rows, lambda item: {}) == result


@pytest.mark.django_db
def test_missing_project_fails_one_person_and_replays(output_fixture):
    f = output_fixture
    activate_granular_permissions()
    grant_operation(f.person, "annotation.confirm_personnel_schedule", scope="self")
    other = Person.objects.create(name="other")
    rows = [{"person_id": f.person.pk}, {"person_id": other.pk}]
    calls = []

    def save(item):
        calls.append(item.person_id)
        project_id = f.project.pk + 1 if item.person_id == f.person.pk else f.project.pk
        services.personnel_schedule_project(f.actor, project_id, f.person.pk, "confirm")
        return {"project_id": project_id}

    result = execute_personnel_batch(f.actor, "missing-project", "confirm", rows, save)
    assert [(row["status"], row["error_code"]) for row in result] == [
        ("FAILED", "NOT_FOUND"),
        ("SUCCEEDED", ""),
    ]
    assert result[1]["result"] == {"project_id": f.project.pk}
    assert execute_personnel_batch(f.actor, "missing-project", "confirm", rows, save) == result
    assert calls == [f.person.pk, other.pk]


@pytest.mark.django_db
def test_stale_arrangement_returns_observed_version_on_replay(output_fixture):
    f = output_fixture
    arrangement = PersonnelArrangement.objects.create(
        person=f.person,
        project=f.project,
        manager=f.person,
        actor=f.actor,
        kind="SECONDMENT",
        starts_on=date(2026, 11, 18),
        ends_on=date(2026, 11, 19),
        version=3,
    )
    rows = [{"person_id": f.person.pk, "version": 2}]

    def save(item):
        confirm_personnel_arrangement(arrangement.pk, rows[0]["version"])
        return {}

    result = execute_personnel_batch(f.actor, "stale-arrangement", "confirm", rows, save)
    assert result[0]["status"] == "FAILED"
    assert result[0]["version"] == 3
    assert result[0]["error_code"] == "VERSION_CONFLICT"
    arrangement.refresh_from_db()
    assert arrangement.status == "PENDING"
    arrangement.version = 4
    arrangement.save(update_fields=["version"])
    assert execute_personnel_batch(f.actor, "stale-arrangement", "confirm", rows, save) == result


@pytest.mark.django_db
@pytest.mark.parametrize("write", ["insert", "update"])
def test_database_rejects_overlapping_confirmed_secondment(output_fixture, write):
    f = output_fixture
    values = dict(
        person=f.person,
        project=f.project,
        manager=f.person,
        actor=f.actor,
        kind="SECONDMENT",
    )
    PersonnelArrangement.objects.create(
        **values, starts_on=date(2026, 11, 18), ends_on=date(2026, 11, 19), status="CONFIRMED"
    )
    next_day = PersonnelArrangement.objects.create(
        **values, starts_on=date(2026, 11, 20), ends_on=date(2026, 11, 20), status="CONFIRMED"
    )
    overlap = dict(starts_on=date(2026, 11, 19), ends_on=date(2026, 11, 19))
    with pytest.raises(IntegrityError), transaction.atomic():
        if write == "insert":
            PersonnelArrangement.objects.create(**values, **overlap, status="CONFIRMED")
        else:
            PersonnelArrangement.objects.filter(pk=next_day.pk).update(**overlap)
