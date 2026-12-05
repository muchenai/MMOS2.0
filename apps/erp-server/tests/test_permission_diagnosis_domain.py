"""Domain diagnosis observes the same rules without executing business commands."""

import json

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from ninja.errors import HttpError
from tests import test_granular_project_operations as granular
from tests import test_project_approval_routing as routing
from tests.granular_helpers import grant_operation
from tests.test_cost_visibility_decisions import visibility_case as visibility_case
from tests.test_quotation_operator_permission import quoting as quoting

from modules.annotation import services
from modules.annotation.models import ProjectQuote, ProjectSigning, ProjectTrialResultRevision
from modules.annotation.use_cases.applications import application_review_decision
from modules.annotation.use_cases.quotation_decisions import quotation_operation_decision
from modules.approval import services as approvals
from modules.iam.models import BusinessPermissionCutover, LoginGrant, User

pytestmark = pytest.mark.django_db
ctx = granular.ctx
routing_case = routing.routing_case


@pytest.fixture
def evaluator():
    return User.objects.create(username="diagnosis-domain-admin", is_superuser=True)


def facts(evaluator, subject, obj, operation, object_type="application"):
    service = getattr(services, "permission_diagnosis_facts", None)
    assert callable(service), "Domain diagnosis service is missing"
    return service(
        evaluator,
        subject,
        object_type=object_type,
        object_id=obj.pk,
        operation=operation,
    )


def options(evaluator, **kwargs):
    service = getattr(services, "permission_diagnosis_options", None)
    assert callable(service), "Domain diagnosis options are missing"
    return service(evaluator, **kwargs)


def check(result, key):
    return next(row for row in result["checks"] if row["key"] == key)


@pytest.mark.parametrize("operation", ["application.approve", "application.return"])
def test_application_diagnosis_agrees_with_decision_and_keeps_command_checks(
    ctx, evaluator, operation
):
    granular.reviewer(ctx, "approve_application", "return_application")
    task = granular.submitted(ctx)
    with CaptureQueriesContext(connection) as queries:
        result = facts(evaluator, ctx.other, ctx.application, operation)
    assert result["qualified"] is True
    assert (
        result["qualified"]
        == application_review_decision(
            ctx.other, ctx.application, operation.split(".")[1] + "_application"
        ).allowed
    )
    assert result["owner_person_id"] == ctx.person.pk
    assert check(result, "business.application_state")["state"] == "pass"
    assert check(result, "approval.task_state_and_round")["state"] == "pass"
    assert "input.review_payload" in result["pending_checks"]
    assert ("business.project_construction" in result["pending_checks"]) == operation.endswith(
        "approve"
    )
    assert {"kind": "approval_task", "id": task.pk, "version": 1} in result["versions"]
    assert all(row["sql"].lstrip().upper().startswith("SELECT") for row in queries)
    assert ctx.application.snapshot["project_name"] not in json.dumps(result["checks"])
    assert set(result) == {
        "object_label",
        "object_version",
        "owner_person_id",
        "assigned",
        "permission_codes",
        "checks",
        "field_access",
        "pending_checks",
        "versions",
        "qualified",
        "entry",
        "submission_mode",
    }


@pytest.mark.parametrize("mutation", ["status", "linked_project", "missing_snapshot", "task_round"])
def test_application_known_business_refusals_are_not_reported_as_qualified(
    ctx, evaluator, mutation
):
    granular.reviewer(ctx, "approve_application", "return_application")
    task = granular.submitted(ctx)
    if mutation == "status":
        ctx.application.status = "RETURNED"
    elif mutation == "linked_project":
        ctx.application.project = ctx.project
    elif mutation == "missing_snapshot":
        ctx.application.details = {}
    else:
        task.instance.current_round = 2
        task.instance.save(update_fields=["current_round"])
    ctx.application.save()
    result = facts(evaluator, ctx.other, ctx.application, "application.return")
    assert result["qualified"] is False
    assert any(row["state"] == "fail" and row["blocking"] for row in result["checks"])
    assert "business.project_construction" not in result["pending_checks"]


def test_application_self_review_remains_blocked(ctx, evaluator):
    granular.submitted(ctx)
    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    result = facts(evaluator, ctx.actor, ctx.application, "application.approve")
    assert result["qualified"] is False
    assert "approval.self_review_forbidden" in {row["reason_code"] for row in result["checks"]}


