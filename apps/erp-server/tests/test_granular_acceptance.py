"""Real-service acceptance authorization, projections and atomic rejection effects."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import ProjectStatusHistory
from modules.annotation.models.acceptance import AcceptanceBatch, AcceptanceEvent
from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity, PermissionScope

pytestmark = pytest.mark.django_db


def facts(ctx):
    """A refused command must preserve records, versions, history and audit."""
    return (
        list(AcceptanceBatch.objects.values()),
        list(type(ctx.project).objects.values()),
        list(AcceptanceEvent.objects.values()),
        list(ProjectStatusHistory.objects.values()),
        list(BusinessOperation.objects.values()),
    )


def invoke(ctx, code):
    payload = {"version": ctx.batch.version}
    if code == "edit_acceptance":
        return services.acceptance_update(
            ctx.actor,
            ctx.batch.pk,
            payload | {"title": "更正", "delivery_scope": "范围", "amount": "99.00"},
        )
    if code == "submit_acceptance":
        return services.acceptance_submit(ctx.actor, ctx.batch.pk, payload)
    if code in {"approve_acceptance", "return_acceptance"}:
        return services.acceptance_review(
            ctx.actor,
            ctx.batch.pk,
            payload
            | {
                "approve": code == "approve_acceptance",
                "reason": "需要整改",
                "tax_basis": "EXCLUSIVE",
            },
        )
    if code in {"confirm_acceptance", "return_customer_acceptance"}:
        return services.acceptance_confirm(
            ctx.actor,
            ctx.batch.pk,
            payload
            | {
                "accepted": code == "confirm_acceptance",
                "reason": "客户整改",
                "evidence_url": "https://example.com/evidence",
                "confirmed_on": timezone.localdate().isoformat(),
            },
        )
    return services.acceptance_void(ctx.actor, ctx.batch.pk, payload | {"reason": "撤销"})


WRITES = (
    ("edit_acceptance", "DRAFT", "DRAFT"),
    ("submit_acceptance", "DRAFT", "SUBMITTED"),
    ("approve_acceptance", "SUBMITTED", "INTERNAL_APPROVED"),
    ("return_acceptance", "SUBMITTED", "NEEDS_CHANGES"),
    ("confirm_acceptance", "INTERNAL_APPROVED", "ACCEPTED"),
    ("return_customer_acceptance", "INTERNAL_APPROVED", "NEEDS_CHANGES"),
    ("void_acceptance", "DRAFT", "VOIDED"),
)


@pytest.mark.parametrize("code,status,want", WRITES)
@pytest.mark.parametrize("authorization", ["missing", "allowed", "denied", "other", "no_view"])
def test_each_write_needs_its_own_current_operation_and_read_scope(
    settings, code, status, want, authorization
):
    ctx = create_settlement_context(settings)
    ctx.batch.status = status
    ctx.batch.save(update_fields=["status"])
    if authorization != "no_view":
        grant_operation(ctx.person, "annotation.view_acceptance")
    if authorization != "missing":
        grant_operation(ctx.person, "annotation." + code, "self")
    if authorization == "denied":
        grant_operation(ctx.person, "annotation." + code, "self", effect="deny")
    if authorization == "other":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    before = facts(ctx)
    if authorization == "allowed":
        result = invoke(ctx, code)
        assert result["status"] == want
        assert result["version"] == 2
        expected_events = 2 if code == "approve_acceptance" else 1
        assert (
            AcceptanceEvent.objects.count() == BusinessOperation.objects.count() == expected_events
        )
    else:
        # Invisible batch is 404; visible batch with missing action is 403.
        with pytest.raises(Http404 if authorization == "no_view" else PermissionDenied):
            invoke(ctx, code)
        assert facts(ctx) == before


@pytest.mark.parametrize("customer", [False, True])
@pytest.mark.parametrize("allowed_choice", [False, True])
def test_opposite_review_choice_cannot_use_union_flag(settings, customer, allowed_choice):
    ctx = create_settlement_context(settings)
    ctx.batch.status = "INTERNAL_APPROVED" if customer else "SUBMITTED"
    ctx.batch.save(update_fields=["status"])
    grant_operation(ctx.person, "annotation.view_acceptance")
    allowed = (
        ("confirm_acceptance" if allowed_choice else "return_customer_acceptance")
        if customer
        else ("approve_acceptance" if allowed_choice else "return_acceptance")
    )
    refused = (
        ("return_customer_acceptance" if allowed_choice else "confirm_acceptance")
        if customer
        else ("return_acceptance" if allowed_choice else "approve_acceptance")
    )
    grant_operation(ctx.person, "annotation." + allowed)
    row = services.acceptance_detail(ctx.actor, ctx.batch.pk)
    if customer:
        assert row["can_confirm"] is allowed_choice
        assert row["can_customer_return"] is not allowed_choice
    else:
        assert row["can_review"] is True
        assert row["can_approve"] is allowed_choice
        assert row["can_return"] is not allowed_choice
    before = facts(ctx)
    with pytest.raises(PermissionDenied):
        invoke(ctx, refused)
    assert facts(ctx) == before
    assert invoke(ctx, allowed)["version"] == 2


@pytest.mark.parametrize(
    "code,status",
    [("return_acceptance", "SUBMITTED"), ("return_customer_acceptance", "INTERNAL_APPROVED")],
)
def test_final_rejection_reopens_only_after_authorized_rejection_without_reopen_grant(
    settings, code, status
):
    ctx = create_settlement_context(settings)
    ctx.project.status = "ACCEPTING"
    ctx.project.save(update_fields=["status"])
    ctx.batch.status = status
    ctx.batch.is_final = True
    ctx.batch.save(update_fields=["status", "is_final"])
    grant_operation(ctx.person, "annotation.view_acceptance")
    before = facts(ctx)
    with pytest.raises(PermissionDenied):
        invoke(ctx, code)
    assert facts(ctx) == before
    grant_operation(ctx.person, "annotation." + code)
    row = invoke(ctx, code)
    ctx.project.refresh_from_db()
    assert (row["status"], row["project_status"], ctx.project.version) == (
        "NEEDS_CHANGES",
        "OPERATING",
        2,
    )
    assert ProjectStatusHistory.objects.get(project=ctx.project).to_status == "OPERATING"
    assert AcceptanceEvent.objects.count() == 1
    assert BusinessOperation.objects.count() == 2


def test_history_requires_both_acceptance_read_and_independent_history_grant(settings):
    ctx = create_settlement_context(settings)
    AcceptanceEvent.objects.create(
        batch=ctx.batch,
        action="REJECT",
        reason="合成私有原因",
        before={"secret": "合成私有快照"},
        after={},
        recorded_by=ctx.actor,
    )
    grant_operation(ctx.person, "annotation.view_acceptance")
    detail = services.acceptance_detail(ctx.actor, ctx.batch.pk)
    listing = services.acceptance_list(ctx.actor)["items"][0]
    for row in (detail, listing):
        assert row["revisions"] == []
        assert row["can_view_history"] is False
    history = grant_operation(ctx.person, "annotation.view_acceptance_history", "self")
    row = services.acceptance_detail(ctx.actor, ctx.batch.pk)
    assert row["can_view_history"] is True
    assert row["revisions"][0]["reason"] == "合成私有原因"
    assert row["revisions"][0]["before"] == {"secret": "合成私有快照"}
    history.is_active = False
    history.save(update_fields=["is_active"])
    assert services.acceptance_detail(ctx.actor, ctx.batch.pk)["revisions"] == []
    PermissionScope.objects.filter(permission__codename="view_acceptance").delete()
    grant_operation(ctx.person, "annotation.view_acceptance_history")
    with pytest.raises(PermissionDenied):
        services.acceptance_list(ctx.actor)
    with pytest.raises(Http404):
        services.acceptance_detail(ctx.actor, ctx.batch.pk)


def test_create_needs_no_acceptance_read_and_does_not_open_subsequent_reads(settings):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.create_acceptance", "self")
    row = services.acceptance_create(
        ctx.actor,
        {
            "project_id": ctx.project.pk,
            "title": "第二期",
            "delivery_scope": "范围",
            "amount": "10.00",
        },
    )
    assert (row["sequence"], row["title"], row["version"]) == (2, "第二期", 1)
    assert row["revisions"] == []
    assert row["can_view_history"] is False
    assert row["can_edit"] is row["can_submit"] is False
    with pytest.raises(PermissionDenied):
        services.acceptance_list(ctx.actor)
    with pytest.raises(Http404):
        services.acceptance_detail(ctx.actor, row["acceptance_id"])


@pytest.mark.parametrize("authorization", ["missing", "denied", "other", "no_project"])
def test_create_refusal_does_not_allocate_sequence_or_write_history(settings, authorization):
    ctx = create_settlement_context(settings)
    if authorization != "missing":
        grant_operation(ctx.person, "annotation.create_acceptance", "self")
    if authorization == "denied":
        grant_operation(ctx.person, "annotation.create_acceptance", effect="deny")
    if authorization == "other":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    if authorization == "no_project":
        PermissionScope.objects.filter(permission__codename="view_project").delete()
    before = facts(ctx)
    with pytest.raises(PermissionDenied):
        services.acceptance_create(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "title": "第二期",
                "delivery_scope": "范围",
                "amount": "10.00",
            },
        )
    assert facts(ctx) == before


def test_scope_intersection_filters_search_count_and_details_before_pagination(settings):
    ctx = create_settlement_context(settings)
    other_project = type(ctx.project).objects.create(
        project_code="P-hidden",
        project_name="隐藏项目",
        customer=ctx.project.customer,
        requirement=ctx.project.requirement,
        pm=ctx.other_person,
        status="OPERATING",
        is_legacy=False,
    )
    other_batch = AcceptanceBatch.objects.create(
        project=other_project,
        sequence=1,
        title="隐藏批次",
        delivery_scope="范围",
        amount="50.00",
        recorded_by=ctx.other,
    )
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    assert services.acceptance_list(ctx.actor, limit=1)["count"] == 1
    assert services.acceptance_list(ctx.actor, search="隐藏项目")["count"] == 0
    with pytest.raises(Http404):
        services.acceptance_detail(ctx.actor, other_batch.pk)
    grant_operation(ctx.person, "annotation.view_acceptance", "all")
    grant_operation(ctx.person, "annotation.view_acceptance", "self", effect="deny")
    rows = services.acceptance_list(ctx.actor)
    assert rows["count"] == 1
    assert rows["items"][0]["acceptance_id"] == other_batch.pk
    with pytest.raises(Http404):
        services.acceptance_detail(ctx.actor, ctx.batch.pk)


@pytest.mark.parametrize(
    "mutation",
    ["revoke", "expire", "actor_disabled", "person_disabled", "reassigned", "view_revoke"],
)
def test_next_request_rechecks_write_capability_after_authorization_change(settings, mutation):
    ctx = create_settlement_context(settings)
    read = grant_operation(ctx.person, "annotation.view_acceptance")
    write = grant_operation(ctx.person, "annotation.submit_acceptance", "self")
    assert services.acceptance_detail(ctx.actor, ctx.batch.pk)["can_submit"] is True
    if mutation == "revoke":
        write.is_active = False
        write.save(update_fields=["is_active"])
    elif mutation == "expire":
        write.valid_until = timezone.now() - timedelta(seconds=1)
        write.save(update_fields=["valid_until"])
    elif mutation == "actor_disabled":
        type(ctx.actor).objects.filter(pk=ctx.actor.pk).update(is_active=False)
    elif mutation == "person_disabled":
        type(ctx.person).objects.filter(pk=ctx.person.pk).update(status="INACTIVE")
    elif mutation == "reassigned":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    else:
        read.is_active = False
        read.save(update_fields=["is_active"])
    before = facts(ctx)
    with pytest.raises(
        Http404 if mutation in {"view_revoke", "person_disabled"} else PermissionDenied
    ):
        invoke(ctx, "submit_acceptance")
    assert facts(ctx) == before
    if mutation in {"revoke", "expire", "reassigned"}:
        assert services.acceptance_detail(ctx.actor, ctx.batch.pk)["can_submit"] is False


def test_legacy_group_and_direct_project_permissions_do_not_bypass_granular_deny(settings):
    from django.contrib.auth.models import Group

    ctx = create_settlement_context(settings)
    permissions = Permission.objects.filter(
        content_type__app_label="annotation", codename__in=["change_project", "manage_all_projects"]
    )
    ctx.actor.user_permissions.add(*permissions)
    group = Group.objects.create(name="legacy-manager")
    group.permissions.add(*permissions)
    ctx.actor.groups.add(group)
    grant_operation(ctx.person, "annotation.view_acceptance")
    grant_operation(ctx.person, "annotation.submit_acceptance")
    grant_operation(ctx.person, "annotation.submit_acceptance", effect="deny")
    before = facts(ctx)
    with pytest.raises(PermissionDenied):
        invoke(ctx, "submit_acceptance")
    assert facts(ctx) == before


def test_output_capability_flags_are_not_accepted_by_input_dto(settings):
    ctx = create_settlement_context(settings)
    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    grant_operation(ctx.person, "annotation.view_acceptance")
    grant_operation(ctx.person, "annotation.submit_acceptance")
    client = Client()
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    before = facts(ctx)
    response = client.post(
        f"/api/v1/annotation-projects/acceptances/{ctx.batch.pk}/submit",
        {"version": 1, "can_approve": True},
        content_type="application/json",
    )
    assert response.status_code == 422
    assert facts(ctx) == before


@pytest.mark.parametrize("status", ["QUOTING", "CLOSED"])
def test_granular_permission_cannot_override_project_business_state(settings, status):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.view_acceptance")
    grant_operation(ctx.person, "annotation.submit_acceptance")
    ctx.project.status = status
    ctx.project.save(update_fields=["status"])
    assert services.acceptance_detail(ctx.actor, ctx.batch.pk)["can_submit"] is False
    before = facts(ctx)
    with pytest.raises(HttpError) as error:
        invoke(ctx, "submit_acceptance")
    assert error.value.status_code == 409
    assert facts(ctx) == before


@pytest.mark.parametrize("authorization", ["missing", "allowed", "denied", "other"])
@pytest.mark.parametrize("history", [False, True])
def test_read_and_history_operations_keep_independent_owner_intersections(
    settings, authorization, history
):
    ctx = create_settlement_context(settings)
    AcceptanceEvent.objects.create(
        batch=ctx.batch,
        action="UPDATE",
        reason="合成敏感历史",
        before={},
        after={},
        recorded_by=ctx.actor,
    )
    code = "view_acceptance_history" if history else "view_acceptance"
    if history:
        grant_operation(ctx.person, "annotation.view_acceptance")
    if authorization != "missing":
        grant_operation(ctx.person, "annotation." + code, "self")
    if authorization == "denied":
        grant_operation(ctx.person, "annotation." + code, "self", effect="deny")
    if authorization == "other":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    if history:
        row = services.acceptance_detail(ctx.actor, ctx.batch.pk)
        assert row["can_view_history"] is (authorization == "allowed")
        assert [event["reason"] for event in row["revisions"]] == (
            ["合成敏感历史"] if authorization == "allowed" else []
        )
    elif authorization == "allowed":
        assert services.acceptance_list(ctx.actor)["count"] == 1
        assert services.acceptance_detail(ctx.actor, ctx.batch.pk)["acceptance_id"] == ctx.batch.pk
    else:
        if authorization == "other":
            assert services.acceptance_list(ctx.actor)["count"] == 0
        else:
            with pytest.raises(PermissionDenied):
                services.acceptance_list(ctx.actor)
        with pytest.raises(Http404):
            services.acceptance_detail(ctx.actor, ctx.batch.pk)


@pytest.mark.parametrize(
    "code,legacy",
    [
        ("view_acceptance", ("view_project",)),
        ("view_acceptance_history", ("view_project",)),
        ("create_acceptance", ("view_project", "change_project")),
        ("edit_acceptance", ("view_project", "change_project")),
        ("submit_acceptance", ("view_project", "change_project")),
        ("void_acceptance", ("view_project", "change_project")),
        ("approve_acceptance", ("view_project", "change_project", "manage_all_projects")),
        ("return_acceptance", ("view_project", "change_project", "manage_all_projects")),
        ("confirm_acceptance", ("view_project", "change_project", "manage_all_projects")),
        ("return_customer_acceptance", ("view_project", "change_project", "manage_all_projects")),
        ("view_settlement_summary", ("view_project", "view_settlement")),
        ("view_settlement_invoice", ("view_project", "view_settlement")),
        ("view_settlement_receipt", ("view_project", "view_settlement")),
        ("view_settlement_receivable", ("view_project", "view_settlement")),
        ("create_settlement_invoice", ("view_project", "view_settlement", "manage_settlement")),
        ("reverse_settlement_invoice", ("view_project", "view_settlement", "manage_settlement")),
        ("create_settlement_receipt", ("view_project", "view_settlement", "record_receipt")),
        ("allocate_settlement_receipt", ("view_project", "view_settlement", "record_receipt")),
        ("reverse_settlement_receipt", ("view_project", "view_settlement", "record_receipt")),
        ("reverse_settlement_allocation", ("view_project", "view_settlement", "record_receipt")),
        ("start_project_execution", ("view_project", "change_project")),
        ("request_final_acceptance", ("view_project", "change_project")),
        ("reopen_project_execution", ("view_project", "change_project")),
        ("establish_project", ("view_project", "change_project", "manage_all_projects")),
        ("start_project_settlement", ("view_project", "change_project", "manage_all_projects")),
        ("close_project", ("view_project", "change_project", "manage_all_projects")),
    ],
)
def test_legacy_adapter_uses_actual_permission_combination_and_scope(settings, code, legacy):
    from modules.annotation.use_cases.settlement_access import operation_allowed, operation_rows
    from modules.iam.models import BusinessPermissionCutover

    ctx = create_settlement_context(settings)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    for key in legacy:
        if key != "view_project":
            grant_operation(ctx.person, "annotation." + key)
    if code in {"approve_acceptance", "return_acceptance"}:
        # 44107a86 (11-12): legacy acceptance review also needs a current PMO reviewer;
        # project management grants alone no longer qualify.
        assert operation_allowed(ctx.actor, ctx.project, "annotation." + code) is False
        make_pmo_reviewer(ctx.person)
    assert operation_allowed(ctx.actor, ctx.project, "annotation." + code) is True
    assert list(
        operation_rows(
            ctx.actor, AcceptanceBatch.objects.all(), "annotation." + code, "project__pm_id"
        )
    ) == [ctx.batch]
    # Explicit read denial remains authoritative even when old management grants view.
    grant_operation(ctx.person, "annotation.view_project", "self", effect="deny")
    assert operation_allowed(ctx.actor, ctx.project, "annotation." + code) is False
    assert (
        operation_rows(
            ctx.actor, AcceptanceBatch.objects.all(), "annotation." + code, "project__pm_id"
        ).count()
        == 0
    )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_adapter_refuses_unknown_codes_even_for_active_superuser(settings, mode):
    from modules.annotation.use_cases.settlement_access import (
        legacy_operation_allowed,
        operation_allowed,
        operation_rows,
        require_operation,
    )
    from modules.iam.models import BusinessPermissionCutover

    ctx = create_settlement_context(settings)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    assert operation_allowed(ctx.actor, ctx.project, "annotation.unknown") is False
    with pytest.raises(PermissionDenied):
        require_operation(ctx.actor, ctx.project, "annotation.unknown")
    with pytest.raises(PermissionDenied):
        operation_rows(
            ctx.actor, AcceptanceBatch.objects.all(), "annotation.unknown", "project__pm_id"
        )
    if mode == "GRANULAR":
        assert (
            legacy_operation_allowed(ctx.actor, ctx.project, "annotation.view_acceptance") is False
        )


@pytest.mark.parametrize("entry", ["service", "api"])
@pytest.mark.parametrize("read_case", ["missing", "other", "denied"])
def test_invisible_write_target_and_nonexistent_id_have_same_not_found_response(
    settings, entry, read_case
):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.submit_acceptance")
    if read_case != "missing":
        grant_operation(ctx.person, "annotation.view_acceptance", "self")
    if read_case == "other":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    elif read_case == "denied":
        grant_operation(ctx.person, "annotation.view_acceptance", "self", effect="deny")
    before = facts(ctx)
    if entry == "service":
        for target in (ctx.batch.pk, 999999999):
            with pytest.raises(Http404):
                services.acceptance_submit(ctx.actor, target, {"version": 1})
    else:
        settings.FEISHU_SSO_ENABLED = True
        settings.SESSION_COOKIE_SECURE = False
        client = Client()
        client.force_login(ctx.actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
        session["iam_auth_version"] = ctx.actor.auth_version
        session.save()
        replies = [
            client.post(
                f"/api/v1/annotation-projects/acceptances/{target}/submit",
                {"version": 1},
                content_type="application/json",
            )
            for target in (ctx.batch.pk, 999999999)
        ]
        assert [reply.status_code for reply in replies] == [404, 404]
        assert replies[0].json() == replies[1].json()
    assert facts(ctx) == before


def api_command(client, target, code):
    path = f"/api/v1/annotation-projects/acceptances/{target}"
    payload = {"version": 1}
    if code == "edit_acceptance":
        return client.patch(
            path,
            payload | {"title": "更正", "delivery_scope": "范围", "amount": "99.00"},
            content_type="application/json",
        )
    if code == "submit_acceptance":
        action = "submit"
    elif code in {"approve_acceptance", "return_acceptance"}:
        action = "review"
        payload |= {"approve": code == "approve_acceptance", "reason": "整改"}
    elif code in {"confirm_acceptance", "return_customer_acceptance"}:
        action = "confirm"
        payload |= {
            "accepted": code == "confirm_acceptance",
            "reason": "客户整改",
            "evidence_url": "https://example.com/evidence",
            "confirmed_on": timezone.localdate().isoformat(),
        }
    else:
        action = "void"
        payload |= {"reason": "撤销"}
    return client.post(path + "/" + action, payload, content_type="application/json")


@pytest.mark.parametrize("code,status,want", WRITES)
@pytest.mark.parametrize("loss", ["removed", "revoked", "denied", "other"])
@pytest.mark.parametrize("entry", ["service", "api"])
def test_project_read_loss_hides_existing_and_missing_targets_for_each_write(
    settings, code, status, want, loss, entry
):
    ctx = create_settlement_context(settings)
    ctx.batch.status = status
    ctx.batch.save(update_fields=["status"])
    grant_operation(ctx.person, "annotation.view_acceptance")
    grant_operation(ctx.person, "annotation." + code)
    read = PermissionScope.objects.get(person=ctx.person, permission__codename="view_project")
    if loss == "removed":
        read.delete()
    elif loss == "revoked":
        read.is_active = False
        read.save(update_fields=["is_active"])
    elif loss == "denied":
        grant_operation(ctx.person, "annotation.view_project", effect="deny")
    else:
        read.scope = "self"
        read.save(update_fields=["scope"])
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    before = facts(ctx)
    if entry == "service":
        errors = []
        for target in (ctx.batch.pk, 999999999):
            ctx.batch.pk = target
            with pytest.raises(Http404) as error:
                invoke(ctx, code)
            errors.append(str(error.value))
        assert errors[0] == errors[1]
    else:
        settings.FEISHU_SSO_ENABLED = True
        settings.SESSION_COOKIE_SECURE = False
        client = Client()
        client.force_login(ctx.actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
        session["iam_auth_version"] = ctx.actor.auth_version
        session.save()
        replies = [api_command(client, target, code) for target in (ctx.batch.pk, 999999999)]
        assert [reply.status_code for reply in replies] == [404, 404]
        assert replies[0].json() == replies[1].json()
    assert facts(ctx) == before


def unowned_context(settings):
    ctx = create_settlement_context(settings)
    ctx.project.pm = None
    ctx.project.is_legacy = True
    ctx.project.save(update_fields=["pm", "is_legacy"])
    grant_operation(ctx.person, "annotation.view_acceptance")
    return ctx


def select_owned_peer(ctx, scope, status="DRAFT"):
    """A legal nonlegacy object demonstrates the same grant's positive behavior."""
    ctx.project = type(ctx.project).objects.create(
        project_code="P-owned-peer",
        project_name="当前项目",
        customer=ctx.project.customer,
        requirement=ctx.project.requirement,
        pm=ctx.other_person if scope == "all_except_self" else ctx.person,
        status="OPERATING",
        is_legacy=False,
    )
    ctx.batch = AcceptanceBatch.objects.create(
        project=ctx.project,
        sequence=1,
        title="当前批次",
        delivery_scope="范围",
        amount="100.00",
        recorded_by=ctx.actor,
        status=status,
    )


