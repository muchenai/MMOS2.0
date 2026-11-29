from datetime import timedelta

import pytest
from django.utils import timezone
from tests.test_project_review import _actor
from tests.test_project_trials import _approved_trial

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _request_recommendation(client, trial_id, *, pool="IDLE", key="recommendation-1"):
    return client.post(
        f"/api/v1/annotation-projects/trials/{trial_id}/resource-recommendations",
        {"pool": pool, "idempotency_key": key},
        content_type="application/json",
    )


def test_recommendation_request_is_recorded_as_not_configured_without_adapter():
    _pmo, pm, _project, trial = _approved_trial()

    response = _request_recommendation(pm, trial.pk)

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["trial_id"] == trial.pk
    assert body["pool"] == "IDLE"
    assert body["status"] == "NOT_CONFIGURED"
    assert body["candidate_count"] == 0
    assert body["can_retry"] is False
    assert body["error_code"] == "ADAPTER_NOT_CONFIGURED"

    replay = _request_recommendation(pm, trial.pk)
    assert replay.status_code == 200, replay.content
    assert replay.json()["request_id"] == body["request_id"]

    from modules.annotation.models import TrialRecommendationRequest

    assert TrialRecommendationRequest.objects.count() == 1


def test_recommendation_request_enforces_project_scope_and_idempotency_payload():
    pmo, pm, _project, trial = _approved_trial()
    outsider = _actor(
        "RESOURCE-OUT",
        permissions=("annotation.view_project", "annotation.change_project"),
    )
    from modules.hr.models import Person

    person = Person.objects.create(employee_no="RESOURCE-OUT", name="其他 PM")
    linked = pmo.post(
        "/api/v1/iam/person-links",
        {"user_id": outsider.session.get("_auth_user_id"), "person_id": person.pk},
        content_type="application/json",
    )
    assert linked.status_code == 200, linked.content

    assert _request_recommendation(outsider, trial.pk).status_code == 404

    created = _request_recommendation(pm, trial.pk)
    assert created.status_code == 200, created.content
    conflict = _request_recommendation(pm, trial.pk, pool="OTHER_PROJECT")
    assert conflict.status_code == 409


def _configured_capabilities():
    unavailable = {
        "configured": False,
        "code": "ADAPTER_NOT_CONFIGURED",
        "message": "未配置",
    }
    return {
        "recommendation": {"configured": True, "code": "", "message": ""},
        "secondment": dict(unavailable),
        "recruitment": dict(unavailable),
    }


def test_empty_idle_result_allows_other_project_query(mocker):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    idle = _request_recommendation(pm, trial.pk, key="idle-empty").json()
    assert idle["status"] == "PENDING"

    from modules.annotation import services

    completed = services.apply_recommendation_result(
        idle["request_id"],
        {"result_key": "idle-result-1", "status": "SUCCEEDED", "candidates": []},
    )
    assert completed["status"] == "SUCCEEDED"
    assert completed["candidate_count"] == 0
    other = _request_recommendation(pm, trial.pk, pool="OTHER_PROJECT", key="other-1")
    assert other.status_code == 200, other.content
    assert other.json()["status"] == "PENDING"


def test_failed_idle_result_does_not_mean_no_candidates(mocker):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    from modules.annotation import services

    failed = _request_recommendation(pm, trial.pk, key="idle-failed").json()
    failure = services.apply_recommendation_result(
        failed["request_id"],
        {
            "result_key": "idle-result-failed",
            "status": "FAILED",
            "error_code": "UPSTREAM_TIMEOUT",
            "candidates": [],
        },
    )
    assert failure["status"] == "FAILED"
    assert failure["can_retry"] is True
    blocked = _request_recommendation(pm, trial.pk, pool="OTHER_PROJECT", key="other-2")
    assert blocked.status_code == 409


def test_other_project_query_uses_latest_idle_result(mocker):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    from modules.annotation import services

    first = _request_recommendation(pm, trial.pk, key="idle-old-empty").json()
    services.apply_recommendation_result(
        first["request_id"],
        {"result_key": "idle-old-empty-result", "status": "SUCCEEDED", "candidates": []},
    )
    latest = _request_recommendation(pm, trial.pk, key="idle-latest-failed").json()
    services.apply_recommendation_result(
        latest["request_id"],
        {
            "result_key": "idle-latest-failed-result",
            "status": "FAILED",
            "error_code": "UPSTREAM_TIMEOUT",
            "candidates": [],
        },
    )

    response = _request_recommendation(
        pm,
        trial.pk,
        pool="OTHER_PROJECT",
        key="other-after-latest-failure",
    )

    assert response.status_code == 409


