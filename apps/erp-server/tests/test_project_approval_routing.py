import pytest
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.iam.models import BusinessPermissionCutover
from modules.iam.use_cases.business_authorization import effective_scope

pytestmark = pytest.mark.django_db


def test_assigned_is_not_generic_self():
    assert effective_scope({"assigned"}, set()) == "none"


@pytest.mark.parametrize(
    "allows,denies,own,assigned,expected",
    [
        ({"assigned"}, set(), False, True, True),
        ({"assigned"}, set(), True, False, False),
        ({"all"}, {"assigned"}, False, True, False),
        ({"all", "assigned"}, {"self"}, True, True, False),
        ({"assigned"}, {"all"}, False, True, False),
        ({"self", "assigned"}, set(), True, False, True),
    ],
)
def test_application_scope_preserves_deny(settings, allows, denies, own, assigned, expected):
    from modules.iam import services

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    actor, person = create_ready_actor(settings, suffix="routing")
    for scope in allows:
        grant_operation(person, "annotation.view_application", scope)
    for scope in denies:
        grant_operation(person, "annotation.view_application", scope, effect="deny")
    assert (
        services.application_has_permission(
            actor,
            "annotation.view_application",
            owner_person_id=person.pk if own else -1,
            assigned=assigned,
        )
        is expected
    )


@pytest.fixture
def routing_case(settings):
    from types import SimpleNamespace

    from modules.annotation.models import Customer, Project, ProjectInitiationRequest
    from modules.iam.models import User

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    admin = User.objects.create(username="routing-admin", is_superuser=True)
    initiator, owner = create_ready_actor(settings, suffix="initiator")
    reviewer, person = create_ready_actor(settings, suffix="reviewer")
    for op in ("view_application", "approve_application", "return_application"):
        grant_operation(person, "annotation." + op, "assigned")
    parent = Project.objects.create(
        project_code="routing-parent",
        project_name="routing",
        customer=Customer.objects.create(customer_name="routing"),
        pm=owner,
    )
    application = ProjectInitiationRequest.objects.create(
        parent=parent,
        parent_version=1,
        actor=initiator,
        responsible_pm=owner,
        project_type="SUBPROJECT",
        status="SUBMITTED",
        idempotency_key="routing-test",
        snapshot={"project_name": "测试路由"},
    )
    return SimpleNamespace(
        admin=admin,
        initiator=initiator,
        owner=owner,
        reviewer=reviewer,
        person=person,
        application=application,
    )


def publish(case, **changes):
    from modules.approval import services

    data = (
        dict(
            version=0, enabled=True, person_ids=[case.person.pk], departments=[], reason="发布测试"
        )
        | changes
    )
    preview = services.preview_project_routing(case.admin, "SUBPROJECT", data)
    return services.save_project_routing(
        case.admin, "SUBPROJECT", data | {"preview_token": preview["preview_token"]}
    )


def test_publish_freezes_task_and_rechecks_current_identity(routing_case):
    from modules.approval import services
    from modules.iam.models import LoginGrant

    c = routing_case
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    assert services.project_task_candidate(c.reviewer, task)
    assert not services.project_task_candidate(c.admin, task)
    publish(c, version=1, enabled=False)
    assert services.project_task_candidate(c.reviewer, task)
    LoginGrant.objects.filter(user=c.reviewer).update(is_active=False)
    assert not services.project_task_candidate(c.reviewer, task)


def test_disabled_policy_and_self_only_block_submission(routing_case):
    from ninja.errors import HttpError

    from modules.approval import services

    c = routing_case
    publish(c)
    publish(c, version=1, enabled=False)
    with pytest.raises(HttpError):
        services.open_project_task(
            application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
        )


def test_policy_preview_is_version_and_candidates_bound(routing_case):
    from ninja.errors import HttpError

    from modules.approval import services

    c = routing_case
    data = dict(version=0, enabled=True, person_ids=[c.person.pk], departments=[], reason="发布")
    preview = services.preview_project_routing(c.admin, "SUBPROJECT", data)
    with pytest.raises(HttpError):
        services.save_project_routing(
            c.admin,
            "SUBPROJECT",
            data | {"person_ids": [], "preview_token": preview["preview_token"]},
        )
    publish(c)
    with pytest.raises(HttpError):
        services.save_project_routing(
            c.admin, "SUBPROJECT", data | {"preview_token": preview["preview_token"]}
        )


