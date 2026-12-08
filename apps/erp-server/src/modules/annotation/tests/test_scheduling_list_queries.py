import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleEvidence,
)

from .test_personnel_transfers import TODAY
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


def test_roster_has_one_permission_evaluation(roster):
    with CaptureQueriesContext(connection) as queries:
        page = services.scheduling_rows(roster.original, view="roster")
    assert any(row["person_id"] == roster.worker.pk for row in page["items"])
    assert len(queries) < 65, len(queries)


def test_changes_to_own_grants_take_effect_on_next_read(roster):
    from tests.granular_helpers import grant_operation

    f = roster
    first = services.scheduling_workspace(f.original)
    first_actions = next(p["actions"] for p in first["projects"] if p["id"] == f.source.pk)
    assert "release" in first_actions and "request" in first_actions
    grant_operation(
        f.original_person, "annotation.release_personnel_schedule", "self", effect="deny"
    )
    second = services.scheduling_workspace(f.original)
    actions = next(p["actions"] for p in second["projects"] if p["id"] == f.source.pk)
    assert "release" not in actions and "request" in actions


def test_case_details_only_enriched_for_selected_page(roster):
    for index in range(5):
        source = f"review-page-{index}"
        evidence = PersonnelScheduleEvidence.objects.create(
            source_system="test",
            source_key=source,
            source_version="1",
            snapshot={"attendance_hours": "8"},
            verified=True,
        )
        row = PersonnelOutputObservation.objects.create(
            evidence=evidence,
            project=roster.source,
            person_id=roster.worker.pk,
            source_key=source,
            work_date=TODAY,
            reason="SOURCE_UNVERIFIED",
        )
        case = PersonnelOutputCase.objects.create(
            project=roster.source,
            person_id=roster.worker.pk,
            starts_on=TODAY,
            ends_on=TODAY,
            reason="SOURCE_UNVERIFIED",
        )
        case.observations.add(row)
    with CaptureQueriesContext(connection) as queries:
        page = services.scheduling_rows(
            roster.original, view="cases", project_id=roster.source.pk, offset=4, limit=1
        )
    assert page["total"] == 5
    assert [item["case_id"] for item in page["items"]] == [case.pk]
    assert page["items"][0]["details"][0]["evidence_id"] == evidence.pk
    assert sum("'personnel_output_review'" in q["sql"] for q in queries) == 1


def test_requests_view_handles_arrangement_without_request_item_id(roster):
    from modules.annotation.use_cases.personnel_todos import personnel_schedule_todos

    plan = PersonnelArrangement.objects.create(
        person=roster.worker,
        project=roster.target,
        manager=roster.receiver_person,
        actor=roster.receiver,
        kind="TRANSFER",
        status="PENDING",
        starts_on=TODAY,
        version=1,
        source={
            "original_project_id": roster.source.pk,
            "original_pm_id": roster.original_person.pk,
        },
    )
    todos = personnel_schedule_todos(roster.original, category="requests")
    matched = [item for item in todos if item.get("arrangement_id") == plan.pk]
    assert len(matched) == 1
    assert matched[0]["created_at"] is not None

    page = services.scheduling_rows(roster.original, view="requests")
    assert any(item["arrangement_id"] == plan.pk for item in page["items"])


def test_rests_view_handles_string_and_boolean_source_payloads(roster):
    str_leave = PersonnelArrangement.objects.create(
        person=roster.worker,
        project=roster.source,
        manager=roster.original_person,
        actor=roster.original,
        kind="LEAVE",
        status="ACTIVE",
        starts_on=TODAY,
        version=1,
        source="legacy-string-source",
    )
    json_leave = PersonnelArrangement.objects.create(
        person=roster.worker,
        project=roster.source,
        manager=roster.original_person,
        actor=roster.original,
        kind="LEAVE",
        status="CONFIRMED",
        starts_on=TODAY,
        version=1,
        source='{"confirmed_at": "2026-12-01T10:00:00+08:00", "output_correction": true}',
    )
    page = services.scheduling_rows(roster.original, view="rests")
    by_id = {item["arrangement_id"]: item for item in page["items"]}
    assert str_leave.pk in by_id
    assert by_id[str_leave.pk]["decided_at"] == ""
    assert json_leave.pk in by_id
    assert by_id[json_leave.pk]["decided_at"] == "2026-12-01T10:00:00+08:00"
