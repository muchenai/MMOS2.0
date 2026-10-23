from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from tests.test_acceptance_v2 import BASE, action, post, setup_v2

from modules.annotation.models import AcceptanceBatch, Project

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def ready():
    pmo, pm, project, row, payload = setup_v2()
    Project.objects.filter(pk=project.pk).update(flow_revision=7)
    project.refresh_from_db()
    return pmo, pm, project, row, payload


@pytest.mark.parametrize("state", ["OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED"])
def test_submit_from_each_business_state_enters_operating_then_review_preserves_pause(state):
    pmo, pm, project, _, payload = ready()
    Project.objects.filter(pk=project.pk).update(status=state)
    options = pm.get(BASE + "/project-options", {"search": project.project_code})
    assert options.json()["count"] == 1
    assert pm.get(f"/api/v1/annotation-projects/projects/{project.pk}").json()[
        "can_create_acceptance"
    ]
    created = post(pm, BASE, {**payload, "idempotency_key": state})
    assert created.status_code == 200, created.content
    submitted = action(pm, created.json(), "submit")
    assert submitted.status_code == 200, submitted.content
    project.refresh_from_db()
    assert project.status == "OPERATING"
    Project.objects.filter(pk=project.pk).update(status="PAUSED")
    approved = action(pmo, submitted.json(), "review", approve=True)
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == "ACCEPTED"
    project.refresh_from_db()
    assert project.status == "PAUSED"


def test_final_approval_closes_immediately_and_old_pending_can_return_resubmit_and_approve():
    pmo, pm, project, stage, payload = ready()
    stage = action(pm, stage, "submit").json()
    final = post(pm, BASE, {**payload, "is_final": True, "idempotency_key": "final"}).json()
    final = action(pm, final, "submit").json()
    with patch(
        "modules.annotation.use_cases.acceptance_group_handoff.materialize_group_handoff",
        side_effect=RuntimeError,
    ):
        approved = action(pmo, final, "review", approve=True)
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == "ACCEPTED"
    assert approved.json()["effective_at"] is not None
    project.refresh_from_db()
    assert project.status == "CLOSED" and project.ended_on
    assert post(pm, BASE, {**payload, "idempotency_key": "after-closed"}).status_code == 409
    returned = action(pmo, stage, "review", approve=False, reason="补充依据")
    assert returned.status_code == 200, returned.content
    resubmitted = action(pm, returned.json(), "submit")
    assert resubmitted.status_code == 200, resubmitted.content
    assert action(pmo, resubmitted.json(), "review", approve=True).status_code == 200
    from modules.annotation.use_cases.billing_closure import sync_project_billing_closure

    sync_project_billing_closure(
        get_user_model().objects.get(pk=pmo.session["_auth_user_id"]), project.pk
    )
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert AcceptanceBatch.objects.get(pk=final["acceptance_id"]).status == "ACCEPTED"


def test_only_actual_pm_can_create_or_submit_and_closed_unsent_draft_is_blocked():
    pmo, pm, project, row, payload = ready()
    assert not pmo.get(f"/api/v1/annotation-projects/projects/{project.pk}").json()[
        "can_create_acceptance"
    ]
    assert not pmo.get(
        f"/api/v1/annotation-projects/projects/{project.pk}/settlement-summary"
    ).json()["can_create_acceptance"]
    assert post(pmo, BASE, {**payload, "idempotency_key": "pmo-on-behalf"}).status_code == 403
    assert action(pmo, row, "submit").status_code == 403
    Project.objects.filter(pk=project.pk).update(status="CLOSED")
    assert action(pm, row, "submit").status_code == 409


def test_approval_storage_failure_rolls_back_final_closure_and_preserves_pending_task():
    from django.db import DatabaseError

    from modules.approval.models import ApprovalTask

    pmo, pm, project, _, payload = ready()
    final = post(
        pm, BASE, {**payload, "is_final": True, "idempotency_key": "final-rollback"}
    ).json()
    final = action(pm, final, "submit").json()
    Project.objects.filter(pk=project.pk).update(status="PAUSED")
    with (
        patch(
            "modules.annotation.use_cases.acceptance_groups.record_business_review",
            side_effect=DatabaseError,
        ),
        pytest.raises(DatabaseError),
    ):
        action(pmo, final, "review", approve=True)
    row = AcceptanceBatch.objects.get(pk=final["acceptance_id"])
    project.refresh_from_db()
    assert project.status == "PAUSED" and project.ended_on is None
    assert row.status == "SUBMITTED" and row.approved_at is None and row.effective_at is None
    assert ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_ACCEPTANCE",
        instance__object_id=str(row.pk),
        status="PENDING",
    ).exists()
