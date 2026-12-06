"""Detail reads must share authorization without retaining it after the call."""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_granular_project_operations as granular_projects
from tests.test_quotations import setup_quote

from granular_helpers import grant_operation
from modules.annotation.services import project_detail
from modules.annotation.use_cases.access import project_result
from modules.iam.models import User

pytestmark = pytest.mark.django_db
ctx = granular_projects.ctx


def test_project_detail_has_bounded_permission_queries(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    _, pm, project, _, _ = setup_quote()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    expected = project_result(actor, project)
    with CaptureQueriesContext(connection) as queries:
        result = project_detail(actor, project.pk)
    assert result == expected
    assert result["can_view_history"] is True
    assert len(queries) <= 60


def test_project_detail_rechecks_granular_grants_between_calls(ctx):
    view = grant_operation(ctx.person, "annotation.view_project", "self")
    edit = grant_operation(ctx.person, "annotation.edit_project_basics", "self")
    assert project_detail(ctx.actor, ctx.project.pk)["can_edit_basics"] is True
    edit.delete()
    assert project_detail(ctx.actor, ctx.project.pk)["can_edit_basics"] is False
    view.delete()
    with pytest.raises(PermissionDenied):
        project_detail(ctx.actor, ctx.project.pk)


def test_project_detail_skips_unrelated_member_assignments_and_list_avoids_n_plus_1(ctx):
    from unittest.mock import patch

    from modules.annotation.models import Project, ProjectRoleAssignment
    from modules.annotation.services import projects as list_projects
    from modules.hr.models import Person
    from modules.iam.use_cases import business_authorization

    grant_operation(ctx.person, "annotation.view_project", "all")

    # Assign ctx.person as PA on 4 unrelated projects owned by distinct PMs.
    other_projects = []
    for index in range(4):
        pm_person = Person.objects.create(
            employee_no=f"UNREL-PM-{index}",
            name=f"其他PM{index}",
            company=ctx.person.company,
            organization=ctx.person.organization,
        )
        other = Project.objects.create(
            project_name=f"其他项目{index}",
            project_code=f"OTH-{index}",
            customer=ctx.project.customer,
            requirement=ctx.project.requirement,
            pm=pm_person,
            status="OPERATING",
            is_legacy=False,
        )
        ProjectRoleAssignment.objects.create(project=other, person=ctx.person, role="PA")
        other_projects.append(other)

    # Reading ctx.project (where actor is NOT PA/QA) must not evaluate unrelated PMs' IAM.
    with (
        patch.object(
            business_authorization,
            "project_member_iam_subjects",
            wraps=business_authorization.project_member_iam_subjects,
        ) as spy,
        CaptureQueriesContext(connection) as detail_queries,
    ):
        detail = project_detail(ctx.actor, ctx.project.pk)
    assert detail["project_id"] == ctx.project.pk
    assert detail["member_actions"] == []
    assert spy.call_count == 0
    assert len(detail_queries) <= 35

    # Listing 1 vs 5 projects preloads member permissions in batch without per-row N+1.
    with CaptureQueriesContext(connection) as one_item:
        page_one = list_projects(ctx.actor, limit=1)
    with CaptureQueriesContext(connection) as five_items:
        page_five = list_projects(ctx.actor, limit=5)
    assert len(page_one["items"]) == 1
    assert len(page_five["items"]) == 5
    # Allow a small constant overhead for manager-chain/preload; must not scale linearly with 5x.
    assert len(five_items) <= len(one_item) + 10
