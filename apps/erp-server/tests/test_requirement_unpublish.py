import json
from datetime import UTC, datetime, timedelta

import pytest
from django.test import Client
from django.utils import timezone

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import Customer, ProjectInitiationRequest, ProjectRequirement
from modules.audit.models import BusinessOperation
from modules.iam.models import BusinessPermissionCutover, FeishuIdentity

BASE = "/api/v1/annotation-projects/requirements"
pytestmark = pytest.mark.django_db


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def context(request, settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    if request.param == "GRANULAR":
        activate_granular_permissions()
    else:
        BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    admin, _ = create_ready_actor(settings, suffix="expiry-admin")
    admin.is_superuser = admin.is_staff = True
    admin.save()
    client = authenticated_client(admin)
    customer = Customer.objects.create(
        customer_code="DEADLINE", customer_name="截止时间客户", project_prefix="DL"
    )
    return admin, client, customer


def authenticated_client(actor):
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


def requirement(context, **changes):
    return ProjectRequirement.objects.create(
        customer=context[2],
        name=changes.pop("name", f"限时需求-{ProjectRequirement.objects.count() + 1}"),
        business_type="标采",
        pricing_method="计件",
        is_legacy=False,
        **{"status": "AVAILABLE", **changes},
    )


def post(client, path, data):
    return client.post(path, json.dumps(data), content_type="application/json")


def test_create_accepts_optional_precise_deadline(context):
    _, client, customer = context
    payload = {
        "name": "按小时截止",
        "customer_id": customer.pk,
        "business_type": "标采",
        "pricing_method": "计件",
    }
    response = post(client, BASE, {**payload, "expires_at": "2027-01-02T18:00:00+08:00"})
    assert response.status_code == 200, response.content
    row = ProjectRequirement.objects.get(pk=response.json()["id"])
    assert row.expires_at == datetime(2027, 1, 2, 10, tzinfo=UTC)
    response = post(client, BASE, {**payload, "name": "无截止时间需求"})
    assert response.status_code == 200
    assert response.json()["expires_at"] is None


def test_requirement_lists_expose_optional_deadline(context):
    deadline = datetime(2027, 1, 2, 10, tzinfo=UTC)
    timed = requirement(context, expires_at=deadline)
    unlimited = requirement(context)
    for path in (BASE, BASE + "/available"):
        response = context[1].get(path)
        assert response.status_code == 200
        items = {item["id"]: item for item in response.json()["items"]}
        assert datetime.fromisoformat(items[timed.pk]["expires_at"]) == deadline
        assert items[unlimited.pk]["expires_at"] is None


def test_manual_unpublish_records_reason_and_keeps_record(context):
    admin, client, _ = context
    row = requirement(context)
    response = post(
        client, f"{BASE}/{row.pk}/unpublish", {"version": row.version, "reason": "  客户暂停招募  "}
    )
    assert response.status_code == 200
    row.refresh_from_db()
    assert row.status == "OFFLINE"
    assert row.version == 2
    assert row.unpublished_at is not None
    assert row.unpublish_reason == "客户暂停招募"
    assert row.unpublish_source == "MANUAL"
    event = BusinessOperation.objects.get(action="requirement.unpublished", object_id=row.pk)
    assert event.actor_id == admin.pk
    assert event.reason == row.unpublish_reason
    assert not response.json()["can_claim"]
    assert not response.json()["can_unpublish"]
    assert client.get(BASE, {"status": "OFFLINE"}).json()["count"] == 1
    assert (
        post(
            client, f"{BASE}/{row.pk}/unpublish", {"version": row.version, "reason": "再次下架"}
        ).status_code
        == 409
    )
    assert (
        BusinessOperation.objects.filter(action="requirement.unpublished", object_id=row.pk).count()
        == 1
    )


@pytest.mark.parametrize("reason", ["", "   "])
def test_unpublish_requires_reason(context, reason):
    row = requirement(context)
    response = post(
        context[1], f"{BASE}/{row.pk}/unpublish", {"version": row.version, "reason": reason}
    )
    assert response.status_code == 422
    row.refresh_from_db()
    assert row.status == "AVAILABLE"


def test_unpublish_rejects_stale_version_and_claimed_requirement(context):
    row = requirement(context)
    assert (
        post(
            context[1], f"{BASE}/{row.pk}/unpublish", {"version": 99, "reason": "撤下"}
        ).status_code
        == 409
    )
    row.status = "CLAIMED"
    row.save(update_fields=["status"])
    assert (
        post(
            context[1], f"{BASE}/{row.pk}/unpublish", {"version": row.version, "reason": "撤下"}
        ).status_code
        == 409
    )
    row.refresh_from_db()
    assert row.status == "CLAIMED"


def test_unpublish_rejects_view_only_actor(context, settings):
    actor, person = create_ready_actor(settings, suffix="expiry-reader")
    if BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR":
        grant_operation(person, "annotation.view_all_requirements")
    row = requirement(context)
    client = authenticated_client(actor)
    assert (
        post(
            client, f"{BASE}/{row.pk}/unpublish", {"version": row.version, "reason": "无权下架"}
        ).status_code
        == 403
    )
    row.refresh_from_db()
    assert row.status == "AVAILABLE"
    assert not BusinessOperation.objects.filter(
        action="requirement.unpublished", object_id=row.pk
    ).exists()


def test_deadline_excludes_available_pool_and_rejects_claim_before_worker_runs(context, settings):
    row = requirement(context, expires_at=timezone.now() - timedelta(seconds=1))
    actor, person = create_ready_actor(settings, suffix="expiry-pm")
    if BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR":
        for permission, scope in [
            ("view_available_requirements", "all"),
            ("claim_requirement", "self"),
            ("view_application", "self"),
        ]:
            grant_operation(person, "annotation." + permission, scope)
    else:
        from django.contrib.auth.models import Permission

        actor.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename="view_project")
        )
    client = authenticated_client(actor)
    assert client.get(BASE + "/available").json()["count"] == 0
    assert client.get(BASE).json()["count"] == 0
    assert context[1].get(f"{BASE}/{row.pk}").json()["status"] == "OFFLINE"
    response = post(
        client,
        f"{BASE}/{row.pk}/claim",
        {"version": row.version, "idempotency_key": "expired-claim"},
    )
    assert response.status_code == 409
    assert not ProjectInitiationRequest.objects.filter(requirement=row).exists()