def test_assigned_task_read_does_not_grant_parent_or_edit(routing_case):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services as annotation
    from modules.annotation.use_cases.applications import (
        application_operation,
        application_review_allowed,
    )
    from modules.approval import services

    c = routing_case
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    detail = services.todo_detail(c.reviewer, task.pk)
    assert detail["can_review"]
    assert not detail["application"]["can_edit"]
    assert not detail["application"]["can_view_parent_project"]
    assert services.todo_count(c.reviewer)["count"] == 1
    assert not application_operation(c.reviewer, c.application, "edit_application")
    assert not application_review_allowed(c.admin, c.application, "approve_application")
    with pytest.raises(PermissionDenied):
        annotation.project_detail(c.reviewer, c.application.parent_id)
    grant_operation(c.person, "annotation.view_application", "assigned", effect="deny")
    assert services.todo_count(c.reviewer)["count"] == 0
    with pytest.raises(PermissionDenied):
        annotation.application_detail(c.reviewer, c.application.pk)


def test_reassignment_freezes_history_and_removes_old_candidate(routing_case, settings):
    from ninja.errors import HttpError

    from modules.approval import services

    c = routing_case
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    user, person = create_ready_actor(settings, suffix="replacement")
    for op in ("view_application", "approve_application"):
        grant_operation(person, "annotation." + op, "assigned")
    data = dict(version=1, person_ids=[person.pk], departments=[], reason="更换审批人")
    preview = services.preview_project_reassignment(c.admin, task.pk, data)
    services.save_project_reassignment(
        c.admin, task.pk, data | {"preview_token": preview["preview_token"]}
    )
    task.refresh_from_db()
    assert services.project_task_candidate(user, task)
    assert not services.project_task_candidate(c.reviewer, task)
    assert task.assignments.get(version=1).candidates[0]["user_id"] == c.reviewer.pk
    with pytest.raises(HttpError):
        services.save_project_reassignment(
            c.admin, task.pk, data | {"preview_token": preview["preview_token"]}
        )


def test_quotation_reviewer_does_not_imply_bypass(routing_case):
    from modules.annotation.use_cases.quotation_queries import can_submit_directly

    c = routing_case
    for op in ("view_quotation", "change_quotation", "review_quotation"):
        grant_operation(c.person, "annotation." + op)
    assert not can_submit_directly(c.reviewer, c.application.parent)


def test_bypass_conversion_preserves_identical_current_sources_and_expiry(routing_case):
    from datetime import timedelta

    from django.utils import timezone

    from modules.iam.models import PermissionScope
    from modules.iam.services import (
        apply_quotation_bypass_conversion,
        preview_quotation_bypass_conversion,
    )

    c = routing_case
    expiry = timezone.now() + timedelta(days=2)
    for op in ("view_quotation", "change_quotation", "review_quotation"):
        grant_operation(c.person, "annotation." + op, "all", valid_until=expiry)
    preview = preview_quotation_bypass_conversion(c.admin)
    apply_quotation_bypass_conversion(c.admin, preview["fingerprint"])
    rows = list(
        PermissionScope.objects.filter(
            person=c.person, permission__codename="bypass_quotation_review"
        ).order_by("effect")
    )
    assert len(rows) == 1
    assert rows[0].valid_until == expiry


def test_department_sources_are_frozen_and_any_source_may_remain_valid(routing_case, settings):
    from modules.approval import services
    from modules.hr.models import EmploymentAssignment

    c = routing_case
    publish(
        c,
        person_ids=[],
        departments=[{"id": c.person.organization_id, "include_descendants": False}],
    )
    task = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    assert services.project_task_candidate(c.reviewer, task)
    EmploymentAssignment.objects.filter(person=c.person).update(status="INACTIVE")
    assert not services.project_task_candidate(c.reviewer, task)
    publish(c, version=1, person_ids=[c.person.pk], departments=[])
    second = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=2, snapshot={}
    )
    assert services.project_task_candidate(c.reviewer, second)
    assert not services.project_task_candidate(c.reviewer, task)


