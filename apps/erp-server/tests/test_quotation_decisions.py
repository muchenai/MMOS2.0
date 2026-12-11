"""Quotation decisions preserve executable authority and leave command checks explicit."""

import importlib
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_quotation_operator_permission import quoting as operator_fixture
from tests.test_quotations import setup_quote

from modules.annotation import services
from modules.annotation.decisions import ActionDecision
from modules.annotation.models import Project, ProjectQuote, ProjectQuoteEvent, ProjectSigning
from modules.annotation.use_cases.quotation_queries import (
    can_submit_directly,
    eligibility,
    quotation_authorization,
    quotation_project,
    quote_capabilities,
    source_for_project,
)
from modules.annotation.use_cases.quotations import require_eligible
from modules.approval.models import ApprovalTask
from modules.iam.models import User

pytestmark = pytest.mark.django_db
quoting = operator_fixture


def decisions():
    name = "modules.annotation.use_cases.quotation_decisions"
    assert importlib.util.find_spec(name) is not None, "Shared quotation decisions are missing"
    return importlib.import_module(name)


@pytest.mark.parametrize(
    "kind, revision, status, initiation, review, allowed, reason",
    [
        ("ORDINARY", 6, "WAITING_QUOTE", None, False, True, None),
        ("ORDINARY", 7, "QUOTING", None, True, True, None),
        ("ORDINARY", 7, "OPERATING", None, False, False, "business.quotation_project_state"),
        (
            "SUBPROJECT",
            6,
            "WAITING_QUOTE",
            "APPROVED",
            False,
            False,
            "business.quotation_legacy_subproject",
        ),
        ("SUBPROJECT", 7, "WAITING_QUOTE", "APPROVED", False, True, None),
        (
            "SUBPROJECT",
            7,
            "WAITING_QUOTE",
            "SUBMITTED",
            False,
            False,
            "business.quotation_subproject_source",
        ),
        (
            "SUBPROJECT",
            7,
            "WAITING_QUOTE",
            "APPROVED",
            True,
            False,
            "business.quotation_subproject_source",
        ),
    ],
)
def test_source_and_flow_rules_match_compatibility(
    kind, revision, status, initiation, review, allowed, reason
):
    project = Project(
        project_type=kind, flow_revision=revision, status=status, commercial_workflow_version=2
    )
    source = dict(
        trial_result="SUCCESS",
        trial_status="SUCCEEDED",
        trial_result_revision_id=1,
        initiation_status=initiation,
    )
    decision = decisions().quotation_eligibility_decision(project, source, review=review)
    assert type(decision) is ActionDecision
    assert decision.allowed is allowed
    assert decision.reason_codes == (() if reason is None else (reason,))
    assert eligibility(project, source, review=review)[0] is allowed


@pytest.mark.parametrize(
    "field, value",
    [
        ("trial_result", "FAILED"),
        ("trial_status", "DRAFT"),
        ("trial_result_revision_id", None),
    ],
)
def test_ordinary_quote_requires_successful_verifiable_trial(field, value):
    project = Project(
        project_type="ORDINARY",
        flow_revision=7,
        status="WAITING_QUOTE",
        commercial_workflow_version=2,
    )
    source = dict(trial_result="SUCCESS", trial_status="SUCCEEDED", trial_result_revision_id=1)
    source[field] = value
    decision = decisions().quotation_eligibility_decision(project, source)
    assert not decision.allowed
    assert decision.reason_codes == ("business.quotation_trial_source",)
    assert eligibility(project, source) == (False, "只有试标成功且有可核验修订记录的项目可以报价")


@pytest.mark.parametrize("operation", ["view_project", "view_quotation", "change_quotation"])
def test_read_and_write_scope_denials_remain_enforced(quoting, operation):
    actor, person, project, _ = quoting
    grant_operation(person, "annotation.perform_project_quotation")
    grant_operation(person, "annotation." + operation, effect="deny")
    authority = quotation_authorization(actor)
    result = decisions().quotation_operation_decision(
        actor, project, "create", authorization=authority
    )
    assert not result.allowed
    assert result.reason_codes == ("permission." + operation,)
    with pytest.raises((PermissionDenied, Http404)):
        quotation_project(actor, project.pk, write=True)
    assert not ProjectQuote.objects.filter(project=project).exists()


@pytest.mark.parametrize(
    "scope, own, allowed",
    [
        ("self", True, True),
        ("self", False, False),
        ("all_except_self", True, False),
        ("all_except_self", False, True),
    ],
)
def test_scoped_write_uses_same_owner_as_existing_guard(quoting, scope, own, allowed):
    actor, person, project, _ = quoting
    grant_operation(person, "annotation.perform_project_quotation")
    from modules.iam.models import PermissionScope

    PermissionScope.objects.filter(person=person, permission__codename="change_quotation").delete()
    if scope == "all_except_self":
        # This is an effective scope, derived from valid stored grants and denies.
        grant_operation(person, "annotation.change_quotation", "all")
        grant_operation(person, "annotation.change_quotation", "self", effect="deny")
    else:
        grant_operation(person, "annotation.change_quotation", scope)
    if own:
        project.pm = person
        project.save(update_fields=["pm"])
    decision = decisions().quotation_write_decision(actor, project)
    assert decision.allowed is allowed
    assert quote_capabilities(actor, project)["can_create"] is allowed
    if allowed:
        assert quotation_project(actor, project.pk, write=True).pk == project.pk
    else:
        with pytest.raises(PermissionDenied):
            quotation_project(actor, project.pk, write=True)


