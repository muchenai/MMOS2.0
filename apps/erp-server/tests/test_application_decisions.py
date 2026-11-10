"""Review qualification agrees with real review paths without promising a write."""

from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from ninja.errors import HttpError
from tests import test_granular_project_operations as granular
from tests import test_project_approval_routing as routing
from tests.granular_helpers import grant_operation

from modules.annotation import services
from modules.annotation.use_cases import applications
from modules.annotation.use_cases.project_read_authorization import ProjectReadAuthorization
from modules.approval import services as approvals
from modules.iam.models import LoginGrant, PermissionScope

pytestmark = pytest.mark.django_db
ctx = granular.ctx
routing_case = routing.routing_case


def decision(actor, application, operation, **kwargs):
    decide = getattr(applications, "application_review_decision", None)
    assert callable(decide), "structured application review qualification is missing"
    return decide(actor, application, operation, **kwargs)


@pytest.mark.parametrize(
    "actions,expected",
    [
        (("approve_application",), (True, False)),
        (("return_application",), (False, True)),
        (("approve_application", "return_application"), (True, True)),
        ((), (False, False)),
    ],
)
def test_review_actions_remain_independent_and_match_buttons(ctx, actions, expected):
    granular.reviewer(ctx, *actions)
    granular.submitted(ctx)
    detail = services.application_detail(ctx.other, ctx.application.pk)
    for operation, allowed, flag in zip(
        ("approve_application", "return_application"),
        expected,
        ("can_approve", "can_return"),
        strict=True,
    ):
        result = decision(ctx.other, ctx.application, operation)
        assert result.allowed is allowed
        assert (
            applications.application_review_allowed(ctx.other, ctx.application, operation)
            is allowed
        )
        assert detail[flag] is allowed
        if not allowed:
            assert result.reason_codes == ("permission.application_operation_not_allowed",)


@pytest.mark.parametrize(
    "own,scope,denied,expected",
    [
        (True, "self", None, True),
        (False, "self", None, False),
        (False, "assigned", None, True),
        (True, "all", "self", False),
        (False, "all", "assigned", False),
        (False, "assigned", "all", False),
    ],
)
def test_review_object_scopes_preserve_self_assigned_and_denies(
    routing_case,
    own,
    scope,
    denied,
    expected,
):
    c = routing_case
    routing.publish(c)
    approvals.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    if own:
        c.application.responsible_pm = c.person
        c.application.save(update_fields=["responsible_pm"])
    PermissionScope.objects.filter(
        person=c.person, permission__codename="approve_application"
    ).delete()
    grant_operation(c.person, "annotation.approve_application", scope)
    if denied:
        grant_operation(c.person, "annotation.approve_application", denied, effect="deny")
    result = decision(c.reviewer, c.application, "approve_application")
    cached = decision(
        c.reviewer,
        c.application,
        "approve_application",
        authorization=ProjectReadAuthorization(c.reviewer),
    )
    assert result.allowed is expected
    assert cached.allowed is expected
    assert (
        applications.application_review_allowed(c.reviewer, c.application, "approve_application")
        is expected
    )


@pytest.mark.parametrize("cached", [False, True])
def test_frozen_candidate_identity_revocation_is_not_mislabeled_as_expiry(routing_case, cached):
    c = routing_case
    routing.publish(c)
    approvals.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    assert decision(c.reviewer, c.application, "approve_application").allowed
    LoginGrant.objects.filter(user=c.reviewer).update(is_active=False)
    kwargs = {"authorization": ProjectReadAuthorization(c.reviewer)} if cached else {}
    result = decision(c.reviewer, c.application, "approve_application", **kwargs)
    assert result.allowed is False
    assert result.reason_codes == ("approval.review_qualification_not_met",)


def test_superuser_cannot_bypass_frozen_candidate_or_self_review(routing_case):
    c = routing_case
    routing.publish(c)
    approvals.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    assert decision(c.admin, c.application, "approve_application").reason_codes == (
        "approval.review_qualification_not_met",
    )
    c.application.actor = c.admin
    c.application.save(update_fields=["actor"])
    result = decision(c.admin, c.application, "approve_application")
    assert result.allowed is False
    assert result.reason_codes == ("approval.self_review_forbidden",)


