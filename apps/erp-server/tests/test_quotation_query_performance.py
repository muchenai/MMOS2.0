"""Quotation reads must remain bounded and preserve fresh authorization."""

import json

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.test_quotations import setup_quote

from modules.annotation import services
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def quotation_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_quotation_list_query_budget_and_legacy_revocation():
    _, pm, project, _, _ = setup_quote()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    with CaptureQueriesContext(connection) as queries:
        result = services.quotations(actor, limit=20)
    assert [row["project_id"] for row in result["items"]] == [project.pk]
    assert result["items"][0]["capabilities"]["can_create"]
    assert len(queries) <= 45
    actor.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        services.quotations(actor, limit=20)


def test_quotation_page_does_not_compile_hundreds_of_jit_functions():
    _, pm, project, _, _ = setup_quote()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    with CaptureQueriesContext(connection) as queries:
        result = services.quotations(actor, limit=20)
    assert result["count"] == 1
    assert result["items"][0]["project_id"] == project.pk
    # Measure the wide display-row query, not the narrow stage aggregation.
    # Force metadata on tiny fixtures rather than relying on evolving estimates.
    page_queries = [
        query
        for query in queries
        if query["sql"].startswith("SELECT")
        and '"project"."project_name"' in query["sql"]
        and 'JOIN "customer"' in query["sql"]
    ]
    assert len(page_queries) == 1
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL jit = on")
        cursor.execute("SET LOCAL jit_above_cost = 0")
        for query in page_queries:
            cursor.execute("EXPLAIN (FORMAT JSON) " + query["sql"])
            plan = cursor.fetchone()[0]
            if isinstance(plan, str):
                plan = json.loads(plan)
            assert plan[0].get("JIT", {}).get("Functions", 0) <= 100, plan[0].get("JIT")


def test_stage_summary_counts_projects_not_distinct_stage_labels():
    from modules.annotation.models import Project, ProjectTrial, ProjectTrialResultRevision

    _, pm, project, _, _ = setup_quote()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    other = Project.objects.get(pk=project.pk)
    other.pk = None
    other.project_code = "PERF-SAME-STAGE"
    other.project_name = "另一同阶段报价项目"
    other.save()
    trial = ProjectTrial.objects.create(project=other, status="SUCCEEDED", result="SUCCESS")
    ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=1,
        result="SUCCESS",
        recorded_by=actor,
        recorded_at=timezone.now(),
    )
    result = services.quotations(actor, offset=1, limit=1)
    assert result["count"] == 2
    assert len(result["items"]) == 1
    assert result["summary"]["WAITING_QUOTE"] == 2
    empty = services.quotations(actor, stage="SUBMITTED")
    assert empty["count"] == 0
    assert empty["items"] == []
    assert empty["summary"]["WAITING_QUOTE"] == 2


@pytest.mark.parametrize(
    ("project_scope", "quote_scope", "deny_self", "expected"),
    [
        ("all", "all", False, "both"),
        ("all", "self", False, "own"),
        ("self", "all", False, "own"),
        ("all", "all", True, "other"),
    ],
)
def test_granular_list_intersects_scopes_and_refreshes_revocation(
    settings, project_scope, quote_scope, deny_self, expected
):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.models import Project, ProjectTrial, ProjectTrialResultRevision

    _, _, project, _, _ = setup_quote()
    other = Project.objects.get(pk=project.pk)
    other.pk = None
    other.project_code = "PERF-OTHER"
    other.project_name = "另一授权范围报价项目"
    other.save()
    trial = ProjectTrial.objects.create(project=other, status="SUCCEEDED", result="SUCCESS")
    actor, person = create_ready_actor(settings, suffix="quote-perf")
    ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=1,
        result="SUCCESS",
        recorded_by=actor,
        recorded_at=timezone.now(),
    )
    project.pm = person
    project.save(update_fields=["pm"])
    activate_granular_permissions()
    grant_operation(person, "annotation.view_project", project_scope)
    view = grant_operation(person, "annotation.view_quotation", quote_scope)
    grant_operation(person, "annotation.change_quotation", "self")
    if deny_self:
        grant_operation(person, "annotation.view_quotation", "self", effect="deny")
    with CaptureQueriesContext(connection) as queries:
        result = services.quotations(actor, limit=1)
    expected_ids = {"both": {project.pk, other.pk}, "own": {project.pk}, "other": {other.pk}}
    assert result["count"] == len(expected_ids[expected])
    assert result["summary"]["WAITING_QUOTE"] == len(expected_ids[expected])
    assert len(result["items"]) == 1
    assert result["items"][0]["project_id"] in expected_ids[expected]
    assert len(queries) <= 45
    full = services.quotations(actor)
    assert {row["project_id"] for row in full["items"]} == expected_ids[expected]
    for row in full["items"]:
        assert row["capabilities"]["can_create"] == (row["project_id"] == project.pk)
    view.is_active = False
    view.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.quotations(actor)
