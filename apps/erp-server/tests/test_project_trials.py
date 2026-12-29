from datetime import UTC, datetime, timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from tests.test_project_review import _actor, _submitted_application

from modules.annotation.models import Project, ProjectStatusHistory, ProjectTrial
from modules.hr.models import Person

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _approved_trial(*, commercial_workflow_version=1):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from tests.granular_helpers import bind_project_pmo, link_ready_person

    pmo, pm, application_id, submitted = _submitted_application()
    approved = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert approved.status_code == 200, approved.content
    pm_user_id = int(pm.session.get("_auth_user_id"))
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="change_project"
    )
    permission.user_set.add(pm_user_id)
    project = Project.objects.get(pk=approved.json()["project_id"])
    project.commercial_workflow_version = commercial_workflow_version
    project.save(update_fields=["commercial_workflow_version"])
    reviewer = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    person = link_ready_person(
        reviewer, suffix="review-pmo", tenant_key="review-tenant", app_id="review-test"
    )
    bind_project_pmo(person)
    return pmo, pm, project, ProjectTrial.objects.get(project=project)


def _record_result(client, trial, **overrides):
    payload = {"version": trial.version, "result": "SUCCESS", **overrides}
    return client.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/result",
        payload,
        content_type="application/json",
    )


def _legacy_failure(client, project, trial):
    """Prepare a historical pending review without invoking the new failure command."""
    from modules.annotation.models import ProjectTrialResultRevision

    trial.result = "FAILURE"
    trial.status = "RETROSPECTIVE"
    trial.failure_reason = "失败原因"
    trial.lessons_learned = "经验总结"
    trial.improvement_actions = "改进措施"
    trial.retrospective_content = "经验总结：经验总结\n改进措施：改进措施"
    trial.first_result_at = timezone.now()
    trial.version += 1
    trial.save()
    ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=1,
        result="FAILURE",
        failure_reason=trial.failure_reason,
        lessons_learned=trial.lessons_learned,
        improvement_actions=trial.improvement_actions,
        recorded_by_id=client.session["_auth_user_id"],
        recorded_at=trial.first_result_at,
    )
    project.status = "RETROSPECTIVE"
    project.version += 1
    project.save()
    ProjectStatusHistory.objects.create(
        project=project,
        from_status="TRIAL",
        to_status="RETROSPECTIVE",
        changed_by_id=client.session["_auth_user_id"],
        reason="历史失败登记",
    )
    return client.get(f"/api/v1/annotation-projects/projects/{project.pk}/trial")


def test_legacy_trial_failure_retrospective_can_still_be_submitted():
    _pmo, pm, project, trial = _approved_trial()
    failed = _legacy_failure(pm, project, trial)
    assert failed.status_code == 200, failed.content
    assert failed.json()["project_status"] == "RETROSPECTIVE"
    assert failed.json()["can_complete_retrospective"] is True

    listed = pm.get("/api/v1/annotation-projects/trials").json()["items"][0]
    assert listed["project_status"] == "RETROSPECTIVE"
    assert listed["version"] == failed.json()["version"]
    assert listed["can_complete_retrospective"] is True

    invalid = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete",
        {
            "version": failed.json()["version"],
            "failure_reason": " ",
            "retrospective_content": "复盘",
        },
        content_type="application/json",
    )
    assert invalid.status_code == 422
    bad_url = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete",
        {
            "version": failed.json()["version"],
            "failure_reason": "样本问题",
            "retrospective_content": "增加预检",
            "material_url": "file:///private/report",
        },
        content_type="application/json",
    )
    assert bad_url.status_code == 422
    project.refresh_from_db()
    assert project.status == "RETROSPECTIVE"
    completed = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete",
        {
            "version": failed.json()["version"],
            "failure_reason": "样本问题",
            "retrospective_content": "增加试标样本预检",
            "material_url": "https://example.test/review",
        },
        content_type="application/json",
    )
    assert completed.status_code == 200, completed.content
    assert completed.json()["project_status"] == "ENDED"
    assert completed.json()["retrospective_content"] == "增加试标样本预检"
    project.refresh_from_db()
    assert project.status == "ENDED"
    assert project.ended_on is not None
    assert pm.get("/api/v1/annotation-projects/trials").json()["count"] == 1
    repeated = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete",
        {
            "version": failed.json()["version"],
            "failure_reason": "样本问题",
            "retrospective_content": "增加预检",
        },
        content_type="application/json",
    )
    assert repeated.status_code == 409


