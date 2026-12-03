"""Real domain approval variants serialize through the delegated CLI projection."""

from datetime import datetime
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.http import Http404
from tests.granular_helpers import create_ready_actor
from tests.test_approval_read_performance import approval_context
from tests.test_attendance231_changes import month_case as _month_case
from tests.test_granular_project_operations import ctx as _ctx
from tests.test_granular_project_operations import submitted

from modules.annotation.tests.conftest import output_fixture as _output_fixture
from modules.annotation.tests.conftest import sync_fixture as _sync_fixture
from modules.annotation.tests.test_output_requests import backfill
from modules.annotation.tests.test_output_requests import request_fixture as _request_fixture
from modules.annotation.tests.test_subproject_amendments import authorize, child, submit
from modules.annotation.tests.test_subproject_applications import (
    subproject_fixture as _subproject_fixture,
)
from modules.annotation.tests.test_subproject_reviews import review_fixture as _review_fixture
from modules.approval import services as approvals
from modules.approval.models import ApprovalAction, ApprovalInstance, ApprovalTask
from modules.assistant.services import command_specs
from test_operating_weekly_reports import http_client

ctx = _ctx
month_case = _month_case
output_fixture = _output_fixture
sync_fixture = _sync_fixture
request_fixture = _request_fixture
subproject_fixture = _subproject_fixture
review_fixture = _review_fixture
pytestmark = pytest.mark.django_db


def project_detail(actor, task):
    original = approvals.todo_detail(actor, task.pk)
    projected = (
        command_specs()["approval.get"]
        .output_schema.model_validate(original)
        .model_dump(mode="json")
    )
    assert projected["id"] == task.pk
    assert projected["type"] == original["type"]
    assert projected["status"] == original["status"]
    assert projected["effective_actions"] == []
    return original, projected


@pytest.mark.parametrize(
    "index,kind,key",
    [(0, "PROJECT_QUOTATION", "quotation"), (1, "PROJECT_ACCEPTANCE", "acceptance")],
)
def test_real_quotation_and_acceptance_projection(settings, index, kind, key):
    actor, _, _, tasks = approval_context(settings, True)
    original, projected = project_detail(actor, tasks[index])
    assert projected["type"] == kind
    assert projected[key]["version"] == original[key]["version"]
    id_key = "quote_id" if index == 0 else "acceptance_id"
    assert projected[key][id_key] == original[key][id_key]


def test_real_initiation_projection(ctx):
    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    task = submitted(ctx)
    original, projected = project_detail(ctx.actor, task)
    assert projected["type"] == "PROJECT_INITIATION"
    assert projected["application"]["id"] == ctx.application.pk
    assert projected["application"]["version"] == original["application"]["version"]


def test_real_pm_month_projection(month_case):
    f = month_case
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    change = f.confirm(f.submit())
    task = ApprovalTask.objects.get(instance__approval_type="PM_MONTH_ATTENDANCE")
    original, projected = project_detail(f.actor, task)
    assert projected["type"] == "PM_MONTH_ATTENDANCE"
    assert projected["attendance_month_change_id"] == change["id"]
    detail = projected["attendance_month_change"]
    assert detail["id"] == change["id"]
    assert detail["version"] == original["attendance_month_change"]["version"]
    assert detail["late"] is True
    assert detail["reviewed_at"] is None
    assert "rows" not in detail
    assert "source_url" not in detail