def test_return_only_and_initiator_candidates_cannot_make_finishable_pool(routing_case):
    from ninja.errors import HttpError

    from modules.approval import services
    from modules.iam.models import PermissionScope

    c = routing_case
    PermissionScope.objects.filter(
        person=c.person, permission__codename="approve_application"
    ).delete()
    with pytest.raises(HttpError):
        publish(c)
    for op in ("view_application", "approve_application"):
        grant_operation(c.owner, "annotation." + op, "assigned")
    publish(c, person_ids=[c.owner.pk])
    with pytest.raises(HttpError):
        services.open_project_task(
            application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
        )


def test_reassignment_admin_has_minimal_pending_list(routing_case):
    from modules.approval import services

    c = routing_case
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot={"project_name": "route"},
    )
    page = services.reassignable_project_tasks(c.admin)
    assert page["count"] == 1
    assert page["items"][0]["id"] == task.pk
    assert page["items"][0]["assignment_version"] == 1
    assert "application" not in page["items"][0]


def test_management_queue_search_type_metadata_and_permission(routing_case):
    from django.core.exceptions import PermissionDenied

    from modules.approval import services

    c = routing_case
    c.owner.name = "发起人甲"
    c.owner.save(update_fields=["name"])
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot={"project_name": "审批管理项目", "initiator_name": "发起人甲"},
    )
    page = services.reassignable_project_tasks(
        c.admin, search="发起人甲", task_type="project_initiation_request"
    )
    assert page["count"] == 1
    assert page["items"][0]["initiator_name"] == "发起人甲"
    assert page["items"][0]["created_at"] == task.created_at
    assert services.reassignable_project_tasks(c.admin, search="不存在")["count"] == 0
    assert services.reassignable_project_tasks(c.admin, task_type="project_quote")["count"] == 0
    with pytest.raises(PermissionDenied):
        services.reassignable_project_tasks(c.initiator, search="审批管理项目")
    task.status = "APPROVED"
    task.save(update_fields=["status"])
    assert services.reassignable_project_tasks(c.admin)["count"] == 0


def test_subproject_routed_return_uses_same_double_gate_and_handler_history(routing_case):
    from uuid import uuid4

    from django.core.exceptions import PermissionDenied

    from modules.annotation import services as annotation
    from modules.approval import services

    c = routing_case
    c.application.details = {"submissions": [{"round": 1, "snapshot": c.application.snapshot}]}
    c.application.save()
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    payload = {
        "version": c.application.version,
        "decision": "RETURN",
        "reason": "补充资料",
        "idempotency_key": str(uuid4()),
    }
    with pytest.raises(PermissionDenied):
        annotation.review_subproject_application(c.admin, c.application.pk, payload)
    result = annotation.review_subproject_application(
        c.reviewer, c.application.pk, payload, task_id=task.pk
    )
    assert result["status"] == "RETURNED"
    historical = services.todo_detail(c.reviewer, task.pk)
    with pytest.raises(PermissionDenied):
        annotation.application_detail(c.reviewer, c.application.pk)
    assert historical["application"] is None
    assert (
        historical["submitted_snapshot"]["project_name"] == c.application.snapshot["project_name"]
    )
    assert not historical["can_review"]
    assert services.todo_count(c.reviewer)["count"] == 0