def test_nonlegacy_project_requires_current_pm_at_database_boundary(settings):
    ctx = create_settlement_context(settings)
    before = facts(ctx)
    with pytest.raises(IntegrityError, match="project_v1_required_links"), transaction.atomic():
        type(ctx.project).objects.filter(pk=ctx.project.pk).update(pm=None)
    assert facts(ctx) == before


def grant_test_scope(person, code, scope):
    # all_except_self is a computed scope, never a configurable input.
    grant_operation(person, "annotation." + code, "all" if scope == "all_except_self" else scope)
    if scope == "all_except_self":
        grant_operation(person, "annotation." + code, "self", effect="deny")


@pytest.mark.parametrize("code,status,want", WRITES)
@pytest.mark.parametrize(
    "scope,allowed", [("self", False), ("all", True), ("all_except_self", True)]
)
def test_unowned_project_write_requires_object_scope_not_ownerless_capability(
    settings, code, status, want, scope, allowed
):
    from modules.annotation.use_cases.acceptances import _result
    from modules.annotation.use_cases.settlement_access import operation_allowed, operation_rows
    from modules.iam.services import business_has_permission

    ctx = unowned_context(settings)
    ctx.batch.status = status
    ctx.batch.save(update_fields=["status"])
    grant_test_scope(ctx.person, code, scope)
    # IAM's ownerless functional-capability API intentionally stays unchanged.
    assert business_has_permission(ctx.actor, "annotation." + code) is True
    before = facts(ctx)
    flag = {
        "edit_acceptance": "can_edit",
        "submit_acceptance": "can_submit",
        "approve_acceptance": "can_approve",
        "return_acceptance": "can_return",
        "confirm_acceptance": "can_confirm",
        "return_customer_acceptance": "can_customer_return",
        "void_acceptance": "can_void",
    }[code]
    assert operation_allowed(ctx.actor, ctx.project, "annotation." + code) is allowed
    assert (
        operation_rows(
            ctx.actor,
            AcceptanceBatch.objects.filter(pk=ctx.batch.pk),
            "annotation." + code,
            "project__pm_id",
        ).exists()
        is allowed
    )
    assert _result(ctx.actor, ctx.batch)[flag] is False  # Legacy domain state stays inoperable.
    with pytest.raises(Http404):
        invoke(ctx, code)
    assert facts(ctx) == before
    select_owned_peer(ctx, scope, status)
    assert services.acceptance_detail(ctx.actor, ctx.batch.pk)[flag] is True
    result = invoke(ctx, code)
    assert (result["status"], result["version"]) == (want, 2)
    if code == "approve_acceptance":
        assert list(AcceptanceEvent.objects.values_list("action", flat=True)) == [
            "TAX_CONFIRM",
            "APPROVE",
        ]
    expected_events = 2 if code == "approve_acceptance" else 1
    assert AcceptanceEvent.objects.count() == BusinessOperation.objects.count() == expected_events


