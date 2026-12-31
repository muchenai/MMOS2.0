"""Application authorization and latest approval tasks have bounded read costs."""

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_granular_project_operations as granular_projects

from granular_helpers import grant_operation
from modules.annotation.models import ProjectInitiationRequest
from modules.annotation.services import application_detail, applications
from modules.annotation.use_cases.applications import _application_result
from modules.approval import services as approvals
from modules.iam.models import BusinessPermissionCutover, LoginGrant, ProjectAuthorizationPolicy

pytestmark = pytest.mark.django_db
ctx = granular_projects.ctx


def configure(ctx, mode):
    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
        ctx.actor.user_permissions.add(Permission.objects.get(codename="view_project"))
    else:
        for code in ("view_application", "edit_application", "withdraw_application"):
            grant_operation(ctx.person, "annotation." + code, "self")


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_application_pages_do_not_repeat_permissions_or_current_task_per_row(ctx, mode):
    configure(ctx, mode)
    roles = {
        "pa_ids": [ctx.person.pk],
        "qa_lead_ids": [ctx.person.pk],
        "pa_people": [{"id": ctx.person.pk, "name": "冻结姓名", "employee_no": "FROZEN-PA"}],
        "qa_lead_people": [{"id": ctx.person.pk, "name": "冻结QA", "employee_no": "FROZEN-QA"}],
    }
    ctx.application.snapshot.update(roles)
    ctx.application.save(update_fields=["snapshot"])
    with CaptureQueriesContext(connection) as captured:
        first = applications(ctx.actor)
    assert first["count"] == 1
    baseline = len(captured)
    for number in range(4):
        ProjectInitiationRequest.objects.create(
            actor=ctx.actor,
            responsible_pm=ctx.person,
            requirement=ctx.requirement,
            idempotency_key=f"read-{number}",
            snapshot={"project_name": f"草稿-{number}", **roles},
            status="RETURNED",
        )
    with CaptureQueriesContext(connection) as captured:
        result = applications(ctx.actor)
    assert result["count"] == 5
    print(f"applications {mode}: one={baseline}, five={len(captured)}")
    assert len(captured) <= baseline + 2, (baseline, len(captured))
    assert len(captured) <= 40
    assert [
        (
            row["can_edit"],
            row["can_withdraw"],
            row["can_approve"],
            row["can_return"],
            row["can_direct_initiate"],
            row["todo_id"],
        )
        for row in result["items"]
    ] == [
        (True, True, False, False, False, None),
    ] * 5
    assert {row["snapshot"]["pm_name"] for row in result["items"]} == {"测试人员"}
    assert all(
        row["snapshot"]["pa_people"][0]["name"] == "冻结姓名"
        and row["snapshot"]["qa_lead_people"][0]["employee_no"] == "FROZEN-QA"
        for row in result["items"]
    )
    for row in result["items"]:
        assert row == _application_result(
            ProjectInitiationRequest.objects.get(pk=row["id"]), ctx.actor
        )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_application_detail_uses_one_authorization_snapshot(ctx, mode):
    configure(ctx, mode)
    with CaptureQueriesContext(connection) as captured:
        row = application_detail(ctx.actor, ctx.application.pk)
    assert (row["status"], row["can_edit"], row["can_withdraw"], row["can_direct_initiate"]) == (
        "EDITING",
        True,
        True,
        False,
    )
    assert row["snapshot"]["pm_name"] == "测试人员"
    assert len(captured) <= 38
    print(f"application_detail {mode}: {len(captured)}")


def test_application_latest_task_and_independent_review_flags(ctx):
    granular_projects.reviewer(ctx, "return_application")
    old = granular_projects.submitted(ctx)
    approvals.finish_project_task(
        application_id=ctx.application.pk,
        actor_id=ctx.other.pk,
        status="RETURNED",
        at=old.created_at,
    )
    latest = approvals.open_project_task(
        application_id=ctx.application.pk,
        initiator_id=ctx.actor.pk,
        round=2,
        snapshot=ctx.application.snapshot,
    )
    row = applications(ctx.other)["items"][0]
    assert (row["todo_id"], row["can_approve"], row["can_return"], row["can_review"]) == (
        latest.pk,
        False,
        True,
        True,
    )
    assert application_detail(ctx.other, ctx.application.pk)["todo_id"] == latest.pk
    approvals.finish_project_task(
        application_id=ctx.application.pk,
        actor_id=ctx.other.pk,
        status="RETURNED",
        at=latest.created_at,
    )
    row = applications(ctx.other)["items"][0]
    assert (row["todo_id"], row["can_approve"], row["can_return"], row["can_review"]) == (
        latest.pk,
        False,
        False,
        False,
    )


