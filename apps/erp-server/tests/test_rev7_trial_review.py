import pytest
from tests.test_project_trials import _approved_trial, _record_result

from modules.annotation.models import Project, ProjectWorkItem

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def trial_setup():
    pmo, pm, project, trial = _approved_trial(commercial_workflow_version=2)
    Project.objects.filter(pk=project.pk).update(flow_revision=7)
    return pmo, pm, project, trial


def complete(pm, trial, **fields):
    trial.refresh_from_db()
    return pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete",
        {"version": trial.version, **fields},
        content_type="application/json",
    )


def test_failure_can_be_completed_in_parts_without_ending_project():
    _, pm, project, trial = trial_setup()
    result = _record_result(pm, trial, result="FAILURE", failure_reason="准确率未达标")
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "RETROSPECTIVE"
    item = ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW")
    assert item.status == "OPEN"
    result = complete(pm, trial, responsibility="项目交付组")
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "RETROSPECTIVE"
    assert result.json()["failure_reason"] == "准确率未达标"
    result = complete(pm, trial, material_url="https://example.com/review")
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "FAILED"
    assert result.json()["responsibility"] == "项目交付组"
    item.refresh_from_db()
    project.refresh_from_db()
    assert item.status == "DONE"
    assert ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").count() == 1
    assert project.status == "TRIAL_FAILED"
    assert project.ended_on is None


def test_all_failure_material_can_be_submitted_at_once():
    _, pm, project, trial = trial_setup()
    response = _record_result(
        pm,
        trial,
        result="FAILURE",
        failure_reason="范围不符合",
        responsibility="需求方",
        material_url="https://example.com/review",
    )
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "FAILED"
    project.refresh_from_db()
    assert project.status == "TRIAL_FAILED"
    assert project.ended_on is None


def test_pmo_cannot_report_another_pms_trial_failure():
    pmo, _, project, trial = trial_setup()
    response = _record_result(
        pmo, trial, result="FAILURE", failure_reason="失败", retrospective_content="旧表单内容"
    )
    assert response.status_code == 403, response.content
    project.refresh_from_db()
    assert project.status == "TRIAL"


def test_failure_reason_is_required_and_save_does_not_clear_previous_material():
    _, pm, _, trial = trial_setup()
    response = _record_result(pm, trial, result="FAILURE", failure_reason="  ")
    assert response.status_code == 422
    trial.refresh_from_db()
    assert trial.result == ""
    response = _record_result(pm, trial, result="FAILURE", failure_reason="失败")
    assert response.status_code == 200
    response = complete(pm, trial, material_url="not a URL")
    assert response.status_code == 422
    trial.refresh_from_db()
    assert trial.failure_reason == "失败"
    assert trial.material_url == ""


def test_result_request_replay_does_not_create_another_failure_revision():
    _, pm, project, trial = trial_setup()
    response = _record_result(
        pm, trial, result="FAILURE", failure_reason="失败", idempotency_key="failure-command"
    )
    assert response.status_code == 200, response.content
    response = _record_result(
        pm, trial, result="FAILURE", failure_reason="失败", idempotency_key="failure-command"
    )
    assert response.status_code == 200, response.content
    assert trial.result_revisions.count() == 1
    assert ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").count() == 1


def test_review_work_failure_preserves_result_and_owner_can_repair():
    from unittest.mock import patch

    from django.contrib.auth import get_user_model

    from modules.annotation import services
    from modules.annotation.models import ProjectFlowEvent

    _, pm, project, trial = trial_setup()
    with patch(
        "modules.annotation.use_cases.trial_revision7.sync_trial_review_work",
        side_effect=RuntimeError("work unavailable"),
    ):
        result = _record_result(pm, trial, result="FAILURE", failure_reason="失败")
    assert result.status_code == 200, result.content
    trial.refresh_from_db()
    assert trial.failure_reason == "失败"
    assert trial.status == "RETROSPECTIVE"
    event = ProjectFlowEvent.objects.get(project=project, kind="TRIAL_REVIEW")
    assert event.status == "FAILED"
    event.attempts = 3
    event.save(update_fields=["attempts"])
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    repaired = services.retry_trial_review_work(user, trial.pk)
    assert repaired["work_update_status"] == "COMPLETE"
    assert ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW").status == "OPEN"