@pytest.mark.parametrize("decision", ["APPROVE", "RETURN"])
def test_configured_ordinary_review_and_creation_accept_assigned_candidate(settings, decision):
    from tests.test_project_review import _submitted_application

    from modules.annotation import services as annotation
    from modules.annotation.models import ProjectInitiationRequest
    from modules.approval import services
    from modules.approval.models import ApprovalAction
    from modules.iam.models import BusinessPermissionCutover, User

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    pmo, pm, app_id, submitted = _submitted_application()
    row = ProjectInitiationRequest.objects.get(pk=app_id)
    reviewer = User.objects.get(pk=pmo.session["_auth_user_id"])
    reviewer, person = create_ready_actor(settings, suffix="ordinary-routing")
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant", "test-tenant"]
    admin = User.objects.create(username="routing-config", is_superuser=True)
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    for op in ("view_application", "approve_application", "return_application"):
        grant_operation(person, "annotation." + op, "assigned")
    data = dict(version=0, enabled=True, person_ids=[person.pk], departments=[], reason="上线配置")
    preview = services.preview_project_routing(admin, "ORDINARY", data)
    services.save_project_routing(
        admin, "ORDINARY", data | {"preview_token": preview["preview_token"]}
    )
    # Existing task remains legacy even after publication; new round freezes policy.
    old = services.current_project_task(row.pk)
    assert old.routing_version_id is None
    from django.utils import timezone

    services.finish_project_task(
        application_id=row.pk, actor_id=reviewer.pk, status="RETURNED", at=timezone.now()
    )
    row.details["submissions"].append(row.details["submissions"][0].copy())
    row.save()
    task = services.open_project_task(
        application_id=row.pk, initiator_id=row.actor_id, round=2, snapshot=row.snapshot
    )
    reason = "完整处理意见" * 166 + "结尾标记"
    result = annotation.review_application(
        reviewer,
        row.pk,
        {"version": submitted["version"], "decision": decision, "reason": reason},
        task_id=task.pk,
    )
    assert result["status"] == ("APPROVED" if decision == "APPROVE" else "RETURNED")
    assert ApprovalAction.objects.filter(instance=task.instance).count() == 1
    action = ApprovalAction.objects.get(instance=task.instance)
    historical = services.todo_detail(reviewer, task.pk)
    assert historical["application"] is None
    assert historical["review_history"] == [
        {
            "round": task.round,
            "decision": result["status"],
            "reviewer_id": reviewer.pk,
            "reviewer_name": person.name,
            "reason": reason,
            "decided_at": action.decided_at,
        }
    ]
    from django.core.serializers.json import DjangoJSONEncoder
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    client = Client()
    client.force_login(reviewer)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=reviewer).pk
    session["iam_auth_version"] = reviewer.auth_version
    session.save()
    response = client.get(f"/api/v1/approvals/todos/{task.pk}")
    assert response.status_code == 200, response.content
    assert response.json()["application"] is None
    assert response.json()["review_history"][0]["reason"] == reason
    assert response.json()["review_history"][0]["decided_at"] == DjangoJSONEncoder().default(
        action.decided_at
    )
    assert (
        client.post(
            f"/api/v1/approvals/todos/{task.pk}/review",
            {"version": 1, "decision": "RETURN", "reason": "超" * 1001},
            content_type="application/json",
        ).status_code
        == 422
    )


def test_selected_empty_department_labels_survive_policy_reload(routing_case):
    from django.core.exceptions import PermissionDenied

    from modules.approval import services
    from modules.organization.models import Organization

    c = routing_case
    for number in range(51):
        Organization.objects.create(
            organization_code=f"empty-options-{number}",
            organization_name=f"选项部门{number}",
            status="ACTIVE",
        )
    empty = Organization.objects.create(
        organization_code="selected-empty", organization_name="已选空部门", status="ACTIVE"
    )
    departments = [{"id": empty.pk, "include_descendants": True}]
    saved = publish(c, departments=departments)
    assert empty.pk not in {
        row["id"] for row in services.project_routing_options(c.admin, kind="department")["items"]
    }
    assert saved["department_labels"] == [{"id": empty.pk, "name": "已选空部门"}]
    frozen = saved["candidates"]
    empty.organization_name = "空部门当前名称"
    empty.status = "INACTIVE"
    empty.save()
    reloaded = services.project_routing_detail(c.admin, "SUBPROJECT")
    assert reloaded["department_labels"] == [{"id": empty.pk, "name": "空部门当前名称"}]
    assert reloaded["departments"] == departments
    assert reloaded["candidates"] == frozen
    assert reloaded["version"] == saved["version"]
    with pytest.raises(PermissionDenied):
        services.project_routing_detail(c.reviewer, "SUBPROJECT")