def test_expiration_is_idempotent_and_only_affects_available_requirements(context):
    due = requirement(context, expires_at=timezone.now() - timedelta(seconds=1))
    future = requirement(context, expires_at=timezone.now() + timedelta(hours=1))
    no_deadline = requirement(context)
    claimed = requirement(context, status="CLAIMED", expires_at=timezone.now() - timedelta(hours=1))
    draft = requirement(context, status="DRAFT", expires_at=timezone.now() - timedelta(hours=1))
    assert services.expire_requirements() == 1
    assert services.expire_requirements() == 0
    due.refresh_from_db()
    assert due.status == "OFFLINE"
    assert due.unpublish_source == "DEADLINE"
    assert due.version == 2
    for row, expected in [
        (future, "AVAILABLE"),
        (no_deadline, "AVAILABLE"),
        (claimed, "CLAIMED"),
        (draft, "DRAFT"),
    ]:
        row.refresh_from_db()
        assert row.status == expected
    event = BusinessOperation.objects.get(action="requirement.expired", object_id=due.pk)
    assert event.actor_id is None


def test_expired_draft_cannot_be_published(context):
    row = requirement(context, status="DRAFT", expires_at=timezone.now() - timedelta(hours=1))
    assert post(context[1], f"{BASE}/{row.pk}/submit", {"version": row.version}).status_code == 409
    row.refresh_from_db()
    assert row.status == "DRAFT"