@pytest.mark.parametrize(
    "scope,allowed", [("self", False), ("all", True), ("all_except_self", True)]
)
def test_unowned_project_create_does_not_treat_self_grant_as_object_authority(
    settings, scope, allowed
):
    from modules.annotation.use_cases.settlement_access import operation_allowed, operation_rows

    ctx = unowned_context(settings)
    grant_test_scope(ctx.person, "create_acceptance", scope)
    before = facts(ctx)
    data = {
        "project_id": ctx.project.pk,
        "title": "第二期",
        "delivery_scope": "范围",
        "amount": "10.00",
    }
    assert operation_allowed(ctx.actor, ctx.project, "annotation.create_acceptance") is allowed
    assert (
        operation_rows(
            ctx.actor,
            type(ctx.project).objects.filter(pk=ctx.project.pk),
            "annotation.create_acceptance",
            "pm_id",
        ).exists()
        is allowed
    )
    with pytest.raises(Http404):
        services.acceptance_create(ctx.actor, data)
    assert facts(ctx) == before
    select_owned_peer(ctx, scope)
    result = services.acceptance_create(ctx.actor, data | {"project_id": ctx.project.pk})
    assert (result["sequence"], result["version"]) == (2, 1)
    assert result["revisions"] == []
    assert AcceptanceEvent.objects.count() == BusinessOperation.objects.count() == 1


