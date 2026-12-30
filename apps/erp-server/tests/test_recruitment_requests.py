from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr.models import RecruitmentDelivery, RecruitmentRequest
from modules.hr.recruitment_schemas import RecruitmentForm
from modules.hr.tasks import maintain_recruitment_requests_task
from modules.hr.use_cases.recruitment_requests import validate_recruitment_form


def test_recruitment_maintenance_is_scheduled_once_per_minute(settings):
    schedules = [
        (name, entry["schedule"])
        for name, entry in settings.CELERY_BEAT_SCHEDULE.items()
        if entry["task"] == maintain_recruitment_requests_task.name
    ]
    assert schedules == [("recruitment-maintenance", 60.0)]


def test_reassign_recruitment_request_service_delegates(monkeypatch):
    from modules.hr import services

    expected = {"status": "ACTIVE"}
    monkeypatch.setattr(
        "modules.hr.use_cases.recruitment_requests.reassign_recruitment_request",
        lambda *args, **kwargs: expected,
    )

    assert services.reassign_recruitment_request("actor", 458, {"reason": "调整"}) == expected


@pytest.fixture
def project_recruitment_context(recruitment_context, monkeypatch):
    from modules.annotation.models import Customer, Project
    from modules.hr.use_cases import recruitment_requests as domain

    owner, _, _, _, values = recruitment_context
    customer = Customer.objects.create(customer_code="TAB", customer_name="Tab")
    projects = [
        Project.objects.create(
            project_code=f"TAB-{i}",
            project_name=f"项目{i}",
            customer=customer,
            status="ESTABLISHED",
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
            pm_id=domain.active_person_id(owner),
        )
        for i in range(2)
    ]
    monkeypatch.setattr(
        domain, "_projects", lambda actor: Project.objects.filter(pk__in=[p.pk for p in projects])
    )
    records = [
        domain.submit_recruitment_request(
            owner,
            {
                "idempotency_key": f"tab-{p.pk}",
                "source": "PROJECT",
                "form": {**values, "ownership_type": "PROJECT", "ownership_id": p.pk},
            },
        )
        for p in projects
    ]
    return owner, projects, records, values


@pytest.mark.django_db
def test_project_list_filters_before_expiry_and_pagination(project_recruitment_context):
    from modules.hr.use_cases import recruitment_requests as domain

    owner, projects, records, _ = project_recruitment_context
    RecruitmentRequest.objects.filter(pk=records[1]["id"]).update(
        deadline=timezone.localdate() - timedelta(days=1)
    )
    result = domain.recruitment_requests_page(owner, project_id=projects[0].pk, limit=1)
    assert result["total"] == 1
    assert [row["id"] for row in result["items"]] == [records[0]["id"]]
    assert RecruitmentRequest.objects.get(pk=records[1]["id"]).status == "PENDING_REVIEW"


@pytest.mark.django_db
def test_project_context_rejects_cross_project_detail_and_submit(project_recruitment_context):
    from django.http import Http404

    from modules.hr.use_cases import recruitment_requests as domain

    owner, projects, records, values = project_recruitment_context
    with pytest.raises(Http404):
        domain.recruitment_request_detail(owner, records[1]["id"], project_id=projects[0].pk)
    before = RecruitmentRequest.objects.count()
    with pytest.raises(HttpError):
        domain.submit_recruitment_request(
            owner,
            {
                "idempotency_key": "wrong-context",
                "context_project_id": projects[0].pk,
                "source": "PROJECT",
                "form": {**values, "ownership_type": "PROJECT", "ownership_id": projects[1].pk},
            },
        )
    assert RecruitmentRequest.objects.count() == before


@pytest.mark.django_db
def test_project_context_requires_project_access(project_recruitment_context, monkeypatch):
    from django.http import Http404

    from modules.annotation.models import Project
    from modules.hr.use_cases import recruitment_requests as domain

    owner, projects, records, _ = project_recruitment_context
    monkeypatch.setattr(domain, "_projects", lambda actor: Project.objects.none())
    with pytest.raises(Http404):
        domain.recruitment_requests_page(owner, project_id=projects[0].pk)
    with pytest.raises(Http404):
        domain.recruitment_request_detail(owner, records[0]["id"], project_id=projects[0].pk)


@pytest.mark.django_db
def test_project_options_and_rejected_resubmit_keep_original_project(
    project_recruitment_context, recruitment_context
):
    from modules.hr.use_cases import recruitment_requests as domain

    owner, projects, records, values = project_recruitment_context
    manager = recruitment_context[2]
    options = domain.recruitment_request_options(owner, project_id=projects[0].pk)
    assert options["ownerships"] == [
        {"type": "PROJECT", "id": projects[0].pk, "name": projects[0].project_name}
    ]
    assert options["capabilities"]["can_submit"] is True
    domain.review_recruitment_request(
        manager,
        records[0]["id"],
        {
            "version": 1,
            "decision": "REJECTED",
            "reason": "补充",
            "idempotency_key": "reject-context",
        },
    )
    with pytest.raises(HttpError):
        domain.resubmit_recruitment_request(
            owner,
            records[0]["id"],
            {
                "version": 1,
                "idempotency_key": "resubmit-context",
                "context_project_id": projects[1].pk,
                "form": {**values, "ownership_type": "PROJECT", "ownership_id": projects[1].pk},
            },
        )
    row = RecruitmentRequest.objects.get(pk=records[0]["id"])
    assert row.project_id == projects[0].pk
    assert row.version == 1
    assert row.status == "REJECTED"


@pytest.mark.django_db
def test_project_filter_does_not_expand_recruitment_visibility(
    project_recruitment_context, recruitment_context
):
    from modules.hr.use_cases import recruitment_requests as domain

    _, projects, _, _ = project_recruitment_context
    other = recruitment_context[1]
    result = domain.recruitment_requests_page(other, project_id=projects[0].pk)
    assert result["items"] == []
    assert result["total"] == 0


@pytest.mark.django_db
@pytest.mark.parametrize("project_id", [0, -1])
def test_invalid_project_filter_is_rejected(recruitment_context, project_id):
    from modules.hr.use_cases import recruitment_requests as domain

    with pytest.raises(HttpError) as error:
        domain.recruitment_requests_page(recruitment_context[0], project_id=project_id)
    assert error.value.status_code == 422


