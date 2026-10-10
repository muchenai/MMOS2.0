"""Lifecycle commands require only their exact action and current project read."""

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import Client
from ninja.errors import HttpError
from tests.test_granular_settlement import facts

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import ProjectStatusHistory
from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity, PermissionScope

pytestmark = pytest.mark.django_db

CASES = [
    ("ESTABLISH", "establish_project", "QUOTING", "ESTABLISHED"),
    ("START", "start_project_execution", "ESTABLISHED", "OPERATING"),
    ("FINAL_REVIEW", "request_final_acceptance", "OPERATING", "ACCEPTING"),
    ("REOPEN", "reopen_project_execution", "ACCEPTING", "OPERATING"),
    ("SETTLE", "start_project_settlement", "ACCEPTING", "SETTLING"),
    ("CLOSE", "close_project", "SETTLING", "CLOSED"),
]


def setup_action(settings, action, status):
    ctx = create_settlement_context(settings)
    ctx.project.status = status
    ctx.project.save(update_fields=["status"])
    ctx.batch.is_final = True
    ctx.batch.status = "SUBMITTED" if action == "FINAL_REVIEW" else "ACCEPTED"
    ctx.batch.save(update_fields=["is_final", "status"])
    if action == "CLOSE":
        invoice, due, receipt, allocation = facts(ctx)
        ctx.batch.amount = "80.00"
        ctx.batch.save(update_fields=["amount"])
        receipt.amount = "80.00"
        receipt.save(update_fields=["amount"])
        allocation.amount = "80.00"
        allocation.save(update_fields=["amount"])
    return ctx


def payload(ctx, action, **changes):
    return {
        "version": ctx.project.version,
        "action": action,
        "reason": "阶段推进",
        "internal_approval_url": "https://example.com/internal",
        "customer_confirmation_url": "https://example.com/customer",
        "scope_complete": True,
        "archive_url": "https://example.com/archive",
    } | changes


@pytest.mark.parametrize("action,code,status,target", CASES)
@pytest.mark.parametrize("grant_scope", ["self", "all"])
def test_exact_action_needs_no_editor_finance_or_acceptance_read(
    settings, action, code, status, target, grant_scope
):
    ctx = setup_action(settings, action, status)
    if grant_scope == "all":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    grant_operation(ctx.person, "annotation." + code, grant_scope)
    detail = services.project_detail(ctx.actor, ctx.project.pk)
    assert detail["lifecycle_actions"] == [action]
    result = services.project_delivery_action(ctx.actor, ctx.project.pk, payload(ctx, action))
    ctx.project.refresh_from_db()
    assert ctx.project.status == target
    assert ctx.project.version == 2
    assert set(result) == {"project_id", "project_status", "project_version", "lifecycle_actions"}
    assert result["project_version"] == 2
    assert ProjectStatusHistory.objects.filter(project=ctx.project, to_status=target).count() == 1
    assert BusinessOperation.objects.filter(action="project.delivery").count() == 1


@pytest.mark.parametrize("action,code,status,target", CASES)
@pytest.mark.parametrize("denial", ["missing", "scope", "deny"])
def test_action_denial_is_atomic_even_with_old_direct_permissions(
    settings, action, code, status, target, denial
):
    ctx = setup_action(settings, action, status)
    ctx.actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=["change_project", "manage_all_projects", "view_settlement"],
        )
    )
    if denial == "scope":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
        grant_operation(ctx.person, "annotation." + code, "self")
    elif denial == "deny":
        grant_operation(ctx.person, "annotation." + code, "all")
        grant_operation(ctx.person, "annotation." + code, "self", effect="deny")
    # A stale version must not disclose business state to an unauthorized action.
    with pytest.raises(PermissionDenied):
        services.project_delivery_action(
            ctx.actor, ctx.project.pk, payload(ctx, action, version=999)
        )
    ctx.project.refresh_from_db()
    assert (ctx.project.status, ctx.project.version) == (status, 1)
    assert not ProjectStatusHistory.objects.exists()
    assert not BusinessOperation.objects.exists()


@pytest.mark.parametrize("action,code,status,target", CASES)
def test_authorized_action_keeps_original_state_and_version_guards(
    settings, action, code, status, target
):
    ctx = setup_action(settings, action, status)
    grant_operation(ctx.person, "annotation." + code, "self")
    with pytest.raises(HttpError) as stale:
        services.project_delivery_action(
            ctx.actor, ctx.project.pk, payload(ctx, action, version=999)
        )
    assert stale.value.status_code == 409
    ctx.project.status = "WAITING_TRIAL"
    ctx.project.save(update_fields=["status"])
    with pytest.raises(HttpError) as conflict:
        services.project_delivery_action(ctx.actor, ctx.project.pk, payload(ctx, action))
    assert conflict.value.status_code == 409
    assert not ProjectStatusHistory.objects.exists()
    assert not BusinessOperation.objects.exists()


