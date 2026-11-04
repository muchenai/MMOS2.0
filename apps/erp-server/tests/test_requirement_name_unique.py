import pytest
from django.db import IntegrityError, transaction
from tests.test_requirement_intake import _actor

from modules.annotation.models import Customer, ProjectRequirement

pytestmark = pytest.mark.django_db
URL = "/api/v1/annotation-projects/requirements"


@pytest.fixture(name="pricing_context")
def requirement_context(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "intake-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["intake-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    client = _actor("NAME-UNIQUE", admin=True)
    customer = Customer.objects.create(
        customer_code="NAME", customer_name="名称校验客户", project_prefix="NAME"
    )
    return client, {"customer_id": customer.pk, "business_type": "标注"}


@pytest.mark.parametrize("name", ["同名需求", " 同名需求 ", "\t同名需求\u3000"])
def test_create_rejects_existing_requirement_name(pricing_context, name):
    client, body = pricing_context
    first = client.post(URL, {**body, "name": "同名需求"}, content_type="application/json")
    assert first.status_code == 200
    second = client.post(URL, {**body, "name": name}, content_type="application/json")
    assert second.status_code == 409
    assert second.json()["detail"] == "需求名称已存在，请使用其他名称"
    assert ProjectRequirement.objects.count() == 1


def test_edit_allows_self_but_rejects_other_name(pricing_context):
    client, body = pricing_context
    first = client.post(URL, {**body, "name": "Alpha"}, content_type="application/json").json()
    second = client.post(URL, {**body, "name": "Beta"}, content_type="application/json").json()
    same = client.patch(
        f"{URL}/{first['id']}",
        {**body, "name": "Alpha", "version": first["version"]},
        content_type="application/json",
    )
    assert same.status_code == 200
    conflict = client.patch(
        f"{URL}/{second['id']}",
        {**body, "name": " alpha ", "version": second["version"]},
        content_type="application/json",
    )
    assert conflict.status_code == 409
    assert ProjectRequirement.objects.get(pk=second["id"]).name == "Beta"


def test_database_rejects_duplicate_name_including_legacy_and_closed():
    ProjectRequirement.objects.create(name="Alpha", status="UNPUBLISHED", is_legacy=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectRequirement.objects.create(name=" ALPHA ", is_legacy=False)


def test_legacy_empty_names_do_not_conflict():
    ProjectRequirement.objects.create(name="", is_legacy=True)
    ProjectRequirement.objects.create(name="", is_legacy=True)


@pytest.mark.django_db(transaction=True)
def test_migration_retains_ids_and_disambiguates_existing_suffix_collisions():
    import importlib

    from django.apps import apps
    from django.db import connection

    migration = importlib.import_module(
        "modules.annotation.migrations.0105_requirement_name_unique"
    )
    constraint = ProjectRequirement._meta.constraints[0]
    with connection.schema_editor(atomic=False) as editor:
        editor.remove_constraint(ProjectRequirement, constraint)
        first = ProjectRequirement.objects.create(name="同名", requirement_code="REQ-1")
        second = ProjectRequirement.objects.create(name=" 同名 ", requirement_code="REQ-2")
        reserved = ProjectRequirement.objects.create(name="同名（REQ-2）", requirement_code="REQ-3")
        unnamed_code = ProjectRequirement.objects.create(name="同名")
        with transaction.atomic():
            migration.disambiguate_names(apps, editor)
        editor.add_constraint(ProjectRequirement, constraint)
    first.refresh_from_db()
    second.refresh_from_db()
    reserved.refresh_from_db()
    unnamed_code.refresh_from_db()
    assert first.name == "同名"
    assert second.name == f"同名（REQ-2-{second.pk}-1）"
    assert reserved.name == "同名（REQ-2）"
    assert unnamed_code.name == f"同名（ID-{unnamed_code.pk}）"
    assert second.version == 2
    assert ProjectRequirement.objects.count() == 4
    with connection.schema_editor(atomic=False) as editor:
        migration.disambiguate_names(apps, editor)
    second.refresh_from_db()
    assert second.version == 2
