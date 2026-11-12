"""Real ORM budgets for bounded HR read projections."""

import json
import tracemalloc
from collections import Counter
from time import perf_counter

import pytest
from django.db import connection
from django.db.models import Q
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.granular_helpers import create_ready_actor

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.use_cases.company_qualification import (
    company_assignment_options_context,
    company_assignment_qualifications,
)
from modules.organization.models import Organization, Position

from . import test_company_assignment as assignments

pytestmark = pytest.mark.django_db
roster = pytest.fixture(name="roster")(assignments.roster.__wrapped__)


class AllScope:
    def people_filter(self):
        return Q()

    def assignment_department_allowed(self, person, department_id):
        return True


@pytest.mark.parametrize("search", ["", "no-match"])
def test_position_options_reuse_organization_context(roster, search):
    r = roster
    counts = []
    for size in (1, 10, 50):
        start = Position.objects.filter(position_code__startswith="PERF-").count()
        Position.objects.bulk_create(
            [
                Position(
                    position_code=f"PERF-{number}",
                    position_name=f"Performance {number}",
                    company=r.company,
                    department=r.first,
                    validity_mode="ALWAYS_ENABLED",
                )
                for number in range(start, size)
            ]
        )
        with CaptureQueriesContext(connection) as queries:
            result = company_assignment_options_context(
                r.person, search, 1, timezone.now(), scope=AllScope()
            )
        assert len(result["positions"]) == (0 if search else 1)
        counts.append(len(queries))
    assert counts == [counts[0]] * 3, counts
    print("HR_POSITION_OPTIONS=" + json.dumps({"search": search, "counts": counts}))


def test_recruitment_manager_batch_matches_scalar_and_has_bounded_queries(settings):
    from modules.hr import services
    from modules.iam.models import LoginGrant

    manager_position = Position.objects.create(position_code="BATCH-MANAGER", position_name="经理")
    settings.RECRUITMENT_MANAGER_POSITION_ID = manager_position.pk
    actors = []
    counts = []
    for size in (1, 10, 50):
        for i in range(len(actors), size):
            actor, person = create_ready_actor(settings, suffix=f"recruitment-batch-{i}")
            Person.objects.filter(pk=person.pk).update(employment_status="EMPLOYED")
            EmploymentAssignment.objects.filter(person=person).update(position=manager_position)
            actors.append(actor)
        with CaptureQueriesContext(connection) as queries:
            result = services.recruitment_manager_eligibilities(actors)
        assert result == {
            actor.pk: services.recruitment_manager_eligible(actor) for actor in actors
        }
        assert all(result.values())
        counts.append(len(queries))
    assert counts == [counts[0]] * 3, counts
    LoginGrant.objects.filter(user=actors[0]).update(is_active=False)
    assert services.recruitment_manager_eligibilities(actors)[actors[0].pk] is False


def test_qualification_loads_only_requested_people_and_manager_closure(roster, monkeypatch):
    r = roster
    assignments.change(r)
    counts = []
    originals = {
        model: model.from_db.__func__
        for model in (Person, Organization, Position, EmploymentAssignment)
    }
    hydrated = Counter()

    def count_rows(cls, db, field_names, values):
        row = originals[cls](cls, db, field_names, values)
        hydrated[(cls.__name__, row.pk)] += 1
        return row

    for model in originals:
        monkeypatch.setattr(model, "from_db", classmethod(count_rows))
    samples = []
    for size in (1, 10, 50):
        start = Person.objects.filter(employee_no__startswith="UNRELATED-").count()
        departments = Organization.objects.bulk_create(
            [
                Organization(
                    organization_code=f"UNRELATED-{i}",
                    organization_name=f"Unrelated {i}",
                    company=r.company,
                    parent=r.company,
                )
                for i in range(start, size)
            ]
        )
        positions = Position.objects.bulk_create(
            [
                Position(
                    position_code=f"UNRELATED-{i}",
                    position_name=f"Unrelated {i}",
                    company=r.company,
                )
                for i in range(start, size)
            ]
        )
        unrelated = Person.objects.bulk_create(
            [Person(employee_no=f"UNRELATED-{i}", name="Unrelated") for i in range(start, size)]
        )
        EmploymentAssignment.objects.bulk_create(
            [
                EmploymentAssignment(
                    person=person,
                    company=r.company,
                    organization=department,
                    position=position,
                    effective_from=timezone.localdate(),
                )
                for person, department, position in zip(
                    unrelated, departments, positions, strict=True
                )
            ]
        )
        hydrated.clear()
        tracemalloc.start()
        started = perf_counter()
        with CaptureQueriesContext(connection) as queries:
            result = company_assignment_qualifications(
                [r.person.pk], expected_versions={r.person.pk: 1}
            )
        elapsed = perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert result == {r.person.pk: "VALID"}
        assert {pk for model, pk in hydrated if model == "Person"} <= {r.person.pk, r.manager.pk}
        assert len(hydrated) == 6, hydrated
        counts.append(len(queries))
        samples.append(
            dict(
                size=size,
                queries=len(queries),
                hydrated=sum(hydrated.values()),
                elapsed_ms=round(elapsed * 1000, 2),
                peak_bytes=peak,
            )
        )
    assert counts == [counts[0]] * 3, counts
    print("HR_SCOPED_QUALIFICATION=" + json.dumps(samples))


def test_assignment_options_skip_unrelated_unowned_people(roster, monkeypatch):
    r = roster
    unrelated = Person.objects.bulk_create(
        [Person(employee_no=f"UNOWNED-{i}", name="Unowned") for i in range(50)]
    )
    original = Person.from_db.__func__
    hydrated = set()

    def count_rows(cls, db, field_names, values):
        row = original(cls, db, field_names, values)
        hydrated.add(row.pk)
        return row

    monkeypatch.setattr(Person, "from_db", classmethod(count_rows))
    company_assignment_options_context(r.person, "", 1, timezone.now(), scope=AllScope())
    assert not hydrated.intersection(row.pk for row in unrelated)