@pytest.fixture
def recruitment_context(settings, monkeypatch):
    from modules.hr.models import EmploymentAssignment, Person
    from modules.hr.use_cases import recruitment_requests as domain
    from modules.iam.models import User, UserPersonLink
    from modules.organization.models import Organization, Position

    department = Organization.objects.create(
        organization_code="D", organization_name="行政与职场运营部"
    )
    hr_department = Organization.objects.create(
        organization_code="HR", organization_name="人才开发部"
    )
    company = Organization.objects.create(
        organization_code="COMPANY", organization_name="公司", organization_type="COMPANY"
    )
    Organization.objects.filter(pk__in=[department.pk, hr_department.pk]).update(
        company=company, parent=company
    )
    department.refresh_from_db()
    hr_department.refresh_from_db()
    position = Position.objects.create(
        position_code="P",
        position_name="招聘经理",
        company=company,
        department=department,
        validity_mode="ALWAYS_ENABLED",
    )
    owner = User.objects.create_user(username="owner")
    other = User.objects.create_user(username="other")
    manager = User.objects.create_user(username="manager")
    hr_user = User.objects.create_user(username="hr-user")
    person = Person.objects.create(name="owner", employment_status="EMPLOYED", employee_no="owner")
    manager_person = Person.objects.create(
        name="manager", employment_status="EMPLOYED", employee_no="manager"
    )
    hr = Person.objects.create(name="hr", employment_status="EMPLOYED", employee_no="hr")
    UserPersonLink.objects.create(user=hr_user, person=hr, created_by=hr_user)
    Person.objects.filter(pk__in=[person.pk, manager_person.pk, hr.pk]).update(company=company)
    for p, dep in [(person, department), (manager_person, department), (hr, hr_department)]:
        EmploymentAssignment.objects.create(
            person=p,
            organization=dep,
            company=company,
            position=position,
            effective_from=timezone.localdate(),
        )
    settings.RECRUITMENT_MANAGER_POSITION_ID = position.pk
    settings.RECRUITMENT_HR_DEPARTMENT_ID = hr_department.pk
    settings.RECRUITMENT_WORK_LOCATIONS = [{"id": 1, "name": "线上"}]
    monkeypatch.setattr(
        domain,
        "active_person_id",
        lambda actor: manager_person.pk if actor.pk == manager.pk else person.pk,
    )
    monkeypatch.setattr(
        domain, "_scope", lambda actor, action: "all" if actor.pk == manager.pk else "self"
    )
    monkeypatch.setattr(domain, "_projects", lambda actor: [])
    monkeypatch.setattr(domain, "_schedule", lambda job_id: None)
    monkeypatch.setattr("modules.iam.services.active_person_id", lambda actor: person.pk)
    values = form_values()
    values.update(department_id=department.pk, ownership_id=department.pk, position_id=position.pk)
    return owner, other, manager, hr, values


@pytest.mark.django_db
def test_recruitment_project_options_have_constant_query_budget(recruitment_context, monkeypatch):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import Customer, Project
    from modules.hr.use_cases import recruitment_requests as domain

    actor = recruitment_context[0]
    customer = Customer.objects.create(customer_code="PERF", customer_name="Performance")
    monkeypatch.setattr(domain, "_projects", lambda actor: Project.objects.filter(is_legacy=False))
    counts = []
    for size in (1, 10, 50):
        start = Project.objects.count()
        Project.objects.bulk_create(
            [
                Project(
                    project_code=f"PERF-{i}",
                    project_name=f"Performance {i}",
                    customer=customer,
                    status="ESTABLISHED",
                    is_legacy=False,
                    project_origin="HISTORICAL_IMPORT",
                    pm_id=domain.active_person_id(actor),
                )
                for i in range(start, size)
            ]
        )
        with CaptureQueriesContext(connection) as queries:
            result = domain.recruitment_request_options(actor)
        assert len([row for row in result["ownerships"] if row["type"] == "PROJECT"]) == size
        counts.append(len(queries))
    assert counts == [counts[0]] * 3, counts
    print(f"HR_RECRUITMENT_PROJECT_OPTIONS={counts}")


@pytest.mark.django_db
def test_submit_idempotence_scope_reject_revision_batch_and_reassign(recruitment_context):
    from django.http import Http404

    from modules.hr.use_cases import recruitment_requests as domain

    owner, other, manager, hr, values = recruitment_context
    command = {"idempotency_key": "first", "form": values}
    first = domain.submit_recruitment_request(owner, command)
    assert domain.submit_recruitment_request(owner, command)["id"] == first["id"]
    with pytest.raises(Http404):
        domain.recruitment_request_detail(other, first["id"])
    with pytest.raises(HttpError):
        domain.review_recruitment_request(
            manager,
            first["id"],
            {
                "version": 1,
                "decision": "REJECTED",
                "reason": " ",
                "idempotency_key": "reject-empty",
            },
        )
    rejected = domain.review_recruitment_request(
        manager,
        first["id"],
        {"version": 1, "decision": "REJECTED", "reason": "补充说明", "idempotency_key": "reject"},
    )
    assert rejected["status"] == "REJECTED"
    revised = domain.resubmit_recruitment_request(
        owner, first["id"], {"version": 1, "idempotency_key": "revision", "form": values}
    )
    assert revised["version"] == 2
    domain.review_recruitment_request(
        manager, first["id"], {"version": 2, "decision": "APPROVED", "idempotency_key": "approve"}
    )
    batch = domain.assign_recruitment_requests(
        manager,
        {
            "idempotency_key": "batch",
            "hr_person_id": hr.pk,
            "items": [{"id": first["id"], "version": 2}, {"id": 99999, "version": 1}],
        },
    )
    assert [r["success"] for r in batch["results"]] == [True, False]
    assert list(
        RecruitmentDelivery.objects.filter(request_id=first["id"])
        .order_by("event_seq", "pk")
        .values_list("operation", flat=True)
    ) == ["CREATE", "REJECT_FIELD", "REJECT_COMMENT", "RESUBMIT", "APPROVE", "ASSIGN"]
    row = RecruitmentRequest.objects.get(pk=first["id"])
    row.external_record_id = "rec-existing"
    row.save()
    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import User, UserPersonLink
    from modules.organization.models import Organization, Position

    hr_department = Organization.objects.get(organization_name="人才开发部")
    hr2_user = User.objects.create_user(username="hr-user-2")
    hr2 = Person.objects.create(
        name="hr2", employment_status="EMPLOYED", employee_no="hr2", company=hr_department.company
    )
    UserPersonLink.objects.create(user=hr2_user, person=hr2, created_by=hr2_user)
    EmploymentAssignment.objects.create(
        person=hr2,
        organization=hr_department,
        company=hr_department.company,
        position=Position.objects.get(pk=values["position_id"]),
        effective_from=timezone.localdate(),
    )
    with pytest.raises(HttpError, match="无需重复改派") as same_hr_err:
        domain.reassign_recruitment_request(
            manager,
            first["id"],
            {
                "version": 2,
                "assignment_version": 1,
                "idempotency_key": "reassign-same",
                "hr_person_id": hr.pk,
                "reason": "误选同人",
            },
        )
    assert same_hr_err.value.status_code == 422
    reassigned = domain.reassign_recruitment_request(
        manager,
        first["id"],
        {
            "version": 2,
            "assignment_version": 1,
            "idempotency_key": "reassign",
            "hr_person_id": hr2.pk,
            "reason": "调整",
        },
    )
    assert reassigned["assignment_version"] == 2
    assert reassigned["hr_person_id"] == hr2.pk
    assert RecruitmentDelivery.objects.latest("pk").operation == "REASSIGN"
    assert row.revisions.count() == 2
    assert revised["snapshot"]["submitted_at"] == first["snapshot"]["submitted_at"]
    with pytest.raises(HttpError):
        domain.reassign_recruitment_request(
            manager,
            first["id"],
            {
                "version": 2,
                "assignment_version": 1,
                "idempotency_key": "stale-reassign",
                "hr_person_id": hr.pk,
                "reason": "过期调整",
            },
        )