def test_trial_success_enters_quoting_list():
    pmo, pm, project, trial = _approved_trial()
    succeeded = _record_result(pmo, trial)
    assert succeeded.status_code == 200, succeeded.content
    assert succeeded.json()["project_status"] == "WAITING_QUOTE"
    quoting = pm.get("/api/v1/annotation-projects/projects?status=WAITING_QUOTE")
    assert quoting.status_code == 200
    assert [row["project_id"] for row in quoting.json()["items"]] == [project.pk]


def test_trial_list_excludes_orphans_and_obeys_project_scope():
    pmo, pm, project, trial = _approved_trial()
    ProjectTrial.objects.create(project=None)
    outsider = _actor("TRIAL-LIST-OUT", permissions=("annotation.view_project",))

    for client in (pmo, pm):
        response = client.get("/api/v1/annotation-projects/trials?offset=0&limit=1")
        assert response.status_code == 200, response.content
        body = response.json()
        assert body["count"] == 1
        assert len(body["items"]) == 1
        item = body["items"][0]
        assert item["trial_id"] == trial.pk
        assert item["project_id"] == project.pk
        assert item["project_code"] == project.project_code
        assert item["project_name"] == project.project_name
        assert item["status"] == trial.status
        assert item["result"] == trial.result
        assert abs(datetime.fromisoformat(item["started_at"]) - trial.started_at) < timedelta(
            milliseconds=1
        )
        assert abs(datetime.fromisoformat(item["updated_at"]) - trial.updated_at) < timedelta(
            milliseconds=1
        )

    outside = outsider.get("/api/v1/annotation-projects/trials")
    assert outside.status_code == 200, outside.content
    assert outside.json() == {"count": 0, "items": []}


def test_trial_list_count_is_filtered_before_pagination():
    _pmo, pm, _project, _trial = _approved_trial()
    ProjectTrial.objects.create(project=None)

    response = pm.get("/api/v1/annotation-projects/trials?offset=1&limit=1")

    assert response.status_code == 200, response.content
    assert response.json() == {"count": 1, "items": []}


def test_trial_list_pmo_sees_all_projects_while_pm_sees_only_own():
    pmo, pm, project, trial = _approved_trial()
    other_project = Project.objects.create(
        project_code="TRIAL-OTHER",
        project_name="其他 PM 项目",
        customer=project.customer,
        requirement=project.requirement,
        purpose="试标列表权限测试",
        pm=Person.objects.create(employee_no="TRIAL-OTHER-PM", name="其他 PM"),
        is_legacy=False,
    )
    other_trial = ProjectTrial.objects.create(project=other_project)

    pmo_first = pmo.get("/api/v1/annotation-projects/trials?offset=0&limit=1")
    pmo_second = pmo.get("/api/v1/annotation-projects/trials?offset=1&limit=1")
    pm_response = pm.get("/api/v1/annotation-projects/trials")

    assert pmo_first.status_code == 200, pmo_first.content
    assert pmo_first.json()["count"] == 2
    assert [item["trial_id"] for item in pmo_first.json()["items"]] == [other_trial.pk]
    assert pmo_second.status_code == 200, pmo_second.content
    assert pmo_second.json()["count"] == 2
    assert [item["trial_id"] for item in pmo_second.json()["items"]] == [trial.pk]
    assert pm_response.status_code == 200, pm_response.content
    assert pm_response.json()["count"] == 1
    assert [item["trial_id"] for item in pm_response.json()["items"]] == [trial.pk]


