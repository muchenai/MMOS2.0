"""Revision seven ordinary initiation is reviewed; withdrawal releases the requirement."""

from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone
from tests.test_pmo_project_initiation import BASE, grant, ok, post
from tests.test_pmo_project_initiation import case as case
from tests.test_requirement_unpublish import context as context
from tests.test_requirement_unpublish import requirement

from modules.annotation.models import Project, ProjectInitiationRequest
from modules.approval.models import ApprovalTask
from modules.iam.models import AuthorizationBinding, ProjectAuthorizationPolicy

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def revision(settings):
    settings.PROJECT_FLOW_REVISION = 7


def claim(f, actor=None):
    return ok(
        post(
            (actor or f.pm).client,
            f"requirements/{f.requirement.pk}/claim",
            {
                "version": f.requirement.version,
                "idempotency_key": str(uuid4()),
            },
        )
    )


def action(actor, app, operation, **kwargs):
    return post(
        actor.client, f"applications/{app['id']}/{operation}", {"version": app["version"], **kwargs}
    )


def test_new_claim_from_old_requirement_is_revision_seven_and_reviews(case):
    app = claim(case)
    assert app["flow_revision"] == 7
    assert not app["can_direct_initiate"]
    app = ok(action(case.pm, app, "submit"))
    app = ok(action(case.pmo, app, "review", decision="APPROVE"))
    project = Project.objects.get(pk=app["project_id"])
    assert project.flow_revision == 7
    assert project.status == "TRIAL"


def test_revision_seven_rejects_pmo_designation_but_keeps_child_authority(case):
    assert post(case.pmo.client, "applications/pmo", case.payload).status_code == 403
    capabilities = ok(case.pmo.client.get(BASE + "capabilities"))
    assert not capabilities["can_pmo_ordinary_initiate"]
    assert not capabilities["can_direct_create_project"]
    assert capabilities["operations"]["annotation.assign_application_pm"]
    assert not ProjectInitiationRequest.objects.exists()


def test_dual_role_cannot_bypass_or_review_own_ordinary_application(case):
    grant(case.pmo.user, case.pmo.person, "claim_requirement", "self")
    for code in (
        "view_project",
        "view_application",
        "approve_application",
        "return_application",
        "manage_all_projects",
    ):
        grant(case.other.user, case.other.person, code)
    policy = ProjectAuthorizationPolicy.objects.get(pk=1)
    AuthorizationBinding.objects.create(
        role=policy.role, person=case.other.person, target_type="person", reason="test"
    )
    app = claim(case, case.pmo)
    assert not app["can_direct_initiate"]
    assert app["can_submit"]
    assert action(case.pmo, app, "direct-initiate").status_code == 403
    app = ok(action(case.pmo, app, "submit"))
    assert action(case.pmo, app, "review", decision="APPROVE").status_code == 403
    assert app["project_id"] is None


@pytest.mark.parametrize("forced", [False, True])
@pytest.mark.parametrize("stage", ["EDITING", "SUBMITTED", "RETURNED"])
def test_withdraw_releases_claim_and_keeps_history(case, forced, stage):
    app = claim(case)
    if stage != "EDITING":
        app = ok(action(case.pm, app, "submit"))
    if stage == "RETURNED":
        app = ok(action(case.pmo, app, "review", decision="RETURN", reason="补充资料"))
    grant(case.pmo.user, case.pmo.person, "force_withdraw_application")
    app = ok(
        action(
            case.pmo if forced else case.pm,
            app,
            "force-withdraw" if forced else "withdraw",
            reason="取消承接",
        )
    )
    case.requirement.refresh_from_db()
    assert case.requirement.status == "AVAILABLE"
    detail = ok(case.pm.client.get(BASE + f"requirements/{case.requirement.pk}"))
    assert detail["claim"] is None and detail["can_claim"]
    assert not app["can_edit"] and not app["can_submit"]
    assert action(case.pm, app, "submit").status_code == 409
    assert not ApprovalTask.objects.filter(status="PENDING").exists()
    new = claim(case, case.other)
    assert new["id"] != app["id"]
    assert action(case.pm, app, "submit").status_code == 409
    stored = ProjectInitiationRequest.objects.get(pk=app["id"])
    assert stored.status == "WITHDRAWN"
    assert stored.details["withdrawal_history"][0]["reason"] == "取消承接"
    if stage == "RETURNED":
        assert stored.details["review_history"][0]["reason"] == "补充资料"


