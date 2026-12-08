from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from modules.annotation import services
from modules.annotation.models import (
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleEvidence,
)
from modules.iam.services import read_scope

from .test_personnel_transfers import TODAY
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("reader", ["workspace", "workspace-self", "counts", "todos"])
def test_schedule_case_reads_stay_batched_across_observations_and_revisions(roster, reader):
    actor = roster.receiver
    actor.is_superuser = reader != "workspace-self"
    actor.save(update_fields=["is_superuser"])
    measured = []
    first_seen = timezone.now() - timedelta(days=5)
    for i in range(6):
        case = PersonnelOutputCase.objects.create(
            project=roster.target,
            person_id=roster.worker.pk,
            reason="MANAGEMENT_UNVERIFIED",
            starts_on=TODAY,
            ends_on=TODAY,
        )
        for revision in range(3):
            key = f"observed-{i}"
            evidence = PersonnelScheduleEvidence.objects.create(
                source_system="output",
                source_key=key,
                source_version=str(revision),
                verified=True,
                snapshot={"attendance_hours": "8"},
            )
            observation = PersonnelOutputObservation.objects.create(
                project=roster.target,
                person_id=roster.worker.pk,
                reason="MANAGEMENT_UNVERIFIED",
                work_date=TODAY,
                source_key=key,
                current=revision == 2,
                evidence=evidence,
            )
            case.observations.add(observation)
            if revision == 0:
                PersonnelScheduleEvidence.objects.filter(pk=evidence.pk).update(
                    created_at=first_seen
                )
        if i == 5:
            # An open database row with no currently matching observation is logically closed.
            observation.reason = "UNCONFIRMED"
            observation.save(update_fields=["reason"])
        elif i != 0:
            continue
        with read_scope(), CaptureQueriesContext(connection) as queries:
            if reader in {"workspace", "workspace-self"}:
                result = services.scheduling_workspace(actor)["reviews"]
            elif reader == "counts":
                result = services.personnel_schedule_todo_counts(actor)["coordination"]
            else:
                todos = services.personnel_schedule_todos(actor)
                assert todos[0]["created_at"] == first_seen
                result = len(todos)
        assert result == (1 if i == 0 else 5)
        measured.append(len(queries))
    assert measured[1] <= measured[0] + 1, measured


def test_data_quality_cases_stay_in_workspace_reviews_but_leave_coordination_todos(roster):
    actor = roster.receiver
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    for idx, reason in enumerate(("UNCONFIRMED", "SOURCE_INACTIVE", "ZERO_HOURS")):
        case = PersonnelOutputCase.objects.create(
            project=roster.target,
            person_id=roster.worker.pk,
            reason=reason,
            starts_on=TODAY - timedelta(days=idx),
            ends_on=TODAY - timedelta(days=idx),
        )
        evidence = PersonnelScheduleEvidence.objects.create(
            source_system="project_output",
            source_key=f"dq-{idx}",
            source_version="1",
            verified=False,
            snapshot={"attendance_hours": "0" if reason == "ZERO_HOURS" else "8"},
        )
        observation = PersonnelOutputObservation.objects.create(
            project=roster.target,
            person_id=roster.worker.pk,
            reason=reason,
            work_date=TODAY - timedelta(days=idx),
            source_key=f"dq-{idx}",
            current=True,
            evidence=evidence,
        )
        case.observations.add(observation)

    assert services.scheduling_workspace(actor)["reviews"] == 3
    assert services.scheduling_workspace(actor)["coordination"] == 0
    assert services.personnel_schedule_todo_counts(actor)["coordination"] == 0
    assert services.personnel_schedule_todos(actor) == []
