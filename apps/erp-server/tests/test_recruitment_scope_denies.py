"""Real IAM grants and ORM/HTTP boundaries for recruitment scope subtraction."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr.models import RecruitmentDelivery, RecruitmentRequest
from modules.hr.recruitment_schemas import RecruitmentForm
from modules.hr.use_cases import recruitment_requests as domain
from modules.iam.models import FeishuIdentity
from modules.iam.services import business_authorization_summary, business_permission_scope
from modules.organization.models import Organization, Position
from test_recruitment_requests import form_values

pytestmark = pytest.mark.django_db
BASE = "/api/v1/hr/recruitment-requests"
VIEW = "hr.view_recruitment_requests"
SUBMIT = "hr.submit_recruitment_request"
RETRY = "hr.retry_recruitment_request"


@pytest.fixture
def context(settings):
    activate_granular_permissions()
    actors = [create_ready_actor(settings, suffix=f"scope-{i}") for i in range(2)]
    for index, (_, person) in enumerate(actors):
        Organization.objects.filter(pk=person.organization_id).update(
            organization_name=f"测试部门{index}"
        )
        attach_company_fixture(person)
        person.employment_status = "EMPLOYED"
        person.save(update_fields=["employment_status"])
        Position.objects.filter(pk=person.position_id).update(
            department_id=person.organization_id, validity_mode="ALWAYS_ENABLED"
        )
    actor, person = actors[0]
    settings.RECRUITMENT_MANAGER_POSITION_ID = person.position_id
    settings.RECRUITMENT_WORK_LOCATIONS = [{"id": 1, "name": "线上"}]
    records = []
    commands = []
    for user, p in actors:
        form = RecruitmentForm(
            **{
                **form_values(),
                "department_id": p.organization_id,
                "ownership_id": p.organization_id,
                "position_id": p.position_id,
                "deadline": timezone.localdate() + timedelta(days=7),
            }
        ).model_dump(mode="json")
        command = {"idempotency_key": f"scope-{user.pk}", "form": form}
        commands.append(command)
        records.append(
            RecruitmentRequest.objects.create(
                applicant=user,
                applicant_person=p,
                department_id=p.organization_id,
                position_id=p.position_id,
                ownership_type="DEPARTMENT",
                ownership_id=p.organization_id,
                headcount=2,
                deadline=form["deadline"],
                idempotency_key=command["idempotency_key"],
                request_hash=domain._hash({"source": "RECRUITMENT", "form": form}),
                snapshot={"form": form, "position": {"name": "测试岗位"}},
                submitted_at=timezone.now(),
                latest_submitted_at=timezone.now(),
            )
        )
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return actor, person, records, commands, client


@pytest.mark.parametrize("stage", ["TRIAL", "OPERATING"])
def test_project_form_checks_current_stage_independently_from_hr_submission(context, stage):
    from modules.annotation.models import Customer, Project, ProjectTrial

    _, person, _, commands, client = context
    project = Project.objects.create(
        project_code="RECRUIT",
        project_name="招聘项目",
        pm=person,
        is_legacy=False,
        customer=Customer.objects.create(customer_name="招聘客户"),
        project_origin="HISTORICAL_IMPORT",
        status=stage,
        first_started_at=timezone.now(),
    )
    trial = None
    if stage == "TRIAL":
        trial = ProjectTrial.objects.create(project=project, status="IN_PROGRESS")
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.view_trial", "self")
    view = grant_operation(person, VIEW, "self")
    submit = grant_operation(person, SUBMIT, "self")
    params = {"trial_id": trial.pk} if trial else {"project_id": project.pk}
    payload = {
        "form": {**commands[0]["form"], "ownership_type": "PROJECT", "ownership_id": project.pk},
        "source": "TRIAL" if trial else "PROJECT",
        "idempotency_key": "project-recruitment",
        **{"context_" + key: value for key, value in params.items()},
    }
    assert client.get(BASE + "/options").json()["capabilities"]["can_submit"]
    assert not client.get(BASE + "/options", params).json()["capabilities"]["can_submit"]
    assert client.post(BASE, payload, content_type="application/json").status_code == 403
    submit.delete()
    codes = ("annotation.request_trial_recruitment", "annotation.request_execution_recruitment")
    wrong, right = codes[::-1] if trial else codes
    mismatched = grant_operation(person, wrong, "self")
    assert not client.get(BASE + "/options", params).json()["capabilities"]["can_submit"]
    enabled = grant_operation(person, right, "self")
    assert not client.get(BASE + "/options").json()["capabilities"]["can_submit"]
    assert client.get(BASE + "/options", params).json()["capabilities"]["can_submit"]
    assert client.get(BASE + "/options", {"project_id": project.pk}).json()["capabilities"][
        "can_submit"
    ]
    mismatched.delete()
    view.delete()
    assert client.get(BASE + "/options").status_code == 403
    assert client.get(BASE + "/options", params).json()["capabilities"]["can_submit"]
    created = client.post(BASE, payload, content_type="application/json")
    assert created.status_code == 200, created.content
    assert not created.json()["capabilities"]["can_review"]
    request_id = created.json()["id"]
    detail = f"{BASE}/{request_id}"
    RecruitmentRequest.objects.filter(pk=request_id).update(status="REJECTED")
    assert client.get(detail).status_code == 404
    assert client.get(detail, {"project_id": project.pk}).json()["capabilities"]["can_resubmit"]
    assert client.get(BASE, {"project_id": project.pk}).json()["total"] == 1
    revision = {**payload, "version": 1, "idempotency_key": "project-revised"}
    revised = client.post(detail + "/resubmit", revision, content_type="application/json")
    assert revised.status_code == 200, revised.content
    if trial:
        trial.status = "FAILED"
        trial.result = "FAILURE"
        trial.save()
        Project.objects.filter(pk=project.pk).update(status="TRIAL_FAILED")
        for url, body in ((BASE, payload), (detail + "/resubmit", revision)):
            replay = client.post(url, body, content_type="application/json")
            assert replay.status_code == 200, replay.content
            data = replay.json()
            assert (data["id"], data["status"], data["end_reason"]) == (
                request_id,
                "ENDED",
                "TRIAL_FAILED",
            )
            assert not data["capabilities"]["can_submit"]
            fresh = {**body, "idempotency_key": "new-after-failure"}
            assert client.post(url, fresh, content_type="application/json").status_code == 403
        row = RecruitmentRequest.objects.get(pk=request_id)
        assert row.deliveries.count() == row.revisions.count() == 2
    deny = grant_operation(person, SUBMIT, "self", effect="deny")
    assert client.post(BASE, payload, content_type="application/json").status_code == 403
    deny.delete()
    enabled.delete()
    assert client.post(BASE, payload, content_type="application/json").status_code == 403
    assert (
        client.post(detail + "/resubmit", revision, content_type="application/json").status_code
        == 403
    )
    assert RecruitmentRequest.objects.filter(project=project).count() == 1


@pytest.mark.parametrize("manager", [False, True])
@pytest.mark.parametrize("scope", ["none", "self", "all", "all_except_self", "deny_all"])
def test_read_scope_http_and_task_projection_agree(context, settings, manager, scope):
    actor, person, rows, _, client = context
    if not manager:
        settings.RECRUITMENT_MANAGER_POSITION_ID = rows[1].position_id
    if scope != "none":
        grant_operation(person, VIEW, "self" if scope == "self" else "all")
    if scope in {"all_except_self", "deny_all"}:
        grant_operation(
            person, VIEW, "self" if scope == "all_except_self" else "all", effect="deny"
        )
    grant_operation(person, "hr.review_recruitment_request", "all")
    expected = (
        {r.pk for r in rows}
        if scope == "all" and manager
        else {rows[0].pk}
        if scope in {"self", "all"}
        else {rows[1].pk}
        if scope == "all_except_self" and manager
        else set()
    )
    if scope == "all_except_self":
        assert business_permission_scope(actor, VIEW) == "all_except_self"
    response = client.get(BASE)
    assert response.status_code == 200, response.content
    assert response.json()["total"] == len(expected)
    assert {r["id"] for r in response.json()["items"]} == expected
    for row in rows:
        response = client.get(f"{BASE}/{row.pk}")
        assert response.status_code == (200 if row.pk in expected else 404), response.content
    authorization = business_authorization_summary(actor)
    authorization["recruitment_manager_eligible"] = manager
    for auth in (None, authorization):
        for tab in ("ALL", "INITIATED", "PENDING"):
            actual = set(
                domain.recruitment_task_scope(actor, tab=tab, authorization=auth).values_list(
                    "pk", flat=True
                )
            )
            tab_expected = expected & {rows[0].pk} if tab == "INITIATED" else expected
            if tab == "PENDING" and not manager:
                tab_expected = set()
            assert actual == tab_expected


@pytest.mark.parametrize("denied_code", [VIEW, SUBMIT])
def test_own_deny_blocks_new_submission_and_idempotent_replay(context, denied_code):
    actor, person, rows, commands, client = context
    grant_operation(person, VIEW, "all")
    grant_operation(person, SUBMIT, "all")
    grant_operation(person, denied_code, "self", effect="deny")
    assert not domain._capabilities(actor)["can_submit"]
    before = RecruitmentRequest.objects.count()
    for command in (commands[0], {**commands[0], "idempotency_key": "fresh-denied"}):
        response = client.post(BASE, command, content_type="application/json")
        assert response.status_code == 403, response.content
    assert RecruitmentRequest.objects.count() == before
    assert not rows[0].events.exists()


def test_submit_deny_blocks_rejected_resubmit(context):
    actor, person, rows, commands, client = context
    grant_operation(person, VIEW, "all")
    grant_operation(person, SUBMIT, "all")
    grant_operation(person, SUBMIT, "self", effect="deny")
    row = rows[0]
    row.status = "REJECTED"
    row.save(update_fields=["status"])
    assert not domain._capabilities(actor, row)["can_resubmit"]
    response = client.post(
        f"{BASE}/{row.pk}/resubmit",
        {**commands[0], "version": 1, "idempotency_key": "resubmit-denied"},
        content_type="application/json",
    )
    assert response.status_code == 403, response.content
    row.refresh_from_db()
    assert row.status == "REJECTED" and row.version == 1
    assert not row.events.exists()


def test_retry_scope_subtracts_self_for_capability_and_write(context):
    actor, person, rows, _, _ = context
    grant_operation(person, VIEW, "all")
    grant_operation(person, RETRY, "all")
    grant_operation(person, RETRY, "self", effect="deny")
    jobs = [
        RecruitmentDelivery.objects.create(
            request=row, version=1, assignment_version=0, operation="CREATE", status="FAILED"
        )
        for row in rows
    ]
    assert not domain._capabilities(actor, rows[0])["can_retry"]
    with pytest.raises(PermissionDenied):
        domain.retry_recruitment_request(actor, rows[0].pk)
    jobs[0].refresh_from_db()
    assert jobs[0].status == "FAILED" and not rows[0].events.exists()
    assert domain._capabilities(actor, rows[1])["can_retry"]
    domain.retry_recruitment_request(actor, rows[1].pk)
    jobs[1].refresh_from_db()
    assert jobs[1].status == "PENDING"