def test_withdraw_expired_requirement_goes_offline(case):
    app = claim(case)
    case.requirement.expires_at = timezone.now() - timedelta(hours=1)
    case.requirement.save(update_fields=["expires_at"])
    ok(action(case.pm, app, "withdraw", reason="取消承接"))
    case.requirement.refresh_from_db()
    assert case.requirement.status == "OFFLINE"
    assert case.requirement.unpublish_source == "DEADLINE"


def test_new_requirement_optional_unpublish_and_controlled_relist(context):
    actor, client, customer = context
    response = post(
        client,
        "requirements",
        {"name": "新需求", "customer_id": customer.pk, "business_type": "标注"},
    )
    row = ok(response)
    assert row["flow_revision"] == 7
    row = ok(post(client, f"requirements/{row['id']}/submit", {"version": row["version"]}))
    row = ok(post(client, f"requirements/{row['id']}/unpublish", {"version": row["version"]}))
    assert row["unpublish_source"] == "MANUAL" and row["can_relist"]
    row = ok(post(client, f"requirements/{row['id']}/relist", {"version": row["version"]}))
    assert row["status"] == "AVAILABLE"


@pytest.mark.parametrize(
    "status,expired", [("CLAIMING", False), ("CLAIMED", False), ("OFFLINE", True)]
)
def test_relist_rechecks_status_and_deadline(context, status, expired):
    row = requirement(
        context,
        status=status,
        flow_revision=7,
        expires_at=timezone.now() - timedelta(seconds=1) if expired else None,
    )
    assert (
        post(context[1], f"requirements/{row.pk}/relist", {"version": row.version}).status_code
        == 409
    )


@pytest.mark.django_db(transaction=True)
def test_two_pms_race_only_one_claim_succeeds(case):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    barrier = Barrier(2)

    def attempt(actor):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return post(
                actor.client,
                f"requirements/{case.requirement.pk}/claim",
                {
                    "version": case.requirement.version,
                    "idempotency_key": str(uuid4()),
                },
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [case.pm, case.other]))
    assert sorted(results) == [200, 409]
    assert ProjectInitiationRequest.objects.filter(requirement=case.requirement).count() == 1


def test_claim_replay_keeps_original_application_and_claim(case):
    payload = {"version": case.requirement.version, "idempotency_key": str(uuid4())}
    first = ok(post(case.pm.client, f"requirements/{case.requirement.pk}/claim", payload))
    second = ok(post(case.pm.client, f"requirements/{case.requirement.pk}/claim", payload))
    assert second["id"] == first["id"] and second["version"] == first["version"]
    assert ProjectInitiationRequest.objects.count() == 1


@pytest.mark.parametrize("expired,status", [(True, "AVAILABLE"), (False, "OFFLINE")])
def test_new_claim_rechecks_deadline_and_listing_status(case, expired, status):
    case.requirement.status = status
    case.requirement.expires_at = timezone.now() - timedelta(seconds=1) if expired else None
    case.requirement.save()
    result = post(
        case.pm.client,
        f"requirements/{case.requirement.pk}/claim",
        {
            "version": case.requirement.version,
            "idempotency_key": str(uuid4()),
        },
    )
    assert result.status_code == 409
    assert not ProjectInitiationRequest.objects.exists()


def test_switch_keeps_saved_legacy_pmo_draft_behavior(case, settings):
    settings.PROJECT_FLOW_REVISION = 1
    app = ok(post(case.pmo.client, "applications/pmo", case.payload))
    settings.PROJECT_FLOW_REVISION = 7
    replay = ok(post(case.pmo.client, "applications/pmo", case.payload))
    assert replay["id"] == app["id"] and replay["flow_revision"] == 1
    assert replay["can_direct_initiate"]
    result = ok(action(case.pmo, replay, "direct-initiate"))
    assert Project.objects.get(pk=result["project_id"]).flow_revision == 1


