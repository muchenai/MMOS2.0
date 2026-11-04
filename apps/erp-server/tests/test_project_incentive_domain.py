"""Approved source facts, immutable association, and independent view scopes."""

from datetime import date

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests import test_granular_project_operations as granular

from granular_helpers import grant_operation
from modules.annotation import services
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db
ctx = granular.ctx


def test_incentive_services_are_public():
    for name in (
        "apply_project_incentive_source",
        "project_incentive_plans",
        "project_incentive_plan_detail",
        "associate_project_incentive_plan",
        "authorize_project_incentive_attachment",
    ):
        assert callable(getattr(services, name, None)), name


@pytest.fixture
def source(ctx):
    from modules.integration.models import ProjectIncentiveSource

    return ProjectIncentiveSource.objects.create(
        company=Organization.objects.get(organization_type="COMPANY"),
        app_id="project-app",
        tenant_key="test-tenant",
        approval_code="3F3054C4-7F77-4C43-BA19-7D9C83726514",
        enabled=True,
        activated_at=timezone.now(),
    )


def apply(source, instance="instance-one", **changes):
    return services.apply_project_incentive_source(
        source.pk,
        source.generation,
        instance,
        {
            "status": "APPROVED",
            "digest": "a" * 64,
            "serial_number": "SN-1",
            "project_name": " 项目 ",
            "execution_date": date(2026, 11, 1),
            "approved_at": timezone.now(),
            "applicant_name": "申请人",
            **changes,
        },
    )


def test_approved_exact_name_is_linked_once_and_dates_do_not_mutate_project(ctx, source):
    plan = apply(source)
    assert plan.project_id == ctx.project.pk
    assert plan.association_status == "LINKED"
    assert plan.version == 1
    before_date = ctx.project.started_on
    same = apply(source)
    assert same.pk == plan.pk and same.version == 1
    assert plan.revisions.count() == 1
    ctx.project.refresh_from_db()
    assert ctx.project.started_on == before_date


def test_pending_source_creates_nothing_and_reverted_preserves_approved_history(ctx, source):
    assert apply(source, status="PENDING") is None
    plan = apply(source)
    changed = apply(source, status="REVERTED", digest="b" * 64)
    assert changed.pk == plan.pk and not changed.is_current
    assert changed.project_id == ctx.project.pk and changed.revisions.count() == 2
    assert changed.revisions.order_by("version").first().source_status == "APPROVED"


def test_source_generation_and_disabled_source_fail_closed(ctx, source):
    source.generation += 1
    source.save()
    with pytest.raises(HttpError) as error:
        services.apply_project_incentive_source(source.pk, source.generation - 1, "stale", {})
    assert error.value.status_code == 409
    source.enabled = False
    source.save()
    with pytest.raises(HttpError):
        apply(source)


def test_multiple_companies_blocks_association_without_pm_company_inference(ctx, source):
    Organization.objects.create(
        organization_code="second", organization_name="第二公司", organization_type="COMPANY"
    )
    plan = apply(source)
    assert plan.project_id is None and plan.association_status == "COMPANY_SCOPE_UNRESOLVED"


def test_source_rename_does_not_move_existing_plan(ctx, source):
    plan = apply(source)
    changed = apply(source, project_name="另一个项目", digest="c" * 64)
    assert changed.pk == plan.pk and changed.project_id == ctx.project.pk
    assert changed.source_project_name == "另一个项目"
    assert plan.revisions.order_by("version").first().source_project_name == " 项目 "


def test_distinct_approved_instances_remain_distinct_plans(ctx, source):
    first = apply(source)
    second = apply(source, instance="instance-two")
    assert first.pk != second.pk and first.project_id == second.project_id


def test_disabled_or_changed_identity_cannot_serve_previously_archived_material(ctx, source):
    plan = apply(source)
    for code in ("view_project", "view_project_incentive_plans"):
        grant_operation(ctx.person, "annotation." + code)
    source.tenant_key = "different-tenant"
    source.save()
    with pytest.raises(HttpError) as error:
        services.authorize_project_incentive_attachment(ctx.actor, plan.pk)
    assert error.value.status_code == 409


def test_paused_polling_preserves_archived_approval_with_unchanged_source_identity(ctx, source):
    plan = apply(source)
    for code in ("view_project", "view_project_incentive_plans"):
        grant_operation(ctx.person, "annotation." + code)
    source.enabled = False
    source.generation += 1
    source.save()
    identity = services.authorize_project_incentive_attachment(ctx.actor, plan.pk)
    assert identity["generation"] == plan.generation
    assert services.project_incentive_plans(ctx.actor, ctx.project.pk)["items"][0]["is_current"]


