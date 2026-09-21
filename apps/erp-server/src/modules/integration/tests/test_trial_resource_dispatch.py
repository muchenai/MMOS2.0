from datetime import timedelta

import pytest
from django.utils import timezone
from tests.test_project_trials import _approved_trial

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _configured_capabilities():
    return {
        "recommendation": {"configured": True, "code": "", "message": ""},
        "secondment": {"configured": True, "code": "", "message": ""},
        "recruitment": {"configured": True, "code": "", "message": ""},
    }


def test_recommendation_dispatch_records_external_request_and_attempt(mocker):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/resource-recommendations",
        {"pool": "IDLE", "idempotency_key": "dispatch-recommendation-1"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    request_id = response.json()["request_id"]
    mocker.patch(
        "modules.integration.use_cases.trial_resource_dispatch.send_trial_resource",
        return_value={
            "provider": "talent-test",
            "external_request_id": "EXT-RECOMMENDATION-1",
        },
    )
    from modules.annotation.models import TrialRecommendationRequest
    from modules.integration import services

    result = services.dispatch_trial_resource_request("recommendation", request_id)

    row = TrialRecommendationRequest.objects.get(pk=request_id)
    assert result == {
        "status": "SENT",
        "provider": "talent-test",
        "external_request_id": "EXT-RECOMMENDATION-1",
    }
    assert row.dispatch_status == "SENT"
    assert row.status == "RUNNING"
    assert row.external_provider == "talent-test"
    assert row.external_request_id == "EXT-RECOMMENDATION-1"
    assert row.attempt_count == 1
    assert row.error_code == ""


@pytest.mark.parametrize("provider", [None, "", "x" * 65])
def test_dispatch_rejects_invalid_external_provider_without_saving_request_id(mocker, provider):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/resource-recommendations",
        {"pool": "IDLE", "idempotency_key": f"invalid-provider-{provider!s}"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    request_id = response.json()["request_id"]
    payload = {"external_request_id": "MUST-NOT-BE-SAVED"}
    if provider is not None:
        payload["provider"] = provider
    mocker.patch(
        "modules.integration.use_cases.trial_resource_dispatch.send_trial_resource",
        return_value=payload,
    )
    from modules.annotation.models import TrialRecommendationRequest
    from modules.integration import services

    result = services.dispatch_trial_resource_request("recommendation", request_id)

    row = TrialRecommendationRequest.objects.get(pk=request_id)
    assert result["status"] == "FAILED"
    assert row.dispatch_status == "FAILED"
    assert row.error_code == "INVALID_EXTERNAL_PROVIDER"
    assert row.external_provider == ""
    assert row.external_request_id == ""


def test_retryable_dispatch_failure_is_recorded_without_external_success(mocker):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/resource-recommendations",
        {"pool": "IDLE", "idempotency_key": "dispatch-retryable-failure-1"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    request_id = response.json()["request_id"]
    from modules.integration.adapters import TrialResourceDispatchError

    mocker.patch(
        "modules.integration.use_cases.trial_resource_dispatch.send_trial_resource",
        side_effect=TrialResourceDispatchError("UPSTREAM_TIMEOUT", retryable=True),
    )
    from modules.annotation.models import TrialRecommendationRequest
    from modules.integration import services
    from modules.integration.use_cases.trial_resource_dispatch import (
        RetryableTrialResourceDispatchError,
    )

    with pytest.raises(RetryableTrialResourceDispatchError):
        services.dispatch_trial_resource_request("recommendation", request_id)

    row = TrialRecommendationRequest.objects.get(pk=request_id)
    assert row.dispatch_status == "FAILED"
    assert row.external_request_id == ""
    assert row.attempt_count == 1
    assert row.error_code == "UPSTREAM_TIMEOUT"
    assert row.last_error_at is not None
    replay = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/resource-recommendations",
        {"pool": "IDLE", "idempotency_key": "dispatch-retryable-failure-1"},
        content_type="application/json",
    )
    assert replay.status_code == 200, replay.content
    assert replay.json()["dispatch_status"] == "FAILED"
    assert replay.json()["can_retry"] is True


def test_configured_recommendation_is_enqueued_only_after_commit(
    mocker, django_capture_on_commit_callbacks
):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    delay = mocker.patch("modules.integration.tasks.dispatch_trial_resource_request_task.delay")

    with django_capture_on_commit_callbacks(execute=True):
        response = pm.post(
            f"/api/v1/annotation-projects/trials/{trial.pk}/resource-recommendations",
            {"pool": "IDLE", "idempotency_key": "dispatch-enqueue-1"},
            content_type="application/json",
        )

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["dispatch_status"] == "PENDING"
    delay.assert_called_once_with("recommendation", body["request_id"])


def test_broker_failure_after_commit_keeps_business_request_pending(
    mocker, django_capture_on_commit_callbacks
):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    mocker.patch(
        "modules.integration.tasks.dispatch_trial_resource_request_task.delay",
        side_effect=RuntimeError("broker unavailable"),
    )

    with django_capture_on_commit_callbacks(execute=True):
        response = pm.post(
            f"/api/v1/annotation-projects/trials/{trial.pk}/resource-recommendations",
            {"pool": "IDLE", "idempotency_key": "dispatch-broker-down-1"},
            content_type="application/json",
        )

    assert response.status_code == 200, response.content
    from modules.annotation.models import TrialRecommendationRequest

    row = TrialRecommendationRequest.objects.get(pk=response.json()["request_id"])
    assert row.dispatch_status == "PENDING"
    assert row.attempt_count == 0


def test_stale_sending_request_is_recovered_and_enqueued(
    mocker, django_capture_on_commit_callbacks
):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/resource-recommendations",
        {"pool": "IDLE", "idempotency_key": "dispatch-stale-1"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    request_id = response.json()["request_id"]
    from modules.annotation.models import TrialRecommendationRequest

    TrialRecommendationRequest.objects.filter(pk=request_id).update(
        dispatch_status="SENDING",
        updated_at=timezone.now() - timedelta(minutes=10),
    )
    delay = mocker.patch("modules.integration.tasks.dispatch_trial_resource_request_task.delay")
    from modules.integration import services

    with django_capture_on_commit_callbacks(execute=True):
        recovered = services.recover_trial_resource_dispatches(stale_seconds=300, limit=100)

    row = TrialRecommendationRequest.objects.get(pk=request_id)
    assert recovered == 1
    assert row.dispatch_status == "PENDING"
    delay.assert_called_once_with("recommendation", request_id)


def test_recovery_task_recovers_stale_requests(
    mocker, settings, django_capture_on_commit_callbacks
):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/resource-recommendations",
        {"pool": "IDLE", "idempotency_key": "dispatch-recovery-task-1"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    request_id = response.json()["request_id"]
    from modules.annotation.models import TrialRecommendationRequest

    TrialRecommendationRequest.objects.filter(pk=request_id).update(
        dispatch_status="SENDING",
        updated_at=timezone.now() - timedelta(minutes=10),
    )
    settings.TRIAL_RESOURCE_DISPATCH_STALE_SECONDS = 300
    settings.TRIAL_RESOURCE_DISPATCH_SCAN_LIMIT = 100
    delay = mocker.patch("modules.integration.tasks.dispatch_trial_resource_request_task.delay")
    from modules.integration.tasks import recover_trial_resource_dispatches_task

    with django_capture_on_commit_callbacks(execute=True):
        recovered = recover_trial_resource_dispatches_task.apply().get()

    row = TrialRecommendationRequest.objects.get(pk=request_id)
    assert recovered == 1
    assert row.dispatch_status == "PENDING"
    delay.assert_called_once_with("recommendation", request_id)


def test_dispatch_task_stops_after_finite_retries(mocker):
    from modules.integration.tasks import dispatch_trial_resource_request_task
    from modules.integration.use_cases.trial_resource_dispatch import (
        RetryableTrialResourceDispatchError,
    )

    dispatch = mocker.patch(
        "modules.integration.services.dispatch_trial_resource_request",
        side_effect=RetryableTrialResourceDispatchError("UPSTREAM_TIMEOUT"),
    )

    result = dispatch_trial_resource_request_task.apply(args=("recommendation", 999))

    assert result.failed()
    assert dispatch.call_count == 4


def test_recruited_person_secondment_uses_same_dispatch_boundary(
    mocker, django_capture_on_commit_callbacks
):
    _pmo, pm, project, trial = _approved_trial()
    from modules.hr.models import Person, RecruitmentDemand, RecruitmentDemandPerson

    person = Person.objects.create(
        employee_no="DISPATCH-RECRUITED-001",
        name="招聘借调派发人员",
    )
    demand = RecruitmentDemand.objects.create(
        demand_type=RecruitmentDemand.DemandType.TRIAL,
        project=project,
        trial=trial,
        initiation_application=project.initiation,
        requested_by_id=int(pm.session["_auth_user_id"]),
        headcount=1,
        requirement_text="内部试标人员",
        status="PERSON_CONFIRMED",
        dispatch_status=RecruitmentDemand.DispatchStatus.SENT,
        idempotency_key="dispatch-recruitment-demand-1",
        request_hash="a" * 64,
    )
    confirmation = RecruitmentDemandPerson.objects.create(
        demand=demand,
        person=person,
        result_key="dispatch-recruited-person-1",
        result_hash="b" * 64,
        confirmed_at=timezone.now(),
    )
    mocker.patch(
        "modules.annotation.use_cases.trial_secondments.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    delay = mocker.patch("modules.integration.tasks.dispatch_trial_resource_request_task.delay")
    with django_capture_on_commit_callbacks(execute=True):
        created = pm.post(
            f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
            {
                "recruitment_person_id": confirmation.pk,
                "idempotency_key": "dispatch-recruited-secondment-1",
            },
            content_type="application/json",
        )
    assert created.status_code == 200, created.content
    request_id = created.json()["request_id"]
    delay.assert_called_once_with("secondment", request_id)
    mocker.patch(
        "modules.integration.use_cases.trial_resource_dispatch.send_trial_resource",
        return_value={
            "provider": "talent-test",
            "external_request_id": "EXT-SECONDMENT-1",
        },
    )
    from modules.annotation.models import ProjectMember, TrialSecondmentRequest
    from modules.integration import services

    result = services.dispatch_trial_resource_request("secondment", request_id)

    row = TrialSecondmentRequest.objects.get(pk=request_id)
    assert result == {
        "status": "SENT",
        "provider": "talent-test",
        "external_request_id": "EXT-SECONDMENT-1",
    }
    assert row.dispatch_status == "SENT"
    assert row.external_provider == "talent-test"
    assert row.external_request_id == "EXT-SECONDMENT-1"
    assert row.attempt_count == 1
    assert row.error_code == ""
    assert ProjectMember.objects.filter(project=project, person=person).count() == 0


def test_recruitment_demand_uses_dispatch_boundary_without_creating_people(
    mocker, django_capture_on_commit_callbacks
):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.hr.use_cases.trial_recruitment.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    delay = mocker.patch("modules.integration.tasks.dispatch_trial_resource_request_task.delay")
    with django_capture_on_commit_callbacks(execute=True):
        created = pm.post(
            f"/api/v1/annotation-projects/trials/{trial.pk}/recruitment-demands",
            {
                "headcount": 2,
                "requirement_text": "需要已进入人员主库的内部试标人员",
                "idempotency_key": "dispatch-recruitment-1",
            },
            content_type="application/json",
        )
    assert created.status_code == 200, created.content
    demand_id = created.json()["demand_id"]
    delay.assert_called_once_with("recruitment", demand_id)
    mocker.patch(
        "modules.integration.use_cases.trial_resource_dispatch.send_trial_resource",
        return_value={
            "provider": "talent-test",
            "external_request_id": "EXT-RECRUITMENT-1",
        },
    )
    from modules.hr.models import Person, RecruitmentDemand
    from modules.integration import services

    people_before = Person.objects.count()
    result = services.dispatch_trial_resource_request("recruitment", demand_id)

    row = RecruitmentDemand.objects.get(pk=demand_id)
    assert result == {
        "status": "SENT",
        "provider": "talent-test",
        "external_request_id": "EXT-RECRUITMENT-1",
    }
    assert row.dispatch_status == "SENT"
    assert row.external_provider == "talent-test"
    assert row.external_request_id == "EXT-RECRUITMENT-1"
    assert row.attempt_count == 1
    assert row.error_code == ""
    assert Person.objects.count() == people_before