def test_deadline_requires_explicit_timezone(context):
    response = post(
        context[1],
        BASE,
        {
            "name": "缺少时区",
            "customer_id": context[2].pk,
            "business_type": "标采",
            "expires_at": "2027-01-02T18:00:00",
        },
    )
    assert response.status_code == 422


def test_old_date_does_not_guess_an_expiry_hour(context):
    row = requirement(context, claim_deadline=timezone.localdate() - timedelta(days=1))
    assert services.expire_requirements() == 0
    assert context[1].get(f"{BASE}/{row.pk}").json()["status"] == "AVAILABLE"


def test_expiry_boundary_is_inclusive_and_visible_in_offline_filter(context, monkeypatch):
    at = timezone.now()
    monkeypatch.setattr(
        "modules.annotation.use_cases.requirement_lifecycle.timezone.now", lambda: at
    )
    row = requirement(context, expires_at=at)
    assert context[1].get(BASE, {"status": "AVAILABLE"}).json()["count"] == 0
    response = context[1].get(BASE, {"status": "OFFLINE"})
    assert response.json()["items"][0]["status"] == "OFFLINE"
    row.refresh_from_db()
    assert row.status == "AVAILABLE"  # GET never writes.
    assert services.expire_requirements() == 1


def test_withdrawing_after_deadline_does_not_reopen_requirement(context):
    row = requirement(context, expires_at=timezone.now() + timedelta(hours=1))
    response = post(
        context[1],
        f"{BASE}/{row.pk}/claim",
        {"version": row.version, "idempotency_key": "before-expiry"},
    )
    assert response.status_code == 200
    application = response.json()
    row.refresh_from_db()
    row.expires_at = timezone.now() - timedelta(seconds=1)
    row.save(update_fields=["expires_at"])
    assert services.expire_requirements() == 0
    response = post(
        context[1],
        f"/api/v1/annotation-projects/applications/{application['id']}/withdraw",
        {"version": application["version"], "reason": "取消申请"},
    )
    assert response.status_code == 200
    row.refresh_from_db()
    assert row.status == "OFFLINE"
    assert row.unpublish_source == "DEADLINE"
    assert ProjectInitiationRequest.objects.get(pk=application["id"]).status == "WITHDRAWN"


def test_audit_failure_rolls_back_expiry(context, monkeypatch):
    row = requirement(context, expires_at=timezone.now() - timedelta(seconds=1))

    def fail(**kwargs):
        raise RuntimeError("Audit unavailable")

    monkeypatch.setattr(
        "modules.annotation.use_cases.requirement_lifecycle.record_business_operation", fail
    )
    with pytest.raises(RuntimeError, match="Audit unavailable"):
        services.expire_requirements()
    row.refresh_from_db()
    assert row.status == "AVAILABLE"
    assert row.version == 1


def test_deadline_task_uses_service_and_is_scheduled(context, settings, monkeypatch):
    from modules.annotation.tasks import expire_requirements_task

    monkeypatch.setattr(services, "expire_requirements", lambda: 7)
    assert expire_requirements_task.run() == {"unpublished": 7}
    assert settings.CELERY_BEAT_SCHEDULE["expire-available-requirements"]["schedule"] == 60.0


def test_editing_an_expired_deadline_cannot_silently_reopen_before_worker_runs(context):
    from modules.annotation.schemas import RequirementInput

    row = requirement(context, expires_at=timezone.now() - timedelta(seconds=1))
    snapshot = context[1].get(f"{BASE}/{row.pk}").json()
    body = {key: snapshot[key] for key in RequirementInput.model_fields}
    body.update(version=row.version, expires_at=(timezone.now() + timedelta(days=1)).isoformat())
    response = context[1].patch(
        f"{BASE}/{row.pk}", json.dumps(body), content_type="application/json"
    )
    assert response.status_code == 200
    row.refresh_from_db()
    assert row.status == "OFFLINE"
    assert (
        BusinessOperation.objects.filter(action="requirement.expired", object_id=row.pk).count()
        == 1
    )