def test_unknown_source_result_does_not_destroy_previous_facts(ctx, source):
    plan = apply(source)
    with pytest.raises(HttpError):
        apply(source, status="UNKNOWN", digest="d" * 64)
    plan.refresh_from_db()
    assert plan.is_current and plan.source_status == "APPROVED"
    assert plan.revisions.count() == 1


def test_plan_and_sensitive_permissions_intersect_project_view(ctx, source):
    plan = apply(source)
    grant_operation(ctx.person, "annotation.view_project", "self")
    with pytest.raises(PermissionDenied):
        services.project_incentive_plans(ctx.actor, ctx.project.pk)
    grant_operation(ctx.person, "annotation.view_project_incentive_plans", "self")
    assert services.project_incentive_plans(ctx.actor, ctx.project.pk)["total"] == 1
    identity = services.authorize_project_incentive_attachment(ctx.actor, plan.pk)
    assert identity["source_id"] == source.pk
    with pytest.raises(PermissionDenied):
        services.authorize_project_incentive_attachment(ctx.actor, plan.pk, sensitive=True)
    grant_operation(ctx.person, "annotation.view_project_incentive_sensitive_attachments", "self")
    assert services.authorize_project_incentive_attachment(ctx.actor, plan.pk, sensitive=True)
    grant_operation(ctx.person, "annotation.view_project", "all", effect="deny")
    with pytest.raises((PermissionDenied, HttpError)):
        services.authorize_project_incentive_attachment(ctx.actor, plan.pk, sensitive=True)


def test_manual_association_requires_current_version_and_is_idempotent(ctx, source):
    from modules.audit.models import BusinessOperation

    plan = apply(source, project_name="待关联")
    for code in ("view_project", "view_project_incentive_plans", "link_project_incentive_plans"):
        grant_operation(ctx.person, "annotation." + code)
    data = {"project_id": ctx.project.pk, "version": plan.version, "request_id": "association-1"}
    result = services.associate_project_incentive_plan(ctx.actor, plan.pk, data)
    assert result["project_id"] == ctx.project.pk
    assert services.associate_project_incentive_plan(ctx.actor, plan.pk, data) == result
    assert BusinessOperation.objects.filter(action="project_incentive.associated").count() == 1
    with pytest.raises(HttpError) as error:
        services.associate_project_incentive_plan(
            ctx.actor, plan.pk, {**data, "request_id": "other"}
        )
    assert error.value.status_code == 409


def test_manual_association_rejects_multi_company_scope(ctx, source):
    plan = apply(source, project_name="待关联")
    for code in ("view_project", "view_project_incentive_plans", "link_project_incentive_plans"):
        grant_operation(ctx.person, "annotation." + code)
    Organization.objects.create(
        organization_code="second", organization_name="第二公司", organization_type="COMPANY"
    )
    with pytest.raises(HttpError) as error:
        services.associate_project_incentive_plan(
            ctx.actor,
            plan.pk,
            {"project_id": ctx.project.pk, "version": plan.version, "request_id": "cross-company"},
        )
    assert error.value.status_code == 409
    plan.refresh_from_db()
    assert plan.project_id is None


def test_plan_self_scope_cannot_read_other_pm_even_with_project_all(ctx, source):
    from django.http import Http404

    plan = apply(source)
    grant_operation(ctx.other_person, "annotation.view_project")
    grant_operation(ctx.other_person, "annotation.view_project_incentive_plans", "self")
    with pytest.raises((PermissionDenied, Http404)):
        services.project_incentive_plan_detail(ctx.other, plan.pk)


def test_unmatched_list_and_detail_do_not_expose_another_company_source(ctx, source):
    from modules.integration.models import ProjectIncentiveSource

    company = Organization.objects.create(
        organization_code="unrelated", organization_name="无关公司", organization_type="COMPANY"
    )
    other_source = ProjectIncentiveSource.objects.create(
        company=company,
        app_id="other-project-app",
        tenant_key="test-tenant",
        approval_code=source.approval_code,
        enabled=True,
        activated_at=timezone.now(),
    )
    plan = apply(other_source)
    for code in ("view_project_incentive_plans", "link_project_incentive_plans"):
        grant_operation(ctx.person, "annotation." + code)
    assert services.unmatched_project_incentive_plans(ctx.actor)["total"] == 0
    with pytest.raises(PermissionDenied):
        services.project_incentive_plan_detail(ctx.actor, plan.pk)


def test_source_revision_is_immutable_in_database(ctx, source):
    from django.db import DatabaseError, transaction

    plan = apply(source)
    with pytest.raises(DatabaseError), transaction.atomic():
        plan.revisions.update(source_status="REJECTED")
    with pytest.raises(DatabaseError), transaction.atomic():
        plan.revisions.all().delete()
    assert plan.revisions.get().source_status == "APPROVED"