def test_bypass_conversion_refuses_review_only_latent_authority(routing_case):
    from ninja.errors import HttpError

    from modules.iam.models import PermissionScope
    from modules.iam.services import (
        apply_quotation_bypass_conversion,
        preview_quotation_bypass_conversion,
    )

    c = routing_case
    grant_operation(c.person, "annotation.review_quotation")
    preview = preview_quotation_bypass_conversion(c.admin)
    assert preview["blockers"]
    with pytest.raises(HttpError):
        apply_quotation_bypass_conversion(c.admin, preview["fingerprint"])
    assert not PermissionScope.objects.filter(
        permission__codename="bypass_quotation_review"
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_two_routed_candidates_only_one_decision(routing_case, settings):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from uuid import uuid4

    from django.core.exceptions import PermissionDenied
    from django.db import close_old_connections, connections
    from ninja.errors import HttpError

    from modules.annotation import services as annotation
    from modules.approval import services
    from modules.approval.models import ApprovalAction
    from modules.iam.models import User

    c = routing_case
    other, person = create_ready_actor(settings, suffix="concurrent")
    for op in ("view_application", "approve_application", "return_application"):
        grant_operation(person, "annotation." + op, "assigned")
    c.application.details = {"submissions": [{"round": 1, "snapshot": c.application.snapshot}]}
    c.application.save()
    publish(c, person_ids=[c.person.pk, person.pk])
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    barrier = Barrier(2)

    def run(uid):
        close_old_connections()
        try:
            actor = User.objects.get(pk=uid)
            barrier.wait(timeout=10)
            try:
                return annotation.review_subproject_application(
                    actor,
                    c.application.pk,
                    {
                        "version": 1,
                        "decision": "RETURN",
                        "reason": "修改",
                        "idempotency_key": str(uuid4()),
                    },
                    task_id=task.pk,
                )
            except (HttpError, PermissionDenied):
                return "rejected"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, uid) for uid in (c.reviewer.pk, other.pk)]
        results = [f.result(timeout=30) for f in futures]
    assert sum(isinstance(result, dict) for result in results) == 1
    assert results.count("rejected") == 1
    assert ApprovalAction.objects.filter(instance=task.instance).count() == 1


def test_bypass_preview_fingerprint_includes_write_changes_and_denies(routing_case):
    from ninja.errors import HttpError

    from modules.iam.models import PermissionScope
    from modules.iam.services import (
        apply_quotation_bypass_conversion,
        preview_quotation_bypass_conversion,
    )

    c = routing_case
    for op in ("view_quotation", "change_quotation", "review_quotation"):
        grant_operation(c.person, "annotation." + op)
    preview = preview_quotation_bypass_conversion(c.admin)
    assert preview["can_apply"]
    grant_operation(c.person, "annotation.change_quotation", effect="deny")
    assert not preview_quotation_bypass_conversion(c.admin)["can_apply"]
    with pytest.raises(HttpError):
        apply_quotation_bypass_conversion(c.admin, preview["fingerprint"])
    assert not PermissionScope.objects.filter(
        permission__codename="bypass_quotation_review"
    ).exists()


def test_routing_policy_http_contract_strict_and_permission_guard(routing_case):
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    c = routing_case
    client = Client()
    assert client.get("/api/v1/approvals/project-routing").status_code == 401
    client.force_login(c.reviewer)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=c.reviewer).pk
    session["iam_auth_version"] = c.reviewer.auth_version
    session.save()
    assert client.get("/api/v1/approvals/project-routing").status_code == 403
    c.reviewer.is_superuser = True
    c.reviewer.save()
    data = dict(version=0, enabled=True, person_ids=[c.person.pk], departments=[], reason="发布")
    url = "/api/v1/approvals/project-routing/SUBPROJECT"
    preview = client.post(url + "/preview", data, content_type="application/json")
    assert preview.status_code == 200, preview.content
    saved = client.put(
        url,
        data | {"preview_token": preview.json()["preview_token"]},
        content_type="application/json",
    )
    assert saved.status_code == 200, saved.content
    assert saved.json()["version"] == 1
    assert saved.json()["history"][0]["actor_name"] != ""
    assert (
        client.post(
            url + "/preview", data | {"unknown": True}, content_type="application/json"
        ).status_code
        == 422
    )