def test_frozen_candidate_and_current_identity_are_distinct_from_permission(routing_case):
    c = routing_case
    c.application.details = {"submissions": [{"round": 1}]}
    c.application.save(update_fields=["details"])
    routing.publish(c)
    task = approvals.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    result = facts(c.admin, c.reviewer, c.application, "application.return")
    assert result["qualified"] is True and result["assigned"] is True
    assert check(result, "approval.frozen_candidate")["state"] == "pass"
    assert check(result, "approval.current_candidate")["state"] == "pass"
    assert check(result, "approval.current_candidate")["blocking"] is False
    assert {"kind": "approval_assignment", "id": task.assignments.get().pk, "version": 1} in result[
        "versions"
    ]
    LoginGrant.objects.filter(user=c.reviewer).update(is_active=False)
    revoked = facts(c.admin, c.reviewer, c.application, "application.return")
    assert revoked["qualified"] is False and revoked["assigned"] is False
    assert check(revoked, "approval.frozen_candidate")["state"] == "pass"
    assert check(revoked, "approval.current_candidate")["state"] == "fail"


@pytest.mark.parametrize("subject_state", ["none", "inactive", "no_permission"])
@pytest.mark.parametrize(
    "operation", ["application.approve", "quotation.submit", "project_cost.view"]
)
def test_subject_denial_returns_safe_facts_instead_of_endpoint_denial(
    ctx, evaluator, subject_state, operation
):
    subject = ctx.other
    if subject_state == "none":
        subject = None
    elif subject_state == "inactive":
        User.objects.filter(pk=subject.pk).update(is_active=False)
    obj = ctx.application if operation.startswith("application") else ctx.project
    result = facts(
        evaluator,
        subject,
        obj,
        operation,
        "application" if operation.startswith("application") else "project",
    )
    assert result["qualified"] is False
    assert result["object_version"] == obj.version
    assert "private body" not in json.dumps(result)


@pytest.mark.parametrize(
    "state,entry",
    [(None, "create"), ("DRAFT", "submit"), ("RETURNED", "requote"), ("SUCCEEDED", "submit")],
)
def test_quote_entry_and_mode_match_current_record_without_testing_future_payload(
    quoting, evaluator, state, entry
):
    actor, person, project, payload = quoting
    grant_operation(person, "annotation.perform_project_quotation")
    quote = None
    if state:
        row = services.quotation_create(actor, {**payload, "submit": False})
        quote = ProjectQuote.objects.get(pk=row["quote_id"])
        quote.status = state
        if state != "DRAFT":
            quote.submitted_by = actor
            quote.submitted_at = timezone.now()
        quote.save(update_fields=["status", "submitted_by", "submitted_at"])
    ProjectSigning.objects.filter(project=project).update(required=True, state="PENDING")
    with CaptureQueriesContext(connection) as queries:
        result = facts(evaluator, actor, project, "quotation.submit", "project")
    assert result["entry"] == entry
    assert result["submission_mode"] == "direct"
    assert result["qualified"] == quotation_operation_decision(actor, project, entry, quote).allowed
    assert result["qualified"] is (state != "SUCCEEDED")
    if result["qualified"]:
        assert "input.quotation_price_and_material" in result["pending_checks"]
    assert "signing" not in json.dumps(result)
    assert all(row["sql"].lstrip().upper().startswith("SELECT") for row in queries)


def test_rev7_quote_responsibility_is_independent(quoting, evaluator):
    actor, _, project, _ = quoting
    result = facts(evaluator, actor, project, "quotation.submit", "project")
    assert not result["qualified"]
    assert "permission.quotation_responsibility" in {row["reason_code"] for row in result["checks"]}


@pytest.mark.parametrize("bypass,mode", [(False, "review"), (True, "direct")])
def test_old_quote_flow_has_independent_bypass_and_mode(quoting, evaluator, bypass, mode):
    actor, person, project, _ = quoting
    project.flow_revision = 6
    project.save(update_fields=["flow_revision"])
    if bypass:
        grant_operation(person, "annotation.bypass_quotation_review")
    result = facts(evaluator, actor, project, "quotation.submit", "project")
    assert result["qualified"] is True
    assert result["submission_mode"] == mode
    assert ("approval.quotation_live_candidates" in result["pending_checks"]) is not bypass


def test_draft_source_revision_mismatch_is_known_business_blocker(quoting, evaluator):
    actor, person, project, payload = quoting
    grant_operation(person, "annotation.perform_project_quotation")
    services.quotation_create(actor, {**payload, "submit": False})
    trial = project.trial
    revision = trial.result_revisions.order_by("-revision").first()
    ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=revision.revision + 1,
        result="SUCCESS",
        recorded_by=actor,
        recorded_at=timezone.now(),
    )
    result = facts(evaluator, actor, project, "quotation.submit", "project")
    assert result["qualified"] is False
    assert check(result, "business.quotation_source_revision")["state"] == "fail"


