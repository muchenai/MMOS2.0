from unittest.mock import patch

import pytest
from django.test import Client

from modules.annotation.models import (
    Customer,
    Project,
    ProjectInitiationRequest,
    ProjectRequirement,
    ProjectStatusHistory,
    ProjectTrial,
)
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity
from modules.iam.services import provision_access

pytestmark = pytest.mark.django_db


def test_application_people_search_is_minimal_and_scoped_to_owner():
    pmo, pm, application_id, _ = _submitted_application()
    ProjectInitiationRequest.objects.filter(pk=application_id).update(status="RETURNED")
    person = Person.objects.create(
        employee_no="ROLE-1", name="同名人员", employment_status="EMPLOYED"
    )
    Person.objects.create(employee_no="ROLE-2", name="同名人员", employment_status="LEFT")
    Person.objects.create(
        employee_no="ROLE-3", name="同名人员", person_type="EXTERNAL", employment_status="EMPLOYED"
    )
    Person.objects.create(employee_no="ROLE-4", name="同名人员")
    url = f"/api/v1/annotation-projects/applications/{application_id}/people-options"
    for search in ("同名人员", "ROLE-"):
        response = pm.get(url, {"search": search})
        assert response.status_code == 200
        assert response.json() == {
            "count": 1,
            "items": [{"id": person.pk, "label": "同名人员 · ROLE-1"}],
        }
    assert pmo.get(url).status_code == 403
    assert Client().get(url).status_code == 401
    assert pm.get("/api/v1/annotation-projects/options/people").status_code == 403


@pytest.mark.parametrize("role", ["pa", "qa_lead", "deputy_pm", "mentor_pm"])
def test_application_role_ids_validate_save_clear_and_preserve_history(role):
    _, pm, application_id, submitted = _submitted_application()
    row = ProjectInitiationRequest.objects.get(pk=application_id)
    row.status = "RETURNED"
    row.snapshot.update({role: "历史同名人员", "purpose": "历史用途"})
    row.save()
    person = Person.objects.create(
        employee_no="ROLE-OK", name="历史同名人员", employment_status="EMPLOYED"
    )
    url = f"/api/v1/annotation-projects/applications/{application_id}"
    unchanged = pm.patch(
        url,
        {"version": submitted["version"], "project_name": "新名称"},
        content_type="application/json",
    )
    assert unchanged.status_code == 200
    assert unchanged.json()["snapshot"][role] == "历史同名人员"
    assert f"{role}_id" not in unchanged.json()["snapshot"]
    key = f"{role}_ids" if role in {"pa", "qa_lead"} else f"{role}_id"
    value = [person.pk] if role in {"pa", "qa_lead"} else person.pk
    saved = pm.patch(
        url,
        {"version": unchanged.json()["version"], key: value},
        content_type="application/json",
    )
    assert saved.status_code == 200, saved.content
    assert saved.json()["snapshot"][key] == value
    assert saved.json()["snapshot"][f"{role}_employee_no"] == "ROLE-OK"
    assert saved.json()["snapshot"]["purpose"] == "历史用途"
    person.employment_status = "LEFT"
    person.save()
    if role not in {"pa", "qa_lead"}:
        denied = pm.post(
            url + "/submit", {"version": saved.json()["version"]}, content_type="application/json"
        )
        assert denied.status_code == 422
    cleared = pm.patch(
        url,
        {"version": saved.json()["version"], key: [] if role in {"pa", "qa_lead"} else None},
        content_type="application/json",
    )
    assert cleared.status_code == 200
    assert cleared.json()["snapshot"][role] == ""
    assert cleared.json()["snapshot"][key] == ([] if role in {"pa", "qa_lead"} else None)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "INACTIVE", "employment_status": "EMPLOYED"},
        {"person_type": "EXTERNAL", "employment_status": "EMPLOYED"},
        {"employment_status": "LEFT"},
        {"employment_status": "LEAVING"},
        {"employment_status": None},
    ],
)
def test_application_rejects_ineligible_person_without_changing_snapshot(changes):
    _, pm, application_id, submitted = _submitted_application()
    ProjectInitiationRequest.objects.filter(pk=application_id).update(status="RETURNED")
    person = Person.objects.create(employee_no="INVALID-ROLE", name="不可选人员", **changes)
    url = f"/api/v1/annotation-projects/applications/{application_id}"
    response = pm.patch(
        url,
        {"version": submitted["version"], "pa_ids": [person.pk]},
        content_type="application/json",
    )
    assert response.status_code == 422
    row = ProjectInitiationRequest.objects.get(pk=application_id)
    assert row.version == submitted["version"]
    assert row.snapshot["pa_ids"] == []