def test_frozen_candidate_rejects_fully_valid_account_rebinding(routing_case, settings):
    from modules.approval import services
    from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
    from modules.iam.services import routing_identity_ready

    c = routing_case
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    replacement, replacement_person = create_ready_actor(settings, suffix="rebound")
    UserPersonLink.objects.filter(user=replacement).delete()
    LoginGrant.objects.filter(user=replacement).delete()
    FeishuIdentity.objects.filter(user=replacement).delete()
    UserPersonLink.objects.filter(user=c.reviewer).update(person=replacement_person)
    LoginGrant.objects.filter(user=c.reviewer).update(employee_no=replacement_person.employee_no)
    FeishuIdentity.objects.filter(user=c.reviewer).update(
        employee_no=replacement_person.employee_no
    )
    assert routing_identity_ready(replacement_person)
    assert not services.project_task_candidate(c.reviewer, task)
    from django.core.exceptions import PermissionDenied
    from django.utils import timezone

    services.finish_project_task(
        application_id=c.application.pk,
        actor_id=c.reviewer.pk,
        status="RETURNED",
        at=timezone.now(),
    )
    grant_operation(replacement_person, "annotation.view_application", "assigned")
    with pytest.raises(PermissionDenied):
        services.todo_detail(c.reviewer, task.pk)


