import pytest
from django.utils import timezone
from tests.test_project_trials import _approved_trial, _record_result

from modules.annotation.models import (
    Project,
    ProjectFlowEvent,
    ProjectOutputConfiguration,
    ProjectTrialResultRevision,
    ProjectWorkItem,
)
from modules.annotation.use_cases.trial_revision7 import sync_trial_review_work
from modules.audit.models import BusinessOperation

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
    ProjectOutputConfiguration.objects.create(
        project=project,
        updated_by_id=int(pm.session["_auth_user_id"]),
        source_status="CONFIGURED",
        logical_source_id="review-source",
        version=1,
        validated_at=timezone.now(),
    )
    return pmo, pm, project, trial


def _historical_review(
    pm, project, trial, *, failure_reason="准确率未达标", responsibility="", material_url=""
):
    """Seed an ungrouped rev7 failure that was already awaiting review before 2.19."""
    Project.objects.filter(pk=project.pk).update(status="RETROSPECTIVE")
    trial.status = "RETROSPECTIVE"
    trial.result = "FAILURE"
    trial.failure_reason = failure_reason
    trial.responsibility = responsibility
    trial.material_url = material_url
    trial.first_result_at = timezone.now()
    trial.version += 1
    trial.save()
    ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=1,
        result=trial.result,
        failure_reason=trial.failure_reason,
        responsibility=responsibility,
        material_url=material_url,
        recorded_by_id=pm.session["_auth_user_id"],
        recorded_at=trial.first_result_at,
    )
    ProjectFlowEvent.objects.create(
        project=project,
        actor_id=pm.session["_auth_user_id"],
        kind="TRIAL_REVIEW",
        source_key=f"trial-review:{trial.pk}",
        payload={"trial_id": trial.pk},
    )
    sync_trial_review_work(trial.pk)


def complete(pm, trial, **fields):
    trial.refresh_from_db()
    return pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete",
        {"version": trial.version, **fields},
        content_type="application/json",
    )


def test_failure_can_be_completed_in_parts_without_ending_project():
    _, pm, project, trial = trial_setup()
    _historical_review(pm, project, trial)
    item = ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW")
    assert item.status == "OPEN"
    assert item.title == "补全试标责任方和复盘链接"
    ProjectOutputConfiguration.objects.filter(project=project).update(source_status="DISABLED")
    result = complete(pm, trial, responsibility="项目交付组")
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "RETROSPECTIVE"
    assert result.json()["failure_reason"] == "准确率未达标"
    audit = BusinessOperation.objects.get(
        action="trial.failure_reviewed", object_type="project_trial", object_id=trial.pk
    )
    assert audit.before["responsibility"] == ""
    assert audit.after["responsibility"] == "项目交付组"
    assert audit.reason == "补填责任方"
    assert trial.result_revisions.get(revision=2).reason == "补全失败复盘（补填责任方）"
    for update in ({"failure_reason": "客户原因"}, {"responsibility": "需求方"}):
        invalid = complete(pm, trial, material_url="https://example.com/review", **update)
        assert invalid.status_code == 422, invalid.content
    assert trial.result_revisions.count() == 2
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


def test_legacy_blank_reason_is_filled_once_without_replacing_registration():
    from modules.annotation.use_cases.operations.trial_costs import _windows

    _, pm, project, trial = trial_setup()
    _historical_review(pm, project, trial, failure_reason="")
    costs = _windows([project.pk])
    original = trial.result_revisions.get()
    assert complete(pm, trial, failure_reason=" ").status_code == 422
    filled = complete(pm, trial, failure_reason="缺少样本")
    assert filled.status_code == 200, filled.content
    assert filled.json()["failure_reason"] == "缺少样本"
    assert complete(pm, trial, failure_reason="修改原因").status_code == 422
    original.refresh_from_db()
    assert original.failure_reason == ""
    assert _windows([project.pk]) == costs
    assert trial.result_revisions.get(revision=2).action == "REVIEWED"


def test_only_missing_responsibility_is_requested_and_retry_repairs_old_title():
    _, pm, project, trial = trial_setup()
    _historical_review(pm, project, trial, material_url="https://example.com/review")
    item = ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW")
    assert item.title == "补全试标责任方"
    ProjectWorkItem.objects.filter(pk=item.pk).update(title="补全试标责任方和复盘链接")
    sync_trial_review_work(trial.pk)
    item.refresh_from_db()
    assert item.title == "补全试标责任方"
    assert item.status == "OPEN"
    assert ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").count() == 1


def test_historical_failure_with_all_material_can_be_completed_without_resubmitting_it():
    _, pm, project, trial = trial_setup()
    _historical_review(
        pm, project, trial, responsibility="需求方", material_url="https://example.com/review"
    )
    response = complete(pm, trial)
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "FAILED"
    project.refresh_from_db()
    assert project.status == "ENDED"
    assert project.ended_on is not None


def test_historical_title_repair_defaults_to_preview_and_only_changes_title():
    from modules.annotation import services

    _, pm, project, trial = trial_setup()
    _historical_review(pm, project, trial, responsibility="交付组")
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


def test_pm_cannot_report_trial_failure():
    _, pm, project, trial = trial_setup()
    response = _record_result(
        pm,
        trial,
        result="FAILURE",
        failure_reason_code="CLIENT_CANCELLED",
        responsibility_code="CLIENT",
    )
    assert response.status_code == 403, response.content
    project.refresh_from_db()
    assert project.status == "TRIAL"


def test_failure_reason_is_required_and_save_does_not_clear_previous_material():
    pmo, pm, project, trial = trial_setup()
    response = _record_result(pmo, trial, result="FAILURE", failure_reason="  ")
    assert response.status_code == 422
    trial.refresh_from_db()
    assert trial.result == ""
    _historical_review(pm, project, trial)
    response = complete(pm, trial, material_url="not a URL")
    assert response.status_code == 422
    trial.refresh_from_db()
    assert trial.failure_reason == "准确率未达标"
    assert trial.material_url == ""


def test_historical_review_replay_does_not_create_another_failure_revision():
    _, pm, project, trial = trial_setup()
    _historical_review(pm, project, trial)
    payload = {
        "version": trial.version,
        "responsibility": "交付组",
        "idempotency_key": "review-command",
    }
    url = f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete"
    response = pm.post(url, payload, content_type="application/json")
    assert response.status_code == 200, response.content
    ProjectOutputConfiguration.objects.filter(project=project).update(source_status="DISABLED")
    response = pm.post(url, payload, content_type="application/json")
    assert response.status_code == 200, response.content
    assert trial.result_revisions.count() == 2
    assert ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").count() == 1


def test_review_work_failure_preserves_result_and_owner_can_repair():
    from unittest.mock import patch

    from django.contrib.auth import get_user_model

    from modules.annotation import services

    _, pm, project, trial = trial_setup()
    _historical_review(pm, project, trial)
    with patch(
        "modules.annotation.use_cases.trial_revision7.sync_trial_review_work",
        side_effect=RuntimeError("work unavailable"),
    ):
        result = complete(pm, trial, responsibility="交付组")
    assert result.status_code == 200, result.content
    trial.refresh_from_db()
    assert trial.responsibility == "交付组"
    assert trial.status == "RETROSPECTIVE"
    event = ProjectFlowEvent.objects.get(project=project, kind="TRIAL_REVIEW")
    assert event.status == "FAILED"
    event.attempts = 3
    event.save(update_fields=["attempts"])
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    repaired = services.retry_trial_review_work(user, trial.pk)
    assert repaired["work_update_status"] == "COMPLETE"
    assert ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW").status == "OPEN"