def test_multiple_application_roles_keep_frozen_identity_and_departed_person_on_approval():
    pmo, pm, application_id, submitted = _submitted_application()
    ProjectInitiationRequest.objects.filter(pk=application_id).update(status="RETURNED")
    people = [
        Person.objects.create(
            employee_no=f"MULTI-APP-{number}", name=f"负责人{number}", employment_status="EMPLOYED"
        )
        for number in range(2)
    ]
    ids = [person.pk for person in people]
    url = f"/api/v1/annotation-projects/applications/{application_id}"
    saved = pm.patch(
        url,
        {"version": submitted["version"], "pa_ids": ids, "qa_lead_ids": [ids[1]]},
        content_type="application/json",
    )
    assert saved.status_code == 200, saved.content
    frozen = ProjectInitiationRequest.objects.get(pk=application_id).snapshot.copy()
    assert frozen["pa_ids"] == ids
    assert frozen["pa_people"][0] == {"id": ids[0], "name": "负责人0", "employee_no": "MULTI-APP-0"}
    people[0].employment_status = "LEFT"
    people[0].name = "当前更名"
    people[0].save()
    resubmitted = pm.post(
        url + "/submit", {"version": saved.json()["version"]}, content_type="application/json"
    )
    assert resubmitted.status_code == 200, resubmitted.content
    approved = pmo.post(
        url + "/review",
        {"version": resubmitted.json()["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert approved.status_code == 200, approved.content
    project = Project.objects.get(pk=approved.json()["project_id"])
    assert (
        list(
            project.role_assignments.filter(role="PA")
            .order_by("person_id")
            .values_list("person_id", flat=True)
        )
        == ids
    )
    assert list(project.role_assignments.filter(role="QA").values_list("person_id", flat=True)) == [
        ids[1]
    ]
    assert ProjectInitiationRequest.objects.get(pk=application_id).snapshot == frozen


def _actor(employee_no, *, admin=False, permissions=()):
    from django.contrib.auth.models import Permission

    grant = provision_access(
        tenant_key="review-tenant",
        employee_no=employee_no,
        display_name=employee_no,
        administrator=admin,
    )
    for value in permissions:
        app, codename = value.split(".")
        grant.user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=codename)
        )
    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id="review-test",
        tenant_key="review-tenant",
        open_id=f"open-{employee_no}",
        employee_no=employee_no,
    )
    client = Client()
    client.force_login(grant.user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.save()
    return client


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _submitted_application(*, change_customer=False, include_optional=True, clear_optional=False):
    pmo = _actor("REVIEW-PMO", admin=True)
    pm = _actor("REVIEW-PM", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="REVIEW-PM", name="审核 PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_name": "审核客户",
            "project_prefix": "REVIEW",
        },
        content_type="application/json",
    ).json()
    alternate_customer = None
    if change_customer:
        alternate_customer = pmo.post(
            "/api/v1/annotation-projects/customers",
            {
                "customer_name": "申请客户",
                "project_prefix": "APPLICATION",
            },
            content_type="application/json",
        ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "审核需求",
            "customer_id": customer["customer_id"],
            "business_type": "文本",
            "pricing_method": "计件",
        },
        content_type="application/json",
    ).json()
    assert (
        pmo.post(
            "/api/v1/iam/person-links",
            {"user_id": pm.session.get("_auth_user_id"), "person_id": person.pk},
            content_type="application/json",
        ).status_code
        == 200
    )
    submitted_requirement = pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    assert submitted_requirement.status_code == 200
    claimed = pm.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/claim",
        {"version": submitted_requirement.json()["version"], "idempotency_key": "review-claim"},
        content_type="application/json",
    )
    assert claimed.status_code == 200, claimed.content
    application = claimed.json()
    saved = pm.patch(
        f"/api/v1/annotation-projects/applications/{application['id']}",
        {
            "version": application["version"],
            "project_name": "审核项目",
            "start_date": "2026-10-01",
            **(
                {"security_level": None}
                if clear_optional
                else ({"security_level": "L2"} if include_optional else {})
            ),
            **(
                {"customer_id": alternate_customer["customer_id"], "task_type": "质检"}
                if alternate_customer
                else {}
            ),
        },
        content_type="application/json",
    )
    assert saved.status_code == 200, saved.content
    submitted = pm.post(
        f"/api/v1/annotation-projects/applications/{application['id']}/submit",
        {"version": saved.json()["version"]},
        content_type="application/json",
    )
    assert submitted.status_code == 200, submitted.content
    return pmo, pm, application["id"], submitted.json()


