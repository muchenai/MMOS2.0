"""Project list permissions are fresh per call, not recomputed per row/flag."""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_granular_project_operations as granular_projects
from tests.test_acceptance_v2 import action, setup_v2
from tests.test_quotations import create, setup_quote

from granular_helpers import grant_operation
from modules.annotation.models import (
    AcceptanceBillingRequest,
    Project,
    ProjectQuote,
)
from modules.annotation.services import projects
from modules.annotation.use_cases.access import project_result
from modules.iam.models import LoginGrant, User

pytestmark = pytest.mark.django_db
ctx = granular_projects.ctx


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_project_list_query_budget_does_not_grow_per_project():
    _, pm, project, _, _ = setup_quote()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    with CaptureQueriesContext(connection) as queries:
        result = projects(actor, limit=20)
    assert result["count"] == 1
    baseline = len(queries)
    for number in range(4):
        clone = Project.objects.get(pk=project.pk)
        clone.pk = None
        clone.project_code = f"PROJECT-PERF-{number}"
        clone.project_name = clone.project_code
        clone.save()
    with CaptureQueriesContext(connection) as queries:
        result = projects(actor, limit=20)
    assert result["count"] == 5
    assert len(result["items"]) == 5
    assert len(queries) <= baseline + 3
    assert len(queries) <= 60


def test_granular_list_scope_projection_and_revocation(ctx):
    view = grant_operation(ctx.person, "annotation.view_project", "self")
    history = grant_operation(ctx.person, "annotation.view_project_history", "self")
    grant_operation(ctx.person, "annotation.view_settlement_summary", "self")
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    Project.objects.create(
        project_code="OTHER",
        project_name="其他项目",
        customer=ctx.customer,
        requirement=ctx.requirement,
        pm=ctx.other_person,
        is_legacy=False,
        status="OPERATING",
    )
    result = projects(ctx.actor)
    assert result["count"] == 1
    item = result["items"][0]
    assert item["can_view_history"] is True
    assert item["can_view_finance"] is True
    assert {k: v for k, v in item.items() if k != "stage_history"} == {
        **project_result(ctx.actor, ctx.project),
        "project_group_state": None,
        "project_group_chat_id": "",
    }
    history.delete()
    assert projects(ctx.actor)["items"][0]["can_view_history"] is False
    view.scope = "all"
    view.save()
    assert projects(ctx.actor)["count"] == 2
    view.delete()
    with pytest.raises(PermissionDenied):
        projects(ctx.actor)


def test_granular_project_projection_has_bounded_queries(ctx):
    grant_operation(ctx.person, "annotation.view_project", "all")
    ctx.project.status = "WAITING_TRIAL"
    ctx.project.save()
    with CaptureQueriesContext(connection) as queries:
        projects(ctx.actor)
    baseline = len(queries)
    for number in range(4):
        clone = Project.objects.get(pk=ctx.project.pk)
        clone.pk = None
        clone.project_code = f"GRANULAR-PERF-{number}"
        clone.project_name = clone.project_code
        clone.save()
    with CaptureQueriesContext(connection) as queries:
        result = projects(ctx.actor)
    assert len(queries) <= baseline + 3
    for item in result["items"]:
        project = Project.objects.get(pk=item["project_id"])
        assert item["can_void"] is False
        assert project_result(ctx.actor, project)["can_void"] is False


def test_legacy_list_quote_plan_matches_detail_and_explicit_plan_wins():
    _, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    ProjectQuote.objects.filter(pk=row["quote_id"]).update(
        status="SUCCEEDED", project_plan="报价执行计划"
    )
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    for explicit in ("", "项目执行计划"):
        project.refresh_from_db()
        project.execution_plan = explicit
        project.save()
        item = projects(actor)["items"][0]
        assert item["execution_plan"] == (explicit or "报价执行计划")
        assert {k: v for k, v in item.items() if k != "stage_history"} == {
            **project_result(actor, project),
            "project_group_state": None,
            "project_group_chat_id": "",
        }


@pytest.mark.parametrize("revoke", ["deny", "login", "inactive"])
def test_list_rechecks_identity_and_denies_with_same_actor_instance(ctx, revoke):
    grant_operation(ctx.person, "annotation.view_project", "all")
    assert projects(ctx.actor)["count"] == 1
    if revoke == "deny":
        grant_operation(ctx.person, "annotation.view_project", "all", effect="deny")
    elif revoke == "login":
        LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    else:
        User.objects.filter(pk=ctx.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        projects(ctx.actor)


def test_v2_list_billing_projection_matches_detail():
    pmo, pm, project, row, _ = setup_v2()
    actor = User.objects.get(pk=pmo.session["_auth_user_id"])
    assert projects(actor)["items"][0]["invoice_status"] == "NOT_APPLICABLE"
    submitted = action(pm, row, "submit")
    assert submitted.status_code == 200
    assert action(pmo, submitted.json(), "review", approve=True).status_code == 200
    for status in ("PENDING", "COMPLETED"):
        AcceptanceBillingRequest.objects.filter(project=project).update(status=status)
        project.refresh_from_db()
        item = projects(actor)["items"][0]
        assert item["invoice_status"] == status
        assert {k: v for k, v in item.items() if k != "stage_history"} == {
            **project_result(actor, project),
            "project_group_state": None,
            "project_group_chat_id": "",
        }
