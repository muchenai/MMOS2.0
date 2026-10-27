"""Project list permissions are fresh per call, not recomputed per row/flag."""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests import test_granular_project_operations as granular_projects
from tests.test_acceptance_v2 import action, setup_v2
from tests.test_quotations import create, setup_quote

from granular_helpers import grant_operation
from modules.annotation.models import (
    AcceptanceBillingRequest,
    Project,
    ProjectMember,
    ProjectQuote,
    ProjectTrial,
    ProjectWorkRecord,
)
from modules.annotation.services import projects
from modules.annotation.use_cases.access import project_result
from modules.annotation.use_cases.preflight import downstream_blockers, preload_void_blockers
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


def test_granular_void_projection_has_bounded_queries(ctx):
    for code in ("view_project", "void_project"):
        grant_operation(ctx.person, "annotation." + code, "all")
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
        assert item["can_void"] == project_result(ctx.actor, project)["can_void"]


@pytest.mark.parametrize(
    ("downstream", "blocked"),
    [
        ("subproject_work", [True, False]),
        ("orphan_trial", [True, True]),
        ("orphan_member", [True, True]),
        ("orphan_work", [True, True]),
        ("legacy_quote", [True, True]),
        ("active_child", [True, False]),
        ("voided_child", [False, False]),
    ],
)
def test_batched_void_blockers_match_current_project_and_global_legacy_checks(
    ctx, downstream, blocked
):
    # Removing the subproject predicate, conservative orphan checks, or child status
    # exclusion would incorrectly enable/disable void on these independently known cases.
    ctx.trial.delete()
    ctx.project.status = "WAITING_TRIAL"
    ctx.project.save(update_fields=["status"])
    clean = Project.objects.create(
        project_code="VOID-CLEAN",
        project_name="无下游项目",
        customer=ctx.customer,
        requirement=ctx.requirement,
        pm=ctx.person,
        is_legacy=False,
        status="WAITING_TRIAL",
    )
    if downstream in {"active_child", "voided_child"}:
        Project.objects.create(
            project_code="VOID-CHILD",
            project_name="子项目",
            customer=ctx.customer,
            requirement=ctx.requirement,
            pm=ctx.person,
            parent=ctx.project,
            is_legacy=False,
            status="VOIDED" if downstream == "voided_child" else "OPERATING",
        )
    elif downstream == "orphan_trial":
        ProjectTrial.objects.create(project=None, details={"historical": True})
    elif downstream == "legacy_quote":
        ProjectQuote.objects.create(project=None, details={"historical": True})
    else:
        owner = Project.objects.create(
            project_code="VOID-WORK-OWNER",
            project_name="工作归属项目",
            customer=ctx.customer,
            requirement=ctx.requirement,
            pm=ctx.person,
            is_legacy=False,
            status="OPERATING",
        )
        member = ProjectMember.objects.create(
            project=None if downstream == "orphan_member" else owner,
            member_type="INTERNAL",
            person=ctx.person,
            project_role="ANNOTATOR",
            work_type="ANNOTATION",
            joined_at=timezone.now(),
            status="ACTIVE",
            name_snapshot=ctx.person.name,
        )
        if downstream in {"subproject_work", "orphan_work"}:
            ProjectWorkRecord.objects.create(
                project_member=member,
                project=None if downstream == "orphan_work" else owner,
                subproject_id=ctx.project.pk if downstream == "subproject_work" else None,
                work_date=timezone.localdate(),
                project_role="ANNOTATOR",
                work_type="ANNOTATION",
                pricing_type="HOURLY",
                unit="HOUR",
            )
    targets = [ctx.project, clean]
    assert [
        project.children.exclude(status="VOIDED").exists() or downstream_blockers(project)
        for project in targets
    ] == blocked
    preload_void_blockers(targets)
    assert [project._void_blocked for project in targets] == blocked
    for code in ("view_project", "void_project"):
        grant_operation(ctx.person, "annotation." + code, "all")
    items = {item["project_id"]: item for item in projects(ctx.actor)["items"]}
    assert [items[project.pk]["can_void"] for project in targets] == [
        not value for value in blocked
    ]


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
