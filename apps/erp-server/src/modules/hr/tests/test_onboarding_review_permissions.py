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


@pytest.mark.django_db
def test_perm_hr_005_onboarding_list_decoupled_from_candidate_scope_permission(client, settings):
    from modules.annotation.models import Customer, Project
    from modules.organization.models import Organization

    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    activate_granular_permissions()

    specialist, specialist_person = create_ready_actor(settings, suffix="perm-hr-005-specialist")
    scope_owner, scope_owner_person = create_ready_actor(settings, suffix="perm-hr-005-scope-owner")
    other_pm, other_pm_person = create_ready_actor(settings, suffix="perm-hr-005-pm")

    grant_operation(specialist_person, "hr.view_onboarding_cases")
    for permission in (
        "hr.view_onboarding_candidates",
        "hr.assess_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.view_onboarding_cases",
    ):
        grant_operation(scope_owner_person, permission)

    company = Organization.objects.create(
        organization_code="HR005-CO",
        organization_name="测试公司005",
        organization_type="COMPANY",
    )
    dept = Organization.objects.create(
        organization_code="HR005-DEPT",
        organization_name="跨部门005",
        company=company,
        parent=company,
    )
    customer = Customer.objects.create(customer_code="HR005-CUST", customer_name="客户005")
    project = Project.objects.create(
        project_code="HR005-PROJ",
        project_name="跨项目005",
        customer=customer,
        pm=other_pm_person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )

    project_candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}hr005-proj",
        training_project=project,
        details={
            "name": "项目待入职",
            "recruitment_number": "HR005-PROJ-1",
            "recruitment_link": "ready",
            "project": project.project_name,
            "arrival_date": "2026-11-12",
        },
    )
    dept_candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}hr005-dept",
        training_department=dept,
        details={
            "name": "部门待入职",
            "recruitment_number": "HR005-DEPT-1",
            "recruitment_link": "ready",
            "department": dept.organization_name,
            "arrival_date": "2026-11-13",
        },
    )
    project_case = PendingOnboarding.objects.create(
        details={
            "local_training_candidate_id": project_candidate.pk,
            "recruitment_number": "HR005-PROJ-1",
            "local_contract_status": "unsigned",
        }
    )
    project_candidate.details = {
        **project_candidate.details,
        "local_training": {"day_2": {"outcome": "passed", "onboarding_id": project_case.pk}},
    }
    project_candidate.save(update_fields=["details"])
    dept_case = PendingOnboarding.objects.create(
        details={
            "local_training_candidate_id": dept_candidate.pk,
            "recruitment_number": "HR005-DEPT-1",
            "local_contract_status": "unsigned",
        }
    )

    def authenticate(actor):
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
        session["iam_auth_version"] = actor.auth_version
        session.save()

    # 1. Read-only HR specialist: only hr.view_onboarding_cases (NO candidate scope permission).
    authenticate(specialist)
    caps = client.get("/api/v1/annotation-projects/capabilities")
    assert caps.status_code == 200, caps.content
    ops = caps.json()["operations"]
    assert ops["hr.view_onboarding_cases"] is True
    assert ops["hr.manage_onboarding_candidate_scope"] is False
    assert ops["hr.view_onboarding_candidates"] is False

    list_resp = client.get("/api/v1/hr/onboarding-samples")
    assert list_resp.status_code == 200, list_resp.content
    rows_by_id = {row["id"]: row for row in list_resp.json()}
    assert set(rows_by_id) == {project_case.pk, dept_case.pk}
    for row in rows_by_id.values():
        assert row["can_manage"] is False
        assert not row["can_prepare"]
        assert not row["can_request_exit"]
        assert not row["can_request_account"]
        assert row["can_simulate"] is False

    page_resp = client.get("/api/v1/hr/onboarding-samples/page")
    assert page_resp.status_code == 200, page_resp.content
    assert page_resp.json()["total"] == 2
    assert {item["id"] for item in page_resp.json()["items"]} == {project_case.pk, dept_case.pk}

    # Onboarding write actions remain rejected without hr.manage_onboarding_cases.
    assert (
        client.post(
            f"/api/v1/hr/onboarding-samples/{project_case.pk}/exit",
            {"reason": "未授权退出"},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/hr/onboarding-samples/{project_case.pk}/simulate",
            {"stage": "create"},
            content_type="application/json",
        ).status_code
        == 403
    )
    prep_url = f"/api/v1/hr/onboarding-cases/{project_case.pk}/preparation"
    assert client.get(prep_url).status_code == 403

    # Add-candidate & training-scope mutation actions remain strictly rejected (403).
    assert (
        client.post(
            "/api/v1/hr/candidate-samples/confirmations",
            {"source_ids": ["rec-005"]},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/hr/candidate-samples/copy-supplement",
            {
                "records": [{"record_id": "rec-005"}],
                "arrival_from": "2026-11-01",
                "arrival_through": "2026-11-30",
                "apply": True,
            },
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/hr/candidate-samples/training/scope-options", {"kind": "department"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/hr/candidate-samples/training/{project_candidate.pk}/scope",
            {"kind": "department", "target_id": dept.pk, "reason": "尝试修改归属"},
            content_type="application/json",
        ).status_code
        == 403
    )

    # 2. Handling HR specialist: grant hr.manage_onboarding_cases (still NO candidate scope).
    grant_operation(specialist_person, "hr.manage_onboarding_cases")
    grant_operation(specialist_person, "hr.view_onboarding_candidates")

    managed_rows = {row["id"]: row for row in client.get("/api/v1/hr/onboarding-samples").json()}
    assert set(managed_rows) == {project_case.pk, dept_case.pk}
    assert managed_rows[project_case.pk]["can_manage"] is True
    assert managed_rows[project_case.pk]["can_request_exit"] is True
    assert (
        client.post(
            f"/api/v1/hr/onboarding-samples/{project_case.pk}/exit",
            {"reason": "待入职人员放弃入职"},
            content_type="application/json",
        ).status_code
        == 200
    )

    # Candidate creation & training-scope mutation stay rejected with manage_onboarding_cases.
    assert (
        client.post(
            "/api/v1/hr/candidate-samples/confirmations",
            {"source_ids": ["rec-005"]},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/hr/candidate-samples/copy-supplement",
            {
                "records": [{"record_id": "rec-005"}],
                "arrival_from": "2026-11-01",
                "arrival_through": "2026-11-30",
                "apply": True,
            },
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/hr/candidate-samples/training/scope-options", {"kind": "department"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/hr/candidate-samples/training/{dept_candidate.pk}/scope",
            {"kind": "department", "target_id": dept.pk, "reason": "尝试修改归属"},
            content_type="application/json",
        ).status_code
        == 403
    )

    # 3. Existing role with hr.manage_onboarding_candidate_scope remains unaffected.
    authenticate(scope_owner)
    assert (
        client.get(
            "/api/v1/hr/candidate-samples/training/scope-options", {"kind": "department"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/hr/candidate-samples/training/{dept_candidate.pk}/scope",
            {"kind": "department", "target_id": dept.pk, "reason": "核对部门归属"},
            content_type="application/json",
        ).status_code
        == 200
    )