@pytest.mark.parametrize(
    "scope,allowed", [("self", False), ("all", True), ("all_except_self", True)]
)
def test_unowned_project_history_flag_and_private_revisions_follow_object_scope(
    settings, scope, allowed
):
    from modules.annotation.use_cases.acceptances import _result
    from modules.annotation.use_cases.settlement_access import operation_allowed, operation_rows

    ctx = unowned_context(settings)
    AcceptanceEvent.objects.create(
        batch=ctx.batch,
        action="REJECT",
        reason="无PM项目合成私有原因",
        before={"secret": "私有快照"},
        after={},
        recorded_by=ctx.actor,
    )
    grant_test_scope(ctx.person, "view_acceptance_history", scope)
    before = facts(ctx)
    row = _result(ctx.actor, ctx.batch)
    assert [event["reason"] for event in row["revisions"]] == (
        ["无PM项目合成私有原因"] if allowed else []
    )
    assert row["can_view_history"] is allowed
    assert (
        operation_allowed(ctx.actor, ctx.project, "annotation.view_acceptance_history") is allowed
    )
    assert (
        operation_rows(
            ctx.actor,
            AcceptanceBatch.objects.filter(pk=ctx.batch.pk),
            "annotation.view_acceptance_history",
            "project__pm_id",
        ).exists()
        is allowed
    )
    if allowed:
        assert row["revisions"][0]["before"] == {"secret": "私有快照"}
    with pytest.raises(Http404):
        services.acceptance_detail(ctx.actor, ctx.batch.pk)
    assert services.acceptance_list(ctx.actor)["count"] == 0
    assert facts(ctx) == before
    select_owned_peer(ctx, scope)
    AcceptanceEvent.objects.create(
        batch=ctx.batch,
        action="UPDATE",
        reason="合法当前项目历史",
        before={},
        after={},
        recorded_by=ctx.actor,
    )
    before = facts(ctx)
    for row in (
        services.acceptance_detail(ctx.actor, ctx.batch.pk),
        services.acceptance_list(ctx.actor)["items"][0],
    ):
        assert row["can_view_history"] is True
        assert [event["reason"] for event in row["revisions"]] == ["合法当前项目历史"]
    assert facts(ctx) == before