def test_trial_detail_obeys_project_scope_and_exposes_no_manual_time_actions():
    _pmo, pm, project, trial = _approved_trial()
    outsider = _actor("TRIAL-OUT", permissions=("annotation.view_project",))

    visible = pm.get(f"/api/v1/annotation-projects/projects/{project.pk}/trial")

    assert visible.status_code == 200, visible.content
    assert visible.json()["trial_id"] == trial.pk
    assert visible.json()["project_code"] == project.project_code
    assert visible.json()["project_name"] == project.project_name
    assert visible.json()["status"] == "IN_PROGRESS"
    assert visible.json()["result"] == ""
    assert visible.json()["first_result_at"] is None
    assert (
        outsider.get(f"/api/v1/annotation-projects/projects/{project.pk}/trial").status_code == 404
    )


def test_success_result_uses_server_time_and_enters_quoting():
    pmo, pm, project, trial = _approved_trial()
    rejected = _record_result(
        pmo,
        trial,
        finished_at="2026-01-01T00:00:00Z",
    )
    assert rejected.status_code == 422

    before = datetime.now(UTC)
    response = _record_result(pmo, trial)
    after = datetime.now(UTC)

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["status"] == "SUCCEEDED"
    assert body["result"] == "SUCCESS"
    result_at = datetime.fromisoformat(body["first_result_at"])
    assert before <= result_at <= after
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"
    assert ProjectStatusHistory.objects.filter(project=project).count() == 2
    from modules.annotation.models import ProjectTrialResultRevision

    revision = ProjectTrialResultRevision.objects.get(trial=trial)
    assert revision.revision == 1
    assert revision.result == "SUCCESS"
    trial.refresh_from_db()
    assert revision.recorded_at == trial.first_result_at


def test_legacy_failure_stays_in_trial_list_until_pm_submits_retrospective():
    _pmo, pm, project, trial = _approved_trial()
    failed = _legacy_failure(pm, project, trial)
    assert failed.status_code == 200, failed.content
    failed_body = failed.json()
    assert failed_body["status"] == "RETROSPECTIVE"
    assert failed_body["project_status"] == "RETROSPECTIVE"
    first_result_at = failed_body["first_result_at"]
    project.refresh_from_db()
    assert project.status == "RETROSPECTIVE"
    completed = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/retrospective/complete",
        {
            "version": failed_body["version"],
            "failure_reason": "样本不符",
            "retrospective_content": "增加预检",
        },
        content_type="application/json",
    )
    assert completed.status_code == 200, completed.content
    assert completed.json()["status"] == "FAILED"
    assert completed.json()["first_result_at"] == first_result_at
    assert completed.json()["retrospective_completed_at"] is not None
    assert completed.json()["project_status"] == "ENDED"
    assert completed.json()["can_complete_retrospective"] is False
    project.refresh_from_db()
    assert project.status == "ENDED"
    assert project.ended_on == timezone.localdate(
        datetime.fromisoformat(completed.json()["retrospective_completed_at"])
    )
    assert list(
        ProjectStatusHistory.objects.filter(project=project)
        .order_by("history_id")
        .values_list("to_status", flat=True)
    ) == ["TRIAL", "RETROSPECTIVE", "ENDED"]


def test_result_can_only_be_recorded_once_by_pmo():
    pmo, pm, _project, trial = _approved_trial()
    first = _record_result(pmo, trial)
    assert first.status_code == 200, first.content

    duplicate = pmo.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/result",
        {
            "version": first.json()["version"],
            "result": "FAILURE",
            "failure_reason": "失败原因",
            "retrospective_content": "复盘内容",
        },
        content_type="application/json",
    )

    assert duplicate.status_code == 409