@pytest.mark.django_db
def test_manager_eligibility_requires_current_position_and_role_permission(
    recruitment_context, monkeypatch
):
    from django.core.exceptions import PermissionDenied

    from modules.hr.use_cases import recruitment_requests as domain
    from modules.organization.models import Position

    _, _, manager, _, _ = recruitment_context
    assert domain.recruitment_manager_eligible(manager)
    monkeypatch.setattr(domain, "_scope", lambda actor, action: "none")
    with pytest.raises(PermissionDenied):
        domain._require_manager(manager, "review_recruitment_request")
    Position.objects.filter(position_name="招聘经理").update(status="INACTIVE")
    assert not domain.recruitment_manager_eligible(manager)


@pytest.mark.django_db
def test_retry_self_scope_denies_other_applicants(recruitment_context, monkeypatch):
    from django.core.exceptions import PermissionDenied

    from modules.hr.use_cases import recruitment_requests as domain

    owner, _, manager, _, values = recruitment_context
    detail = domain.submit_recruitment_request(owner, {"idempotency_key": "scope", "form": values})
    row = RecruitmentRequest.objects.get(pk=detail["id"])
    row.deliveries.filter(operation="CREATE").update(status="FAILED")
    monkeypatch.setattr(
        domain,
        "_scope",
        lambda actor, action: "self" if action == "retry_recruitment_request" else "all",
    )
    assert not domain.recruitment_request_detail(manager, row.pk)["capabilities"]["can_retry"]
    with pytest.raises(PermissionDenied):
        domain.retry_recruitment_request(manager, row.pk)


@pytest.mark.django_db
def test_hr_primary_assignment_cannot_borrow_current_secondary_end_date(recruitment_context):
    from modules.hr.models import EmploymentAssignment
    from modules.hr.use_cases import recruitment_requests as domain

    _, _, _, hr, values = recruitment_context
    assignment = EmploymentAssignment.objects.get(person=hr)
    assignment.effective_to = timezone.localdate() - timedelta(days=1)
    assignment.save()
    EmploymentAssignment.objects.create(
        person=hr,
        organization_id=values["department_id"],
        position_id=values["position_id"],
        effective_from=timezone.localdate(),
        is_primary=False,
    )
    assert not domain._hr_people().filter(pk=hr.pk).exists()


@pytest.mark.django_db
def test_company_level_positions_available_and_cross_company_positions_denied(recruitment_context):
    from modules.hr.use_cases import recruitment_requests as domain
    from modules.organization.models import Organization, Position

    owner, _, manager, _, values = recruitment_context
    own_position = Position.objects.get(pk=values["position_id"])
    assert own_position.organization_id is None
    other_company = Organization.objects.create(
        organization_code="OTHER-COMPANY", organization_name="另一公司", organization_type="COMPANY"
    )
    foreign = Position.objects.create(
        position_code="FOREIGN", position_name="其他公司岗位", company=other_company
    )
    for actor in (owner, manager):
        choices = domain.recruitment_request_options(actor)["positions"]
        # Multiple companies are unverified under the new single-company policy.
        assert own_position.pk not in {choice["id"] for choice in choices}
        assert foreign.pk not in {choice["id"] for choice in choices}
    foreign_form = {**values, "position_id": foreign.pk}
    with pytest.raises(HttpError):
        domain.submit_recruitment_request(
            owner, {"idempotency_key": "cross-company", "form": foreign_form}
        )
    assert not RecruitmentRequest.objects.filter(idempotency_key="cross-company").exists()


