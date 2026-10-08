import pytest
from ninja.errors import HttpError
from tests.test_project_trials import _approved_trial

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_execution_recruitment_uses_project_without_active_trial():
    from django.contrib.auth import get_user_model

    from modules.annotation import services
    from modules.annotation.models import Project
    from modules.hr.models import RecruitmentDemand

    _pmo, pm, project, _trial = _approved_trial()
    actor = get_user_model().objects.get(pk=int(pm.session["_auth_user_id"]))
    Project.objects.filter(pk=project.pk).update(status="OPERATING")
    command = {"headcount": 2, "requirement_text": "执行团队招聘", "idempotency_key": "execution-1"}
    result = services.create_execution_recruitment_request(actor, project.pk, command)
    replay = services.create_execution_recruitment_request(actor, project.pk, command)
    demand = RecruitmentDemand.objects.get(pk=result["demand_id"])
    assert result["demand_type"] == "EXECUTION"
    assert demand.trial_id is None
    assert demand.initiation_application_id == project.initiation.pk
    assert result["dispatch_status"] == "NOT_CONFIGURED"
    assert replay["demand_id"] == result["demand_id"]
    listed = services.execution_recruitment_demands(actor, project.pk)
    assert [row["demand_id"] for row in listed] == [result["demand_id"]]
    from modules.hr import services as hr_services

    assert hr_services.prepare_trial_recruitment_dispatch(result["demand_id"]) is None


def test_execution_recruitment_requires_operating_project():
    from django.contrib.auth import get_user_model

    from modules.annotation import services

    _pmo, pm, project, _trial = _approved_trial()
    actor = get_user_model().objects.get(pk=int(pm.session["_auth_user_id"]))
    with pytest.raises(HttpError) as exc:
        services.create_execution_recruitment_request(
            actor,
            project.pk,
            {"headcount": 1, "requirement_text": "执行团队招聘", "idempotency_key": "execution-2"},
        )
    assert exc.value.status_code == 409


def test_execution_recruitment_project_api_lists_saved_demand():
    from modules.annotation.models import Project

    _pmo, pm, project, _trial = _approved_trial()
    Project.objects.filter(pk=project.pk).update(status="OPERATING")
    path = f"/api/v1/annotation-projects/projects/{project.pk}/recruitment-demands"
    created = pm.post(
        path,
        {"headcount": 1, "requirement_text": "项目执行招聘", "idempotency_key": "execution-api-1"},
        content_type="application/json",
    )
    assert created.status_code == 200, created.content
    assert created.json()["trial_id"] is None
    listed = pm.get(path)
    assert listed.status_code == 200, listed.content
    assert [row["demand_id"] for row in listed.json()] == [created.json()["demand_id"]]
