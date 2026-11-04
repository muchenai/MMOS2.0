from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.utils import timezone
from tests import test_requirement_unpublish as expiry

from granular_helpers import attach_company_fixture, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import ProjectInitiationRequest
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import BusinessPermissionCutover, ProjectAuthorizationPolicy, RoleProfile
from modules.iam.services import active_person_id

pytestmark = pytest.mark.django_db
context = expiry.context
BASE = expiry.BASE


def pm(context, settings, suffix):
    actor, person = create_ready_actor(settings, suffix=suffix)
    if BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR":
        for code in (
            "view_available_requirements",
            "view_application",
            "claim_requirement",
            "submit_application",
            "withdraw_application",
        ):
            grant_operation(
                person,
                "annotation." + code,
                "all" if code == "view_available_requirements" else "self",
            )
    else:
        actor.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename="view_project")
        )
    return actor, person, expiry.authenticated_client(actor)


def claim(context, actor, **changes):
    row = expiry.requirement(context, resource_start_date=timezone.localdate(), **changes)
    result = services.claim_requirement(
        actor, row.pk, {"version": row.version, "idempotency_key": f"claim-{row.pk}"}
    )
    row.refresh_from_db()
    return row, result


def test_claiming_requirement_is_visible_only_with_current_application_scope(context, settings):
    actor, _, client = pm(context, settings, "section-pm")
    _, _, stranger = pm(context, settings, "section-other")
    row, application = claim(context, actor)
    assert row.status == "CLAIMING"
    for viewer, expected in ((context[1], 1), (client, 1), (stranger, 0)):
        result = viewer.get(BASE, {"status": "CLAIMING"})
        assert result.status_code == 200, result.content
        assert result.json()["count"] == expected
        assert viewer.get(BASE, {"status": "CLAIMED"}).json()["count"] == 0
    detail = client.get(f"{BASE}/{row.pk}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["claim"]["application_id"] == application["id"]
    assert detail.json()["source_text"] == ""
    assert not detail.json()["can_claim"]
    assert stranger.get(f"{BASE}/{row.pk}").status_code == 404
    duplicate = services.claim_requirement(
        actor, row.pk, {"version": 1, "idempotency_key": f"claim-{row.pk}"}
    )
    assert duplicate["id"] == application["id"]
    assert ProjectInitiationRequest.objects.filter(requirement=row).count() == 1


def test_return_keeps_claiming_and_approval_completes_claim(context, settings):
    actor, _, client = pm(context, settings, "approval-pm")
    row, app = claim(context, actor)
    app = services.submit_application(actor, app["id"], {"version": app["version"]})
    app = services.review_application(
        context[0],
        app["id"],
        {"version": app["version"], "decision": "RETURN", "reason": "补充资料"},
    )
    row.refresh_from_db()
    assert row.status == "CLAIMING"
    app = services.submit_application(actor, app["id"], {"version": app["version"]})
    app = services.review_application(
        context[0], app["id"], {"version": app["version"], "decision": "APPROVE", "reason": "同意"}
    )
    row.refresh_from_db()
    assert row.status == "CLAIMED"
    assert row.version == 3
    assert app["project_id"] is not None
    audit = BusinessOperation.objects.get(action="requirement.claim_completed", object_id=row.pk)
    assert audit.before["status"] == "CLAIMING"
    assert audit.after["status"] == "CLAIMED"
    assert client.get(BASE, {"status": "CLAIMING"}).json()["count"] == 0
    assert client.get(BASE, {"status": "CLAIMED"}).json()["items"][0]["id"] == row.pk


def test_historical_direct_initiation_also_completes_claim(context):
    admin = context[0]
    person = Person.objects.get(pk=active_person_id(admin))
    attach_company_fixture(person)
    role = RoleProfile.objects.create(group=Group.objects.create(name="section-pmo-policy"))
    ProjectAuthorizationPolicy.objects.update_or_create(
        pk=1, defaults={"department": person.organization, "role": role}
    )
    row, app = claim(context, admin)
    assert row.status == "CLAIMING"
    # Explicit historical fixture: current PM-created entries must use review.
    historical = ProjectInitiationRequest.objects.get(pk=app["id"])
    historical.details.pop("initiation_entry")
    historical.save(update_fields=["details"])
    app = services.direct_initiate_application(admin, app["id"], {"version": app["version"]})
    row.refresh_from_db()
    assert row.status == "CLAIMED"
    assert app["status"] == "APPROVED"


@pytest.mark.parametrize("expired", [False, True])
def test_withdrawal_releases_claiming_with_deadline_rechecked(context, expired):
    row, app = claim(context, context[0])
    assert row.status == "CLAIMING"
    if expired:
        row.expires_at = timezone.now() - timedelta(hours=1)
        row.save(update_fields=["expires_at"])
    assert services.expire_requirements() == 0
    services.withdraw_application(
        context[0], app["id"], {"version": app["version"], "reason": "取消申请"}
    )
    row.refresh_from_db()
    assert row.status == ("OFFLINE" if expired else "AVAILABLE")


def test_granular_deny_self_never_reads_previous_claimant(context, settings):
    if BusinessPermissionCutover.objects.get(pk=1).mode != "GRANULAR":
        return
    actor, person, client = pm(context, settings, "deny-current")
    row, _ = claim(context, actor)
    grant_operation(person, "annotation.view_application", "all")
    grant_operation(person, "annotation.view_application", "self", effect="deny")
    assert client.get(BASE, {"status": "CLAIMING"}).json()["count"] == 0
    assert client.get(f"{BASE}/{row.pk}").status_code == 404
    ProjectInitiationRequest.objects.filter(requirement=row).update(status="WITHDRAWN")
    assert client.get(BASE, {"status": "CLAIMING"}).json()["count"] == 0


def test_all_requirements_keeps_drafts_and_incomplete(context):
    for status in ("DRAFT", "INCOMPLETE", "AVAILABLE", "CLAIMING", "CLAIMED", "OFFLINE"):
        expiry.requirement(context, status=status, name=f"限时需求-{status}")
    assert context[1].get(BASE).json()["count"] == 6
    for status in ("AVAILABLE", "CLAIMING", "CLAIMED", "OFFLINE"):
        result = context[1].get(BASE, {"status": status})
        assert result.status_code == 200
        assert [row["status"] for row in result.json()["items"]] == [status]
