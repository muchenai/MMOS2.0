import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.annotation import services
from modules.annotation.models import (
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