def test_pmo_can_correct_failure_to_success_before_review_finishes():
    pmo, pm, project, trial = _approved_trial()
    failed = _legacy_failure(pm, project, trial).json()
    assert failed["retrospective_content"] == "经验总结：经验总结\n改进措施：改进措施"
    corrected = pmo.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/correction",
        {"version": failed["version"], "result": "SUCCESS", "reason": "结果复核纠正"},
        content_type="application/json",
    )
    assert corrected.status_code == 200, corrected.content
    assert corrected.json()["project_status"] == "WAITING_QUOTE"
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"


def test_pmo_can_correct_result_before_completion_without_overwriting_first_time():
    pmo, pm, project, trial = _approved_trial()
    succeeded = _record_result(pmo, trial).json()
    first_result_at = succeeded["first_result_at"]

    corrected = pmo.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/correction",
        {
            "version": succeeded["version"],
            "result": "FAILURE",
            "reason": "复核发现试标结论记录错误",
            "failure_reason": "准确率未达到要求",
            "retrospective_content": "统一复核口径",
            "lessons_learned": "首次复核口径不完整",
            "improvement_actions": "统一复核口径",
        },
        content_type="application/json",
    )

    assert corrected.status_code == 200, corrected.content
    assert corrected.json()["status"] == "FAILED"
    assert corrected.json()["first_result_at"] == first_result_at
    project.refresh_from_db()
    assert project.status == "ENDED"
    from modules.annotation.models import ProjectTrialResultRevision

    revisions = list(ProjectTrialResultRevision.objects.filter(trial=trial).order_by("revision"))
    assert [(row.revision, row.result, row.is_correction) for row in revisions] == [
        (1, "SUCCESS", False),
        (2, "FAILURE", True),
    ]
    assert revisions[1].reason == "复核发现试标结论记录错误"


def test_completed_failure_cannot_be_reopened_by_correction():
    pmo, pm, project, trial = _approved_trial()
    failed = _record_result(
        pmo,
        trial,
        result="FAILURE",
        failure_reason="失败原因",
        retrospective_content="复盘内容",
        lessons_learned="经验总结",
        improvement_actions="改进措施",
    ).json()
    completed = failed

    response = pmo.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/correction",
        {
            "version": completed["version"],
            "result": "SUCCESS",
            "reason": "尝试重开",
        },
        content_type="application/json",
    )

    assert response.status_code == 409
    project.refresh_from_db()
    assert project.status == "ENDED"


def test_trial_result_revisions_are_immutable_in_orm_and_database():
    pmo, pm, _project, trial = _approved_trial()
    response = _record_result(pmo, trial)
    assert response.status_code == 200, response.content
    from modules.annotation.models import ProjectTrialResultRevision

    revision = ProjectTrialResultRevision.objects.get(trial=trial)
    revision.reason = "篡改"
    with pytest.raises(ValueError, match="immutable"):
        revision.save()
    with pytest.raises(ValueError, match="immutable"):
        ProjectTrialResultRevision.objects.filter(pk=revision.pk).update(reason="篡改")
    with pytest.raises(ValueError, match="immutable"):
        revision.delete()

    with (
        pytest.raises(DatabaseError, match="immutable"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE project_trial_result_revision SET reason = %s WHERE id = %s",
            ["篡改", revision.pk],
        )

    revision.refresh_from_db()
    assert revision.reason == ""


def test_v2_legacy_failure_can_be_corrected_to_success_without_losing_revision_history():
    pmo, pm, project, trial = _approved_trial(commercial_workflow_version=2)
    first = _legacy_failure(pm, project, trial).json()
    corrected = pmo.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/correction",
        {"version": first["version"], "result": "SUCCESS", "reason": "复核成功"},
        content_type="application/json",
    )
    assert corrected.status_code == 200, corrected.content
    assert corrected.json()["project_status"] == "WAITING_QUOTE"
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"
    trial.refresh_from_db()
    assert list(trial.result_revisions.order_by("revision").values_list("result", flat=True)) == [
        "FAILURE",
        "SUCCESS",
    ]