def test_old_round_candidate_cannot_access_new_round_task(routing_case, settings):
    from django.core.exceptions import PermissionDenied
    from django.utils import timezone

    from modules.approval import services

    c = routing_case
    publish(c)
    old = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    services.record_project_review(
        application_id=c.application.pk,
        actor_id=c.reviewer.pk,
        decision="RETURNED",
        reason="旧轮次专属原因",
        version=1,
        round=1,
        decided_at=timezone.now(),
    )
    services.finish_project_task(
        application_id=c.application.pk,
        actor_id=c.reviewer.pk,
        status="RETURNED",
        at=timezone.now(),
    )
    replacement, person = create_ready_actor(settings, suffix="new-round")
    for op in ("view_application", "approve_application"):
        grant_operation(person, "annotation." + op, "assigned")
    publish(c, version=1, person_ids=[person.pk])
    current = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=2, snapshot={}
    )
    historical = services.todo_detail(c.reviewer, old.pk)
    assert historical["application"] is None
    assert [row["reason"] for row in historical["review_history"]] == ["旧轮次专属原因"]
    with pytest.raises(PermissionDenied):
        services.todo_detail(c.reviewer, current.pk)
    assert services.todo_detail(replacement, current.pk)["can_review"]
    services.record_project_review(
        application_id=c.application.pk,
        actor_id=replacement.pk,
        decision="APPROVED",
        reason="新轮次保密原因",
        version=2,
        round=2,
        decided_at=timezone.now(),
    )
    services.finish_project_task(
        application_id=c.application.pk,
        actor_id=replacement.pk,
        status="APPROVED",
        at=timezone.now(),
    )
    from modules.approval.models import ApprovalAction, ApprovalInstance

    unrelated = ApprovalInstance.objects.create(approval_type="PROJECT_INITIATION")
    ApprovalAction.objects.create(
        instance=unrelated, round=1, decision="RETURNED", reason="其他申请私有原因"
    )
    historical = services.todo_detail(c.reviewer, old.pk)
    assert [row["reason"] for row in historical["review_history"]] == ["旧轮次专属原因"]
    assert historical["submitted_snapshot"] == old.details["snapshot"]
    from modules.iam.models import FeishuIdentity, LoginGrant, PermissionScope, UserPersonLink

    PermissionScope.objects.filter(
        person=c.person, permission__codename="view_application"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.todo_detail(c.reviewer, old.pk)
    grant_operation(c.person, "annotation.view_application", "assigned")
    substitute, subperson = create_ready_actor(settings, suffix="history-rebind")
    UserPersonLink.objects.filter(user=substitute).delete()
    LoginGrant.objects.filter(user=substitute).delete()
    FeishuIdentity.objects.filter(user=substitute).delete()
    UserPersonLink.objects.filter(user=c.reviewer).update(person=subperson)
    LoginGrant.objects.filter(user=c.reviewer).update(employee_no=subperson.employee_no)
    FeishuIdentity.objects.filter(user=c.reviewer).update(employee_no=subperson.employee_no)
    grant_operation(subperson, "annotation.view_application", "assigned")
    with pytest.raises(PermissionDenied):
        services.todo_detail(c.reviewer, old.pk)


@pytest.mark.parametrize("days,expected", [(-1, False), (0, False), (1, True)])
def test_department_membership_end_date_matches_iam(routing_case, days, expected):
    from datetime import timedelta

    from django.utils import timezone

    from modules.approval import services
    from modules.hr.models import EmploymentAssignment

    c = routing_case
    publish(
        c,
        person_ids=[],
        departments=[{"id": c.person.organization_id, "include_descendants": False}],
    )
    task = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    EmploymentAssignment.objects.filter(person=c.person).update(
        effective_to=timezone.localdate() + timedelta(days=days)
    )
    assert services.project_task_candidate(c.reviewer, task) is expected


def test_assigned_return_replay_is_frozen_and_rechecks_permissions(routing_case, settings):
    from uuid import uuid4

    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError

    from modules.annotation import services as annotation
    from modules.approval import services
    from modules.iam.models import PermissionScope

    c = routing_case
    c.application.details = {"submissions": [{"round": 1, "snapshot": c.application.snapshot}]}
    c.application.save()
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    payload = {
        "version": 1,
        "decision": "RETURN",
        "reason": "补充",
        "idempotency_key": str(uuid4()),
    }
    first = annotation.review_subproject_application(
        c.reviewer, c.application.pk, payload, task_id=task.pk
    )
    assert (
        annotation.review_subproject_application(
            c.reviewer, c.application.pk, payload, task_id=task.pk
        )
        == first
    )
    with pytest.raises(HttpError):
        annotation.review_subproject_application(
            c.reviewer, c.application.pk, payload | {"reason": "different"}, task_id=task.pk
        )
    c.application.refresh_from_db()
    c.application.snapshot["project_name"] = "new private draft"
    c.application.save()
    assert (
        annotation.review_subproject_application(
            c.reviewer, c.application.pk, payload, task_id=task.pk
        )
        == first
    )
    next_user, next_person = create_ready_actor(settings, suffix="next-replay-round")
    for op in ("view_application", "approve_application"):
        grant_operation(next_person, "annotation." + op, "assigned")
    publish(c, version=1, person_ids=[next_person.pk])
    c.application.status = "SUBMITTED"
    c.application.save()
    newer = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=2,
        snapshot=c.application.snapshot,
    )
    assert (
        annotation.review_subproject_application(
            c.reviewer, c.application.pk, payload, task_id=task.pk
        )
        == first
    )
    with pytest.raises(HttpError):
        annotation.review_subproject_application(
            c.reviewer, c.application.pk, payload, task_id=newer.pk
        )
    with pytest.raises(PermissionDenied):
        annotation.review_subproject_application(
            c.reviewer,
            c.application.pk,
            payload | {"idempotency_key": str(uuid4())},
            task_id=newer.pk,
        )
    PermissionScope.objects.filter(
        person=c.person, permission__codename="return_application"
    ).delete()
    with pytest.raises(PermissionDenied):
        annotation.review_subproject_application(
            c.reviewer, c.application.pk, payload, task_id=task.pk
        )
    from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink

    substitute, subperson = create_ready_actor(settings, suffix="replay-rebind")
    UserPersonLink.objects.filter(user=substitute).delete()
    LoginGrant.objects.filter(user=substitute).delete()
    FeishuIdentity.objects.filter(user=substitute).delete()
    UserPersonLink.objects.filter(user=c.reviewer).update(person=subperson)
    LoginGrant.objects.filter(user=c.reviewer).update(employee_no=subperson.employee_no)
    FeishuIdentity.objects.filter(user=c.reviewer).update(employee_no=subperson.employee_no)
    for op in ("view_application", "return_application"):
        grant_operation(subperson, "annotation." + op, "assigned")
    with pytest.raises(PermissionDenied):
        annotation.review_subproject_application(
            c.reviewer, c.application.pk, payload, task_id=task.pk
        )


