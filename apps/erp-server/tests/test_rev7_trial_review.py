import pytest
from tests.test_project_trials import _approved_trial, _record_result

from modules.annotation.models import Project, ProjectWorkItem

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity_settings(settings, monkeypatch):
    # 复现字典切换前的历史申请及未完结复盘，验证旧单仍可续办。
    monkeypatch.setattr("modules.annotation.use_cases.trials.current_failure_flow", lambda: "")
    monkeypatch.setattr(
        "modules.annotation.use_cases.trial_revision7.current_failure_flow", lambda: ""
    )
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def trial_setup():
    from django.utils import timezone

    from modules.annotation.models import ProjectOutputConfiguration

    pmo, pm, project, trial = _approved_trial(commercial_workflow_version=2)
    Project.objects.filter(pk=project.pk).update(flow_revision=7)
    ProjectOutputConfiguration.objects.create(
        project=project,
        updated_by_id=int(pm.session["_auth_user_id"]),
        source_status="CONFIGURED",
        logical_source_id="review-source",
        version=1,
        validated_at=timezone.now(),
    )
    return pmo, pm, project, trial


def complete(pm, trial, **fields):
    trial.refresh_from_db()
    return pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete",
        {"version": trial.version, **fields},
        content_type="application/json",
    )


def test_failure_can_be_completed_in_parts_without_ending_project():
    from modules.annotation.models import ProjectOutputConfiguration

    _, pm, project, trial = trial_setup()
    result = _record_result(pm, trial, result="FAILURE", failure_reason="准确率未达标")
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "RETROSPECTIVE"
    item = ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW")
    assert item.status == "OPEN"
    assert item.title == "补全试标责任方和复盘链接"
    ProjectOutputConfiguration.objects.filter(project=project).update(source_status="DISABLED")
    result = complete(pm, trial, responsibility="项目交付组")
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "RETROSPECTIVE"
    assert result.json()["failure_reason"] == "准确率未达标"
    item.refresh_from_db()
    assert item.title == "补全试标复盘链接"
    result = complete(pm, trial, material_url="https://example.com/review")
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "FAILED"
    assert result.json()["responsibility"] == "项目交付组"
    item.refresh_from_db()
    project.refresh_from_db()
    assert item.status == "DONE"
    assert item.title == "试标复盘资料已补齐"
    assert ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").count() == 1
    assert project.status == "ENDED"
    assert project.ended_on is not None


def test_only_missing_responsibility_is_requested_and_retry_repairs_old_title():
    from modules.annotation.use_cases.trial_revision7 import sync_trial_review_work

    _, pm, project, trial = trial_setup()
    response = _record_result(
        pm,
        trial,
        result="FAILURE",
        failure_reason="失败",
        material_url="https://example.com/review",
    )
    assert response.status_code == 200
    item = ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW")
    assert item.title == "补全试标责任方"
    ProjectWorkItem.objects.filter(pk=item.pk).update(title="补全试标责任方和复盘链接")
    sync_trial_review_work(trial.pk)
    item.refresh_from_db()
    assert item.title == "补全试标责任方"
    assert item.status == "OPEN"
    assert ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").count() == 1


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
    assert response.json()["status"] == "RETROSPECTIVE"
    project.refresh_from_db()
    assert project.status == "RETROSPECTIVE"
    assert project.ended_on is None


def test_historical_title_repair_defaults_to_preview_and_only_changes_title():
    from modules.annotation import services

    _, pm, project, trial = trial_setup()
    response = _record_result(
        pm, trial, result="FAILURE", failure_reason="失败", responsibility="交付组"
    )
    assert response.status_code == 200
    item = ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW")
    ProjectWorkItem.objects.filter(pk=item.pk).update(title="补全试标责任方和复盘链接")
    before = ProjectWorkItem.objects.filter(pk=item.pk).values().get()
    preview = services.reconcile_trial_review_titles()
    assert preview == [
        {
            "work_item_id": item.pk,
            "trial_id": trial.pk,
            "before": before["title"],
            "after": "补全试标复盘链接",
        }
    ]
    assert ProjectWorkItem.objects.filter(pk=item.pk).values().get() == before
    assert services.reconcile_trial_review_titles(apply=True) == preview
    after = ProjectWorkItem.objects.filter(pk=item.pk).values().get()
    assert after == {**before, "title": "补全试标复盘链接"}
    assert services.reconcile_trial_review_titles(apply=True) == []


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
    from modules.annotation.models import ProjectOutputConfiguration

    _, pm, project, trial = trial_setup()
    response = _record_result(
        pm, trial, result="FAILURE", failure_reason="失败", idempotency_key="failure-command"
    )
    assert response.status_code == 200, response.content
    ProjectOutputConfiguration.objects.filter(project=project).update(source_status="DISABLED")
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
