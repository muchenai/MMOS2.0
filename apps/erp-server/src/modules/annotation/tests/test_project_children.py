from datetime import date
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import Customer, Project, ProjectInitiationRequest
from modules.iam.models import BusinessPermissionCutover, FeishuIdentity

pytestmark = pytest.mark.django_db


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def family(settings, request):
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": request.param})
    actor, person = create_ready_actor(settings, suffix="family-pm")
    outsider, other_person = create_ready_actor(settings, suffix="family-other")
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="view_project"
    )
    actor.user_permissions.add(permission)
    scope = grant_operation(person, "annotation.view_project", "self")
    customer = Customer.objects.create(customer_name="关联客户", project_prefix="FAM")
    parent = Project.objects.create(
        project_code="MAIN",
        project_name="主项目",
        customer=customer,
        pm=person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    hidden_parent = Project.objects.create(
        project_code="HIDDEN",
        project_name="隐藏主项目",
        customer=customer,
        pm=other_person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )

    def child(number, *, owner=person, parent_project=parent, status="OPERATING"):
        return Project.objects.create(
            project_code=f"SUB-{number}",
            project_name=f"子项目{number}",
            customer=customer,
            pm=owner,
            parent=parent_project,
            is_legacy=False,
            project_type="SUBPROJECT",
            status=status,
            started_on=date(2026, 11, 1),
        )

    def client(user=actor):
        result = Client()
        result.force_login(user)
        session = result.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
        session["iam_auth_version"] = user.auth_version
        session.save()
        return result

    return SimpleNamespace(
        actor=actor,
        person=person,
        scope=scope,
        parent=parent,
        hidden_parent=hidden_parent,
        other_person=other_person,
        outsider=outsider,
        child=child,
        client=client,
    )


def test_children_http_filters_scope_before_count_and_page(family):
    f = family
    f.child("hidden", owner=f.other_person)
    own = [f.child(i, status="PAUSED" if i == 0 else "CLOSED") for i in range(3)]
    f.child("other-parent", parent_project=f.hidden_parent)
    for status in ("DRAFT", "SUBMITTED"):
        ProjectInitiationRequest.objects.create(
            status=status,
            project_type="SUBPROJECT",
            parent=f.parent,
            responsible_pm=f.person,
            actor=f.actor,
            parent_version=f.parent.version,
        )
    url = f"/api/v1/annotation-projects/projects/{f.parent.pk}/children"
    response = f.client().get(url, {"offset": 1, "limit": 1})
    assert response.status_code == 200, response.content
    assert response.json() == {
        "count": 3,
        "items": [
            {
                "project_id": own[1].pk,
                "project_code": own[1].project_code,
                "project_name": own[1].project_name,
                "pm_name": f.person.name,
                "status": "CLOSED",
                "started_on": "2026-11-01",
            }
        ],
    }
    assert f.client().get(url, {"offset": 3, "limit": 1}).json() == {"count": 3, "items": []}
    for query in ({"offset": -1}, {"limit": 101}, {"limit": 0}):
        assert f.client().get(url, query).status_code == 422
    f.scope.scope = "all"
    f.scope.save()
    assert f.client().get(url).json()["count"] == 4


def test_children_http_requires_visible_parent_and_child_permission(family):
    f = family
    f.child("hidden", owner=f.other_person)
    f.child("own-under-hidden", parent_project=f.hidden_parent)
    assert f.client().get(
        f"/api/v1/annotation-projects/projects/{f.parent.pk}/children"
    ).json() == {"count": 0, "items": []}
    for parent_id in (f.hidden_parent.pk, 999999):
        assert (
            f.client().get(f"/api/v1/annotation-projects/projects/{parent_id}/children").status_code
            == 404
        )
    assert (
        f.client(f.outsider)
        .get(f"/api/v1/annotation-projects/projects/{f.parent.pk}/children")
        .status_code
        == 403
    )


def test_children_query_count_does_not_grow_per_row(family):
    f = family
    f.child(0)
    with CaptureQueriesContext(connection) as queries:
        result = services.project_children(f.actor, f.parent.pk)
    baseline = len(queries)
    assert result["count"] == 1
    for i in range(1, 25):
        f.child(i)
    with CaptureQueriesContext(connection) as queries:
        result = services.project_children(f.actor, f.parent.pk, limit=20)
    assert result["count"] == 25
    assert len(result["items"]) == 20
    assert len(queries) <= baseline


@pytest.mark.parametrize("parent_visible", [True, False])
def test_child_parent_link_id_requires_independent_parent_visibility(family, parent_visible):
    f = family
    parent = f.parent if parent_visible else f.hidden_parent
    child = f.child("backlink", parent_project=parent)
    url = f"/api/v1/annotation-projects/projects/{child.pk}"
    response = f.client().get(url)
    assert response.status_code == 200, response.content
    assert response.json()["parent"] == {
        "project_id": parent.pk if parent_visible else None,
        "project_code": parent.project_code,
        "project_name": parent.project_name,
    }
    f.scope.scope = "all"
    f.scope.save()
    assert f.client().get(url).json()["parent"]["project_id"] == parent.pk
    parent.is_legacy = True
    parent.project_origin = "NATIVE"
    parent.save(update_fields=["is_legacy", "project_origin"])
    assert f.client().get(url).json()["parent"]["project_id"] is None


def test_parent_link_projection_does_not_add_per_project_queries(family):
    f = family
    f.child(0)
    with CaptureQueriesContext(connection) as queries:
        services.projects(f.actor)
    baseline = len(queries)
    for i in range(1, 5):
        f.child(i)
    with CaptureQueriesContext(connection) as queries:
        result = services.projects(f.actor)
    children = [row for row in result["items"] if row["parent"]]
    assert len(children) == 5
    assert all(row["parent"].get("project_id") == f.parent.pk for row in children)
    assert len(queries) <= baseline
