from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from tests.test_acceptance_v2 import BASE, action, post
from tests.test_rev7_acceptance import configure, ready  # noqa: F401

from modules.annotation.models import Project, ProjectWorkItem
from modules.annotation.use_cases.project_reminders import (
    schedule_project_inactivity_reminders,
    schedule_project_monthly_maintenance,
)
from modules.annotation.use_cases.project_work_items import project_work_items

pytestmark = pytest.mark.django_db


def test_final_acceptance_retires_execution_reminders():
    pmo, pm, project, _, payload = ready()
    now = datetime(2026, 10, 9, 10, tzinfo=ZoneInfo("Asia/Shanghai"))
    Project.objects.filter(pk=project.pk).update(first_started_at=now - timedelta(days=9))
    schedule_project_monthly_maintenance(now=now)
    schedule_project_inactivity_reminders(now=now)
    assert ProjectWorkItem.objects.filter(project=project, status="OPEN").count() == 2
    final = post(
        pm, BASE, {**payload, "is_final": True, "idempotency_key": "final-reminders"}
    ).json()
    final = action(pm, final, "submit").json()
    approved = action(pmo, final, "review", approve=True)
    assert approved.status_code == 200, approved.content
    project.refresh_from_db()
    assert project.status == "CLOSED"
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    items = project_work_items(actor)["items"]
    open_reminders = [
        item
        for item in items
        if item["kind"] in {"MONTHLY_MAINTENANCE", "OUTPUT_INACTIVITY"} and item["status"] == "OPEN"
    ]
    assert not open_reminders, open_reminders


@pytest.mark.parametrize("state", ["WAITING_START", "STAGE_DELIVERED", "FINAL_DELIVERED"])
def test_new_execution_states_survive_server_stage_filter(state):
    from modules.annotation.use_cases.overview import project_overview
    from modules.annotation.use_cases.projects import projects

    _, pm, project, _, _ = ready()
    Project.objects.filter(pk=project.pk).update(status=state)
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    overview = project_overview(actor, stage="OPERATING")
    filtered = projects(actor, stage="OPERATING")
    assert overview["count"] == 1 and filtered["count"] == 1, (overview["count"], filtered["count"])


def test_rev7_pending_signing_is_not_reported_as_unknown_history():
    from tests.test_rev7_startup import waiting_project

    from modules.annotation.use_cases.project_read_authorization import ProjectReadAuthorization
    from modules.annotation.use_cases.project_signing import project_signing_summaries

    _, manager, project = waiting_project(signing=True)
    result = project_signing_summaries(
        manager, [project], authorization=ProjectReadAuthorization(manager)
    )
    assert result[project.pk]["state"] == "PENDING", result[project.pk]
