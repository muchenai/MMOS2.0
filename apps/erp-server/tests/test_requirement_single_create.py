import uuid
from datetime import timedelta

import pytest
from django.utils import timezone
from tests.test_requirement_intake import _actor

from modules.annotation.models import Customer, ProjectRequirement

pytestmark = pytest.mark.django_db
URL = "/api/v1/annotation-projects/requirements"


@pytest.fixture
def context(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "intake-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["intake-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    actor = _actor("ONE-STEP", admin=True)
    customer = Customer.objects.create(
        customer_code="ONE", customer_name="单步客户", project_prefix="ONE"
    )
    return actor, {
        "customer_id": customer.pk,
        "name": "单步需求",
        "business_type": "标注",
        "idempotency_key": str(uuid.uuid4()),
    }


def test_create_is_available_and_replay_does_not_duplicate(context):
    actor, body = context
    first = actor.post(URL, body, content_type="application/json")
    assert first.status_code == 200, first.content
    assert first.json()["status"] == "AVAILABLE"
    again = actor.post(URL, body, content_type="application/json")
    assert again.status_code == 200, again.content
    assert again.json()["id"] == first.json()["id"]
    assert ProjectRequirement.objects.count() == 1
    changed = actor.post(URL, {**body, "name": "不同需求"}, content_type="application/json")
    assert changed.status_code == 409


def test_elapsed_deadline_does_not_save(context):
    actor, body = context
    response = actor.post(
        URL,
        {**body, "expires_at": (timezone.now() - timedelta(hours=1)).isoformat()},
        content_type="application/json",
    )
    assert response.status_code == 422, response.content
    assert not ProjectRequirement.objects.exists()


@pytest.mark.parametrize("status", ["DRAFT", "INCOMPLETE", "ACTIVE"])
def test_saving_old_draft_validates_and_publishes(context, status):
    actor, body = context
    body.pop("idempotency_key")
    row = ProjectRequirement.objects.create(**body, status=status, is_legacy=False, flow_revision=7)
    response = actor.patch(
        f"{URL}/{row.pk}", {**body, "version": row.version}, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "AVAILABLE"


def test_create_only_permission_and_replay_rechecks_permission(settings):
    from django.contrib.auth.models import Permission
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import (
        activate_granular_permissions,
        attach_company_fixture,
        create_ready_actor,
        grant_operation,
    )

    from modules.annotation.services import save_requirement
    from modules.iam.models import PermissionScope

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="requirement-create-only")
    attach_company_fixture(person)
    person.employment_status = "EMPLOYED"
    person.save()
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="create_requirement")
    )
    grant_operation(person, "annotation.create_requirement")
    customer = Customer.objects.create(customer_name="创建权限客户", project_prefix="CP")
    payload = {
        "customer_id": customer.pk,
        "name": "仅创建权限",
        "business_type": "标注",
        "idempotency_key": str(uuid.uuid4()),
    }
    row = save_requirement(actor, payload)
    assert row.status == "AVAILABLE"
    PermissionScope.objects.filter(
        person=person, permission__codename="create_requirement"
    ).delete()
    with pytest.raises(PermissionDenied):
        save_requirement(actor, payload)


def test_offline_save_does_not_republish(context):
    actor, body = context
    body.pop("idempotency_key")
    row = ProjectRequirement.objects.create(
        **body, status="OFFLINE", is_legacy=False, flow_revision=7
    )
    response = actor.patch(
        f"{URL}/{row.pk}", {**body, "version": row.version}, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "OFFLINE"


def test_disabled_customer_rejected_at_creation(context):
    actor, body = context
    Customer.objects.filter(pk=body["customer_id"]).update(status="INACTIVE")
    response = actor.post(URL, body, content_type="application/json")
    assert response.status_code == 422, response.content
    assert response.json()["detail"] == "客户已停用，请重新选择"
    assert not ProjectRequirement.objects.exists()


def test_created_request_replay_survives_customer_disabling(context):
    actor, body = context
    first = actor.post(URL, body, content_type="application/json")
    assert first.status_code == 200
    Customer.objects.filter(pk=body["customer_id"]).update(status="INACTIVE")
    replay = actor.post(URL, body, content_type="application/json")
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]
    assert ProjectRequirement.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_creation_waits_for_customer_disable_transaction(context):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from threading import Event

    from django.db import close_old_connections, transaction

    from modules.organization.services import lock_structure_mutation

    actor, body = context
    entered = Event()

    def create_request():
        close_old_connections()
        try:
            entered.set()
            return actor.post(URL, body, content_type="application/json")
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            lock_structure_mutation()
            Customer.objects.select_for_update().get(pk=body["customer_id"])
            Customer.objects.filter(pk=body["customer_id"]).update(status="INACTIVE")
            pending = pool.submit(create_request)
            assert entered.wait(5)
            with pytest.raises(TimeoutError):
                pending.result(timeout=0.2)
        response = pending.result(timeout=15)
    assert response.status_code == 422, response.content
    assert not ProjectRequirement.objects.exists()


def test_existing_requirement_can_be_edited_after_customer_disabled(context):
    actor, body = context
    first = actor.post(URL, body, content_type="application/json").json()
    Customer.objects.filter(pk=body["customer_id"]).update(status="INACTIVE")
    body.pop("idempotency_key")
    response = actor.patch(
        f"{URL}/{first['id']}",
        {**body, "name": "修改已有需求", "version": first["version"]},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["name"] == "修改已有需求"