def test_rev7_requires_independent_quotation_responsibility(quoting):
    actor, person, project, payload = quoting
    decision = decisions().quotation_write_decision(actor, project)
    assert not decision.allowed
    assert decision.reason_codes == ("permission.quotation_responsibility",)
    assert not quote_capabilities(actor, project)["can_create"]
    with pytest.raises(PermissionDenied):
        services.quotation_create(actor, {**payload, "submit": False})
    grant_operation(person, "annotation.perform_project_quotation")
    assert decisions().quotation_write_decision(actor, project).allowed
    assert services.quotation_create(actor, {**payload, "submit": False})["status"] == "DRAFT"


def test_new_and_draft_actions_are_read_only_and_expose_unchecked_command_conditions(quoting):
    actor, person, project, payload = quoting
    grant_operation(person, "annotation.perform_project_quotation")
    source = source_for_project(project)
    authority = quotation_authorization(actor)
    before = (
        ProjectQuote.objects.count(),
        ProjectQuoteEvent.objects.count(),
        ApprovalTask.objects.count(),
    )
    result = decisions().quotation_operation_decision(
        actor, project, "create", authorization=authority, source=source
    )
    assert result.allowed
    assert {
        "input.quotation_payload",
        "business.quotation_source_revision",
        "concurrency.quotation_version",
        "concurrency.quotation_idempotency",
    } <= set(result.pending_checks)
    assert (
        not decisions()
        .quotation_operation_decision(
            actor, project, "submit", authorization=authority, source=source
        )
        .allowed
    )
    assert (
        ProjectQuote.objects.count(),
        ProjectQuoteEvent.objects.count(),
        ApprovalTask.objects.count(),
    ) == before
    row = services.quotation_create(actor, {**payload, "submit": False, "unit_price": None})
    quote = ProjectQuote.objects.get(pk=row["quote_id"])
    result = decisions().quotation_operation_decision(
        actor, project, "submit", quote=quote, authorization=authority, source=source
    )
    assert result.allowed  # Button eligibility does not certify an absent price.
    assert "input.quotation_price_and_material" in result.pending_checks
    with pytest.raises(HttpError) as error:
        services.quotation_submit(
            actor, quote.pk, {"version": quote.version, "idempotency_key": "no-price"}
        )
    assert error.value.status_code == 422


@pytest.mark.parametrize(
    "mode, bypass, direct",
    [
        ("REQUIRED", "all", False),
        ("AUTHORIZED_BYPASS", "none", False),
        ("AUTHORIZED_BYPASS", "all", True),
    ],
)
def test_direct_mode_is_independent_and_does_not_replace_total_authority(mode, bypass, direct):
    actor = SimpleNamespace(is_active=True, pk=10)
    project = Project(
        pk=1,
        pm_id=2,
        flow_revision=6,
        project_type="ORDINARY",
        commercial_workflow_version=2,
        status="WAITING_QUOTE",
    )
    authority = dict(
        person_id=2,
        write="all",
        scopes={
            "annotation.view_project": "none",
            "annotation.view_quotation": "all",
            "annotation.bypass_quotation_review": bypass,
        },
        quotation_policies={"ORDINARY_QUOTATION": {"mode": mode}},
    )
    decision = decisions().quotation_direct_decision(actor, project, authorization=authority)
    assert decision.allowed is direct
    assert can_submit_directly(actor, project, authorization=authority) is direct
    assert (
        not decisions()
        .quotation_operation_decision(actor, project, "create", authorization=authority)
        .allowed
    )


def test_pending_signing_does_not_block_quotation_decisions(quoting):
    actor, person, project, payload = quoting
    grant_operation(person, "annotation.perform_project_quotation")
    ProjectSigning.objects.filter(project=project).update(required=True, state="PENDING")
    result = decisions().quotation_operation_decision(actor, project, "create")
    assert result.allowed
    assert not any("signing" in item for item in result.reason_codes + result.pending_checks)
    assert services.quotation_create(actor, payload)["status"] == "SUCCEEDED"
    assert ProjectSigning.objects.get(project=project).state == "PENDING"


def test_legacy_history_compatibility_and_live_candidates_remain_explicit(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    _, pm, project, _, _ = setup_quote(legacy=False)
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    result = decisions().quotation_operation_decision(actor, project, "create")
    assert result.allowed
    assert "approval.quotation_live_candidates" in result.pending_checks
    project.commercial_workflow_version = 1
    project.status = "QUOTING"
    project.save(update_fields=["commercial_workflow_version", "status"])
    source = source_for_project(project)
    assert decisions().quotation_eligibility_decision(project, source).reason_codes == (
        "business.quotation_legacy_state",
    )
    assert eligibility(project, source) == (False, "历史项目须核验后接入报价流程")
    with pytest.raises(HttpError) as error:
        require_eligible(project)
    assert error.value.status_code == 409
    assert error.value.message == "历史项目须核验后接入报价流程"