def test_cost_aggregate_and_details_are_independent_without_cost_queries(
    visibility_case, evaluator
):
    c = visibility_case
    grant_operation(c.person, "annotation.view_operating_cost", "self")
    with CaptureQueriesContext(connection) as queries:
        result = facts(evaluator, c.actor, c.project, "project_cost.view", "project")
    fields = {row["key"]: row for row in result["field_access"]}
    assert "annotation.view_project_cost_details" in result["permission_codes"]
    assert result["qualified"] is True
    assert fields["cost"]["allowed"] is True
    assert fields["details"]["allowed"] is False
    assert fields["margin"]["allowed"] is False
    assert result["pending_checks"] == []
    assert not any(
        table in row["sql"].lower()
        for row in queries
        for table in (
            "annotation_operating_weekly_report",
            "position_cost_version",
            "project_output_fact",
        )
    )
    assert all(row["sql"].lstrip().upper().startswith("SELECT") for row in queries)
    grant_operation(c.person, "annotation.view_project_cost_details", "self")
    granted = facts(evaluator, c.actor, c.project, "project_cost.view", "project")
    assert {row["key"]: row["allowed"] for row in granted["field_access"]}["details"] is True
    denied = facts(evaluator, c.actor, c.other, "project_cost.view", "project")
    assert not denied["qualified"]
    assert all(not row["allowed"] for row in denied["field_access"])


def test_cost_field_grants_never_replace_page_scope(visibility_case, evaluator):
    c = visibility_case
    grant_operation(c.person, "annotation.view_operating_reports", "all")
    grant_operation(c.person, "annotation.view_operating_cost", "all")
    result = facts(evaluator, c.actor, c.other, "project_cost.view", "project")
    assert not result["qualified"]
    assert all(not row["allowed"] for row in result["field_access"])


def test_legacy_allows_existing_coarse_authority_without_false_granular_dependencies(
    ctx, evaluator
):
    granular.submitted(ctx)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    application = facts(evaluator, evaluator, ctx.application, "application.return")
    assert application["qualified"] is True
    assert set(application["permission_codes"]) == {
        "annotation.view_project",
        "annotation.manage_all_projects",
    }
    cost = facts(evaluator, evaluator, ctx.project, "project_cost.view", "project")
    assert cost["qualified"] is True
    assert all(row["allowed"] for row in cost["field_access"])
    assert "annotation.view_operating_cost" not in cost["permission_codes"]
    assert "annotation.view_project_cost_details" not in cost["permission_codes"]


def test_options_are_bounded_metadata_not_subject_scope(ctx, evaluator):
    result = options(evaluator, object_type="application", search="待立项", offset=0, limit=1)
    assert result["count"] == 1 and len(result["items"]) == 1
    assert set(result["items"][0]) == {"id", "label"}
    assert result["items"][0]["id"] == ctx.application.pk
    assert "private body" not in json.dumps(result)
    assert options(evaluator, object_type="application", offset=1, limit=1)["items"] == []
    assert options(evaluator, object_type="project", search="no-such-project")["count"] == 0
    with pytest.raises(HttpError) as error:
        options(evaluator, object_type="project", limit=51)
    assert error.value.status_code == 422


def test_evaluator_must_be_current_admin_and_unavailable_object_is_404(ctx, evaluator):
    with pytest.raises(PermissionDenied):
        facts(ctx.other, ctx.actor, ctx.application, "application.approve")
    User.objects.filter(pk=evaluator.pk).update(is_superuser=False)
    with pytest.raises(PermissionDenied):
        options(evaluator, object_type="project")
    evaluator.refresh_from_db()
    evaluator.is_superuser = True
    evaluator.save(update_fields=["is_superuser"])
    with pytest.raises(Http404):
        services.permission_diagnosis_facts(
            evaluator,
            ctx.actor,
            object_type="project",
            object_id=99999999,
            operation="project_cost.view",
        )


@pytest.mark.parametrize(
    "object_type,operation",
    [
        ("project", "application.approve"),
        ("application", "quotation.submit"),
        ("project", "unknown"),
    ],
)
def test_unknown_and_mismatched_operations_are_422(ctx, evaluator, object_type, operation):
    with pytest.raises(HttpError) as error:
        facts(evaluator, ctx.actor, ctx.project, operation, object_type)
    assert error.value.status_code == 422