def test_approval_creates_project_when_risk_purpose_and_security_level_are_blank():
    pmo, _, application_id, submitted = _submitted_application(include_optional=False)

    approved = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )

    assert approved.status_code == 200, approved.content
    project = Project.objects.get(pk=approved.json()["project_id"])
    assert project.purpose == ""
    assert project.confidentiality_level == ""
    assert project.risk_level is None


def test_approval_creates_project_when_optional_fields_are_explicitly_cleared():
    pmo, _, application_id, submitted = _submitted_application(clear_optional=True)

    approved = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )

    assert approved.status_code == 200, approved.content
    project = Project.objects.get(pk=approved.json()["project_id"])
    assert project.purpose == ""
    assert project.confidentiality_level == ""
    assert project.risk_level is None


def test_non_pmo_cannot_review_project_application():
    _, pm, application_id, submitted = _submitted_application()

    response = pm.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )

    assert response.status_code == 403
    assert Project.objects.count() == 0


def test_application_initiator_cannot_review_own_application_even_when_pmo():
    pmo, _, application_id, submitted = _submitted_application()
    ProjectInitiationRequest.objects.filter(pk=application_id).update(
        actor_id=int(pmo.session.get("_auth_user_id"))
    )

    response = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )

    assert response.status_code == 403
    assert Project.objects.count() == 0


def test_review_rejects_stale_version_and_requires_reason_for_return():
    pmo, _, application_id, submitted = _submitted_application()

    stale = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"] - 1, "decision": "APPROVE"},
        content_type="application/json",
    )
    assert stale.status_code == 409

    missing_reason = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "RETURN"},
        content_type="application/json",
    )
    assert missing_reason.status_code == 422
    assert Project.objects.count() == 0


def test_ordinary_initiation_filter_includes_snapshots_without_project_type():
    pmo, pm, _, submitted = _submitted_application()
    todos = "/api/v1/approvals/todos"
    ordinary = {"task_type": "PROJECT_INITIATION"}
    page = pmo.get("/api/v1/approvals/pending-inbox", ordinary).json()
    assert page["count"] == 1
    assert pm.get(todos, {**ordinary, "tab": "INITIATED"}).json()["count"] == 1
    assert pmo.get(todos, {"task_type": "PROJECT_SUBPROJECT"}).json()["count"] == 0
    task = page["items"][0]["approval"]
    response = pmo.post(
        f"{todos}/{task['id']}/review",
        {"version": submitted["version"], "decision": "RETURN", "reason": "请补资料"},
        content_type="application/json",
    )
    assert response.status_code == 200
    assert pmo.get(todos, {**ordinary, "tab": "HANDLED"}).json()["count"] == 1


def test_pmo_return_keeps_application_history_without_creating_project():
    from modules.approval.models import ApprovalAction, ApprovalInstance

    pmo, _, application_id, submitted = _submitted_application()

    returned = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {
            "version": submitted["version"],
            "decision": "RETURN",
            "reason": "请补充试标范围",
        },
        content_type="application/json",
    )

    assert returned.status_code == 200, returned.content
    assert returned.json()["status"] == "RETURNED"
    assert Project.objects.count() == 0
    assert ProjectInitiationRequest.objects.get(pk=application_id).project_id is None
    instance = ApprovalInstance.objects.get()
    action = ApprovalAction.objects.get()
    assert instance.approval_type == "PROJECT_INITIATION"
    assert instance.object_type == "project_initiation_request"
    assert instance.object_id == application_id
    assert instance.current_round == 1
    assert action.instance_id == instance.pk
    assert action.decision == "RETURNED"
    assert action.actor_id == int(pmo.session.get("_auth_user_id"))
    assert action.reason == "请补充试标范围"
    assert returned.json()["review"]["decided_at"] == action.decided_at.isoformat()