@pytest.mark.django_db
def test_http_contract_uses_real_iam_grants_and_manager_position(settings):
    from django.test import Client

    from granular_helpers import (
        activate_granular_permissions,
        attach_company_fixture,
        create_ready_actor,
        grant_operation,
    )
    from modules.hr.models import Person
    from modules.iam.models import FeishuIdentity
    from modules.organization.models import Position

    actor, person = create_ready_actor(settings, suffix="recruit-http")
    from modules.organization.models import Organization

    Organization.objects.filter(pk=person.organization_id).update(organization_name="申请部门")
    manager, manager_person = create_ready_actor(settings, suffix="recruit-manager-http")
    attach_company_fixture(person)
    attach_company_fixture(manager_person)
    for participant in (person, manager_person):
        Position.objects.filter(pk=participant.position_id).update(
            department_id=participant.organization_id, validity_mode="ALWAYS_ENABLED"
        )
    Person.objects.filter(pk__in=[person.pk, manager_person.pk]).update(
        employment_status="EMPLOYED"
    )
    Position.objects.filter(pk=manager_person.position_id).update(position_name="招聘经理")
    settings.RECRUITMENT_MANAGER_POSITION_ID = manager_person.position_id
    settings.RECRUITMENT_WORK_LOCATIONS = [{"id": 1, "name": "线上"}]
    activate_granular_permissions()
    grant_operation(person, "hr.view_recruitment_requests", "self")
    grant_operation(person, "hr.submit_recruitment_request", "self")
    grant_operation(manager_person, "hr.view_recruitment_requests", "all")
    grant_operation(manager_person, "hr.review_recruitment_request", "all")

    def authenticated(user):
        client = Client()
        client.force_login(user)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
        session["iam_auth_version"] = user.auth_version
        session.save()
        return client

    client = authenticated(actor)
    base = "/api/v1/hr/recruitment-requests"
    options = client.get(base + "/options")
    assert options.status_code == 200, options.content
    values = form_values()
    values.update(
        department_id=person.organization_id,
        ownership_id=person.organization_id,
        position_id=person.position_id,
    )
    response = client.post(
        base,
        {"idempotency_key": "http", "form": RecruitmentForm(**values).model_dump(mode="json")},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    detail = response.json()
    denied = client.post(
        f"{base}/{detail['id']}/review",
        {"version": 1, "decision": "APPROVED", "idempotency_key": "denied"},
        content_type="application/json",
    )
    assert denied.status_code == 403
    approved = authenticated(manager).post(
        f"{base}/{detail['id']}/review",
        {"version": 1, "decision": "APPROVED", "idempotency_key": "http-review"},
        content_type="application/json",
    )
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == "PENDING_ASSIGNMENT"


@pytest.mark.django_db
def test_only_final_accepted_batch_fully_invoiced_ends_project(recruitment_context):
    from modules.annotation.models import AcceptanceBatch, AcceptanceEvent, Customer, Project
    from modules.annotation.models.billing_requests import AcceptanceBillingRequest
    from modules.hr.models import Person
    from modules.hr.use_cases import recruitment_requests as domain

    owner, _, _, _, _ = recruitment_context
    person = Person.objects.get(employee_no="owner")
    customer = Customer.objects.create(customer_code="C", customer_name="客户")
    project = Project.objects.create(
        project_code="P", project_name="项目", customer=customer, status="PAUSED", is_legacy=True
    )
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="阶段",
        delivery_scope="范围",
        amount=1,
        status="ACCEPTED",
        effective_at=timezone.now(),
        recorded_by=owner,
    )
    event = AcceptanceEvent.objects.create(batch=batch, action="ACCEPT", recorded_by=owner)
    billing = AcceptanceBillingRequest.objects.create(
        batch=batch,
        project=project,
        customer=customer,
        pm=person,
        amount=1,
        approved_at=timezone.now(),
        source_event=event,
        created_by=owner,
        status="COMPLETED",
    )
    assert not domain.recruitment_project_completed(project.pk)
    batch.is_final = True
    batch.save()
    billing.status = "PENDING"
    billing.save()
    assert not domain.recruitment_project_completed(project.pk)
    billing.status = "COMPLETED"
    billing.save()
    assert domain.recruitment_project_completed(project.pk)


def form_values():
    return dict(
        department_id=1,
        work_location_ids=[1],
        position_id=1,
        ownership_type="DEPARTMENT",
        ownership_id=1,
        capability_direction="AI",
        priority="常规招聘",
        headcount=2,
        earliest_entry_date=timezone.localdate(),
        deadline=timezone.localdate(),
        employment_types=["全职"],
        age="不限",
        currently_employed="不限",
        majors=["不限"],
        institution_levels=["不限"],
        keywords=["不限"],
        gender="不限",
        job_hopping="不限",
        education=["不限"],
        experience=["不限"],
    )


@pytest.mark.parametrize(
    "field", ["majors", "institution_levels", "keywords", "education", "experience"]
)
def test_unlimited_is_exclusive(field):
    values = form_values()
    values[field] = ["不限", "其他"]
    with pytest.raises(HttpError):
        validate_recruitment_form(
            RecruitmentForm(**values), conditional_fields=[], required_fields=[]
        )


def test_deadline_is_inclusive_and_dates_ordered():
    values = form_values()
    validate_recruitment_form(RecruitmentForm(**values), conditional_fields=[], required_fields=[])
    values["deadline"] -= timedelta(days=1)
    with pytest.raises(HttpError):
        validate_recruitment_form(
            RecruitmentForm(**values), conditional_fields=[], required_fields=[]
        )


def test_optional_department_values_are_cleared():
    values = form_values()
    values["project_overview"] = "https://example.com"
    result = validate_recruitment_form(
        RecruitmentForm(**values), conditional_fields=[], required_fields=[]
    )
    assert result["project_overview"] == ""


@pytest.mark.django_db
def test_repeated_maintenance_ends_request_without_sending_or_dropping_known_update(settings):
    from modules.hr.models import Person
    from modules.iam.models import User
    from modules.organization.models import Organization, Position

    actor = User.objects.create_user(username="request-owner")
    department = Organization.objects.create(
        organization_code="request-dept", organization_name="人才开发部"
    )
    position = Position.objects.create(position_code="request-position", position_name="招聘经理")
    person = Person.objects.create(name="申请人")
    row = RecruitmentRequest.objects.create(
        applicant=actor,
        applicant_person=person,
        department=department,
        position=position,
        ownership_type="DEPARTMENT",
        ownership_id=department.pk,
        headcount=1,
        deadline=timezone.localdate() - timedelta(days=1),
        idempotency_key="end",
        request_hash="hash",
        submitted_at=timezone.now(),
        latest_submitted_at=timezone.now(),
        status="ACTIVE",
    )
    create = RecruitmentDelivery.objects.create(
        request=row, version=1, assignment_version=1, operation="CREATE"
    )
    update = RecruitmentDelivery.objects.create(
        request=row, version=1, assignment_version=2, operation="UPDATE_HR", record_id="rec1"
    )
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = False
    with patch("modules.approval.services.finish_business_task") as finish:
        assert maintain_recruitment_requests_task.run() == 0
        assert maintain_recruitment_requests_task.run() == 0
    finish.assert_called_once()
    assert row.events.filter(action="ENDED").count() == 1
    row.refresh_from_db()
    create.refresh_from_db()
    update.refresh_from_db()
    assert row.status == "ENDED"
    assert create.status == "STOPPED"
    assert update.status == "PENDING"


@pytest.mark.django_db
def test_functional_ownership_honors_self_and_all_scopes(recruitment_context):
    from modules.hr.use_cases import recruitment_requests as domain
    from modules.organization.models import Organization

    owner, _, manager, _, values = recruitment_context
    department = Organization.objects.get(pk=values["department_id"])
    other = Organization.objects.create(
        organization_code="OTHER-FUNC",
        organization_name="财务部门",
        company_id=department.company_id,
    )
    own = domain.recruitment_request_options(owner)["ownerships"]
    all_departments = domain.recruitment_request_options(manager)["ownerships"]
    assert other.pk not in {row["id"] for row in own if row["type"] == "DEPARTMENT"}
    assert other.pk in {row["id"] for row in all_departments if row["type"] == "DEPARTMENT"}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "parent_name,technical,equipment",
    [
        ("开发部", True, False),
        ("AI数据交付中心", True, True),
        ("IT部", False, True),
        ("行政部", False, False),
    ],
)
def test_recruitment_fields_inherit_department_ancestors(parent_name, technical, equipment):
    from modules.hr.use_cases.recruitment_requests import _conditional
    from modules.organization.models import Organization

    parent = Organization.objects.create(organization_code="COND-P", organization_name=parent_name)
    child = Organization.objects.create(
        organization_code="COND-C", organization_name="下属组", parent=parent
    )
    leaf = Organization.objects.create(
        organization_code="COND-L", organization_name="下属小组", parent=child
    )
    for department in [parent, child, leaf]:
        visible, required = _conditional(department.pk)
        assert ("written_test" in visible) is technical
        assert ("face_verification" in visible) is technical
        assert ("own_equipment" in visible) is equipment
        assert required == (["project_overview", "confidentiality"] if technical else [])