def test_claim_permission_revocation_blocks_replay(case):
    from tests.granular_helpers import grant_operation

    from modules.iam.models import BusinessPermissionCutover

    payload = {"version": case.requirement.version, "idempotency_key": str(uuid4())}
    ok(post(case.pm.client, f"requirements/{case.requirement.pk}/claim", payload))
    if BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR":
        grant_operation(case.pm.person, "annotation.claim_requirement", "self", effect="deny")
    else:
        grant_operation(case.pm.person, "annotation.view_project", "self", effect="deny")
    assert (
        post(case.pm.client, f"requirements/{case.requirement.pk}/claim", payload).status_code
        == 403
    )


def test_relist_rejects_stale_version_and_view_only_actor(context, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation
    from tests.test_requirement_unpublish import authenticated_client

    row = requirement(context, status="OFFLINE", flow_revision=7)
    assert post(context[1], f"requirements/{row.pk}/relist", {"version": 99}).status_code == 409
    actor, person = create_ready_actor(settings, suffix="rev7-viewer")
    grant_operation(person, "annotation.view_all_requirements")
    assert (
        post(
            authenticated_client(actor), f"requirements/{row.pk}/relist", {"version": row.version}
        ).status_code
        == 403
    )


def test_relist_capability_matches_inactive_customer_rejection(context):
    row = requirement(context, status="OFFLINE", flow_revision=7)
    row.customer.status = "INACTIVE"
    row.customer.save(update_fields=["status"])
    detail = ok(context[1].get(BASE + f"requirements/{row.pk}"))
    assert not detail["can_relist"]
    assert (
        post(context[1], f"requirements/{row.pk}/relist", {"version": row.version}).status_code
        == 409
    )


def test_new_revision_blocks_legacy_direct_creation_endpoint(case):
    case.requirement.status = "ACTIVE"
    case.requirement.save(update_fields=["status"])
    response = post(
        case.pmo.client,
        "projects",
        {
            "idempotency_key": str(uuid4()),
            "project_name": "不可旁路的新项目",
            "requirement_id": case.requirement.pk,
            "purpose": "测试",
            "pm_id": case.pm.person.pk,
        },
    )
    assert response.status_code == 409
    assert not ProjectInitiationRequest.objects.exists()


@pytest.mark.parametrize("expired", [False, True])
def test_repair_stranded_withdrawals_is_safe_and_idempotent(case, expired):
    from importlib import import_module
    from types import SimpleNamespace

    from django.apps import apps
    from django.db import connection

    from modules.annotation.models import ProjectRequirement
    from modules.audit.models import BusinessOperation

    app = claim(case)
    ProjectInitiationRequest.objects.filter(pk=app["id"]).update(status="WITHDRAWN")
    if expired:
        ProjectRequirement.objects.filter(pk=case.requirement.pk).update(
            expires_at=timezone.now() - timedelta(hours=1)
        )
    repair = import_module("modules.annotation.migrations.0091_release_withdrawn_requirements")
    repair.release_withdrawn_requirements(apps, SimpleNamespace(connection=connection))
    case.requirement.refresh_from_db()
    assert case.requirement.status == ("OFFLINE" if expired else "AVAILABLE")
    version = case.requirement.version
    repair.release_withdrawn_requirements(apps, SimpleNamespace(connection=connection))
    case.requirement.refresh_from_db()
    assert case.requirement.version == version
    assert BusinessOperation.objects.filter(action="requirement.withdrawal_repaired").count() == 1
    assert ProjectInitiationRequest.objects.get(pk=app["id"]).status == "WITHDRAWN"


def test_repair_keeps_current_claim_and_existing_project(case):
    from importlib import import_module
    from types import SimpleNamespace

    from django.apps import apps
    from django.db import connection

    app = claim(case)
    ProjectInitiationRequest.objects.create(
        requirement=case.requirement,
        status="WITHDRAWN",
        flow_revision=7,
        actor=case.pm.user,
        responsible_pm=case.pm.person,
    )
    repair = import_module("modules.annotation.migrations.0091_release_withdrawn_requirements")
    repair.release_withdrawn_requirements(apps, SimpleNamespace(connection=connection))
    case.requirement.refresh_from_db()
    assert case.requirement.status == "CLAIMING"
    ProjectInitiationRequest.objects.filter(pk=app["id"]).update(status="WITHDRAWN")
    case.parent.requirement = case.requirement
    case.parent.save(update_fields=["requirement"])
    repair.release_withdrawn_requirements(apps, SimpleNamespace(connection=connection))
    case.requirement.refresh_from_db()
    assert case.requirement.status == "CLAIMING"
