"""Requirement flags reuse one fresh authorization evaluation per read."""

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_granular_project_operations as granular_projects

from granular_helpers import grant_operation
from modules.annotation.models import ProjectInitiationRequest, ProjectRequirement
from modules.annotation.schemas import RequirementOut
from modules.annotation.services import available_requirements, requirement_detail, requirements
from modules.annotation.use_cases.catalog import requirement_result
from modules.iam.models import BusinessPermissionCutover, LoginGrant

pytestmark = pytest.mark.django_db
ctx = granular_projects.ctx


def configure(ctx, mode):
    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
        ctx.actor.user_permissions.add(Permission.objects.get(codename="view_project"))
    else:
        for code in ("view_available_requirements", "claim_requirement", "view_application"):
            grant_operation(
                ctx.person, "annotation." + code, "self" if code == "claim_requirement" else "all"
            )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("read", [requirements, available_requirements])
def test_requirement_pages_do_not_repeat_authorization_per_row(ctx, mode, read):
    # Reintroducing per-row IAM calls grows SQL with the page while flags/body
    # assertions catch a snapshot that broadens visibility or claim permission.
    configure(ctx, mode)
    with CaptureQueriesContext(connection) as captured:
        first = read(ctx.actor)
    assert first["count"] == 1
    baseline = len(captured)
    for number in range(4):
        ProjectRequirement.objects.create(
            name=f"需求-{number}",
            customer=ctx.customer,
            status="AVAILABLE",
            is_legacy=False,
            source_text="private body",
            business_type="文本",
        )
    with CaptureQueriesContext(connection) as captured:
        result = read(ctx.actor)
    assert result["count"] == 5
    print(f"{read.__name__} {mode}: one={baseline}, five={len(captured)}")
    assert len(captured) <= baseline + 2, (baseline, len(captured))
    assert len(captured) <= 40
    assert [
        (row.can_edit, row.can_submit, row.can_claim, row.source_text) for row in result["items"]
    ] == [(False, False, True, "")] * 5
    assert {row.customer.customer_name for row in result["items"]} == {"客户"}
    for row in result["items"]:
        original = requirement_result(ctx.actor, ProjectRequirement.objects.get(pk=row.pk))
        assert (
            RequirementOut.model_validate(row).model_dump()
            == RequirementOut.model_validate(original).model_dump()
        )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_requirement_detail_reuses_authorization_and_keeps_private_body_hidden(ctx, mode):
    configure(ctx, mode)
    with CaptureQueriesContext(connection) as captured:
        row = requirement_detail(ctx.actor, ctx.requirement.pk)
    assert (row.name, row.source_text, row.can_edit, row.can_submit, row.can_claim) == (
        "需求",
        "",
        False,
        False,
        True,
    )
    assert len(captured) <= 38
    print(f"requirement_detail {mode}: {len(captured)}")


def test_requirement_read_rechecks_action_revocation_and_login_with_same_actor(ctx):
    configure(ctx, "GRANULAR")
    assert requirements(ctx.actor)["items"][0].can_claim is True
    grant_operation(ctx.person, "annotation.claim_requirement", "self", effect="deny")
    assert requirements(ctx.actor)["items"][0].can_claim is False
    LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    with pytest.raises(PermissionDenied):
        requirements(ctx.actor)


def test_requirement_full_reader_keeps_source_and_independent_edit_submit_flags(ctx):
    grant_operation(ctx.person, "annotation.view_all_requirements")
    grant_operation(ctx.person, "annotation.edit_requirement")
    ctx.requirement.status = "DRAFT"
    ctx.requirement.save(update_fields=["status"])
    row = requirements(ctx.actor, status="DRAFT")["items"][0]
    assert (row.source_text, row.can_edit, row.can_submit, row.can_claim) == (
        "private body",
        True,
        False,
        False,
    )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("status", ["EDITING", "RETURNED", "SUBMITTED", "APPROVED"])
def test_claimed_requirement_exposes_scoped_current_application(ctx, mode, status):
    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
        ctx.actor.is_superuser = True
        ctx.actor.save(update_fields=["is_superuser"])
    else:
        grant_operation(ctx.person, "annotation.view_all_requirements")
        grant_operation(ctx.person, "annotation.view_application", "self")
    ctx.requirement.status = "CLAIMED"
    ctx.requirement.save(update_fields=["status"])
    ctx.application.status = status
    ctx.application.save(update_fields=["status"])
    row = RequirementOut.model_validate(requirement_detail(ctx.actor, ctx.requirement.pk))
    claim = row.model_dump()["claim"]
    assert claim == {
        "application_id": ctx.application.pk,
        "claimant_name": ctx.person.name,
        "claimed_at": ctx.application.created_at,
        "application_status": status,
    }


@pytest.mark.parametrize("scope", ["none", "self", "all_except_self"])
def test_claim_information_requires_independent_application_scope(ctx, scope):
    grant_operation(ctx.person, "annotation.view_all_requirements")
    if scope == "all_except_self":
        grant_operation(ctx.person, "annotation.view_application", "all")
        grant_operation(ctx.person, "annotation.view_application", "self", effect="deny")
    elif scope != "none":
        grant_operation(ctx.person, "annotation.view_application", scope)
    ctx.requirement.status = "CLAIMED"
    ctx.requirement.save(update_fields=["status"])
    if scope == "self":
        ctx.application.responsible_pm = ctx.other_person
        ctx.application.actor = ctx.other
        ctx.application.save(update_fields=["responsible_pm", "actor"])
    row = RequirementOut.model_validate(requirement_detail(ctx.actor, ctx.requirement.pk))
    assert row.model_dump()["claim"] is None


def test_claim_information_uses_latest_current_application_not_withdrawn_history(ctx):
    grant_operation(ctx.person, "annotation.view_all_requirements")
    grant_operation(ctx.person, "annotation.view_application")
    ctx.requirement.status = "CLAIMED"
    ctx.requirement.save(update_fields=["status"])
    ctx.application.status = "WITHDRAWN"
    ctx.application.save(update_fields=["status"])
    current = ProjectInitiationRequest.objects.create(
        requirement=ctx.requirement,
        actor=ctx.other,
        responsible_pm=ctx.other_person,
        status="EDITING",
    )
    # A later withdrawn row must not replace the active claim.
    ProjectInitiationRequest.objects.create(
        requirement=ctx.requirement, actor=ctx.actor, responsible_pm=ctx.person, status="WITHDRAWN"
    )
    result = RequirementOut.model_validate(requirement_detail(ctx.actor, ctx.requirement.pk))
    assert result.model_dump()["claim"]["application_id"] == current.pk
    current.status = "WITHDRAWN"
    current.save(update_fields=["status"])
    result = RequirementOut.model_validate(requirement_detail(ctx.actor, ctx.requirement.pk))
    assert result.model_dump()["claim"] is None
