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
from modules.integration.models import FeishuPersonalAttendanceRead

from .test_personnel_transfers import TODAY
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


def test_clockin_reviews_batch_days_preserve_link_scope_and_refresh(roster):
    actor = roster.receiver
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    days = [TODAY - timedelta(days=i) for i in range(6)]
    attempt = timezone.now()

    def snapshot(dates, state="SUCCESS"):
        FeishuPersonalAttendanceRead.objects.create(
            person=roster.worker,
            month=TODAY.replace(day=1),
            attempted_at=attempt,
            state=state,
            daily=[{"date": d.isoformat(), "status": "Normal"} for d in dates],
        )

    def observe(project, day, key, **values):
        evidence = PersonnelScheduleEvidence.objects.create(
            source_system="output", source_key=key, source_version="1", snapshot=values
        )
        return PersonnelOutputObservation.objects.create(
            person_id=roster.worker.pk,
            work_date=day,
            project=project,
            source_key=key,
            current=True,
            evidence=evidence,
        )

    snapshot([])
    snapshot(days)
    snapshot([], "FAILED")
    measured = []
    list_queries = []
    for i, day in enumerate(days):
        case = PersonnelOutputCase.objects.create(
            project=roster.target,
            person_id=roster.worker.pk,
            reason="CLOCKIN_WITHOUT_OUTPUT",
            starts_on=day,
            ends_on=day,
        )
        obs = observe(roster.target, day, f"clockin:{i}")
        if i != 5:
            case.observations.add(obs)
        if i not in (0, 5):
            continue
        with CaptureQueriesContext(connection) as queries:
            result = services.scheduling_workspace(actor)
        # Live coordination can precede the case link. Reviews require that link.
        assert result["reviews"] == 1
        assert result["coordination"] == 1
        measured.append(len(queries))
        with CaptureQueriesContext(connection) as queries:
            page = services.scheduling_rows(actor, view="cases", limit=1)
        assert page["total"] == result["reviews"]
        assert len(page["items"]) == 1
        assert {day for part in page["items"][0]["case_parts"] for day in part["work_dates"]} == {
            d.isoformat() for d in days[: min(i + 1, 5)]
        }
        list_queries.append(len(queries))
    assert services.personnel_schedule_todo_counts(actor)["coordination"] == 1
    (todo,) = services.personnel_schedule_todos(actor)
    assert todo["target_url"] == f"/project-people?view=cases&row_key={page['items'][0]['key']}"
    second = PersonnelOutputCase.objects.create(
        project=roster.extra,
        person_id=roster.worker.pk,
        reason="CLOCKIN_WITHOUT_OUTPUT",
        starts_on=days[0],
        ends_on=days[0],
    )
    second.observations.add(observe(roster.extra, days[0], "clockin:another-project"))
    from modules.annotation.use_cases.personnel_todos import schedule_work_items

    (item,) = schedule_work_items(actor, roster.extra.project_code)
    assert item["target_url"] == todo["target_url"]
    assert item["project_id"] == roster.extra.pk
    assert roster.target.project_name in item["project_name"]
    assert measured[1] <= measured[0] + 1, measured
    assert list_queries[1] <= list_queries[0] + 1, list_queries
    observe(roster.source, days[0], "fact:elsewhere", record_kind="DETAIL", attendance_hours="1")
    observe(
        roster.source,
        days[1],
        "fact:withdrawn",
        record_kind="DETAIL",
        attendance_hours="1",
        withdrawal_job_id=42,
    )
    assert services.scheduling_workspace(actor)["reviews"] == 1
    row = services.scheduling_rows(actor, view="cases")["items"][0]
    assert len(row["case_parts"]) == 4
    snapshot([])
    assert services.scheduling_workspace(actor)["reviews"] == 0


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