@pytest.mark.parametrize(
    "action,code,status,change,want",
    [
        ("ESTABLISH", "establish_project", "QUOTING", {"internal_approval_url": ""}, 422),
        ("FINAL_REVIEW", "request_final_acceptance", "OPERATING", {"scope_complete": False}, 422),
        ("SETTLE", "start_project_settlement", "ACCEPTING", {}, 409),
        ("CLOSE", "close_project", "SETTLING", {"archive_url": ""}, 422),
    ],
)
def test_original_evidence_and_acceptance_conditions_remain(
    settings, action, code, status, change, want
):
    ctx = setup_action(settings, action, status)
    if action == "SETTLE":
        ctx.batch.status = "SUBMITTED"
        ctx.batch.save(update_fields=["status"])
    grant_operation(ctx.person, "annotation." + code, "self")
    with pytest.raises(HttpError) as failure:
        services.project_delivery_action(ctx.actor, ctx.project.pk, payload(ctx, action, **change))
    assert failure.value.status_code == want
    assert not BusinessOperation.objects.exists()


def test_close_checks_money_without_disclosing_it(settings):
    ctx = setup_action(settings, "CLOSE", "SETTLING")
    grant_operation(ctx.person, "annotation.close_project", "self")
    ctx.batch.amount = "123.45"
    ctx.batch.save(update_fields=["amount"])
    with pytest.raises(HttpError) as failure:
        services.project_delivery_action(ctx.actor, ctx.project.pk, payload(ctx, "CLOSE"))
    assert failure.value.status_code == 409
    assert "123.45" not in failure.value.message
    assert "80.00" not in failure.value.message
    assert not BusinessOperation.objects.exists()


def test_next_request_rechecks_current_actor_and_current_pm(settings):
    ctx = setup_action(settings, "START", "ESTABLISHED")
    grant_operation(ctx.person, "annotation.start_project_execution", "self")
    assert services.project_detail(ctx.actor, ctx.project.pk)["lifecycle_actions"] == ["START"]
    type(ctx.actor).objects.filter(pk=ctx.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.project_delivery_action(ctx.actor, ctx.project.pk, payload(ctx, "START"))
    assert not BusinessOperation.objects.exists()


@pytest.mark.parametrize("action,code,status,target", CASES)
def test_api_minimal_result_and_strict_flags(settings, action, code, status, target):
    ctx = setup_action(settings, action, status)
    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    grant_operation(ctx.person, "annotation." + code, "self")
    client = Client()
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    path = f"/api/v1/annotation-projects/projects/{ctx.project.pk}/delivery-action"
    forged = client.post(
        path, payload(ctx, action, lifecycle_actions=[action]), content_type="application/json"
    )
    assert forged.status_code == 422
    assert not BusinessOperation.objects.exists()
    response = client.post(path, payload(ctx, action), content_type="application/json")
    assert response.status_code == 200, response.content
    assert set(response.json()) == {
        "project_id",
        "project_status",
        "project_version",
        "lifecycle_actions",
    }
    assert response.json()["project_status"] == target


@pytest.mark.parametrize(
    "scope,deny,allowed", [("self", False, False), ("all", False, True), ("all", True, True)]
)
def test_unsaved_unowned_object_helper_scope_characterization(settings, scope, deny, allowed):
    from modules.annotation.use_cases.delivery import lifecycle_actions
    from modules.annotation.use_cases.settlement_access import operation_allowed

    ctx = setup_action(settings, "START", "ESTABLISHED")
    # V1's database constraint forbids this as a persisted non-legacy project.
    # Exercise the shared object decision on an unowned instance, without bypassing it.
    ctx.project.pm = None
    grant_operation(ctx.person, "annotation.start_project_execution", scope)
    if deny:
        grant_operation(ctx.person, "annotation.start_project_execution", "self", effect="deny")
    assert lifecycle_actions(ctx.actor, ctx.project) == (["START"] if allowed else [])
    assert (
        operation_allowed(ctx.actor, ctx.project, "annotation.start_project_execution") is allowed
    )


def test_lawful_persisted_legacy_unowned_project_is_excluded_from_public_lifecycle(settings):
    ctx = setup_action(settings, "START", "ESTABLISHED")
    ctx.project.pm = None
    ctx.project.is_legacy = True
    ctx.project.save(update_fields=["pm", "is_legacy"])
    grant_operation(ctx.person, "annotation.start_project_execution", "all")
    with pytest.raises(Http404):
        services.project_detail(ctx.actor, ctx.project.pk)
    with pytest.raises(Http404):
        services.project_delivery_action(ctx.actor, ctx.project.pk, payload(ctx, "START"))
    assert services.projects(ctx.actor)["count"] == 0
    ctx.project.refresh_from_db()
    assert (ctx.project.status, ctx.project.version) == ("ESTABLISHED", 1)
    assert not BusinessOperation.objects.exists()


def test_pm_change_and_revoked_action_take_effect_on_next_request(settings):
    ctx = setup_action(settings, "START", "ESTABLISHED")
    grant = grant_operation(ctx.person, "annotation.start_project_execution", "self")
    assert services.project_detail(ctx.actor, ctx.project.pk)["lifecycle_actions"] == ["START"]
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    with pytest.raises(PermissionDenied):
        services.project_delivery_action(ctx.actor, ctx.project.pk, payload(ctx, "START"))
    ctx.project.pm = ctx.person
    ctx.project.save(update_fields=["pm"])
    PermissionScope.objects.filter(pk=grant.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.project_delivery_action(ctx.actor, ctx.project.pk, payload(ctx, "START"))
    assert not BusinessOperation.objects.exists()