@pytest.mark.django_db
def test_subdepartment_submission_keeps_original_department_and_enforces_inherited_fields(
    recruitment_context,
):
    from modules.hr.models import RecruitmentRequest
    from modules.hr.use_cases import recruitment_requests as domain
    from modules.organization.models import Organization

    owner, _, _, _, values = recruitment_context
    child = Organization.objects.get(pk=values["department_id"])
    parent = Organization.objects.create(
        organization_code="DEV",
        organization_name="开发部",
        company_id=child.company_id,
        parent_id=child.company_id,
    )
    child.parent = parent
    child.organization_name = "开发组"
    child.save()
    options = domain.recruitment_request_options(owner)
    assert options["department_id"] == child.pk
    assert options["department_name"] == "开发组"
    assert "written_test" in options["conditional_fields"]
    with pytest.raises(HttpError):
        domain.submit_recruitment_request(owner, {"idempotency_key": "child", "form": values})
    values.update(
        project_overview="https://example.com/project",
        confidentiality="L2",
        written_test="https://example.com/test",
        face_verification="无需",
    )
    result = domain.submit_recruitment_request(owner, {"idempotency_key": "child", "form": values})
    saved = RecruitmentRequest.objects.get(pk=result["id"])
    assert saved.department_id == child.pk
    assert saved.snapshot["form"]["written_test"] == values["written_test"]
    assert saved.snapshot["form"]["face_verification"] == "无需"


@pytest.mark.django_db
def test_conditional_department_explicit_id_survives_rename(settings):
    from modules.hr.use_cases.recruitment_requests import _conditional
    from modules.organization.models import Organization

    parent = Organization.objects.create(organization_code="RENAMED", organization_name="研发部")
    child = Organization.objects.create(organization_code="CHILD", parent=parent)
    settings.RECRUITMENT_CONDITIONAL_DEPARTMENT_IDS = {"开发部": parent.pk}
    assert "written_test" in _conditional(child.pk)[0]


@pytest.mark.django_db
@pytest.mark.parametrize("invalid_parent", ["inactive", "other_company", "cycle"])
def test_conditional_department_does_not_inherit_invalid_hierarchy(invalid_parent):
    from modules.hr.use_cases.recruitment_requests import _conditional
    from modules.organization.models import Organization

    parent = Organization.objects.create(organization_code="PARENT", organization_name="开发部")
    child = Organization.objects.create(organization_code="CHILD", parent=parent)
    if invalid_parent == "inactive":
        parent.status = "INACTIVE"
    elif invalid_parent == "other_company":
        company = Organization.objects.create(
            organization_code="OTHER", organization_type="COMPANY"
        )
        parent.company = company
    else:
        parent.parent = child
    parent.save()
    if invalid_parent == "cycle":
        with pytest.raises(HttpError, match="层级存在循环"):
            _conditional(child.pk)
    else:
        assert _conditional(child.pk) == ([], [])


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["ALWAYS_DISABLED", "DATE_RANGE"])
def test_recruitment_rejects_positions_disabled_by_organization_policy(recruitment_context, mode):
    from modules.hr.use_cases import recruitment_requests as domain
    from modules.organization.models import Position

    owner, _, _, _, values = recruitment_context
    position = Position.objects.get(pk=values["position_id"])
    position.department_id = values["department_id"]
    position.validity_mode = mode
    position.valid_from = (
        timezone.localdate() - timedelta(days=10) if mode == "DATE_RANGE" else None
    )
    position.valid_until = (
        timezone.localdate() - timedelta(days=1) if mode == "DATE_RANGE" else None
    )
    position.save()
    assert not any(
        row["id"] == position.pk for row in domain.recruitment_request_options(owner)["positions"]
    )
    with pytest.raises(HttpError):
        domain.submit_recruitment_request(
            owner, {"idempotency_key": "invalid-position", "form": values}
        )


@pytest.mark.django_db
def test_hr_people_requires_enabled_mmos_account(recruitment_context):
    from modules.hr.use_cases import recruitment_requests as domain
    from modules.iam.models import UserPersonLink

    _, _, manager, hr, values = recruitment_context
    assert domain._hr_people().filter(pk=hr.pk).exists()
    link = UserPersonLink.objects.get(person=hr)
    link.user.is_active = False
    link.user.save(update_fields=["is_active"])
    assert not domain._hr_people().filter(pk=hr.pk).exists()
    detail = domain.submit_recruitment_request(
        recruitment_context[0], {"idempotency_key": "hr-check", "form": values}
    )
    domain.review_recruitment_request(
        manager,
        detail["id"],
        {"version": 1, "decision": "APPROVED", "idempotency_key": "hr-check-ok"},
    )
    with pytest.raises(HttpError) as exc:
        domain.assign_recruitment_requests(
            manager,
            {
                "idempotency_key": "hr-disabled",
                "hr_person_id": hr.pk,
                "items": [{"id": detail["id"], "version": 1}],
            },
        )
    assert exc.value.status_code == 422


@pytest.mark.django_db
def test_trial_failure_blocks_options_and_ends_active_requests(recruitment_context, monkeypatch):
    from modules.annotation.models import Customer, Project, ProjectTrial
    from modules.hr.models import Person
    from modules.hr.use_cases import recruitment_requests as domain

    owner, _, _, _, values = recruitment_context
    person = Person.objects.get(employee_no="owner")
    customer = Customer.objects.create(customer_code="TR", customer_name="客户")
    project = Project.objects.create(
        project_code="TR-1",
        project_name="试标项目",
        customer=customer,
        status="TRIAL",
        pm=person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        first_started_at=timezone.now(),
    )
    trial = ProjectTrial.objects.create(project=project, status="IN_PROGRESS")
    monkeypatch.setattr(domain, "_projects", lambda actor: Project.objects.filter(pk=project.pk))
    created = domain.submit_recruitment_request(
        owner,
        {
            "idempotency_key": "trial-req",
            "source": "TRIAL",
            "context_trial_id": trial.pk,
            "form": {**values, "ownership_type": "PROJECT", "ownership_id": project.pk},
        },
    )
    assert created["trial_id"] == trial.pk
    trial.status = "FAILED"
    trial.result = "FAILURE"
    trial.save()
    domain.terminate_project_recruitment_requests(project_id=project.pk, trial_id=trial.pk)
    ended = RecruitmentRequest.objects.get(pk=created["id"])
    assert ended.status == "ENDED"
    assert ended.end_reason == "TRIAL_FAILED"
    opts = domain.recruitment_request_options(owner, trial_id=trial.pk)
    assert not opts["capabilities"]["can_submit"]


