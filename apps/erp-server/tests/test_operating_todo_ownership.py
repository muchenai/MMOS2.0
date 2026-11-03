"""Personal operating work is ownership-filtered even for global administrators."""

import pytest

from granular_helpers import activate_granular_permissions, grant_operation
from modules.annotation import services
from modules.annotation.models import ProjectWorkItem
from modules.approval.services import todo_count
from modules.iam.models import UserPersonLink
from test_operating_weekly_reports import http_client
from test_operating_weekly_reports import setup as weekly_setup

setup = weekly_setup
pytestmark = pytest.mark.django_db


@pytest.fixture
def queues(setup):
    pm, person, other, other_person, manager, project, foreign = setup
    own_person = UserPersonLink.objects.get(user=manager).person
    foreign.pm = own_person
    foreign.save(update_fields=["pm"])
    for target in (project, foreign):
        ProjectWorkItem.objects.create(
            project=target,
            kind="OPERATING_RECONCILE",
            title="核对周数据",
            source_key=f"ownership:{target.pk}",
            # Deliberately stale cached assignee: ownership follows current project PM.
            assignee=person,
            evidence={"week_start": "2026-10-23"},
        )
    return pm, person, other, manager, own_person, project, foreign


@pytest.mark.parametrize("granular", [False, True])
@pytest.mark.parametrize("superuser", [False, True])
def test_personal_admin_queue_and_badge_exclude_other_managers(queues, granular, superuser):
    _, _, _, actor, person, _, own = queues
    actor.is_superuser = superuser
    actor.save(update_fields=["is_superuser"])
    if granular:
        activate_granular_permissions()
        grant_operation(person, "annotation.view_operating_reports", "all")
        grant_operation(person, "annotation.comment_operating_reports", "all")
    result = services.operating_issues(actor)
    assert result["count"] == 1
    assert [row["project_id"] for row in result["items"]] == [own.pk]
    assert todo_count(actor)["count"] == 1
    client = http_client(actor)
    response = client.get("/api/v1/annotation-projects/operations/issues")
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert client.get("/api/v1/approvals/todos/count").json()["count"] == 1


def test_explicit_supervision_can_filter_manager_and_does_not_affect_personal_count(queues):
    _, other_person, _, actor, _, other_project, own = queues
    client = http_client(actor)
    base = "/api/v1/annotation-projects/operations/issues"
    all_rows = client.get(base, {"scope": "supervision", "limit": 1}).json()
    assert all_rows["count"] == 2
    assert len(all_rows["items"]) == 1
    selected = client.get(base, {"scope": "supervision", "pm_id": other_person.pk}).json()
    assert selected["count"] == 1
    assert selected["items"][0]["project_id"] == other_project.pk
    assert services.operating_issues(actor)["items"][0]["project_id"] == own.pk
    assert todo_count(actor)["count"] == 1


def test_personal_pm_filter_cannot_expand_to_another_owner(queues):
    _, other_person, _, actor, _, _, _ = queues
    page = services.operating_issues(actor, pm_id=other_person.pk)
    assert page == {"count": 0, "items": []}


def test_regular_manager_cannot_request_supervision(queues):
    pm, _, _, _, _, _, _ = queues
    response = http_client(pm).get(
        "/api/v1/annotation-projects/operations/issues", {"scope": "supervision"}
    )
    assert response.status_code == 403


def test_superuser_without_person_link_has_no_personal_operating_items(queues):
    _, _, _, actor, _, _, _ = queues
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    UserPersonLink.objects.filter(user=actor).delete()
    assert services.operating_issues(actor) == {"count": 0, "items": []}
    assert todo_count(actor)["count"] == 0