# Kept at the end so line references in docs/permissions/2026-11-13-phase1/catalog.json hold.
def make_pmo_reviewer(person):
    """Bind the person's department to the PMO policy role, as a real PMO reviewer.

    Only the reviewer binding is kept: the role's own grants are removed, so the
    parametrized legacy permission combination still decides the operation.
    """
    from django.contrib.auth.models import Group

    from granular_helpers import attach_company_fixture
    from modules.iam.models import PermissionScope, RoleProfile, User
    from modules.iam.services import initialize_pmo_policy

    # Reviewer bindings only match a company-qualified current assignment.
    attach_company_fixture(person)
    role = RoleProfile.objects.create(group=Group.objects.create(name="验收审核PMO"))
    admin = User.objects.create(username="acceptance-review-admin", is_superuser=True)
    initialize_pmo_policy(department_id=person.organization_id, role_id=role.pk, actor=admin)
    role.permissions.clear()
    PermissionScope.objects.filter(binding__role=role).delete()


@pytest.mark.parametrize("code", ["approve_acceptance", "return_acceptance"])
def test_legacy_review_rows_need_a_pmo_reviewer(settings, code):
    """Review candidate rows follow the same reviewer rule as operation_allowed."""
    from modules.annotation.use_cases.project_read_authorization import ProjectReadAuthorization
    from modules.annotation.use_cases.settlement_access import operation_rows
    from modules.iam.models import BusinessPermissionCutover

    ctx = create_settlement_context(settings)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    for key in ("change_project", "manage_all_projects"):
        grant_operation(ctx.person, "annotation." + key)

    def rows(permission_code):
        batches = AcceptanceBatch.objects.all()
        snapshot = ProjectReadAuthorization(ctx.actor)
        return (
            list(operation_rows(ctx.actor, batches, permission_code, "project__pm_id")),
            list(
                operation_rows(
                    ctx.actor, batches, permission_code, "project__pm_id", authorization=snapshot
                )
            ),
        )

    # Management grants alone still confirm, but leave nothing to review.
    assert rows("annotation.confirm_acceptance") == ([ctx.batch], [ctx.batch])
    assert rows("annotation." + code) == ([], [])
    make_pmo_reviewer(ctx.person)
    assert rows("annotation." + code) == ([ctx.batch], [ctx.batch])


def test_legacy_group_candidates_need_a_pmo_reviewer(settings):
    """The group candidate service lists nothing to review for a non-reviewer."""
    from modules.iam.models import BusinessPermissionCutover

    ctx = create_settlement_context(settings)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    for key in ("change_project", "manage_all_projects"):
        grant_operation(ctx.person, "annotation." + key)
    type(ctx.project).objects.filter(pk=ctx.project.pk).update(flow_revision=7)
    AcceptanceBatch.objects.filter(pk=ctx.batch.pk).update(
        workflow_version=2, status="SUBMITTED", submitted_by=ctx.other
    )

    def candidates():
        result = services.acceptance_group_candidates(ctx.actor)
        return result["count"], [row["acceptance_id"] for row in result["items"]]

    assert candidates() == (0, [])
    make_pmo_reviewer(ctx.person)
    assert candidates() == (1, [ctx.batch.pk])