def test_recommendation_result_validates_cross_project_candidate_and_is_idempotent(mocker):
    _pmo, pm, target_project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    from modules.annotation import services
    from modules.annotation.models import Project, ProjectMember, TrialResourceCandidate
    from modules.hr.models import Person

    idle = _request_recommendation(pm, trial.pk, key="idle-before-other").json()
    services.apply_recommendation_result(
        idle["request_id"],
        {"result_key": "idle-none", "status": "SUCCEEDED", "candidates": []},
    )
    other = _request_recommendation(
        pm,
        trial.pk,
        pool="OTHER_PROJECT",
        key="other-candidates",
    ).json()
    candidate = Person.objects.create(employee_no="RESOURCE-001", name="候选人员")
    source_project = Project.objects.create(
        project_code="RESOURCE-SOURCE-1",
        project_name="候选来源项目",
        customer=target_project.customer,
        status="TRIAL",
        requirement=target_project.requirement,
        purpose="候选来源验证",
        pm=target_project.pm,
        business_type=target_project.business_type,
        confidentiality_level=target_project.confidentiality_level,
        is_legacy=False,
    )
    ProjectMember.objects.create(
        project=source_project,
        member_type="INTERNAL",
        person=candidate,
        project_role="ANNOTATOR",
        work_type="TRIAL",
        joined_at=timezone.now(),
        status="ACTIVE",
        name_snapshot=candidate.name,
        employee_no_snapshot=candidate.employee_no,
    )
    command = {
        "result_key": "other-result-1",
        "status": "SUCCEEDED",
        "candidates": [{"person_id": candidate.pk, "source_project_id": source_project.pk}],
    }

    completed = services.apply_recommendation_result(other["request_id"], command)
    replay = services.apply_recommendation_result(other["request_id"], command)

    assert completed == replay
    assert completed["candidate_count"] == 1
    assert completed["expires_at"] is not None
    assert completed["candidates"] == [
        {
            "candidate_id": completed["candidates"][0]["candidate_id"],
            "person_id": candidate.pk,
            "display_name": "候选人员",
            "employee_no": "RESOURCE-001",
            "source_pool": "OTHER_PROJECT",
        }
    ]
    assert TrialResourceCandidate.objects.count() == 1


def test_secondment_request_only_records_cross_project_boundary(mocker):
    _pmo, pm, target_project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    from modules.annotation import services
    from modules.annotation.models import Project, ProjectMember
    from modules.hr.models import Person

    idle = _request_recommendation(pm, trial.pk, key="secondment-idle").json()
    services.apply_recommendation_result(
        idle["request_id"],
        {"result_key": "secondment-idle-none", "status": "SUCCEEDED", "candidates": []},
    )
    other = _request_recommendation(
        pm,
        trial.pk,
        pool="OTHER_PROJECT",
        key="secondment-other",
    ).json()
    person = Person.objects.create(employee_no="SECONDMENT-001", name="借调候选")
    source = Project.objects.create(
        project_code="SECONDMENT-SOURCE",
        project_name="借调来源项目",
        customer=target_project.customer,
        status="TRIAL",
        requirement=target_project.requirement,
        purpose="借调来源",
        pm=target_project.pm,
        business_type=target_project.business_type,
        confidentiality_level=target_project.confidentiality_level,
        is_legacy=False,
    )
    ProjectMember.objects.create(
        project=source,
        member_type="INTERNAL",
        person=person,
        project_role="ANNOTATOR",
        work_type="TRIAL",
        joined_at=timezone.now(),
        status="ACTIVE",
        name_snapshot=person.name,
        employee_no_snapshot=person.employee_no,
    )
    completed = services.apply_recommendation_result(
        other["request_id"],
        {
            "result_key": "secondment-result",
            "status": "SUCCEEDED",
            "candidates": [{"person_id": person.pk, "source_project_id": source.pk}],
        },
    )
    candidate_id = completed["candidates"][0]["candidate_id"]
    payload = {"candidate_id": candidate_id, "idempotency_key": "secondment-request-1"}

    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
        payload,
        content_type="application/json",
    )

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["trial_id"] == trial.pk
    assert body["person_id"] == person.pk
    assert body["status"] == "PENDING"
    assert body["dispatch_status"] == "NOT_CONFIGURED"
    assert body["can_retry"] is False
    replay = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
        payload,
        content_type="application/json",
    )
    assert replay.status_code == 200, replay.content
    assert replay.json()["request_id"] == body["request_id"]
    assert ProjectMember.objects.filter(project=target_project, person=person).count() == 0

    duplicate_person = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
        {"candidate_id": candidate_id, "idempotency_key": "secondment-request-2"},
        content_type="application/json",
    )
    assert duplicate_person.status_code == 409

    from modules.annotation.models import (
        TrialRecommendationRequest,
        TrialSecondmentRequest,
    )

    TrialSecondmentRequest.objects.filter(pk=body["request_id"]).update(status="REJECTED")
    TrialRecommendationRequest.objects.filter(pk=other["request_id"]).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    expired = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
        {"candidate_id": candidate_id, "idempotency_key": "secondment-expired"},
        content_type="application/json",
    )
    assert expired.status_code == 409


