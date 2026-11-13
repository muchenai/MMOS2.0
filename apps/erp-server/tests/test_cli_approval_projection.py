"""Real domain approval variants serialize through the delegated CLI projection."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from tests.test_approval_read_performance import approval_context
from tests.test_attendance231_changes import month_case as _month_case
from tests.test_granular_project_operations import ctx as _ctx
from tests.test_granular_project_operations import submitted

from modules.annotation.tests.conftest import output_fixture as _output_fixture
from modules.annotation.tests.conftest import sync_fixture as _sync_fixture
from modules.annotation.tests.test_monthly_attendance import (
    attendance_fixture as _attendance_fixture,
)
from modules.annotation.tests.test_output_requests import backfill
from modules.annotation.tests.test_output_requests import request_fixture as _request_fixture
from modules.annotation.tests.test_subproject_amendments import authorize, child, submit
from modules.annotation.tests.test_subproject_applications import (
    subproject_fixture as _subproject_fixture,
)
from modules.annotation.tests.test_subproject_reviews import review_fixture as _review_fixture
from modules.approval import services as approvals
from modules.approval.models import ApprovalTask
from modules.assistant.services import command_specs

ctx = _ctx
month_case = _month_case
output_fixture = _output_fixture
sync_fixture = _sync_fixture
attendance_fixture = _attendance_fixture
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


def test_real_late_attendance_projection_preserves_nulls(attendance_fixture):
    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    submission = f.submit()
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_MONTHLY_ATTENDANCE")
    original, projected = project_detail(f.actor, task)
    assert projected["type"] == "PROJECT_MONTHLY_ATTENDANCE"
    request = projected["attendance_request"]
    assert request["id"] == submission["id"]
    assert request["version"] == original["attendance_request"]["version"]
    assert request["reviewer_id"] is None
    assert request["reviewed_at"] is None


def test_real_pm_month_projection(month_case):
    f = month_case
    f.clock[0] = datetime(2026, 11, 4, tzinfo=f.clock[0].tzinfo)
    change = f.confirm(f.submit())
    task = ApprovalTask.objects.get(instance__approval_type="PM_MONTH_ATTENDANCE")
    original, projected = project_detail(f.actor, task)
    assert projected["type"] == "PM_MONTH_ATTENDANCE"
    assert projected["attendance_month_change"]["id"] == change["id"]
    assert (
        projected["attendance_month_change"]["version"]
        == original["attendance_month_change"]["version"]
    )
    assert projected["attendance_month_change"]["reviewed_at"] is None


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
