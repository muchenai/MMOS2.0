import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.annotation import services
from modules.annotation.use_cases.operations import work_items
from modules.approval.services import todo_count
from modules.iam.services import read_scope
from modules.iam.use_cases import project_authorization
from test_operating_todo_ownership import queues as owner_queues
from test_operating_todo_ownership import setup as owner_setup

queues = owner_queues
setup = owner_setup

pytestmark = pytest.mark.django_db


def test_badge_without_request_middleware_reuses_permissions_across_its_five_sources(queues):
    actor = queues[3]
    with read_scope(), CaptureQueriesContext(connection) as scoped:
        expected = todo_count(actor)
    with CaptureQueriesContext(connection) as standalone:
        assert todo_count(actor) == expected == {"count": 1}
    assert len(standalone) <= len(scoped)


def test_badge_reuses_one_fresh_permission_context(queues, mocker):
    actor = queues[3]
    context = mocker.spy(project_authorization, "evaluation_context")
    assert todo_count(actor)["count"] == 1
    assert context.call_count == 1
    context.reset_mock()
    assert todo_count(actor)["count"] == 1
    assert context.call_count == 1


def test_operating_count_does_not_build_week_or_item_projections(queues, mocker):
    actor = queues[3]
    weeks = mocker.spy(work_items, "project_week_scopes")
    projection = mocker.spy(work_items, "issue_result")
    assert services.operating_issue_count(actor) == 1
    assert weeks.call_count == 0
    assert projection.call_count == 0


def test_next_badge_call_observes_owner_change(queues):
    actor, project = queues[3], queues[6]
    assert todo_count(actor)["count"] == 1
    project.pm = queues[1]
    project.save(update_fields=["pm"])
    assert todo_count(actor)["count"] == 0