def test_idle_candidate_also_requires_secondment_before_project_membership(mocker):
    _pmo, pm, target_project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    from modules.annotation import services
    from modules.annotation.models import ProjectMember, TrialSecondmentRequest
    from modules.hr.models import Person

    person = Person.objects.create(employee_no="IDLE-SECONDMENT-001", name="空闲借调候选")
    request = _request_recommendation(pm, trial.pk, key="idle-secondment").json()
    completed = services.apply_recommendation_result(
        request["request_id"],
        {
            "result_key": "idle-secondment-result",
            "status": "SUCCEEDED",
            "candidates": [{"person_id": person.pk, "source_project_id": None}],
        },
    )

    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
        {
            "candidate_id": completed["candidates"][0]["candidate_id"],
            "idempotency_key": "idle-secondment-request",
        },
        content_type="application/json",
    )

    assert response.status_code == 200, response.content
    secondment = TrialSecondmentRequest.objects.get(pk=response.json()["request_id"])
    assert secondment.source_project_id is None
    assert secondment.status == "PENDING"
    assert ProjectMember.objects.filter(project=target_project, person=person).count() == 0


def test_approved_secondment_atomically_adds_one_internal_trial_member(mocker):
    _pmo, pm, target_project, trial = _approved_trial()
    capabilities = _configured_capabilities()
    capabilities["secondment"] = {"configured": True, "code": "", "message": ""}
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=capabilities,
    )
    mocker.patch(
        "modules.annotation.use_cases.trial_secondments.trial_resource_capabilities",
        return_value=capabilities,
    )
    from modules.annotation import services
    from modules.annotation.models import ProjectMember
    from modules.hr.models import Person

    person = Person.objects.create(employee_no="APPROVED-SECONDMENT-001", name="已批准借调人员")
    recommendation = _request_recommendation(
        pm, trial.pk, key="approved-secondment-recommendation"
    ).json()
    result = services.apply_recommendation_result(
        recommendation["request_id"],
        {
            "result_key": "approved-secondment-recommendation-result",
            "status": "SUCCEEDED",
            "candidates": [{"person_id": person.pk, "source_project_id": None}],
        },
    )
    secondment = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
        {
            "candidate_id": result["candidates"][0]["candidate_id"],
            "idempotency_key": "approved-secondment-request",
        },
        content_type="application/json",
    ).json()
    command = {
        "result_key": "approved-secondment-result",
        "status": "APPROVED",
        "reason": "资源负责人批准",
    }

    roster_url = f"/api/v1/annotation-projects/projects/{target_project.pk}/personnel"
    assert person.employee_no not in {row["employee_no"] for row in pm.get(roster_url).json()}
    approved = services.apply_secondment_result(secondment["request_id"], command)
    replay = services.apply_secondment_result(secondment["request_id"], command)

    assert approved == replay
    assert approved["status"] == "APPROVED"
    assert approved["project_member_id"] is not None
    member = ProjectMember.objects.get(pk=approved["project_member_id"])
    assert member.project_id == target_project.pk
    assert member.person_id == person.pk
    assert member.member_type == "INTERNAL"
    assert member.project_role == "TRIAL_PARTICIPANT"
    assert member.work_type == "TRIAL"
    assert member.status == "ACTIVE"
    assert ProjectMember.objects.filter(project=target_project, person=person).count() == 1
    roster = pm.get(roster_url)
    assert roster.status_code == 200
    borrowed = next(row for row in roster.json() if row["employee_no"] == person.employee_no)
    assert borrowed["roles"] == ["试标人员"]
    assert borrowed["current_member"] is True
    member.exited_at = timezone.now()
    member.save(update_fields=["exited_at"])
    # Exited members stay in the roster history but no longer count as current.
    exited = [row for row in pm.get(roster_url).json() if row["employee_no"] == person.employee_no]
    assert [row["current_member"] for row in exited] == [False]