@pytest.mark.django_db
def test_partial_stage_batch_invoicing_prevents_final_project_completion(recruitment_context):
    from modules.annotation.models import AcceptanceBatch, AcceptanceEvent, Customer, Project
    from modules.annotation.models.billing_requests import AcceptanceBillingRequest
    from modules.hr.models import Person
    from modules.hr.use_cases import recruitment_requests as domain

    owner, _, _, _, _ = recruitment_context
    person = Person.objects.get(employee_no="owner")
    customer = Customer.objects.create(customer_code="PC", customer_name="客户")
    project = Project.objects.create(
        project_code="PC-1",
        project_name="分段项目",
        customer=customer,
        status="DELIVERY_COMPLETED",
        pm=person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    stage_batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="阶段1",
        delivery_scope="r",
        amount=10,
        status="ACCEPTED",
        effective_at=timezone.now(),
        recorded_by=owner,
    )
    stage_evt = AcceptanceEvent.objects.create(
        batch=stage_batch, action="ACCEPT", recorded_by=owner
    )
    stage_billing = AcceptanceBillingRequest.objects.create(
        batch=stage_batch,
        project=project,
        customer=customer,
        pm=person,
        amount=10,
        approved_at=timezone.now(),
        source_event=stage_evt,
        created_by=owner,
        status="PENDING",
    )
    final_batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=2,
        title="终验",
        delivery_scope="r",
        amount=20,
        is_final=True,
        status="ACCEPTED",
        effective_at=timezone.now(),
        recorded_by=owner,
    )
    final_evt = AcceptanceEvent.objects.create(
        batch=final_batch, action="ACCEPT", recorded_by=owner
    )
    AcceptanceBillingRequest.objects.create(
        batch=final_batch,
        project=project,
        customer=customer,
        pm=person,
        amount=20,
        approved_at=timezone.now(),
        source_event=final_evt,
        created_by=owner,
        status="COMPLETED",
    )
    assert not domain.recruitment_project_completed(project.pk)
    stage_billing.status = "COMPLETED"
    stage_billing.save()
    assert domain.recruitment_project_completed(project.pk)


@pytest.mark.django_db
def test_functional_department_manager_and_position_department_validation(recruitment_context):
    from modules.hr.use_cases import recruitment_requests as domain
    from modules.organization.models import Organization, Position, WorkLocation

    owner, _, _, _, values = recruitment_context
    dept = Organization.objects.get(pk=values["department_id"])
    dept.organization_name = "智能产品方案部"
    dept.manager_user = owner
    dept.save()
    other_dept = Organization.objects.create(
        organization_code="OTHER-DEP",
        organization_name="IT部",
        organization_type="DEPARTMENT",
        company=dept.company,
        parent=dept.company,
    )
    other_pos = Position.objects.create(
        position_code="OTHER-POS",
        position_name="IT专员",
        company=dept.company,
        department=other_dept,
        validity_mode="ALWAYS_ENABLED",
    )
    from uuid import uuid4

    wl = WorkLocation.objects.create(
        code="LOC-TEST-1",
        name="渝-汉国中心",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=owner,
    )
    opts = domain.recruitment_request_options(owner)
    assert opts["department_name"] == "AI产品与应用部"
    assert [row["name"] for row in opts["work_locations"]] == ["渝-汉国中心"]
    with pytest.raises(HttpError, match="所属部门"):
        domain.submit_recruitment_request(
            owner,
            {
                "idempotency_key": "wrong-dept-pos",
                "form": {**values, "work_location_ids": [wl.pk], "position_id": other_pos.pk},
            },
        )
    ok = domain.submit_recruitment_request(
        owner, {"idempotency_key": "ok-dept-pos", "form": {**values, "work_location_ids": [wl.pk]}}
    )
    assert ok["department_name"] == "AI产品与应用部"
    assert ok["ownership_name"] == "AI产品与应用部"


@pytest.mark.django_db
def test_per_task_retry_targets_failed_comment_independently(recruitment_context):
    from modules.hr.use_cases import recruitment_requests as domain

    owner, _, manager, _, values = recruitment_context
    detail = domain.submit_recruitment_request(
        owner, {"idempotency_key": "comment-retry", "form": values}
    )
    domain.review_recruitment_request(
        manager,
        detail["id"],
        {"version": 1, "decision": "REJECTED", "reason": "补充详情", "idempotency_key": "reject-c"},
    )
    field_job = RecruitmentDelivery.objects.get(request_id=detail["id"], operation="REJECT_FIELD")
    comment_job = RecruitmentDelivery.objects.get(
        request_id=detail["id"], operation="REJECT_COMMENT"
    )
    field_job.status = "SUCCEEDED"
    field_job.save()
    comment_job.status = "FAILED"
    comment_job.error_code = "comment_failed"
    comment_job.save()
    retried = domain.retry_recruitment_request(owner, detail["id"], delivery_id=comment_job.pk)
    comment_job.refresh_from_db()
    field_job.refresh_from_db()
    assert comment_job.status == "PENDING"
    assert field_job.status == "SUCCEEDED"
    assert retried["capabilities"]["can_retry"] is False


