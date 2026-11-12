import pytest
from pydantic import ValidationError

from modules.annotation.schemas import CustomerCreate, CustomerInput


@pytest.mark.parametrize(
    "value", [None, "", "   ", "项目", "A B", "A-1", "A" * 17, 123, "ｍｃ", "ß"]
)
def test_prefix_rejects_invalid_values(value):
    with pytest.raises(ValidationError):
        CustomerCreate(customer_name="客户", project_prefix=value)


def test_prefix_is_required_and_normalized():
    with pytest.raises(ValidationError):
        CustomerCreate(customer_name="客户")
    assert CustomerCreate(customer_name="客户", project_prefix=" mc01 ").project_prefix == "MC01"


def test_prefix_is_not_an_update_field():
    with pytest.raises(ValidationError):
        CustomerInput(version=1, project_prefix="NEW")


@pytest.mark.django_db
def test_creation_preserves_prefix_and_replay_without_allocating_prefix_sequence(settings):
    from django.contrib.auth.models import Permission
    from ninja.errors import HttpError

    from granular_helpers import create_ready_actor
    from modules.annotation import services
    from modules.annotation.models import Customer, CustomerNumberSequence

    actor, _ = create_ready_actor(settings)
    actor.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    payload = {
        "customer_name": "手填前缀客户",
        "project_prefix": " mc ",
        "idempotency_key": "prefix-create",
    }
    first = services.save_customer(actor, payload)
    replay = services.save_customer(actor, {**payload, "project_prefix": "MC"})
    assert first["customer_id"] == replay["customer_id"]
    row = Customer.objects.get(pk=first["customer_id"])
    assert row.project_prefix == "MC"
    assert CustomerNumberSequence.objects.get(pk="customer").project_prefix_value == 0
    with pytest.raises(HttpError):
        services.save_customer(actor, {"customer_name": "另一客户", "project_prefix": "mc"})
    with pytest.raises(HttpError):
        services.save_customer(
            actor, {"version": row.version, "project_prefix": "CHANGED"}, customer_id=row.pk
        )
    row.refresh_from_db()
    assert row.project_prefix == "MC"
    assert Customer.objects.count() == 1


@pytest.mark.django_db
def test_create_only_permission_accepts_prefix_without_granting_update(settings, client):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.models import Customer
    from modules.iam.models import FeishuIdentity

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="prefix-only")
    for code in (
        "iam.access_finance",
        "annotation.create_customer",
        "iam.fin_customer_customer_name_edit",
        "iam.fin_customer_customer_name_view",
    ):
        grant_operation(person, code)
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    base = "/api/v1/annotation-projects/customers"
    missing = client.post(base, {"customer_name": "必填客户"}, content_type="application/json")
    assert missing.status_code == 422
    result = client.post(
        base,
        {"customer_name": "创建权限客户", "project_prefix": " abc1 "},
        content_type="application/json",
    )
    assert result.status_code == 200, result.content
    row = Customer.objects.get(customer_name="创建权限客户")
    assert row.project_prefix == "ABC1"
    denied = client.patch(
        f"{base}/{row.pk}",
        {"version": row.version, "project_prefix": "OTHER"},
        content_type="application/json",
    )
    assert denied.status_code == 422
    row.refresh_from_db()
    assert row.project_prefix == "ABC1"


@pytest.mark.django_db
def test_historical_lowercase_prefix_is_reserved_and_project_code_uses_manual_prefix(settings):
    from django.contrib.auth.models import Permission
    from django.db import transaction
    from ninja.errors import HttpError

    from granular_helpers import create_ready_actor
    from modules.annotation import services
    from modules.annotation.models import Customer
    from modules.annotation.use_cases.creation import next_code

    actor, _ = create_ready_actor(settings)
    actor.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    legacy = Customer.objects.create(
        customer_code="LEGACY", customer_name="历史客户", project_prefix="mc"
    )
    with pytest.raises(HttpError, match="前缀已被使用"):
        services.save_customer(actor, {"customer_name": "重复客户", "project_prefix": "MC"})
    legacy.refresh_from_db()
    assert legacy.project_prefix == "mc"
    with transaction.atomic():
        first, second = next_code("ABC1"), next_code("ABC1")
    assert first.startswith("ABC1") and first.endswith("0001")
    assert second.startswith("ABC1") and second.endswith("0002")


@pytest.mark.django_db(transaction=True)
def test_concurrent_creation_cannot_reuse_prefix(settings):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.contrib.auth.models import Permission
    from django.db import close_old_connections
    from ninja.errors import HttpError

    from granular_helpers import create_ready_actor
    from modules.annotation import services
    from modules.annotation.models import Customer
    from modules.iam.models import User

    actor, _ = create_ready_actor(settings, suffix="prefix-concurrent")
    actor.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    barrier = Barrier(2)

    def create(index):
        close_old_connections()
        try:
            user = User.objects.get(pk=actor.pk)
            barrier.wait(timeout=10)
            try:
                services.save_customer(
                    user, {"customer_name": f"并发客户{index}", "project_prefix": "DUP"}
                )
                return 200
            except HttpError as error:
                return error.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(create, [1, 2]))
    assert sorted(statuses) == [200, 409]
    assert Customer.objects.filter(project_prefix="DUP").count() == 1
