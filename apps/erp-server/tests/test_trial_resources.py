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


def _resources(client, trial_id, kind):
    return client.get(f"/api/v1/annotation-projects/trials/{trial_id}/resources", {"kind": kind})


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
    state = _resources(pm, trial.pk, "recommendation").json()
    assert not state["configured"] and not state["can_query_other"]
    assert state["records"][0]["status_label"] == "未配置"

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
    assert _resources(outsider, trial.pk, "recommendation").status_code == 404
    assert _resources(outsider, trial.pk, "secondment").status_code == 404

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


def test_resource_read_and_submit_follow_separate_grants_and_active_trial(mocker):
    from tests.granular_helpers import activate_granular_permissions, grant_operation
    from tests.legacy_recruitment_helpers import seed_recruitment_demand

    from modules.hr import services as hr
    from modules.hr.models import Person

    capabilities = _configured_capabilities()
    capabilities["secondment"] = {"configured": True, "code": "", "message": ""}
    for module in ("trial_resources", "trial_secondments", "trial_recommendations"):
        mocker.patch(
            f"modules.annotation.use_cases.{module}.trial_resource_capabilities",
            return_value=capabilities,
        )
    for module in ("trial_secondments", "trial_recommendations"):
        mocker.patch(f"modules.annotation.use_cases.{module}.schedule_trial_resource_dispatch")
    _pmo, pm, project, trial = _approved_trial()
    demand = seed_recruitment_demand(project, pm, trial=trial)
    person = Person.objects.create(employee_no="RECRUIT-014", name="到位人员")
    hr.confirm_trial_recruitment_person(
        demand_id=demand.pk,
        command={"person_id": person.pk, "result_key": "confirmed-014"},
    )
    activate_granular_permissions()
    for code in ("view_project", "view_trial"):
        grant_operation(project.pm, "annotation." + code, "self")
    detail = f"/api/v1/annotation-projects/projects/{project.pk}/trial"
    for kind in ("recommendation", "secondment"):
        assert _resources(pm, trial.pk, kind).status_code == 403
    recommendation = grant_operation(project.pm, "annotation.request_trial_recommendation", "self")
    only_rec = pm.get(detail).json()
    assert only_rec["can_request_recommendation"] and not only_rec["can_request_secondment"]
    assert not only_rec["can_record_result"] and not only_rec["can_correct_result"]
    assert _resources(pm, trial.pk, "recommendation").json()["candidates"] == []
    assert _request_recommendation(pm, trial.pk).status_code == 200
    assert _resources(pm, trial.pk, "recommendation").json()["recommendation_pending"]
    assert _resources(pm, trial.pk, "secondment").status_code == 403
    grant_operation(project.pm, "annotation.request_trial_secondment", "self")
    both = pm.get(detail).json()
    assert both["can_request_recommendation"] and both["can_request_secondment"]
    recommendation.delete()
    assert _resources(pm, trial.pk, "recommendation").status_code == 403
    assert _request_recommendation(pm, trial.pk).status_code == 403
    only_loan = pm.get(detail).json()
    assert only_loan["can_request_secondment"] and not only_loan["can_request_recommendation"]
    confirmation = demand.confirmed_people.get()
    options = _resources(pm, trial.pk, "secondment").json()
    assert options["configured"]
    assert options["candidates"] == [
        {
            "candidate_id": None,
            "recruitment_person_id": confirmation.pk,
            "display_name": "到位人员",
            "source": "招聘到位",
        }
    ]
    url = f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests"
    body = {"recruitment_person_id": confirmation.pk, "idempotency_key": "borrow-014"}
    person.employment_status = "LEFT"
    person.save(update_fields=["employment_status"])
    assert _resources(pm, trial.pk, "secondment").json()["candidates"] == []
    assert pm.post(url, body, content_type="application/json").status_code == 409
    person.employment_status = "EMPLOYED"
    person.save(update_fields=["employment_status"])
    assert pm.post(url, body, content_type="application/json").status_code == 200
    after = _resources(pm, trial.pk, "secondment").json()
    assert not after["candidates"]
    assert [row["status_label"] for row in after["records"]] == ["待处理"]
    trial.status = "SUCCEEDED"
    trial.save(update_fields=["status"])
    assert _resources(pm, trial.pk, "secondment").status_code == 409
    stale = pm.post(url, {**body, "idempotency_key": "stale-014"}, content_type="application/json")
    assert stale.status_code == 409
    assert trial.secondment_requests.count() == 1