def test_returned_application_can_be_resubmitted_and_approved_as_second_round():
    from modules.approval.models import ApprovalAction, ApprovalInstance

    pmo, pm, application_id, submitted = _submitted_application()
    returned = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {
            "version": submitted["version"],
            "decision": "RETURN",
            "reason": "请补充范围",
        },
        content_type="application/json",
    ).json()
    revised = pm.patch(
        f"/api/v1/annotation-projects/applications/{application_id}",
        {
            "version": returned["version"],
            "project_name": "二轮审核项目",
        },
        content_type="application/json",
    )
    assert revised.status_code == 200, revised.content
    resubmitted = pm.post(
        f"/api/v1/annotation-projects/applications/{application_id}/submit",
        {"version": revised.json()["version"]},
        content_type="application/json",
    )
    assert resubmitted.status_code == 200, resubmitted.content
    approved = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": resubmitted.json()["version"], "decision": "APPROVE"},
        content_type="application/json",
    )

    assert approved.status_code == 200, approved.content
    instance = ApprovalInstance.objects.get()
    assert instance.current_round == 2
    assert list(instance.actions.order_by("round").values_list("decision", flat=True)) == [
        "RETURNED",
        "APPROVED",
    ]
    assert ApprovalAction.objects.count() == 2
    assert Project.objects.count() == 1
    assert ProjectTrial.objects.count() == 1
    application = ProjectInitiationRequest.objects.get(pk=application_id)
    assert [row["snapshot"]["project_name"] for row in application.details["submissions"]] == [
        "审核项目",
        "二轮审核项目",
    ]


def test_pmo_approval_creates_project_once_and_records_status_history():
    from modules.approval.models import ApprovalAction, ApprovalInstance

    pmo, _, application_id, submitted = _submitted_application()

    approved = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )

    assert approved.status_code == 200, approved.content
    body = approved.json()
    assert body["status"] == "APPROVED"
    assert body["project_id"] is not None
    assert Project.objects.count() == 1
    project = Project.objects.get()
    assert project.status == "TRIAL"
    assert str(project.started_on) == "2026-10-01"
    assert project.confidentiality_level == "L2"
    assert project.risk_level is None
    listed = pmo.get("/api/v1/annotation-projects/projects")
    assert listed.status_code == 200, listed.content
    assert listed.json()["items"][0]["risk_level"] is None
    assert ProjectInitiationRequest.objects.get(pk=application_id).project_id == body["project_id"]
    assert ProjectStatusHistory.objects.filter(project_id=body["project_id"]).count() == 1
    trial = ProjectTrial.objects.get(project_id=body["project_id"])
    assert trial.status == "IN_PROGRESS"
    assert trial.started_at is not None
    instance = ApprovalInstance.objects.get()
    action = ApprovalAction.objects.get()
    assert instance.approval_type == "PROJECT_INITIATION"
    assert instance.object_id == application_id
    assert action.instance_id == instance.pk
    assert action.decision == "APPROVED"
    assert action.decided_at == trial.started_at

    history = pmo.get(f"/api/v1/annotation-projects/projects/{body['project_id']}/history")
    assert history.status_code == 200, history.content
    assert history.json()["application"]["status"] == "APPROVED"
    assert history.json()["application"]["reviews"][0]["decision"] == "APPROVED"
    reviewed_at = history.json()["application"]["reviews"][0]["decided_at"]
    assert reviewed_at == action.decided_at.isoformat()

    duplicate = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": body["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert duplicate.status_code == 409
    assert Project.objects.count() == 1
    assert ApprovalAction.objects.count() == 1


def test_application_customer_edit_is_private_and_approved_project_uses_it():
    pmo, _, application_id, submitted = _submitted_application(change_customer=True)
    application = ProjectInitiationRequest.objects.get(pk=application_id)
    source_customer_id = ProjectRequirement.objects.get(pk=application.requirement_id).customer_id
    assert application.snapshot["customer_id"] != source_customer_id
    assert application.snapshot["customer_name"] == "申请客户"

    approved = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert approved.status_code == 200, approved.content
    project = Project.objects.get(pk=approved.json()["project_id"])
    assert project.customer == Customer.objects.get(customer_name="申请客户")
    assert project.project_code.startswith(project.customer.project_prefix)
    assert project.business_type == "质检"
    assert (
        ProjectRequirement.objects.get(pk=application.requirement_id).customer_id
        == source_customer_id
    )
    assert approved.json()["project_code"] == project.project_code


