"""Fresh response authorization and intake selectors have bounded query costs."""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_granular_project_operations as operations

from granular_helpers import bind_project_pmo, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.use_cases.applications import _application_result
from modules.annotation.use_cases.catalog import requirement_result
from modules.annotation.use_cases.trials import _trial_result
from modules.iam.models import LoginGrant

pytestmark = pytest.mark.django_db
ctx = operations.ctx


def test_trial_summary_shares_project_and_trial_scope_checks(ctx):
    operations.grant(ctx, "view_project", "view_trial", scope="self")
    with CaptureQueriesContext(connection) as captured:
        result = services.trial_summary(ctx.actor)
    assert result == {"in_progress": 1, "retrospective": 0, "succeeded": 0, "failed": 0}
    print(f"trial summary: {len(captured)} SQL")
    assert len(captured) <= 23
    grant_operation(ctx.person, "annotation.view_trial", "self", effect="deny")
    assert services.trial_summary(ctx.actor)["in_progress"] == 0


def test_submit_ready_application_does_not_query_per_candidate_user(ctx, settings):
    operations.grant(ctx, "view_application", "submit_application", scope="self")
    operations.reviewer(ctx, "approve_application")
    with CaptureQueriesContext(connection) as captured:
        first = services.application_detail(ctx.actor, ctx.application.pk)
    baseline = len(captured)
    assert first["can_submit"] is True
    for index in range(5):
        create_ready_actor(settings, suffix=f"candidate-growth-{index}")
    with CaptureQueriesContext(connection) as captured:
        result = services.application_detail(ctx.actor, ctx.application.pk)
    print(f"submit-ready candidate growth: {baseline} -> {len(captured)} SQL")
    assert result == first
    assert len(captured) <= baseline + 2
    grant_operation(ctx.other_person, "annotation.approve_application", "all", effect="deny")
    assert services.application_detail(ctx.actor, ctx.application.pk)["can_submit"] is False


@pytest.mark.parametrize("kind", ["requirement", "application", "trial"])
def test_default_write_response_projection_uses_fresh_bounded_authorization(ctx, kind):
    if kind == "trial":
        bind_project_pmo(ctx.person)
    operations.grant(
        ctx,
        "view_all_requirements",
        "edit_requirement",
        "submit_requirement",
        "view_application",
        "edit_application",
        "withdraw_application",
        "view_project",
        "view_trial",
        "record_trial_result",
        "request_trial_recruitment",
    )
    read = {
        "requirement": lambda: requirement_result(ctx.actor, ctx.requirement),
        "application": lambda: _application_result(ctx.application, ctx.actor),
        "trial": lambda: _trial_result(ctx.trial, ctx.actor),
    }[kind]
    with CaptureQueriesContext(connection) as captured:
        result = read()
    print(f"default {kind} projection: {len(captured)} SQL")
    assert len(captured) <= 28
    flag = {
        "requirement": lambda row: row.can_edit,
        "application": lambda row: row["can_edit"],
        "trial": lambda row: row["can_record_result"],
    }[kind]
    assert flag(result) is True
    LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    assert flag(read()) is False


def test_candidates_combine_scopes_without_repeated_authorization(ctx):
    operations.grant(ctx, "view_application", "edit_application", "claim_requirement", scope="self")
    operations.grant(ctx, "view_available_requirements")
    with CaptureQueriesContext(connection) as captured:
        result = services.application_candidates(ctx.actor)
    print(f"application candidates: {len(captured)} SQL")
    assert len(captured) <= 28
    assert result["count"] == 2
    assert result["can_claim"] is True
    assert {row["kind"] for row in result["items"]} == {"REQUIREMENT", "APPLICATION"}
    grant_operation(ctx.person, "annotation.claim_requirement", "self", effect="deny")
    assert services.application_candidates(ctx.actor)["can_claim"] is False


def test_parent_options_share_entry_and_scope_evaluation(ctx):
    operations.grant(ctx, "edit_project_basics", "view_project", scope="self")
    with CaptureQueriesContext(connection) as captured:
        result = services.options(ctx.actor, "parents")
    print(f"parent options: {len(captured)} SQL")
    assert len(captured) <= 25
    assert result["items"] == [{"id": ctx.project.pk, "label": "GP · 项目"}]
    grant_operation(ctx.person, "annotation.edit_project_basics", "self", effect="deny")
    with pytest.raises(PermissionDenied):
        services.options(ctx.actor, "parents")


def test_application_update_still_checks_permission_after_previous_read(ctx):
    operations.grant(ctx, "view_application", "edit_application", scope="self")
    assert services.application_detail(ctx.actor, ctx.application.pk)["can_edit"] is True
    result = services.save_application(
        ctx.actor, ctx.application.pk, {"version": 1, "project_name": "更新项目"}
    )
    assert result["snapshot"]["project_name"] == "更新项目"
    assert result["version"] == 2
    grant_operation(ctx.person, "annotation.edit_application", "self", effect="deny")
    with pytest.raises(PermissionDenied):
        services.save_application(
            ctx.actor, ctx.application.pk, {"version": 2, "project_name": "禁止变更"}
        )
    ctx.application.refresh_from_db()
    assert ctx.application.snapshot["project_name"] == "更新项目"
