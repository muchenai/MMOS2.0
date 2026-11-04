"""Trial pages batch output rights without retaining them across service calls."""

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_granular_project_operations as granular_projects

from granular_helpers import grant_operation
from modules.annotation import services
from modules.annotation.models import Project, ProjectRoleAssignment, ProjectTrial
from modules.annotation.use_cases.trial_output import trial_binding_capabilities
from modules.iam.models import BusinessPermissionCutover, LoginGrant

pytestmark = pytest.mark.django_db
ctx = granular_projects.ctx


def _grant(ctx, mode):
    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
        ctx.actor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="annotation",
                codename__in=["view_project", "change_project", "manage_all_projects"],
            )
        )
    else:
        for code in (
            "view_project",
            "view_trial",
            "record_trial_result",
            "complete_trial_retrospective",
        ):
            grant_operation(ctx.person, "annotation." + code, "all")
        grant_operation(ctx.person, "annotation.manage_project_output_configuration", "self")


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_trial_output_queries_remain_bounded_at_one_five_twenty_rows(ctx, mode):
    _grant(ctx, mode)
    Project.objects.filter(pk=ctx.project.pk).update(flow_revision=7)
    for index in range(1, 20):
        project = Project.objects.create(
            project_code=f"OUTPUT-PERF-{index}",
            project_name=f"Output trial {index}",
            customer=ctx.customer,
            requirement=ctx.requirement,
            pm=ctx.other_person if index % 3 else ctx.person,
            status="TRIAL",
            flow_revision=7,
            is_legacy=False,
        )
        ProjectTrial.objects.create(project=project, status="IN_PROGRESS")
        if index % 3:
            ProjectRoleAssignment.objects.create(
                project=project, person=ctx.person, role="PA" if index % 3 == 1 else "QA"
            )
    expected = {
        trial.pk: trial_binding_capabilities(ctx.actor, trial)
        for trial in ProjectTrial.objects.select_related("project")
    }
    counts = []
    for limit in (1, 5, 20):
        with CaptureQueriesContext(connection) as queries:
            page = services.trials(ctx.actor, limit=limit)
        counts.append(len(queries))
        assert page["count"] == 20
        assert len(page["items"]) == limit
        for row in page["items"]:
            assert {key: row[key] for key in expected[row["trial_id"]]} == expected[row["trial_id"]]
    print(f"trial output {mode}: queries at 1/5/20 = {counts}")
    assert max(counts) <= min(counts) + 1
    assert max(counts) <= 35


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_trial_output_rights_refresh_after_permission_and_login_revocation(ctx, mode):
    _grant(ctx, mode)
    assert services.trials(ctx.actor)["items"][0]["can_configure_output"] is True
    if mode == "LEGACY":
        ctx.actor.user_permissions.remove(
            *Permission.objects.filter(
                content_type__app_label="annotation",
                codename__in=["change_project", "manage_all_projects"],
            )
        )
    else:
        grant_operation(
            ctx.person, "annotation.manage_project_output_configuration", "all", effect="deny"
        )
    assert services.trials(ctx.actor)["items"][0]["can_configure_output"] is False
    if mode == "LEGACY":
        ctx.actor.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename="change_project")
        )
        # Legacy self visibility also disappears when the current login link is revoked.
        LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
        assert services.trials(ctx.actor) == {"count": 0, "items": []}


def test_trial_output_explicit_self_deny_excludes_pm_and_pa_but_not_qa(ctx):
    _grant(ctx, "GRANULAR")
    grant_operation(ctx.person, "annotation.manage_project_output_configuration", "all")
    grant_operation(
        ctx.person, "annotation.manage_project_output_configuration", "self", effect="deny"
    )
    expected = {ctx.trial.pk: False}
    for index, role in enumerate(("PA", "QA")):
        project = Project.objects.create(
            project_code=f"DENY-{index}",
            project_name=role,
            customer=ctx.customer,
            requirement=ctx.requirement,
            pm=ctx.other_person,
            status="TRIAL",
            is_legacy=False,
        )
        trial = ProjectTrial.objects.create(project=project, status="IN_PROGRESS")
        ProjectRoleAssignment.objects.create(project=project, person=ctx.person, role=role)
        expected[trial.pk] = role == "QA"
    assert {
        row["trial_id"]: row["can_configure_output"] for row in services.trials(ctx.actor)["items"]
    } == expected
