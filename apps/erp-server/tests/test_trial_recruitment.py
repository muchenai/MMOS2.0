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


def _create_recruitment(client, trial_id, *, headcount=2, key="recruitment-1"):
    return client.post(
        f"/api/v1/annotation-projects/trials/{trial_id}/recruitment-demands",
        {
            "headcount": headcount,
            "requirement_text": "需要熟悉文本标注的内部试标人员",
            "idempotency_key": key,
        },
        content_type="application/json",
    )


def test_trial_recruitment_is_local_draft_and_does_not_create_people():
    _pmo, pm, project, trial = _approved_trial()
    from modules.hr.models import Candidate, Person, RecruitmentDemand

    people_before = Person.objects.count()

    response = _create_recruitment(pm, trial.pk)

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["demand_type"] == "TRIAL"
    assert body["project_id"] == project.pk
    assert body["trial_id"] == trial.pk
    assert body["application_id"] == project.initiation.pk
    assert body["headcount"] == 2
    assert body["status"] == "DRAFT"
    assert body["dispatch_status"] == "NOT_CONFIGURED"
    assert body["can_retry"] is False
    assert Person.objects.count() == people_before
    assert Candidate.objects.count() == 0
    demand = RecruitmentDemand.objects.get(pk=body["demand_id"])
    assert demand.project_id == project.pk
    assert demand.trial_id == trial.pk

    replay = _create_recruitment(pm, trial.pk)
    assert replay.status_code == 200, replay.content
    assert replay.json()["demand_id"] == body["demand_id"]
    assert RecruitmentDemand.objects.count() == 1


def test_trial_recruitment_rejects_idempotency_payload_change():
    _pmo, pm, _project, trial = _approved_trial()

    assert _create_recruitment(pm, trial.pk).status_code == 200
    conflict = _create_recruitment(pm, trial.pk, headcount=3)

    assert conflict.status_code == 409


def test_recruitment_confirmation_requires_master_people_and_never_matches_by_name():
    _pmo, pm, project, trial = _approved_trial()
    from modules.annotation.models import ProjectMember
    from modules.hr import services as hr_services
    from modules.hr.models import Person, RecruitmentDemandPerson

    demand = _create_recruitment(pm, trial.pk, headcount=2).json()
    first = Person.objects.create(employee_no="RECRUITED-001", name="招聘入库人员一")
    second = Person.objects.create(employee_no="RECRUITED-002", name="招聘入库人员二")

    first_result = hr_services.confirm_trial_recruitment_person(
        demand_id=demand["demand_id"],
        command={"person_id": first.pk, "result_key": "recruited-person-1"},
    )
    completed = hr_services.confirm_trial_recruitment_person(
        demand_id=demand["demand_id"],
        command={"person_id": second.pk, "result_key": "recruited-person-2"},
    )
    replay = hr_services.confirm_trial_recruitment_person(
        demand_id=demand["demand_id"],
        command={"person_id": second.pk, "result_key": "recruited-person-2"},
    )

    assert first_result["status"] == "PROCESSING"
    assert first_result["confirmed_count"] == 1
    assert completed == replay
    assert completed["status"] == "PERSON_CONFIRMED"
    assert completed["confirmed_count"] == 2
    assert set(
        RecruitmentDemandPerson.objects.filter(demand_id=demand["demand_id"]).values_list(
            "person_id", flat=True
        )
    ) == {first.pk, second.pk}
    assert (
        ProjectMember.objects.filter(project=project, person_id__in=[first.pk, second.pk]).count()
        == 0
    )


def test_recruitment_confirmation_rejects_name_fallback_and_unknown_person():
    _pmo, pm, _project, trial = _approved_trial()
    from modules.hr import services as hr_services
    from modules.hr.models import RecruitmentDemandPerson

    demand = _create_recruitment(pm, trial.pk, headcount=1).json()

    with pytest.raises(HttpError) as name_only:
        hr_services.confirm_trial_recruitment_person(
            demand_id=demand["demand_id"],
            command={"name": "同名人员", "result_key": "name-only-result"},
        )
    with pytest.raises(HttpError) as unknown_person:
        hr_services.confirm_trial_recruitment_person(
            demand_id=demand["demand_id"],
            command={"person_id": 999999999, "result_key": "unknown-person-result"},
        )

    assert name_only.value.status_code == 422
    assert unknown_person.value.status_code == 409
    assert RecruitmentDemandPerson.objects.filter(demand_id=demand["demand_id"]).count() == 0


def test_closed_recruitment_demand_cannot_accept_new_people():
    _pmo, pm, _project, trial = _approved_trial()
    from modules.hr import services as hr_services
    from modules.hr.models import Person, RecruitmentDemand, RecruitmentDemandPerson

    demand = _create_recruitment(pm, trial.pk, headcount=1).json()
    RecruitmentDemand.objects.filter(pk=demand["demand_id"]).update(status="CLOSED")
    person = Person.objects.create(employee_no="CLOSED-DEMAND-001", name="关闭后回传人员")

    with pytest.raises(HttpError) as conflict:
        hr_services.confirm_trial_recruitment_person(
            demand_id=demand["demand_id"],
            command={"person_id": person.pk, "result_key": "closed-demand-result"},
        )

    assert conflict.value.status_code == 409
    assert RecruitmentDemandPerson.objects.filter(demand_id=demand["demand_id"]).count() == 0


def test_confirmed_recruited_person_uses_standard_secondment_before_joining(mocker):
    _pmo, pm, project, trial = _approved_trial()
    from modules.annotation import services as annotation_services
    from modules.annotation.models import ProjectMember
    from modules.hr import services as hr_services
    from modules.hr.models import Person, RecruitmentDemandPerson

    capabilities = {
        "recommendation": {"configured": False, "code": "ADAPTER_NOT_CONFIGURED", "message": ""},
        "secondment": {"configured": True, "code": "", "message": ""},
        "recruitment": {"configured": False, "code": "ADAPTER_NOT_CONFIGURED", "message": ""},
    }
    mocker.patch(
        "modules.annotation.use_cases.trial_secondments.trial_resource_capabilities",
        return_value=capabilities,
    )
    demand = _create_recruitment(pm, trial.pk, headcount=1).json()
    person = Person.objects.create(employee_no="RECRUIT-SECONDMENT-001", name="招聘借调人员")
    hr_services.confirm_trial_recruitment_person(
        demand_id=demand["demand_id"],
        command={"person_id": person.pk, "result_key": "recruitment-confirmed-1"},
    )
    confirmation = RecruitmentDemandPerson.objects.get(demand_id=demand["demand_id"], person=person)

    response = pm.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/secondment-requests",
        {
            "recruitment_person_id": confirmation.pk,
            "idempotency_key": "recruitment-secondment-1",
        },
        content_type="application/json",
    )

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["candidate_id"] is None
    assert body["recruitment_person_id"] == confirmation.pk
    assert body["status"] == "PENDING"
    assert ProjectMember.objects.filter(project=project, person=person).count() == 0

    approved = annotation_services.apply_secondment_result(
        body["request_id"],
        {
            "result_key": "recruitment-secondment-approved-1",
            "status": "APPROVED",
            "reason": "招聘人员借调批准",
        },
    )
    assert approved["status"] == "APPROVED"
    assert ProjectMember.objects.filter(project=project, person=person).count() == 1