def test_trial_creation_failure_rolls_back_review_project_and_history():
    from modules.approval.models import ApprovalAction, ApprovalInstance

    pmo, _, application_id, submitted = _submitted_application()

    with (
        patch(
            "modules.annotation.use_cases.creation.ProjectTrial.objects.create",
            side_effect=RuntimeError("trial write failed"),
        ),
        pytest.raises(RuntimeError, match="trial write failed"),
    ):
        pmo.post(
            f"/api/v1/annotation-projects/applications/{application_id}/review",
            {"version": submitted["version"], "decision": "APPROVE"},
            content_type="application/json",
        )

    application = ProjectInitiationRequest.objects.get(pk=application_id)
    assert application.status == "SUBMITTED"
    assert application.project_id is None
    assert Project.objects.count() == 0
    assert ProjectTrial.objects.count() == 0
    assert ProjectStatusHistory.objects.count() == 0
    assert ApprovalInstance.objects.get().status == "PENDING"
    assert ApprovalAction.objects.count() == 0


def test_shared_todo_return_resubmit_and_withdraw():
    from modules.approval.models import ApprovalTask

    pmo, pm, application_id, submitted = _submitted_application()
    listed = pmo.get("/api/v1/approvals/todos").json()
    assert listed["count"] == 1
    task = listed["items"][0]
    assert task["initiator_name"] == "审核 PM"
    assert pm.get("/api/v1/approvals/todos/count").json()["count"] == 0
    assert pm.get("/api/v1/approvals/todos", {"tab": "INITIATED"}).json()["count"] == 1
    returned = pmo.post(
        f"/api/v1/approvals/todos/{task['id']}/review",
        {"version": submitted["version"], "decision": "RETURN", "reason": "补充资料"},
        content_type="application/json",
    )
    assert returned.status_code == 200, returned.content
    resubmitted = pm.post(
        f"/api/v1/annotation-projects/applications/{application_id}/submit",
        {"version": returned.json()["version"]},
        content_type="application/json",
    )
    assert resubmitted.status_code == 200
    assert ApprovalTask.objects.filter(status="PENDING", round=2).count() == 1
    old_review = pmo.post(
        f"/api/v1/approvals/todos/{task['id']}/review",
        {"version": resubmitted.json()["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert old_review.status_code == 403
    withdrawn = pm.post(
        f"/api/v1/annotation-projects/applications/{application_id}/withdraw",
        {"version": resubmitted.json()["version"], "reason": "取消"},
        content_type="application/json",
    )
    assert withdrawn.status_code == 200
    assert not ApprovalTask.objects.filter(status="PENDING").exists()


def test_superuser_without_department_cannot_direct_initiate():
    pmo, _, application_id, submitted = _submitted_application()
    response = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/direct-initiate",
        {"version": submitted["version"]},
        content_type="application/json",
    )
    assert response.status_code == 403
    assert Project.objects.count() == 0


def test_resubmission_requires_available_reviewer():
    from modules.iam.models import User

    pmo, pm, application_id, submitted = _submitted_application()
    returned = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "RETURN", "reason": "补充"},
        content_type="application/json",
    ).json()
    User.objects.filter(pk=pmo.session["_auth_user_id"]).update(is_active=False)
    response = pm.post(
        f"/api/v1/annotation-projects/applications/{application_id}/submit",
        {"version": returned["version"]},
        content_type="application/json",
    )
    assert response.status_code == 409
    assert ProjectInitiationRequest.objects.get(pk=application_id).status == "RETURNED"


