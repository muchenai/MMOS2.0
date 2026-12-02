import pytest
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr.models import Candidate, EmploymentContract, PendingOnboarding, Person
from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX
from modules.iam.models import FeishuIdentity


@pytest.mark.django_db
def test_granular_hr_workflow_requires_independent_person_status_permission(client, settings):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    activate_granular_permissions()
    actor, operator_person = create_ready_actor(settings, suffix="onboarding-review")
    for permission in (
        "hr.view_people",
        "hr.view_onboarding_candidates",
        "hr.assess_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_cases",
    ):
        grant_operation(operator_person, permission)
    assert not actor.is_superuser
    assert not actor.has_perm("hr.view_candidate")

    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    caps = client.get("/api/v1/annotation-projects/capabilities")
    assert caps.status_code == 200, caps.content
    operations = caps.json()["operations"]
    assert operations["hr.view_onboarding_candidates"]
    assert operations["hr.view_onboarding_cases"]

    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}review",
        details={
            "name": "Imported applicant",
            "recruitment_number": "DEMO-REVIEW",
            "recruitment_link": "ready",
            "department": "Delivery",
            "project": "Review project",
            "role": "Review role",
            "arrival_date": "2026-11-12",
        },
    )
    training = "/api/v1/hr/candidate-samples/training"
    listed = client.get(training)
    assert listed.status_code == 200
    response = listed.json()[0]
    assert (
        response["department"],
        response["project"],
        response["role"],
        response["arrival_date"],
    ) == ("Delivery", "Review project", "Review role", "2026-11-12")
    assert response["can_edit"]
    assert (
        client.post(
            f"{training}/{candidate.pk}", {"action": "day_one"}, content_type="application/json"
        ).status_code
        == 200
    )
    # 首日通过不再自动生成入职案例，历史「培训储备」选项已停止新选。
    candidate.refresh_from_db()
    assert candidate.details["local_training"]["day_1"]["outcome"] == "passed"
    assert (
        client.post(
            f"{training}/{candidate.pk}",
            {"action": "day_two_reserve"},
            content_type="application/json",
        ).status_code
        == 422
    )

    case = PendingOnboarding.objects.create(
        details={
            "local_training_candidate_id": candidate.pk,
            "recruitment_number": "DEMO-REVIEW",
            "local_contract_status": "unsigned",
        }
    )
    onboarding = f"/api/v1/hr/onboarding-samples/{case.pk}"

    def post(path, **payload):
        return client.post(f"{onboarding}/{path}", payload, content_type="application/json")

    assert client.get("/api/v1/hr/onboarding-samples").status_code == 200
    assert post("simulate", stage="create").status_code == 200
    assert post("simulate", stage="activate").status_code == 200
    assert post("contract-launch", action="prepare").status_code == 200
    assert post("contract-launch", action="launch").status_code == 200
    assert post("contract-receipt", signed=False).status_code == 200
    case.refresh_from_db()
    employee = Person.objects.create(
        name="Incoming employee",
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    case.person = employee
    case.details = {**case.details, "local_registered_at": timezone.now().isoformat()}
    case.save(update_fields=["person", "details"])

    returned = client.get("/api/v1/hr/onboarding-samples").json()[0]
    assert returned["can_simulate"]
    assert returned["can_confirm_signature"] is False
    assert post("contract-receipt", signed=True).status_code == 403
    grant_operation(operator_person, "hr.set_person_status", "self")
    assert post("contract-receipt", signed=True).status_code == 403
    employee.refresh_from_db()
    case.refresh_from_db()
    assert employee.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING
    assert case.details["local_contract_status"] == "unsigned"
    assert EmploymentContract.objects.get().details["signing_status"] == "unsigned"

    grant_operation(operator_person, "hr.set_person_status")
    assert post("contract-receipt", signed=True).status_code == 200
    employee.refresh_from_db()
    assert employee.employment_status == Person.EmploymentStatus.EMPLOYED