def test_source_entry_requires_sensitive_permission_and_uses_only_official_applink(ctx, source):
    from urllib.parse import parse_qs, urlsplit

    plan = apply(source, instance="498f5d9b-138b-4ed4-ab4c-bbdaf32f9956")
    for code in ("view_project", "view_project_incentive_plans"):
        grant_operation(ctx.person, "annotation." + code)
    assert services.project_incentive_plan_detail(ctx.actor, plan.pk)["source_entry_url"] is None
    grant_operation(ctx.person, "annotation.view_project_incentive_sensitive_attachments")
    link = services.project_incentive_plan_detail(ctx.actor, plan.pk)["source_entry_url"]
    assert link is not None
    parsed = urlsplit(link)
    assert parsed.scheme == "https" and parsed.netloc == "applink.feishu.cn"
    assert parse_qs(parsed.query)["path"] == [
        "pc/pages/in-process/index?instanceId=498f5d9b-138b-4ed4-ab4c-bbdaf32f9956"
    ]


def test_incentive_permissions_are_manual_only():
    from modules.iam.permission_catalog import BUSINESS_CATALOG
    from modules.iam.use_cases.permission_conversion import (
        MANUAL_ONLY_OPERATIONS,
        mapped_operations,
    )

    codes = {
        "annotation.view_project_incentive_plans",
        "annotation.view_project_incentive_sensitive_attachments",
        "annotation.link_project_incentive_plans",
        "integration.manage_project_incentive_sync",
        "integration.retry_project_incentive_sync",
    }
    assert codes <= BUSINESS_CATALOG.keys()
    assert codes <= MANUAL_ONLY_OPERATIONS
    assert not codes.intersection(
        code for code, _ in mapped_operations("annotation.manage_all_projects", "all", "allow")
    )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_capabilities_require_explicit_incentive_grants_and_view_intersection(ctx, mode):
    from django.contrib.auth.models import Permission

    from modules.annotation.use_cases.access import operation_capabilities
    from modules.iam.models import BusinessPermissionCutover

    BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)

    def grant(code):
        if mode == "GRANULAR":
            return grant_operation(ctx.person, code)
        app_label, codename = code.split(".")
        ctx.actor.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=codename)
        )

    grant("annotation.view_project")
    assert not operation_capabilities(ctx.actor)["annotation.view_project_incentive_plans"]
    grant("annotation.view_project_incentive_plans")
    grant("annotation.link_project_incentive_plans")
    grant("integration.manage_project_incentive_sync")
    grant("integration.retry_project_incentive_sync")
    capabilities = operation_capabilities(ctx.actor)
    assert capabilities["annotation.view_project_incentive_plans"]
    assert not capabilities["annotation.view_project_incentive_sensitive_attachments"]
    assert capabilities["annotation.link_project_incentive_plans"]
    assert capabilities["integration.manage_project_incentive_sync"]
    assert capabilities["integration.retry_project_incentive_sync"]
    if mode == "GRANULAR":
        grant_operation(ctx.person, "annotation.view_project", "all", effect="deny")
    else:
        ctx.actor.user_permissions.remove(Permission.objects.get(codename="view_project"))
    assert not operation_capabilities(ctx.actor)["annotation.view_project_incentive_plans"]


def test_plan_list_query_count_does_not_grow_with_page_size(ctx, source):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    for code in ("view_project", "view_project_incentive_plans"):
        grant_operation(ctx.person, "annotation." + code)
    apply(source)
    with CaptureQueriesContext(connection) as one:
        assert services.project_incentive_plans(ctx.actor, ctx.project.pk)["total"] == 1
    for number in range(2, 21):
        apply(source, instance=f"instance-{number}")
    with CaptureQueriesContext(connection) as page:
        result = services.project_incentive_plans(ctx.actor, ctx.project.pk)
    assert len(result["items"]) == 20
    assert len(page) <= len(one) + 1


def test_http_list_and_detail_respect_independent_plan_permission(ctx, source, client, settings):
    from modules.iam.models import FeishuIdentity

    plan = apply(source)
    settings.SESSION_COOKIE_SECURE = False
    grant_operation(ctx.person, "annotation.view_project", "self")
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    path = f"/api/v1/annotation-projects/projects/{ctx.project.pk}/incentive-plans"
    assert client.get(path).status_code == 403
    grant_operation(ctx.person, "annotation.view_project_incentive_plans", "self")
    response = client.get(path)
    assert response.status_code == 200, response.content
    assert response.json()["items"][0]["id"] == plan.pk
    detail = client.get(f"/api/v1/annotation-projects/incentive-plans/{plan.pk}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["attachments"] == []
    assert detail.json()["source_entry_url"] is None