def test_retired_task_ids_cannot_handle_a_pm_month_with_the_same_object_id(month_case, settings):
    f = month_case
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    change = f.confirm(f.submit())
    live = approvals.current_business_task(
        approval_type="PM_MONTH_ATTENDANCE", object_id=change["id"]
    )
    reviewer, _ = create_ready_actor(settings, suffix="retired-task-reviewer")
    reviewer.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="review_monthly_attendance"
        )
    )
    legacy = ApprovalInstance.objects.create(
        approval_type="PROJECT_MONTHLY_ATTENDANCE",
        object_type="monthly_attendance_submission",
        object_id=change["id"],
        status="PENDING",
        current_round=2,
    )
    handled = ApprovalTask.objects.create(
        instance=legacy, round=1, initiator=f.actor, handled_by=reviewer, status="RETURN"
    )
    action = ApprovalAction.objects.create(
        instance=legacy, round=1, actor=reviewer, status="RETURN", decision="RETURN"
    )
    pending = ApprovalTask.objects.create(
        instance=legacy, round=2, initiator=f.actor, status="PENDING"
    )
    with pytest.raises(ValueError, match="Unsupported fixed approval type"):
        approvals.open_business_task(
            approval_type=legacy.approval_type,
            object_type=legacy.object_type,
            object_id=legacy.object_id,
            initiator_id=f.actor.pk,
            round=3,
            snapshot={},
        )

    assert [item["id"] for item in approvals.todos(f.actor, tab="INITIATED")["items"]] == [live.pk]
    assert [item["id"] for item in approvals.todos(reviewer)["items"]] == [live.pk]
    assert approvals.todos(reviewer, tab="HANDLED")["count"] == 0
    assert approvals.todo_count(reviewer)["count"] == 1
    inbox = approvals.pending_inbox(reviewer)
    assert [item["key"] for item in inbox["items"]] == [f"APPROVAL:{live.pk}"]
    client = http_client(reviewer)
    url = "/api/v1/approvals/todos"
    decision = {
        "version": change["version"],
        "decision": "RETURN",
        "reason": "请核对",
        "idempotency_key": str(uuid4()),
    }
    for task in (handled, pending):
        with pytest.raises(Http404):
            approvals.cli_read(reviewer, "approval.get", {"id": task.pk})
        assert client.get(f"{url}/{task.pk}").status_code == 404
        response = client.post(f"{url}/{task.pk}/review", decision, content_type="application/json")
        assert response.status_code == 404

    detail = client.get(f"{url}/{live.pk}").json()
    assert detail["attendance_month_change"]["id"] == change["id"]
    assert detail["can_review"]
    assert "attendance_request" not in detail
    assert "attendance_submission_id" not in detail
    review_url = f"{url}/{live.pk}/review"
    invalid = client.post(
        review_url, {**decision, "period_start": "2026-10-01"}, content_type="application/json"
    )
    assert invalid.status_code == 422
    result = client.post(review_url, decision, content_type="application/json")
    assert result.status_code == 200 and result.json()["status"] == "REJECTED"
    assert set(legacy.tasks.values_list("pk", "status")) == {
        (handled.pk, "RETURN"),
        (pending.pk, "PENDING"),
    }
    assert list(legacy.actions.values_list("pk", "decision")) == [(action.pk, "RETURN")]


def test_real_output_backfill_projection(request_fixture, settings):
    from modules.iam.models import User

    job = backfill(request_fixture)
    actor = User.objects.create_user(username="cli-output-reviewer", is_superuser=True)
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_OUTPUT_BACKFILL")
    original, projected = project_detail(actor, task)
    assert projected["type"] == "PROJECT_OUTPUT_BACKFILL"
    assert projected["output_request"]["id"] == job["id"]
    assert projected["output_request"]["version"] == original["output_request"]["version"]
    assert projected["output_request"]["finished_at"] is None


def test_real_subproject_quotation_amendment_projection(review_fixture):
    f = review_fixture
    project, quote, _ = child(f)
    authorize(
        f.creator,
        f.person,
        "view_project",
        "view_quotation",
        "request_quotation_amendment",
        "review_quotation_amendment",
    )
    amendment, _ = submit(f.creator, project, quote)
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION_AMENDMENT")
    original, projected = project_detail(f.reviewer, task)
    assert projected["type"] == "PROJECT_QUOTATION_AMENDMENT"
    assert projected["amendment"]["id"] == amendment["id"]
    assert projected["amendment"]["version"] == original["amendment"]["version"]
    assert projected["amendment"]["quote_id"] == quote.pk