def _qualify_pm_for_direct(pmo, pm, *, department_member=True):
    from django.contrib.auth.models import Group
    from django.utils import timezone
    from tests.granular_helpers import attach_company_fixture

    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import AuthorizationBinding, PermissionScope, RoleProfile, User
    from modules.iam.services import initialize_pmo_policy
    from modules.organization.models import Organization

    admin = User.objects.get(pk=pmo.session["_auth_user_id"])
    user = User.objects.get(pk=pm.session["_auth_user_id"])
    person = Person.objects.get(employee_no="REVIEW-PM")
    department = Organization.objects.create(
        organization_code="direct-pmo", organization_name="PMO"
    )
    role = RoleProfile.objects.create(group=Group.objects.create(name="direct-PMO"))
    initialize_pmo_policy(department_id=department.pk, role_id=role.pk, actor=admin)
    if department_member:
        person.organization = department
        person.save(update_fields=["organization"])
        EmploymentAssignment.objects.create(
            person=person, organization=department, effective_from=timezone.localdate()
        )
        attach_company_fixture(person)
    else:
        binding = AuthorizationBinding.objects.create(
            role=role, target_type="person", person=person, reason="跨部门审核"
        )
        for permission in role.permissions.all():
            PermissionScope.objects.create(binding=binding, permission=permission, scope="all")
    return user


def test_direct_conversion_creates_once_without_fake_review():
    from modules.approval.models import ApprovalAction, ApprovalTask

    pmo, pm, application_id, submitted = _submitted_application()
    _qualify_pm_for_direct(pmo, pm)
    url = f"/api/v1/annotation-projects/applications/{application_id}/direct-initiate"
    # New PM entries cannot convert to direct; only pre-entry historical records can.
    assert (
        pm.post(url, {"version": submitted["version"]}, content_type="application/json").status_code
        == 403
    )
    historical = ProjectInitiationRequest.objects.get(pk=application_id)
    historical.details.pop("initiation_entry")
    historical.save(update_fields=["details"])
    response = pm.post(url, {"version": submitted["version"]}, content_type="application/json")
    assert response.status_code == 200, response.content
    assert response.json()["initiation_method"] == "DIRECT"
    assert response.json()["review"] is None
    assert response.json()["initiation"]["basis"]["department_id"]
    assert ApprovalTask.objects.get().status == "CANCELLED"
    assert not ApprovalAction.objects.exists()
    assert Project.objects.count() == ProjectTrial.objects.count() == 1
    assert (
        pm.post(url, {"version": submitted["version"]}, content_type="application/json").status_code
        == 409
    )
    assert Project.objects.count() == 1


def test_reviewer_without_current_assignment_cannot_direct():
    from modules.iam.services import project_reviewer_eligible

    pmo, pm, application_id, submitted = _submitted_application()
    user = _qualify_pm_for_direct(pmo, pm, department_member=False)
    assert project_reviewer_eligible(user)
    response = pm.post(
        f"/api/v1/annotation-projects/applications/{application_id}/direct-initiate",
        {"version": submitted["version"]},
        content_type="application/json",
    )
    assert response.status_code == 403
    assert not Project.objects.exists()


def test_self_view_denial_hides_initiated_todo_metadata():
    from django.contrib.auth.models import Permission

    from modules.iam.models import PermissionScope

    pmo, pm, _, _ = _submitted_application()
    _qualify_pm_for_direct(pmo, pm)
    PermissionScope.objects.create(
        person=Person.objects.get(employee_no="REVIEW-PM"),
        permission=Permission.objects.get(codename="view_project"),
        effect="deny",
        scope="self",
    )
    response = pm.get("/api/v1/approvals/todos", {"tab": "INITIATED"})
    assert response.status_code == 200
    assert response.json() == {"count": 0, "items": []}


def test_backfill_preserves_submitted_application_and_is_repeatable():
    from importlib import import_module

    from django.apps import apps

    from modules.approval.models import ApprovalInstance, ApprovalTask

    _, _, application_id, submitted = _submitted_application()
    ApprovalTask.objects.all().delete()
    ApprovalInstance.objects.all().delete()
    migrate = import_module("modules.approval.migrations.0004_backfill_project_tasks").backfill
    migrate(apps, None)
    migrate(apps, None)
    application = ProjectInitiationRequest.objects.get(pk=application_id)
    assert application.status == "SUBMITTED"
    assert application.version == submitted["version"]
    assert application.project_id is None
    assert not Project.objects.exists()
    assert ApprovalTask.objects.count() == 1
    task = ApprovalTask.objects.get()
    assert task.status == "PENDING"
    assert task.instance.object_id == application_id
    assert task.details["snapshot"]["project_name"] == submitted["snapshot"]["project_name"]