@pytest.mark.django_db
def test_resubmit_clears_trial_id_only_when_changing_away_from_trial_project(
    recruitment_context, monkeypatch
):
    from modules.annotation.models import Customer, Project, ProjectTrial
    from modules.hr.models import Person
    from modules.hr.use_cases import recruitment_requests as domain

    owner, _, manager, _, values = recruitment_context
    person = Person.objects.get(employee_no="owner")
    customer = Customer.objects.create(customer_code="TR-SW", customer_name="客户")
    trial_project = Project.objects.create(
        project_code="TR-SW-1",
        project_name="试标项目",
        customer=customer,
        status="TRIAL",
        pm=person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        first_started_at=timezone.now(),
    )
    other_project = Project.objects.create(
        project_code="TR-SW-2",
        project_name="正式项目",
        customer=customer,
        status="ESTABLISHED",
        pm=person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        first_started_at=timezone.now(),
    )
    trial = ProjectTrial.objects.create(project=trial_project, status="IN_PROGRESS")
    monkeypatch.setattr(
        domain,
        "_projects",
        lambda actor: Project.objects.filter(pk__in=[trial_project.pk, other_project.pk]),
    )
    created = domain.submit_recruitment_request(
        owner,
        {
            "idempotency_key": "trial-resubmit-1",
            "source": "TRIAL",
            "context_trial_id": trial.pk,
            "form": {**values, "ownership_type": "PROJECT", "ownership_id": trial_project.pk},
        },
    )
    assert created["trial_id"] == trial.pk
    domain.review_recruitment_request(
        manager,
        created["id"],
        {"version": 1, "decision": "REJECTED", "reason": "补资料", "idempotency_key": "rej-1"},
    )
    kept = domain.resubmit_recruitment_request(
        owner,
        created["id"],
        {
            "version": 1,
            "idempotency_key": "resubmit-same",
            "form": {**values, "ownership_type": "PROJECT", "ownership_id": trial_project.pk},
        },
    )
    assert kept["trial_id"] == trial.pk
    domain.review_recruitment_request(
        manager,
        created["id"],
        {"version": 2, "decision": "REJECTED", "reason": "改归属", "idempotency_key": "rej-2"},
    )
    switched = domain.resubmit_recruitment_request(
        owner,
        created["id"],
        {
            "version": 2,
            "idempotency_key": "resubmit-other",
            "form": {**values, "ownership_type": "PROJECT", "ownership_id": other_project.pk},
        },
    )
    assert switched["trial_id"] is None
    assert RecruitmentRequest.objects.get(pk=created["id"]).trial_id is None


@pytest.mark.django_db
@pytest.mark.parametrize("bad_headcount", [2147483648, 10000, 0, -1])
def test_headcount_upper_and_lower_bounds_reject_with_422(settings, bad_headcount):
    from django.test import Client

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam.models import FeishuIdentity

    actor, person = create_ready_actor(settings, suffix=f"hc-{bad_headcount}")
    activate_granular_permissions()
    grant_operation(person, "hr.view_recruitment_requests", "self")
    grant_operation(person, "hr.submit_recruitment_request", "self")
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()

    values = form_values()
    values.update(
        department_id=person.organization_id,
        ownership_id=person.organization_id,
        position_id=person.position_id,
    )
    resp = client.post(
        "/api/v1/hr/recruitment-requests",
        {
            "idempotency_key": f"bad-hc-{bad_headcount}",
            "form": {**values, "headcount": bad_headcount},
        },
        content_type="application/json",
    )
    assert resp.status_code == 422


@pytest.mark.django_db
def test_recruitment_validation_errors_use_chinese_field_labels(recruitment_context):
    from modules.hr.use_cases import recruitment_requests as domain

    _, _, _, _, values = recruitment_context
    with pytest.raises(HttpError) as url_err:
        domain.validate_recruitment_form(
            RecruitmentForm.model_validate({**values, "project_overview": "http://localhost/doc"}),
            conditional_fields=["project_overview"],
            required_fields=["project_overview"],
        )
    assert url_err.value.status_code == 422
    assert "项目概览" in str(url_err.value)
    assert "project_overview" not in str(url_err.value)

    with pytest.raises(HttpError) as req_err:
        domain.validate_recruitment_form(
            RecruitmentForm.model_validate({**values, "project_overview": ""}),
            conditional_fields=["project_overview"],
            required_fields=["project_overview"],
        )
    assert req_err.value.status_code == 422
    assert "项目概览" in str(req_err.value)
    assert "project_overview" not in str(req_err.value)


@pytest.mark.django_db
def test_recruitment_search_supports_hash_id_and_pending_waiting_delivery_filter(
    recruitment_context,
):
    from modules.hr.use_cases import recruitment_requests as domain

    owner, _, manager, hr, values = recruitment_context
    waiting_req = domain.submit_recruitment_request(
        owner, {"idempotency_key": "wait-list", "form": values}
    )
    pending_req = domain.submit_recruitment_request(
        owner, {"idempotency_key": "pend-list", "form": values}
    )
    domain.review_recruitment_request(
        manager,
        pending_req["id"],
        {"version": 1, "decision": "APPROVED", "idempotency_key": "approve-pend"},
    )
    domain.assign_recruitment_requests(
        manager,
        {
            "idempotency_key": "assign-pend",
            "hr_person_id": hr.pk,
            "items": [{"id": pending_req["id"], "version": 1}],
        },
    )
    done_req = domain.submit_recruitment_request(
        owner, {"idempotency_key": "done-list", "form": values}
    )
    domain.review_recruitment_request(
        manager,
        done_req["id"],
        {"version": 1, "decision": "APPROVED", "idempotency_key": "approve-done"},
    )
    RecruitmentDelivery.objects.filter(request_id=done_req["id"]).update(status="SUCCEEDED")

    # BUG-REC-003: search #ID, plain ID, and huge overflow ID safely
    assert [
        row["id"]
        for row in domain.recruitment_requests_page(owner, search=f"#{waiting_req['id']}")["items"]
    ] == [waiting_req["id"]]
    assert [
        row["id"]
        for row in domain.recruitment_requests_page(owner, search=str(waiting_req["id"]))["items"]
    ] == [waiting_req["id"]]
    assert domain.recruitment_requests_page(owner, search="#9999999999999999")["items"] == []

    # REC-S1: both PENDING and WAITING return rows with no deliveries alongside latest=PENDING rows
    for delivery_filter in ("PENDING", "WAITING"):
        ids = {
            row["id"]
            for row in domain.recruitment_requests_page(owner, delivery_status=delivery_filter)[
                "items"
            ]
        }
        assert waiting_req["id"] in ids
        assert pending_req["id"] in ids
        assert done_req["id"] not in ids


