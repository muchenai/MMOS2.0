from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from tests.test_project_trials import _approved_trial, _record_result

from modules.annotation.models import ProjectStatusHistory, ProjectTrialResultRevision
from modules.annotation.services import record_trial_result
from modules.audit.models import BusinessOperation

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def trial_auth(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


FAILURE = {
    "result": "FAILURE",
    "failure_reason": "准确率未达标",
    "retrospective_content": "补充样本校准和交叉复核",
    "material_url": "https://example.test/review",
}


@pytest.mark.parametrize(
    "fields",
    [
        {"result": "FAILURE"},
        {"result": "FAILURE", "failure_reason": "原因"},
        {**FAILURE, "failure_reason": " \n "},
        {**FAILURE, "retrospective_content": " \n "},
        {**FAILURE, "material_url": "file:///private/review"},
    ],
)
def test_failure_without_valid_review_leaves_trial_and_project_unchanged(fields):
    _pmo, pm, project, trial = _approved_trial()
    before_history = ProjectStatusHistory.objects.filter(project=project).count()
    response = _record_result(pm, trial, **fields)
    assert response.status_code == 422, response.content
    trial.refresh_from_db()
    project.refresh_from_db()
    assert (trial.status, trial.result, trial.version) == ("IN_PROGRESS", "", 1)
    assert trial.retrospective_completed_at is None
    assert project.status == "TRIAL"
    assert not ProjectTrialResultRevision.objects.filter(trial=trial).exists()
    assert ProjectStatusHistory.objects.filter(project=project).count() == before_history


@pytest.mark.parametrize("actor_role", ["PM", "PMO"])
def test_failure_with_review_is_one_request_and_ends_project(actor_role):
    pmo, pm, project, trial = _approved_trial()
    response = _record_result(pm if actor_role == "PM" else pmo, trial, **FAILURE)
    assert response.status_code == 200, response.content
    result = response.json()
    assert (result["result"], result["status"], result["project_status"]) == (
        "FAILURE",
        "FAILED",
        "ENDED",
    )
    assert result["failure_reason"] == FAILURE["failure_reason"]
    assert result["retrospective_content"] == FAILURE["retrospective_content"]
    assert result["retrospective_completed_at"] is not None
    assert result["can_complete_retrospective"] is False
    assert result["can_record_failure"] is False
    assert ProjectTrialResultRevision.objects.filter(trial=trial).count() == 1
    assert list(
        ProjectStatusHistory.objects.filter(project=project)
        .order_by("history_id")
        .values_list("to_status", flat=True)
    ) == ["TRIAL", "RETROSPECTIVE", "ENDED"]
    assert BusinessOperation.objects.filter(
        object_type="project_trial", object_id=str(trial.pk), action="trial.retrospective_completed"
    ).exists()
    trial.refresh_from_db()
    repeated = _record_result(pm, trial, **FAILURE)
    assert repeated.status_code == 409
    assert ProjectTrialResultRevision.objects.filter(trial=trial).count() == 1


def test_failure_review_and_result_rollback_together_when_end_transition_fails():
    _pmo, pm, project, trial = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    from modules.annotation.use_cases import trials

    transition = trials._transition_project
    before_audits = BusinessOperation.objects.count()
    before_histories = ProjectStatusHistory.objects.count()

    def fail_end(actor, project, status, **kwargs):
        if status == "ENDED":
            raise RuntimeError("end failed")
        return transition(actor, project, status, **kwargs)

    with (
        patch.object(trials, "_transition_project", side_effect=fail_end),
        pytest.raises(RuntimeError, match="end failed"),
        transaction.atomic(),
    ):
        record_trial_result(actor, trial.pk, {"version": trial.version, **FAILURE})
    trial.refresh_from_db()
    project.refresh_from_db()
    assert (trial.status, trial.result, trial.retrospective_content) == ("IN_PROGRESS", "", "")
    assert trial.retrospective_completed_at is None
    assert project.status == "TRIAL"
    assert not ProjectTrialResultRevision.objects.filter(trial=trial).exists()
    assert BusinessOperation.objects.count() == before_audits
    assert ProjectStatusHistory.objects.count() == before_histories
