"""Real HTTP: shared initiation respects current PM/PMO authority and PM assignment."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.test import Client
from django.utils import timezone
from tests.granular_helpers import attach_company_fixture, create_ready_actor, grant_operation

from modules.annotation.models import (
    Customer,
    Project,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectQuoteEvent,
    ProjectRequirement,
    SubprojectApprovalEvent,
)
from modules.approval.models import ApprovalAction, ApprovalTask
from modules.audit.models import BusinessOperation
from modules.iam.models import (
    AuthorizationBinding,
    BusinessPermissionCutover,
    FeishuIdentity,
    PermissionScope,
    ProjectAuthorizationPolicy,
    RoleProfile,
)

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/"


def post(client, path, data):
    return client.post(BASE + path, data, content_type="application/json")


def patch(client, application, data):
    return client.patch(
        BASE + f"applications/{application['id']}",
        {"version": application["version"], **data},
        content_type="application/json",
    )


def ok(response):
    assert response.status_code == 200, response.content
    return response.json()


def grant(user, person, code, scope="all"):
    permission = Permission.objects.get(content_type__app_label="annotation", codename=code)
    user.user_permissions.add(permission)
    return grant_operation(person, "annotation." + code, scope)


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def case(settings, request, monkeypatch):
    # Freeze before creating dated employment/session fixtures. Moving the clock
    # backwards only in the test would make today's assignments not yet effective.
    # UTC is still October 19; the business day in Shanghai is October 20.
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 19, 16, 30, tzinfo=UTC))
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": request.param})
    # Bootstrap the future operation for behavior RED; registration has its own test.
    Permission.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(ProjectInitiationRequest),
        codename="assign_application_pm",
        defaults={"name": "PMO发起立项并指定PM"},
    )
    actors = {}
    for role in ("pmo", "pm", "other"):
        user, person = create_ready_actor(settings, suffix="init-" + role)
        attach_company_fixture(person)
        person.name = "合成" + role
        person.employment_status = "EMPLOYED"
        person.save()
        client = Client()
        client.force_login(user)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
        session["iam_auth_version"] = user.auth_version
        session.save()
        actors[role] = SimpleNamespace(user=user, person=person, client=client)
    pmo, pm, other = (actors[key] for key in ("pmo", "pm", "other"))
    role = RoleProfile.objects.create(group=Group.objects.create(name="合成PMO立项角色"))
    ProjectAuthorizationPolicy.objects.create(pk=1, department=pmo.person.organization, role=role)
    AuthorizationBinding.objects.create(
        role=role, person=pmo.person, target_type="person", reason="test"
    )
    for actor in (pm, other):
        for code in (
            "view_project",
            "view_application",
            "edit_application",
            "submit_application",
            "withdraw_application",
            "claim_requirement",
            "create_subproject",
        ):
            grant(actor.user, actor.person, code, "self")
        grant(actor.user, actor.person, "view_available_requirements")
    for code in (
        "view_project",
        "manage_all_projects",
        "view_application",
        "edit_application",
        "view_all_requirements",
        "approve_application",
        "return_application",
        "direct_create_project",
        "create_subproject",
        "assign_application_pm",
    ):
        grant(pmo.user, pmo.person, code)
    customer = Customer.objects.create(customer_name="合成PMO立项客户", project_prefix="PDI")
    requirement = ProjectRequirement.objects.create(
        name="合成立项需求",
        customer=customer,
        status="AVAILABLE",
        is_legacy=False,
        business_type="标注",
        resource_start_date=date(2026, 10, 19),
    )
    parent = Project.objects.create(
        project_code="PDI-PARENT",
        project_name="合成主项目",
        customer=customer,
        pm=other.person,
        status="OPERATING",
        is_legacy=False,
        business_type="标注",
        requirement=ProjectRequirement.objects.create(
            name="合成主项目来源",
            customer=customer,
            status="CLAIMED",
            is_legacy=False,
        ),
    )
    payload = {
        "requirement_id": requirement.pk,
        "version": requirement.version,
        "pm_id": pm.person.pk,
        "idempotency_key": str(uuid4()),
    }
    return SimpleNamespace(**actors, requirement=requirement, parent=parent, payload=payload)


def test_ordinary_update_rejects_removed_parent_name_without_writing(case):
    f = case
    application = ok(post(f.pmo.client, "applications/pmo", f.payload))
    response = patch(f.pmo.client, application, {"main_project_name": "伪造主项目"})
    assert response.status_code == 422
    persisted = ProjectInitiationRequest.objects.get(pk=application["id"])
    assert persisted.version == application["version"]
    assert "main_project_name" not in persisted.snapshot


def test_assignment_operation_is_registered_without_implicit_grants():
    permission = Permission.objects.filter(
        content_type__app_label="annotation", codename="assign_application_pm"
    ).first()
    assert permission is not None
    assert not permission.user_set.exists()
    assert not permission.group_set.exists()
    assert not PermissionScope.objects.filter(permission=permission).exists()


@pytest.mark.parametrize("configured_policy", [True, False])
def test_direct_initiation_depends_on_permissions_not_fixed_department(case, configured_policy):
    from modules.annotation.use_cases.pmo_initiation import pmo_initiation_allowed

    if configured_policy:
        ProjectAuthorizationPolicy.objects.filter(pk=1).update(
            department=case.other.person.organization
        )
    else:
        ProjectAuthorizationPolicy.objects.all().delete()
    assert pmo_initiation_allowed(case.pmo.user)
    assert not pmo_initiation_allowed(case.pm.user)
    response = post(case.pmo.client, "applications/pmo", case.payload)
    assert response.status_code == 200, response.content


@pytest.mark.parametrize("entry", ["PM", "PMO"])
@pytest.mark.parametrize("resource_start", [None, date(2026, 10, 1)])
def test_new_application_defaults_to_local_today_and_preserves_saved_date(
    case, monkeypatch, settings, entry, resource_start
):
    f = case
    settings.SESSION_COOKIE_AGE = 3 * 24 * 60 * 60
    for actor in (f.pm, f.pmo):
        session = actor.client.session
        session.set_expiry(settings.SESSION_COOKIE_AGE)
        session.save()
    f.requirement.resource_start_date = resource_start
    f.requirement.save(update_fields=["resource_start_date"])
    if entry == "PMO":
        client, path, payload = f.pmo.client, "applications/pmo", f.payload
    else:
        client, path, payload = (
            f.pm.client,
            f"requirements/{f.requirement.pk}/claim",
            {"version": f.requirement.version, "idempotency_key": str(uuid4())},
        )
    application = ok(post(client, path, payload))
    assert application["snapshot"]["start_date"] == "2026-10-20"
    f.requirement.refresh_from_db()
    assert f.requirement.resource_start_date == resource_start

    saved = ok(patch(client, application, {"start_date": "2026-11-05"}))
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 20, 16, 30, tzinfo=UTC))
    replayed = ok(post(client, path, payload))
    assert replayed["id"] == saved["id"]
    assert replayed["version"] == saved["version"]
    assert replayed["snapshot"]["start_date"] == "2026-11-05"
    detail = ok(client.get(BASE + f"applications/{saved['id']}"))
    assert detail["snapshot"]["start_date"] == "2026-11-05"


def test_pmo_creates_for_selected_pm_without_claim_and_directly_establishes(case):
    f = case
    assert not f.pmo.user.user_permissions.filter(codename="claim_requirement").exists()
    application = ok(post(f.pmo.client, "applications/pmo", f.payload))
    assert application["responsible_pm_id"] == f.pm.person.pk
    assert application["initiator_name"] == f.pmo.person.name
    assert application["initiation_entry"] == "PMO"
    assert application["can_submit"] is False
    assert application["can_direct_initiate"] is True
    assert not BusinessOperation.objects.filter(action="requirement.claimed").exists()
    result = ok(
        post(
            f.pmo.client,
            f"applications/{application['id']}/direct-initiate",
            {"version": application["version"]},
        )
    )
    row = ProjectInitiationRequest.objects.get(pk=result["id"])
    assert row.actor_id == f.pmo.user.pk
    assert row.project.pm_id == f.pm.person.pk
    assert row.status == "APPROVED"
    assert row.details["initiation"]["method"] == "DIRECT"
    assert not row.details.get("review_history")
    assert not ApprovalTask.objects.exists()
    assert not ApprovalAction.objects.exists()
    f.requirement.refresh_from_db()
    assert f.requirement.status == "CLAIMED"
    assert BusinessOperation.objects.filter(
        action="application.direct_initiated", actor=f.pmo.user
    ).exists()


def test_pm_claim_is_self_only_and_requires_pmo_review(case):
    f = case
    denied = post(
        f.pm.client,
        f"requirements/{f.requirement.pk}/claim",
        {
            "version": f.requirement.version,
            "idempotency_key": str(uuid4()),
            "pm_id": f.other.person.pk,
        },
    )
    assert denied.status_code == 422
    application = ok(
        post(
            f.pm.client,
            f"requirements/{f.requirement.pk}/claim",
            {
                "version": f.requirement.version,
                "idempotency_key": str(uuid4()),
            },
        )
    )
    assert application["responsible_pm_id"] == f.pm.person.pk
    assert application["can_direct_initiate"] is False
    assert patch(f.pm.client, application, {"pm_id": f.other.person.pk}).status_code == 403
    submitted = ok(
        post(
            f.pm.client,
            f"applications/{application['id']}/submit",
            {"version": application["version"]},
        )
    )
    assert submitted["status"] == "SUBMITTED" and submitted["project_id"] is None
    approved = ok(
        post(
            f.pmo.client,
            f"applications/{application['id']}/review",
            {"version": submitted["version"], "decision": "APPROVE"},
        )
    )
    assert Project.objects.get(pk=approved["project_id"]).pm_id == f.pm.person.pk


def test_non_pmo_cannot_use_direct_entry_even_with_operation_grants(case):
    f = case
    for code in ("assign_application_pm", "direct_create_project"):
        grant(f.pm.user, f.pm.person, code)
    assert post(f.pm.client, "applications/pmo", f.payload).status_code == 403
    assert f.pm.client.get(BASE + "applications/pmo/pm-options").status_code == 403
    assert not ProjectInitiationRequest.objects.exists()


def test_pmo_must_have_independent_assignment_permission(case):
    f = case
    permission = Permission.objects.get(codename="assign_application_pm")
    f.pmo.user.user_permissions.remove(permission)
    PermissionScope.objects.filter(person=f.pmo.person, permission=permission).delete()
    assert post(f.pmo.client, "applications/pmo", f.payload).status_code == 403


def test_pmo_draft_owner_stays_actual_initiator_when_pm_changes(case):
    f = case
    application = ok(post(f.pmo.client, "applications/pmo", f.payload))
    changed = ok(patch(f.pmo.client, application, {"pm_id": f.other.person.pk}))
    assert changed["responsible_pm_id"] == f.other.person.pk
    assert changed["snapshot"]["pm_name"] == f.other.person.name
    assert ProjectInitiationRequest.objects.get(pk=changed["id"]).actor_id == f.pmo.user.pk
    assert (
        post(
            f.pmo.client, f"applications/{changed['id']}/submit", {"version": changed["version"]}
        ).status_code
        == 409
    )
    assert patch(f.pmo.client, application, {"pm_id": f.pm.person.pk}).status_code == 409
    assert (
        post(
            f.pmo.client, "applications/pmo", {**f.payload, "pm_id": f.other.person.pk}
        ).status_code
        == 409
    )


def test_revoked_assignment_permission_cannot_edit_or_confirm_saved_draft(case):
    f = case
    application = ok(post(f.pmo.client, "applications/pmo", f.payload))
    grant_operation(f.pmo.person, "annotation.assign_application_pm", "all", effect="deny")
    assert patch(f.pmo.client, application, {"project_name": "越权改名"}).status_code == 403
    assert (
        post(
            f.pmo.client,
            f"applications/{application['id']}/direct-initiate",
            {"version": application["version"]},
        ).status_code
        == 403
    )
    row = ProjectInitiationRequest.objects.get(pk=application["id"])
    assert row.project_id is None and row.snapshot["project_name"] == "合成立项需求"


def test_pmo_options_use_real_eligible_people_and_available_requirements(case):
    f = case
    f.other.person.status = "INACTIVE"
    f.other.person.save()
    people = ok(
        f.pmo.client.get(BASE + "applications/pmo/pm-options", {"search": f.pm.person.employee_no})
    )
    assert f.pm.person.pk in [row["id"] for row in people["items"]]
    assert all(f.pm.person.employee_no in row["label"] for row in people["items"])
    absent = ok(
        f.pmo.client.get(
            BASE + "applications/pmo/pm-options", {"search": f.other.person.employee_no}
        )
    )
    assert absent["count"] == 0
    sources = ok(f.pmo.client.get(BASE + "applications/pmo/requirements"))
    assert [row["id"] for row in sources["items"]] == [f.requirement.pk]
    ok(post(f.pmo.client, "applications/pmo", f.payload))
    assert ok(f.pmo.client.get(BASE + "applications/pmo/requirements"))["count"] == 0


def test_pmo_direct_child_confirms_quote_without_approval_task_or_self_review(case):
    f = case
    preview = ok(f.pmo.client.get(BASE + f"subprojects/parents/{f.parent.pk}/inheritance"))
    application = ok(
        post(
            f.pmo.client,
            "subprojects/applications",
            {
                "parent_id": f.parent.pk,
                "parent_version": preview["parent_version"],
                "inheritance_token": preview["inheritance_token"],
                "idempotency_key": str(uuid4()),
                "initiation_entry": "PMO",
                "pm_id": f.pm.person.pk,
                "project_name": "合成PMO指定子项目",
                "quotation": {"pricing_method": "计件", "unit_price": "1.250000"},
            },
        )
    )
    assert application["can_submit"] is False
    assert application["can_direct_initiate"] is True
    command = {"version": application["version"], "idempotency_key": str(uuid4())}
    result = ok(
        post(f.pmo.client, f"subprojects/applications/{application['id']}/direct-initiate", command)
    )
    replay = ok(
        post(f.pmo.client, f"subprojects/applications/{application['id']}/direct-initiate", command)
    )
    assert replay["project_id"] == result["project_id"]
    project = Project.objects.get(pk=result["project_id"])
    quote = ProjectQuote.objects.get(project=project)
    row = ProjectInitiationRequest.objects.get(pk=result["id"])
    assert project.status == "OPERATING" and project.pm_id == f.pm.person.pk
    assert row.actor_id == f.pmo.user.pk and row.details["initiation"]["method"] == "DIRECT"
    assert row.status == "APPROVED" and not row.details.get("review_history")
    assert quote.source == "SUBPROJECT" and quote.status == "SUCCEEDED"
    assert str(quote.unit_price) == "1.250000"
    assert SubprojectApprovalEvent.objects.filter(application=row).count() == 1
    assert ProjectQuoteEvent.objects.filter(quote=quote, action="SUBPROJECT_DIRECT").count() == 1
    assert not ApprovalTask.objects.exists() and not ApprovalAction.objects.exists()
    f.parent.refresh_from_db()
    assert f.parent.pm_id == f.other.person.pk


def child_payload(f, **extra):
    preview = ok(f.pmo.client.get(BASE + f"subprojects/parents/{f.parent.pk}/inheritance"))
    return {
        "parent_id": f.parent.pk,
        "parent_version": preview["parent_version"],
        "inheritance_token": preview["inheritance_token"],
        "idempotency_key": str(uuid4()),
        "project_name": "合成统一入口子项目",
        "quotation": {"pricing_method": "计件", "unit_price": "1.25"},
        **extra,
    }


@pytest.mark.parametrize("source", ["CREATE", "PROJECT_DETAIL"])
def test_shared_child_entry_recognizes_pmo_and_explicit_selected_pm(case, source):
    f = case
    payload = child_payload(f, pm_id=f.pm.person.pk, entry_source=source)
    if source == "PROJECT_DETAIL":
        payload["entry_parent_id"] = f.parent.pk
    application = ok(post(f.pmo.client, "subprojects/applications", payload))
    assert application["responsible_pm_id"] == f.pm.person.pk
    replay = ok(post(f.pmo.client, "subprojects/applications", payload))
    assert replay["id"] == application["id"] and replay["version"] == application["version"]
    assert application["can_assign_pm"] and application["can_direct_initiate"]
    assert not application["can_submit"]
    established = ok(
        post(
            f.pmo.client,
            f"subprojects/applications/{application['id']}/direct-initiate",
            {"version": application["version"], "idempotency_key": str(uuid4())},
        )
    )
    assert established["status"] == "APPROVED"
    assert Project.objects.get(pk=established["project_id"]).pm_id == f.pm.person.pk
    assert not ApprovalTask.objects.exists()


def test_shared_child_pmo_must_explicitly_select_pm(case):
    f = case
    response = post(f.pmo.client, "subprojects/applications", child_payload(f))
    assert response.status_code == 422
    assert not ProjectInitiationRequest.objects.exists()


def test_existing_child_draft_uses_current_pmo_assignment_and_direct_authority(case):
    f = case
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="assign_application_pm"
    )
    f.pmo.user.user_permissions.remove(permission)
    PermissionScope.objects.filter(person=f.pmo.person, permission=permission).delete()
    payload = child_payload(f)
    draft = ok(post(f.pmo.client, "subprojects/applications", payload))
    assert not draft["can_assign_pm"] and not draft["can_direct_initiate"]
    grant(f.pmo.user, f.pmo.person, "assign_application_pm")
    current = ok(f.pmo.client.get(BASE + f"applications/{draft['id']}"))
    assert current["can_assign_pm"] and current["can_direct_initiate"]
    assert not current["can_submit"]
    saved = ok(
        post(
            f.pmo.client,
            "subprojects/applications",
            {
                **payload,
                "application_id": draft["id"],
                "version": current["version"],
                "idempotency_key": str(uuid4()),
                "initiation_entry": "PMO",
                "pm_id": f.pm.person.pk,
            },
        )
    )
    assert saved["responsible_pm_id"] == f.pm.person.pk
    established = ok(
        post(
            f.pmo.client,
            f"subprojects/applications/{saved['id']}/direct-initiate",
            {"version": saved["version"], "idempotency_key": str(uuid4())},
        )
    )
    assert Project.objects.get(pk=established["project_id"]).pm_id == f.pm.person.pk
    assert not ApprovalTask.objects.exists()


def test_existing_pending_pmo_child_converts_to_direct_and_cancels_review(case):
    f = case
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="assign_application_pm"
    )
    f.pmo.user.user_permissions.remove(permission)
    PermissionScope.objects.filter(person=f.pmo.person, permission=permission).delete()
    grant(f.pmo.user, f.pmo.person, "submit_application")
    AuthorizationBinding.objects.create(
        role=ProjectAuthorizationPolicy.objects.get(pk=1).role,
        person=f.other.person,
        target_type="person",
        reason="合成其他审核人",
    )
    for code in (
        "manage_all_projects",
        "view_project",
        "view_application",
        "approve_application",
        "return_application",
    ):
        grant(f.other.user, f.other.person, code)
    draft = ok(post(f.pmo.client, "subprojects/applications", child_payload(f)))
    pending = ok(
        post(
            f.pmo.client,
            f"subprojects/applications/{draft['id']}/submit",
            {"version": draft["version"], "idempotency_key": str(uuid4())},
        )
    )
    assert ApprovalTask.objects.get().status == "PENDING"
    grant(f.pmo.user, f.pmo.person, "assign_application_pm")
    detail = ok(f.pmo.client.get(BASE + f"applications/{draft['id']}"))
    assert detail["can_convert_to_direct"]
    command = {"version": pending["version"], "idempotency_key": str(uuid4())}
    established = ok(
        post(f.pmo.client, f"subprojects/applications/{draft['id']}/direct-initiate", command)
    )
    replay = ok(
        post(f.pmo.client, f"subprojects/applications/{draft['id']}/direct-initiate", command)
    )
    assert replay["project_id"] == established["project_id"]
    assert established["initiation_method"] == "DIRECT" and not established["review_history"]
    assert ApprovalTask.objects.get().status == "CANCELLED"
    assert not ApprovalAction.objects.exists()


def test_assigned_pm_losing_access_blocks_confirmation_without_partial_writes(case):
    f = case
    application = ok(post(f.pmo.client, "applications/pmo", f.payload))
    f.pm.person.employment_status = "LEFT"
    f.pm.person.save(update_fields=["employment_status"])
    response = post(
        f.pmo.client,
        f"applications/{application['id']}/direct-initiate",
        {"version": application["version"]},
    )
    assert response.status_code == 404
    row = ProjectInitiationRequest.objects.get(pk=application["id"])
    assert row.status == "EDITING" and row.project_id is None
    assert not ApprovalTask.objects.exists()


def test_pmo_capability_and_shared_claim_entry_directly_initiates_without_review(case):
    f = case
    capabilities = ok(f.pmo.client.get(BASE + "capabilities"))
    assert capabilities["operations"]["annotation.assign_application_pm"] is True
    assert (
        ok(f.pm.client.get(BASE + "capabilities"))["operations"]["annotation.assign_application_pm"]
        is False
    )
    grant(f.pmo.user, f.pmo.person, "claim_requirement", "self")
    grant(f.pmo.user, f.pmo.person, "submit_application", "all")
    response = post(
        f.pmo.client,
        f"requirements/{f.requirement.pk}/claim",
        {"version": f.requirement.version, "idempotency_key": str(uuid4())},
    )
    application = ok(response)
    assert application["initiation_entry"] == "PM"
    assert application["can_direct_initiate"] is True
    assert application["can_submit"] is False
    assert (
        post(
            f.pmo.client,
            f"applications/{application['id']}/submit",
            {"version": application["version"]},
        ).status_code
        == 409
    )
    established = ok(
        post(
            f.pmo.client,
            f"applications/{application['id']}/direct-initiate",
            {"version": application["version"]},
        )
    )
    assert established["initiation_method"] == "DIRECT"
    assert established["status"] == "APPROVED"
    assert not ApprovalTask.objects.exists()
    f.requirement.refresh_from_db()
    assert f.requirement.status == "CLAIMED"


def test_existing_pm_entry_draft_uses_current_pmo_direct_authority(case):
    f = case
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="assign_application_pm"
    )
    f.pmo.user.user_permissions.remove(permission)
    PermissionScope.objects.filter(person=f.pmo.person, permission=permission).delete()
    grant(f.pmo.user, f.pmo.person, "claim_requirement", "self")
    application = ok(
        post(
            f.pmo.client,
            f"requirements/{f.requirement.pk}/claim",
            {"version": f.requirement.version, "idempotency_key": str(uuid4())},
        )
    )
    assert not application["can_direct_initiate"]
    grant(f.pmo.user, f.pmo.person, "assign_application_pm")
    detail = ok(f.pmo.client.get(BASE + f"applications/{application['id']}"))
    assert detail["can_direct_initiate"] is True
    assert detail["can_submit"] is False
    result = ok(
        post(
            f.pmo.client,
            f"applications/{application['id']}/direct-initiate",
            {"version": detail["version"]},
        )
    )
    assert result["status"] == "APPROVED" and result["initiation_method"] == "DIRECT"
    assert not ApprovalTask.objects.exists()


def test_child_pmo_cannot_switch_entry_and_revocation_blocks_direct(case):
    f = case
    preview = ok(f.pmo.client.get(BASE + f"subprojects/parents/{f.parent.pk}/inheritance"))
    payload = {
        "parent_id": f.parent.pk,
        "parent_version": preview["parent_version"],
        "inheritance_token": preview["inheritance_token"],
        "idempotency_key": str(uuid4()),
        "initiation_entry": "PMO",
        "pm_id": f.pm.person.pk,
        "project_name": "合成撤权子项目",
        "quotation": {"pricing_method": "计件", "unit_price": "2"},
    }
    application = ok(post(f.pmo.client, "subprojects/applications", payload))
    changed = ok(
        post(
            f.pmo.client,
            "subprojects/applications",
            {
                **payload,
                "idempotency_key": str(uuid4()),
                "application_id": application["id"],
                "version": application["version"],
                "pm_id": f.other.person.pk,
            },
        )
    )
    assert changed["responsible_pm_id"] == f.other.person.pk
    assert changed["initiator_name"] == f.pmo.person.name
    assert (
        post(
            f.pmo.client,
            f"subprojects/applications/{application['id']}/submit",
            {
                "version": changed["version"],
                "idempotency_key": str(uuid4()),
            },
        ).status_code
        == 409
    )
    grant_operation(f.pmo.person, "annotation.assign_application_pm", "all", effect="deny")
    assert (
        post(
            f.pmo.client,
            f"subprojects/applications/{application['id']}/direct-initiate",
            {
                "version": changed["version"],
                "idempotency_key": str(uuid4()),
            },
        ).status_code
        == 403
    )
    assert not ProjectQuote.objects.exists()
    assert not ApprovalTask.objects.exists()


def test_pm_picker_excludes_people_who_cannot_read_the_assigned_project(case):
    f = case
    grant_operation(f.pm.person, "annotation.view_project", "self", effect="deny")
    options = ok(f.pmo.client.get(BASE + "applications/pmo/pm-options"))
    assert f.pm.person.pk not in {row["id"] for row in options["items"]}
    assert post(f.pmo.client, "applications/pmo", f.payload).status_code == 422


def test_pmo_child_creation_scope_must_cover_assigned_pm(case):
    f = case
    permission = Permission.objects.get(codename="create_subproject")
    f.pmo.user.user_permissions.remove(permission)
    PermissionScope.objects.filter(person=f.pmo.person, permission=permission).delete()
    grant_operation(f.pmo.person, "annotation.create_subproject", "self")
    preview = ok(f.pmo.client.get(BASE + f"subprojects/parents/{f.parent.pk}/inheritance"))
    response = post(
        f.pmo.client,
        "subprojects/applications",
        {
            "parent_id": f.parent.pk,
            "parent_version": preview["parent_version"],
            "inheritance_token": preview["inheritance_token"],
            "idempotency_key": str(uuid4()),
            "initiation_entry": "PMO",
            "pm_id": f.pm.person.pk,
            "project_name": "范围外草稿",
        },
    )
    assert response.status_code == 403
    assert not ProjectInitiationRequest.objects.exists()