@pytest.mark.django_db
def test_perm_hrd_008_all_scope_viewer_reads_all_requests_without_manager_position(settings):
    from django.test import Client

    from granular_helpers import (
        activate_granular_permissions,
        attach_company_fixture,
        create_ready_actor,
        grant_operation,
    )
    from modules.hr.use_cases import recruitment_requests as domain
    from modules.iam.models import FeishuIdentity
    from modules.organization.models import Organization, Position

    activate_granular_permissions()
    hr_director, hr_director_person = create_ready_actor(settings, suffix="hrd008-director")
    applicant_a, person_a = create_ready_actor(settings, suffix="hrd008-a")
    applicant_b, person_b = create_ready_actor(settings, suffix="hrd008-b")
    for index, (_, person) in enumerate(
        (
            (hr_director, hr_director_person),
            (applicant_a, person_a),
            (applicant_b, person_b),
        )
    ):
        Organization.objects.filter(pk=person.organization_id).update(
            organization_name=f"提报部门{index}"
        )
        attach_company_fixture(person)
        person.employment_status = "EMPLOYED"
        person.save(update_fields=["employment_status"])
        Position.objects.filter(pk=person.position_id).update(
            department_id=person.organization_id, validity_mode="ALWAYS_ENABLED"
        )

    # HR Director explicitly does NOT hold the recruitment manager position.
    settings.RECRUITMENT_MANAGER_POSITION_ID = person_b.position_id
    settings.RECRUITMENT_WORK_LOCATIONS = [{"id": 1, "name": "线上"}]
    assert not domain.recruitment_manager_eligible(hr_director)

    grant_operation(hr_director_person, "hr.view_recruitment_requests", "all")
    grant_operation(person_a, "hr.view_recruitment_requests", "self")

    created_rows = []
    for index, (user, person) in enumerate(((applicant_a, person_a), (applicant_b, person_b))):
        form = RecruitmentForm(
            **{
                **form_values(),
                "department_id": person.organization_id,
                "ownership_id": person.organization_id,
                "position_id": person.position_id,
                "deadline": timezone.localdate() + timedelta(days=7),
            }
        ).model_dump(mode="json")
        created_rows.append(
            RecruitmentRequest.objects.create(
                applicant=user,
                applicant_person=person,
                department_id=person.organization_id,
                position_id=person.position_id,
                ownership_type="DEPARTMENT",
                ownership_id=person.organization_id,
                headcount=2,
                deadline=form["deadline"],
                idempotency_key=f"hrd008-{index}",
                request_hash=domain._hash({"source": "RECRUITMENT", "form": form}),
                snapshot={"form": form, "position": {"name": f"岗位{index}"}},
                submitted_at=timezone.now(),
                latest_submitted_at=timezone.now(),
            )
        )
    req_a, req_b = created_rows
    RecruitmentDelivery.objects.create(
        request=req_a, version=1, assignment_version=0, operation="CREATE", status="FAILED"
    )

    client = Client()

    def authenticate(actor):
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
        session["iam_auth_version"] = actor.auth_version
        session.save()

    # 1. HR Director with all-scope read (no manager position) reads all company requests read-only.
    authenticate(hr_director)
    caps = client.get("/api/v1/annotation-projects/capabilities")
    assert caps.status_code == 200, caps.content
    ops = caps.json()["operations"]
    assert ops["hr.view_recruitment_requests"] is True
    assert ops["hr.submit_recruitment_request"] is False
    assert ops["hr.review_recruitment_request"] is False
    assert ops["hr.assign_recruitment_request"] is False
    assert ops["hr.retry_recruitment_request"] is False

    base = "/api/v1/hr/recruitment-requests"
    page = client.get(base)
    assert page.status_code == 200, page.content
    assert page.json()["total"] == 2
    assert {item["id"] for item in page.json()["items"]} == {req_a.pk, req_b.pk}
    for item in page.json()["items"]:
        assert item["capabilities"] == {
            "can_submit": False,
            "can_review": False,
            "can_assign": False,
            "can_reassign": False,
            "can_resubmit": False,
            "can_retry": False,
        }

    for row in created_rows:
        detail = client.get(f"{base}/{row.pk}")
        assert detail.status_code == 200, detail.content
        assert detail.json()["id"] == row.pk
        assert all(not allowed for allowed in detail.json()["capabilities"].values())

    options = client.get(f"{base}/options")
    assert options.status_code == 200, options.content
    assert options.json()["hr_people"] == []
    assert all(not allowed for allowed in options.json()["capabilities"].values())

    # Write endpoints remain strictly forbidden for read-only HR Director.
    submit_form = RecruitmentForm(
        **{
            **form_values(),
            "department_id": hr_director_person.organization_id,
            "ownership_id": hr_director_person.organization_id,
            "position_id": hr_director_person.position_id,
            "deadline": timezone.localdate() + timedelta(days=7),
        }
    ).model_dump(mode="json")
    assert (
        client.post(
            base,
            {"idempotency_key": "hrd008-readonly-submit", "form": submit_form},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{base}/{req_a.pk}/review",
            {"version": 1, "decision": "APPROVED", "idempotency_key": "hrd008-review"},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{base}/assign",
            {
                "idempotency_key": "hrd008-assign",
                "hr_person_id": person_b.pk,
                "items": [{"id": req_a.pk, "version": 1}],
            },
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{base}/{req_a.pk}/reassign",
            {
                "version": 1,
                "assignment_version": 0,
                "hr_person_id": person_b.pk,
                "idempotency_key": "hrd008-reassign",
            },
            content_type="application/json",
        ).status_code
        == 403
    )
    # Resubmit looks up the current applicant's own requests, even with all-scope read access.
    assert (
        client.post(
            f"{base}/{req_a.pk}/resubmit",
            {
                "version": 1,
                "idempotency_key": "hrd008-resubmit",
                "form": submit_form,
            },
            content_type="application/json",
        ).status_code
        == 404
    )
    assert client.post(f"{base}/{req_a.pk}/retry").status_code == 403

    # 2. Even if granted review/assign operations without manager position, manager-only
    # writes and PENDING approval queue remain strictly blocked.
    for op in (
        "hr.review_recruitment_request",
        "hr.assign_recruitment_request",
    ):
        grant_operation(hr_director_person, op, "all")
    assert (
        client.post(
            f"{base}/{req_a.pk}/review",
            {"version": 1, "decision": "APPROVED", "idempotency_key": "hrd008-review-2"},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{base}/assign",
            {
                "idempotency_key": "hrd008-assign-2",
                "hr_person_id": person_b.pk,
                "items": [{"id": req_a.pk, "version": 1}],
            },
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{base}/{req_a.pk}/reassign",
            {
                "version": 1,
                "assignment_version": 0,
                "hr_person_id": person_b.pk,
                "idempotency_key": "hrd008-reassign-2",
            },
            content_type="application/json",
        ).status_code
        == 403
    )
    assert list(domain.recruitment_task_scope(hr_director, tab="PENDING")) == []
    assert set(
        domain.recruitment_task_scope(hr_director, tab="ALL").values_list("pk", flat=True)
    ) == {req_a.pk, req_b.pk}

    # 3. Non-all (self) viewer still sees only their own request and gets 404 for others.
    authenticate(applicant_a)
    self_page = client.get(base)
    assert self_page.status_code == 200, self_page.content
    assert self_page.json()["total"] == 1
    assert [item["id"] for item in self_page.json()["items"]] == [req_a.pk]
    assert client.get(f"{base}/{req_a.pk}").status_code == 200
    assert client.get(f"{base}/{req_b.pk}").status_code == 404