def test_qualified_return_uses_real_write_gate_and_independent_approve_denial(ctx):
    granular.reviewer(ctx, "return_application")
    task = granular.submitted(ctx)
    assert decision(ctx.other, ctx.application, "approve_application").allowed is False
    with pytest.raises(PermissionDenied):
        services.review_application(
            ctx.other,
            ctx.application.pk,
            {
                "version": ctx.application.version,
                "decision": "APPROVE",
                "reason": "",
            },
        )
    result = decision(ctx.other, ctx.application, "return_application")
    assert result.allowed is True
    assert "business.project_construction" not in result.pending_checks
    returned = services.review_application(
        ctx.other,
        ctx.application.pk,
        {
            "version": ctx.application.version,
            "decision": "RETURN",
            "reason": "补充资料",
        },
        task_id=task.pk,
    )
    assert returned["status"] == "RETURNED"


@pytest.mark.parametrize("operation", ["approve_application", "return_application"])
def test_qualification_leaves_state_version_input_and_construction_to_write_gate(ctx, operation):
    granular.reviewer(ctx, "approve_application", "return_application")
    granular.submitted(ctx)
    result = decision(ctx.other, ctx.application, operation)
    assert result.allowed is True
    assert result.reason_codes == ()
    assert set(result.pending_checks) == {
        "business.application_state",
        "approval.task_state_and_round",
        "concurrency.application_version",
        "input.review_payload",
        "business.submission_snapshot",
    } | ({"business.project_construction"} if operation == "approve_application" else set())
    with pytest.raises(HttpError) as error:
        services.review_application(
            ctx.other,
            ctx.application.pk,
            {
                "version": ctx.application.version + 1,
                "decision": "APPROVE" if operation == "approve_application" else "RETURN",
                "reason": "补充资料",
            },
        )
    assert error.value.status_code == 409
    ctx.application.status = "RETURNED"
    ctx.application.save(update_fields=["status"])
    assert decision(ctx.other, ctx.application, operation).allowed is True
    detail = services.application_detail(ctx.other, ctx.application.pk)
    assert (detail["can_approve"], detail["can_return"]) == (False, False)


def test_legacy_composite_requires_quotation_review_and_missing_task_is_explicit(ctx):
    granular.reviewer(ctx, "approve_application", "return_application")
    ctx.application.details = {"quotation_composite": True}
    ctx.application.save(update_fields=["details"])
    result = decision(ctx.other, ctx.application, "approve_application")
    assert result.allowed is False
    assert result.reason_codes == ("approval.quotation_composite_not_allowed",)
    granular.submitted(ctx)
    ctx.application.details["quotation_composite"] = True
    ctx.application.save(update_fields=["details"])
    result = decision(ctx.other, ctx.application, "approve_application")
    assert result.allowed is False
    assert result.reason_codes == ("approval.quotation_composite_not_allowed",)


def test_decisions_only_read_and_reuse_the_same_authorization_snapshot(routing_case):
    c = routing_case
    routing.publish(c)
    task = approvals.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    authorization = ProjectReadAuthorization(c.reviewer)
    with CaptureQueriesContext(connection) as queries:
        first = decision(
            c.reviewer, c.application, "approve_application", authorization=authorization
        )
    assert first.allowed is True
    assert all(row["sql"].lstrip().upper().startswith("SELECT") for row in queries)
    assert authorization.application_tasks[c.application.pk].pk == task.pk
    with CaptureQueriesContext(connection) as repeated:
        second = decision(
            c.reviewer, c.application, "return_application", authorization=authorization
        )
    assert second.allowed is True
    assert len(repeated) == 0
    assert c.application.status == "SUBMITTED"


def test_subproject_return_keeps_idempotency_as_a_pending_write_check(routing_case):
    c = routing_case
    c.application.details = {"submissions": [{"round": 1, "snapshot": c.application.snapshot}]}
    c.application.save(update_fields=["details"])
    routing.publish(c)
    task = approvals.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    result = decision(c.reviewer, c.application, "return_application")
    assert result.allowed is True
    assert "concurrency.review_idempotency" in result.pending_checks
    returned = services.review_subproject_application(
        c.reviewer,
        c.application.pk,
        {
            "version": c.application.version,
            "decision": "RETURN",
            "reason": "补充资料",
            "idempotency_key": str(uuid4()),
        },
        task_id=task.pk,
    )
    assert returned["status"] == "RETURNED"