def test_unrelated_routed_history_does_not_grow_todo_queries(routing_case):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.approval import services
    from modules.approval.models import ApprovalInstance, ApprovalTask

    c = routing_case
    publish(c)
    task = services.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    with CaptureQueriesContext(connection) as queries:
        assert services.todo_count(c.reviewer)["count"] == 1
    baseline = len(queries)
    for number in range(15):
        from modules.annotation.models import ProjectInitiationRequest

        app = ProjectInitiationRequest.objects.create(
            actor=c.initiator,
            responsible_pm=c.owner,
            parent=c.application.parent,
            parent_version=1,
            project_type="SUBPROJECT",
            status="RETURNED",
            idempotency_key=f"history-{number}",
        )
        instance = ApprovalInstance.objects.create(
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=app.pk,
            current_round=1,
        )
        ApprovalTask.objects.create(
            instance=instance,
            initiator=c.initiator,
            routing_version=task.routing_version,
            assignment_version=1,
            round=1,
            status="RETURNED",
        )
    with CaptureQueriesContext(connection) as queries:
        assert services.todo_count(c.reviewer)["count"] == 1
    assert len(queries) <= baseline + 2, (baseline, len(queries))
    with CaptureQueriesContext(connection) as queries:
        assert services.todo_detail(c.reviewer, task.pk)["can_review"]
    assert len(queries) <= 70, len(queries)


def test_unrelated_configured_task_does_not_change_legacy_handled_visibility(routing_case):
    from django.contrib.auth.models import Permission
    from django.utils import timezone

    from modules.approval import services
    from modules.approval.models import ApprovalTask, ProjectApprovalPolicyVersion
    from modules.approval.use_cases.todos import _initiation_query, _read_authorization
    from modules.iam.models import BusinessPermissionCutover

    c = routing_case
    old = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    services.finish_project_task(
        application_id=c.application.pk,
        actor_id=c.reviewer.pk,
        status="RETURNED",
        at=timezone.now(),
    )
    publish(c)
    c.reviewer.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    assert not _initiation_query(c.reviewer, "HANDLED", _read_authorization(c.reviewer)).exists()
    ApprovalTask.objects.create(
        instance=old.instance,
        initiator=c.initiator,
        round=2,
        status="PENDING",
        routing_version=ProjectApprovalPolicyVersion.objects.get(version=1),
        assignment_version=1,
    )
    assert not _initiation_query(c.reviewer, "HANDLED", _read_authorization(c.reviewer)).exists()


def test_same_day_department_move_invalidates_old_source(routing_case, settings):
    from datetime import timedelta

    from django.utils import timezone

    from modules.approval import services
    from modules.hr.models import EmploymentAssignment

    c = routing_case
    _, other = create_ready_actor(settings, suffix="moved-department")
    publish(
        c,
        person_ids=[],
        departments=[{"id": c.person.organization_id, "include_descendants": False}],
    )
    task = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    old = EmploymentAssignment.objects.get(person=c.person)
    old.effective_from = timezone.localdate() - timedelta(days=1)
    old.effective_to = timezone.localdate()
    old.save()
    # Ending primary assignment is no longer effective today; new primary starts today.
    old.is_primary = False
    old.save()
    EmploymentAssignment.objects.create(
        person=c.person,
        organization=other.organization,
        position=other.position,
        effective_from=timezone.localdate(),
    )
    assert not services.project_task_candidate(c.reviewer, task)


def test_mixed_legacy_initiated_scope_stays_restricted(routing_case):
    from django.contrib.auth.models import Permission

    from modules.approval import services
    from modules.approval.models import ApprovalTask, ProjectApprovalPolicyVersion
    from modules.approval.use_cases.todos import _initiation_query, _read_authorization
    from modules.iam.models import BusinessPermissionCutover

    c = routing_case
    old = services.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    c.application.responsible_pm = c.person
    c.application.save()
    publish(c)
    c.initiator.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    assert not _initiation_query(
        c.initiator, "INITIATED", _read_authorization(c.initiator)
    ).exists()
    ApprovalTask.objects.create(
        instance=old.instance,
        initiator=c.reviewer,
        round=2,
        status="PENDING",
        routing_version=ProjectApprovalPolicyVersion.objects.get(version=1),
        assignment_version=1,
    )
    assert not _initiation_query(
        c.initiator, "INITIATED", _read_authorization(c.initiator)
    ).exists()