@pytest.mark.parametrize("scope,expected", [("self", 1), ("all", 2), ("all_except_self", 1)])
def test_application_scope_and_same_actor_permission_narrowing(ctx, scope, expected):
    view = grant_operation(
        ctx.person, "annotation.view_application", "all" if scope == "all_except_self" else scope
    )
    deny = (
        grant_operation(ctx.person, "annotation.view_application", "self", effect="deny")
        if scope == "all_except_self"
        else None
    )
    ProjectInitiationRequest.objects.create(
        actor=ctx.other,
        responsible_pm=ctx.other_person,
        requirement=ctx.requirement,
        status="EDITING",
        snapshot={"project_name": "其他申请"},
    )
    result = applications(ctx.actor)
    assert result["count"] == expected
    assert {row["snapshot"]["project_name"] for row in result["items"]} == (
        {"待立项项目"}
        if scope == "self"
        else {"其他申请"}
        if scope == "all_except_self"
        else {"待立项项目", "其他申请"}
    )
    view.scope = "self"
    view.save()
    if deny:
        deny.delete()
    assert applications(ctx.actor)["count"] == 1
    view.delete()
    with pytest.raises(PermissionDenied):
        applications(ctx.actor)


def test_application_detail_rechecks_login_revocation_with_same_actor(ctx):
    configure(ctx, "GRANULAR")
    assert application_detail(ctx.actor, ctx.application.pk)["can_edit"] is True
    LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    with pytest.raises(PermissionDenied):
        application_detail(ctx.actor, ctx.application.pk)


def test_application_detail_only_returns_a_visible_source_code(ctx, client, settings):
    from modules.iam.models import FeishuIdentity

    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    configure(ctx, "GRANULAR")
    ctx.requirement.requirement_code = "REQ-2026-ALPHA"
    ctx.requirement.status = "CLAIMING"
    ctx.requirement.save(update_fields=["requirement_code", "status"])
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    url = f"/api/v1/annotation-projects/applications/{ctx.application.pk}"
    assert client.get(url).json()["requirement_code"] is None

    grant_operation(ctx.person, "annotation.view_available_requirements")
    detail = client.get(url).json()
    assert detail["requirement_id"] == ctx.requirement.pk
    assert detail["requirement_code"] == "REQ-2026-ALPHA"

    ctx.requirement.status = "DRAFT"
    ctx.requirement.save(update_fields=["status"])
    assert client.get(url).json()["requirement_code"] is None


def test_complete_application_page_reuses_eligible_approvers_and_keeps_view_dependency(ctx):
    configure(ctx, "GRANULAR")
    grant_operation(ctx.person, "annotation.submit_application", "self")
    granular_projects.reviewer(ctx, "approve_application")
    with CaptureQueriesContext(connection) as captured:
        first = applications(ctx.actor)
    assert first["items"][0]["can_submit"] is True
    baseline = len(captured)
    for number in range(4):
        ProjectInitiationRequest.objects.create(
            actor=ctx.actor,
            responsible_pm=ctx.person,
            requirement=ctx.requirement,
            idempotency_key=f"complete-{number}",
            status="EDITING",
            snapshot=ctx.application.snapshot,
        )
    with CaptureQueriesContext(connection) as captured:
        result = applications(ctx.actor)
    assert result["count"] == 5
    assert [row["can_submit"] for row in result["items"]] == [True] * 5
    assert len(captured) <= baseline + 2, (baseline, len(captured))
    print(f"complete applications GRANULAR: one={baseline}, five={len(captured)}")
    grant_operation(ctx.other_person, "annotation.view_application", "all", effect="deny")
    assert [row["can_submit"] for row in applications(ctx.actor)["items"]] == [False] * 5


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_direct_flags_ignore_policy_department_and_refresh_revocation(ctx, mode):
    configure(ctx, mode)
    granular_projects.reviewer(ctx, "approve_application")
    policy = ProjectAuthorizationPolicy.objects.get(pk=1)
    policy.department = ctx.person.organization
    policy.save(update_fields=["department"])
    if mode == "LEGACY":
        ctx.actor.user_permissions.add(Permission.objects.get(codename="direct_create_project"))
    else:
        grant_operation(ctx.person, "annotation.direct_create_project")
    row = applications(ctx.actor)["items"][0]
    assert (row["can_direct_initiate"], row["can_convert_to_direct"]) == (True, False)
    assert row == _application_result(ctx.application, ctx.actor)
    ctx.application.status = "SUBMITTED"
    ctx.application.save(update_fields=["status"])
    row = application_detail(ctx.actor, ctx.application.pk)
    assert (row["can_direct_initiate"], row["can_convert_to_direct"]) == (False, True)
    policy.department = ctx.other_person.organization
    policy.save(update_fields=["department"])
    row = application_detail(ctx.actor, ctx.application.pk)
    assert (row["can_direct_initiate"], row["can_convert_to_direct"]) == (False, True)
    grant_operation(ctx.person, "annotation.direct_create_project", "all", effect="deny")
    row = application_detail(ctx.actor, ctx.application.pk)
    assert (row["can_direct_initiate"], row["can_convert_to_direct"]) == (False, False)