def test_empty_idle_result_allows_other_project_query(mocker):
    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    idle = _request_recommendation(pm, trial.pk, key="idle-empty").json()
    assert idle["status"] == "PENDING"
    assert _resources(pm, trial.pk, "recommendation").json()["recommendation_pending"]

    from modules.annotation import services

    completed = services.apply_recommendation_result(
        idle["request_id"],
        {"result_key": "idle-result-1", "status": "SUCCEEDED", "candidates": []},
    )
    assert completed["status"] == "SUCCEEDED"
    assert completed["candidate_count"] == 0
    state = _resources(pm, trial.pk, "recommendation").json()
    assert state["can_query_other"] and not state["recommendation_pending"]
    assert state["records"][0]["status_label"] == "暂无推荐人选"
    other = _request_recommendation(pm, trial.pk, pool="OTHER_PROJECT", key="other-1")
    assert other.status_code == 200, other.content
    assert other.json()["status"] == "PENDING"


def test_expired_empty_idle_result_no_longer_allows_other_project_query(mocker):
    from modules.annotation import services

    _pmo, pm, _project, trial = _approved_trial()
    mocker.patch(
        "modules.annotation.use_cases.trial_recommendations.trial_resource_capabilities",
        return_value=_configured_capabilities(),
    )
    for key in ("previous", "latest"):
        idle = _request_recommendation(pm, trial.pk, key=key).json()
        services.apply_recommendation_result(
            idle["request_id"], {"result_key": key, "status": "SUCCEEDED", "candidates": []}
        )
    assert _resources(pm, trial.pk, "recommendation").json()["can_query_other"]
    trial.recommendation_requests.filter(pk=idle["request_id"]).update(expires_at=timezone.now())

    state = _resources(pm, trial.pk, "recommendation").json()
    assert state["records"][0]["status_label"] == "已过期"
    assert not state["can_query_other"]
    blocked = _request_recommendation(pm, trial.pk, pool="OTHER_PROJECT", key="other-stale")
    assert blocked.status_code == 409
    assert not trial.recommendation_requests.filter(pool="OTHER_PROJECT").exists()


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
    state = _resources(pm, trial.pk, "recommendation").json()
    assert not state["can_query_other"]
    assert state["records"][0]["status_label"] == "失败"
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
    choices = _resources(pm, trial.pk, "secondment").json()["candidates"]
    assert [row["candidate_id"] for row in choices] == [candidate_id]
    source_members = ProjectMember.objects.filter(project=source, person=person)
    source_members.update(exited_at=timezone.now())
    assert not _resources(pm, trial.pk, "secondment").json()["candidates"]
    source_members.update(exited_at=None)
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
    state = _resources(pm, trial.pk, "secondment").json()
    assert not state["candidates"]
    assert [r["request_id"] for r in state["records"]] == [body["request_id"]]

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
    assert not _resources(pm, trial.pk, "secondment").json()["candidates"]
    results = _resources(pm, trial.pk, "recommendation").json()
    assert results["records"][0]["status_label"] == "已过期"
    assert not results["candidates"]


@pytest.mark.parametrize("already_joined", [False, True])
def test_idle_candidate_secondment_rechecks_target_membership(mocker, already_joined):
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
    options = _resources(pm, trial.pk, "secondment").json()["candidates"]
    assert [option["candidate_id"] for option in options] == [
        completed["candidates"][0]["candidate_id"]
    ]
    if already_joined:
        ProjectMember.objects.create(
            project=target_project,
            member_type="INTERNAL",
            person=person,
            project_role="ANNOTATOR",
            work_type="TRIAL",
            joined_at=timezone.now(),
            status="ACTIVE",
            name_snapshot=person.name,
            employee_no_snapshot=person.employee_no,
        )
        assert not _resources(pm, trial.pk, "secondment").json()["candidates"]

    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
        {
            "candidate_id": options[0]["candidate_id"],
            "idempotency_key": "idle-secondment-request",
        },
        content_type="application/json",
    )

    if already_joined:
        assert response.status_code == 409
        assert not trial.secondment_requests.exists()
        return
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
